import asyncio
import json
from datetime import date, timedelta

import httpx
import pytest

from app import cli
from app.adapters.wechat_history import WechatSettings, build_wechat_registry
from app.agent.llm_client import ToolCall
from app.config import Settings
from app.tools.executor import ToolExecutor

WECHAT = WechatSettings("history-test", "cloudbase-test-access-token")
OPENID = "test-owner-openid"
HOST = "history-test.api.tcloudbasegateway.com"
PATH = "/v1/database/instances/(default)/databases/(default)/collections/yima_records/documents"
MODEL = Settings(f"https://{HOST}/v1", "test-model", "model-test-key", 30, 3, 6, 24_000)
START = {"_openid": OPENID, "date": "2025-01-01", "periodPhase": "开始"}
END = {"_openid": OPENID, "date": "2025-01-04", "isPeriodEnd": True}
SPORTS = [
    {"_openid": OPENID, "date": "2025-01-02", "sportsDetail": [
        {"type": "travel", "minutes": {"$numberInt": "2"}, "distance": 99},
        {"type": "yoga", "minutes": "10"},
        {"type": "unknown", "minutes": 10},
    ]},
    {"_openid": OPENID, "date": "2025-01-04", "sportsDetail": [
        {"type": "run", "minutes": {"$numberLong": "25"}, "distance": {"$numberDouble": "2.5"}},
    ]},
]


def query(request):
    assert request.method == "GET"
    assert request.url.host == HOST
    assert request.url.path == PATH
    assert request.headers["authorization"] == "Bearer " + WECHAT.token
    assert request.headers["cache-control"] == "no-cache, no-store"
    result = json.loads(request.url.params["query"])
    assert result["_openid"] == OPENID
    projection = json.loads(request.url.params["projection"])
    assert projection["_id"] == 0
    assert projection["_openid"] == projection["date"] == 1
    return result, projection


async def test_wechat_mode_queries_database_and_passes_only_mapped_history_to_model(monkeypatch, caplog):
    caplog.set_level("INFO", logger=cli.__name__)
    cloud_queries = []
    model_calls = 0

    def reply(call=None, content=None):
        message = {"role": "assistant", "content": content}
        if call:
            message["tool_calls"] = [call.as_message_item()]
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "tool_calls" if call else "stop",
            "message": message,
        }]})

    async def respond(request):
        nonlocal model_calls
        if request.url.path == PATH:
            filters, projection = query(request)
            cloud_queries.append(filters)
            if len(cloud_queries) == 1:
                assert projection == {
                    "_id": 0, "_openid": 1, "date": 1, "isPeriodStart": 1,
                    "isPeriodEnd": 1, "periodPhase": 1,
                }
                assert "$or" in filters
                assert json.loads(request.url.params["order"]) == [{"field": "date", "direction": "desc"}]
                rows = [END, START]
            else:
                assert projection == {"_id": 0, "_openid": 1, "date": 1, "sportsDetail": 1}
                assert json.loads(request.url.params["order"]) == [{"field": "date", "direction": "asc"}]
                rows = SPORTS

            return httpx.Response(
                200, json={"offset": 0, "limit": 100, "list": [{**row, "note": "private note"} for row in rows]},
                headers={"Set-Cookie": "cloud_session=cloud-only; Path=/; Secure"},
            )

        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer model-test-key"
        assert "cookie" not in request.headers
        for private in (WECHAT.token, OPENID, "private note", "_openid", "sportsDetail"):
            assert private not in request.content.decode()
        messages = json.loads(request.content)["messages"]
        assert "微信小程序历史记录" in messages[0]["content"]
        model_calls += 1
        if model_calls == 1:
            return reply(ToolCall("period-id", "get_recent_periods", '{"limit": 1}'))
        if model_calls == 2:
            assert messages[-1]["tool_call_id"] == "period-id"
            period = json.loads(messages[-1]["content"])["data"][0]
            assert period == {
                "start_date": START["date"], "end_date": END["date"],
                "source_id": f"wechat-period:{START['date']}", "actual": True,
            }
            arguments = {key: period[key] for key in ("start_date", "end_date")}
            return reply(ToolCall("exercise-id", "get_exercises", json.dumps(arguments)))
        assert messages[-1]["tool_call_id"] == "exercise-id"
        exercises = json.loads(messages[-1]["content"])["data"]
        assert [record["type"] for record in exercises] == ["旅行", "瑜伽", "跑步"]
        assert (exercises[0]["minutes"], exercises[0]["days"]) == (None, 2)
        assert all("distance" not in record for record in exercises[:2])
        assert (exercises[2]["minutes"], exercises[2]["distance"]) == (25, 2.5)
        return reply(content="该区间有旅行 2 天、瑜伽 10 分钟和跑步 25 分钟。")

    client_class = httpx.AsyncClient
    monkeypatch.setattr(
        "app.cli.httpx.AsyncClient",
        lambda: client_class(transport=httpx.MockTransport(respond)),
    )
    result = await cli.run_query("最近一次实际经期期间有哪些活动？", MODEL, wechat=WECHAT, openid=OPENID)

    assert (result.status, result.answer, result.steps) == (
        "completed", "该区间有旅行 2 天、瑜伽 10 分钟和跑步 25 分钟。", 3,
    )
    assert len(cloud_queries) == 2
    assert "数据源 · 微信云数据库（真实记录）" in caplog.text
    assert cloud_queries[1]["date"] == {"$gte": START["date"], "$lte": END["date"]}


async def test_database_reads_again_on_each_tool_call_and_preserves_open_period():
    calls = 0

    async def respond(request):
        nonlocal calls
        query(request)
        calls += 1
        rows = [END, START] if calls == 2 else [START]
        return httpx.Response(200, json={"list": rows})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        executor = ToolExecutor(build_wechat_registry(http, WECHAT, openid=OPENID))
        unrecognized = await executor.execute("get_recent_periods", '{"user_id":"another-user"}')
        first = await executor.execute("get_recent_periods", '{"limit": 1}')
        second = await executor.execute("get_recent_periods", '{"limit": 1}')

    assert unrecognized.error_code == "invalid_arguments"
    assert calls == 2
    assert json.loads(first.content)["data"][0]["end_date"] is None
    assert json.loads(second.content)["data"][0]["end_date"] == END["date"]


async def test_recent_periods_collect_multiple_cycles_newest_first():
    earlier_start = {"_openid": OPENID, "date": "2024-12-20", "periodPhase": "开始"}
    earlier_end = {"_openid": OPENID, "date": "2024-12-24", "isPeriodEnd": True}

    async def respond(request):
        query(request)
        return httpx.Response(200, json={"list": [END, START, earlier_end, earlier_start]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        executor = ToolExecutor(build_wechat_registry(http, WECHAT, openid=OPENID))
        one = await executor.execute("get_recent_periods", '{"limit": 1}')
        two = await executor.execute("get_recent_periods", '{"limit": 2}')

    assert [item["start_date"] for item in json.loads(one.content)["data"]] == [START["date"]]
    assert [item["start_date"] for item in json.loads(two.content)["data"]] == [
        START["date"], earlier_start["date"],
    ]
    assert [item["end_date"] for item in json.loads(two.content)["data"]] == [
        END["date"], earlier_end["date"],
    ]


async def test_latest_exercise_pages_past_invalid_entries_and_keeps_same_day_records(monkeypatch):
    monkeypatch.setattr("app.adapters.wechat_history._PAGE_SIZE", 1)
    recent = {"_openid": OPENID, "date": "2025-01-06", "sportsDetail": [{"type": "unknown"}]}
    responses = iter([[recent], [SPORTS[0]]])
    filters_seen = []

    async def respond(request):
        filters, projection = query(request)
        filters_seen.append(filters)
        assert projection == {"_id": 0, "_openid": 1, "date": 1, "sportsDetail": 1}
        assert json.loads(request.url.params["order"]) == [{"field": "date", "direction": "desc"}]
        return httpx.Response(200, json={"list": next(responses)})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        executor = ToolExecutor(build_wechat_registry(http, WECHAT, openid=OPENID))
        result = await executor.execute("get_latest_exercise", "{}")
    assert result.error_code is None
    data = json.loads(result.content)["data"]
    assert data["date"] == SPORTS[0]["date"]
    assert [record["type"] for record in data["records"]] == ["旅行", "瑜伽"]
    assert filters_seen[0]["sportsDetail.0"] == {"$exists": True}
    assert filters_seen[1]["date"]["$lt"] == recent["date"]


async def test_latest_exercise_returns_null_when_no_documents_match():
    async def respond(request):
        query(request)
        return httpx.Response(200, json={"list": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        executor = ToolExecutor(build_wechat_registry(http, WECHAT, openid=OPENID))
        result = await executor.execute("get_latest_exercise", "{}")
    assert json.loads(result.content) == {"ok": True, "data": None}


async def test_latest_exercise_omits_inapplicable_distance_and_retains_missing_distance():
    async def respond(request):
        query(request)
        return httpx.Response(200, json={"list": [{
            "_openid": OPENID,
            "date": "2025-01-05",
            "sportsDetail": [
                {"type": "gym", "minutes": 15, "distance": 99},
                {"type": "run", "minutes": 30},
            ],
        }]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        executor = ToolExecutor(build_wechat_registry(http, WECHAT, openid=OPENID))
        result = await executor.execute("get_latest_exercise", "{}")

    strength, run = json.loads(result.content)["data"]["records"]
    assert strength["type"] == "力量"
    assert strength["minutes"] == 15
    assert "distance" not in strength
    assert run["distance"] is None


async def test_concurrent_queries_are_scoped_to_their_request_openids(monkeypatch):
    monkeypatch.setenv("WECHAT_HISTORY_OPENID", "local-cli-owner")
    other_openid = "other-request-owner"
    dates_by_owner = {OPENID: "2025-01-01", other_openid: "2025-01-06"}
    queried = []

    async def respond(request):
        owner = json.loads(request.url.params["query"])["_openid"]
        queried.append(owner)
        await asyncio.sleep(0)
        return httpx.Response(200, json={"list": [{
            "_openid": owner, "date": dates_by_owner[owner], "isPeriodStart": True,
        }]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        first = ToolExecutor(build_wechat_registry(http, WECHAT, openid=OPENID))
        second = ToolExecutor(build_wechat_registry(http, WECHAT, openid=other_openid))
        results = await asyncio.gather(
            first.execute("get_recent_periods", '{"limit": 1}'),
            second.execute("get_recent_periods", '{"limit": 1}'),
        )

    assert sorted(queried) == sorted(dates_by_owner)
    assert [json.loads(result.content)["data"][0]["start_date"] for result in results] == [
        dates_by_owner[OPENID], dates_by_owner[other_openid],
    ]


async def test_article_tools_read_archived_articles_from_mysql_fake():
    from hashlib import sha256
    from contextlib import contextmanager
    from datetime import datetime

    source_url = "https://mp.weixin.qq.com/s/test-article"
    source_id = sha256(source_url.encode()).hexdigest()
    row = (
        source_id,
        "测试文章",
        datetime(2026, 11, 17, 8),
        source_url,
        "正文提到 2026-11-07 的经期和瑜伽。",
        '["https://img.example.test/pic.jpg"]',
    )

    class Cursor:
        def __init__(self):
            self.rows = [row]

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            pass

        def execute(self, sql, params=None):
            params = params or ()
            if len(params) == 1:
                self.rows = [row] if params[0] == source_id else []
            else:
                self.rows = [row] if params and "瑜伽" in str(params[0]) else []
                if sql.lstrip().startswith("SELECT COUNT"):
                    self.count = len(self.rows)
                    self.rows = []

        def fetchall(self):
            return tuple((item[0], item[1], item[2], item[3], item[4]) for item in self.rows)

        def fetchone(self):
            return (self.count,) if getattr(self, "count", None) is not None else self.rows[0] if self.rows else None

    class ConnectionSource:
        @contextmanager
        def borrow(self):
            class Connection:
                def cursor(self):
                    return Cursor()
            yield Connection()

        def close(self):
            pass

    async def respond(request):
        pytest.fail("文章工具不应访问 CloudBase")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        executor = ToolExecutor(
            build_wechat_registry(http, WECHAT, openid=OPENID, connection_source=ConnectionSource())
        )
        search = await executor.execute("search_articles", '{"keyword": "瑜伽"}')
        article = await executor.execute("get_article", json.dumps({"source_id": source_id}))

    results = json.loads(search.content)["data"]
    assert results == {
        "items": [{
            "source_id": source_id,
            "title": "测试文章",
            "publish_date": "2026-11-17",
            "url": source_url,
            "excerpt": "正文提到 2026-11-07 的经期和瑜伽。",
        }],
        "total": 1,
        "truncated": False,
    }
    payload = json.loads(article.content)["data"]
    assert payload["body"] == "正文提到 2026-11-07 的经期和瑜伽。"
    assert payload["images"] == ["https://img.example.test/pic.jpg"]


async def test_article_tools_fail_clearly_when_database_missing():
    async with httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: pytest.fail("文章工具不应访问 CloudBase")
    )) as http:
        executor = ToolExecutor(build_wechat_registry(http, WECHAT, openid=OPENID))
        result = await executor.execute("search_articles", '{"keyword": "瑜伽"}')
    assert result.error_code == "tool_failure"


async def test_wechat_request_requires_identity_even_with_cli_fallback_configured(monkeypatch):
    monkeypatch.setenv("WECHAT_HISTORY_OPENID", "local-cli-owner")

    def unexpected_client():
        pytest.fail("An identity is required before starting any HTTP client")

    monkeypatch.setattr("app.cli.httpx.AsyncClient", unexpected_client)
    with pytest.raises(ValueError, match="OpenID"):
        await cli.run_query("上一次经期什么时候开始？", MODEL, wechat=WECHAT)


@pytest.mark.parametrize("direction", ["asc", "desc"])
async def test_database_pages_by_unique_date(direction, monkeypatch):
    monkeypatch.setattr("app.adapters.wechat_history._PAGE_SIZE", 2)
    template = {"_openid": OPENID, "sportsDetail": [{"type": "yoga", "minutes": 8}]}
    start = date(2025, 1, 1)
    records = [{**template, "date": (start + timedelta(days=i)).isoformat()} for i in range(5)]
    records[0]["isPeriodStart"] = True
    records[1]["isPeriodEnd"] = True
    pages = [records[:2], records[2:4], records[4:]]
    if direction == "desc":
        reverse = records[::-1]
        pages = [reverse[:2], reverse[2:4], reverse[4:]]
    called = []

    async def respond(request):
        filters, _ = query(request)
        assert request.url.params["limit"] == "2"
        called.append(filters["date"])
        return httpx.Response(200, json={"list": pages[len(called) - 1]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        executor = ToolExecutor(build_wechat_registry(http, WECHAT, openid=OPENID))
        if direction == "asc":
            args = json.dumps({"start_date": records[0]["date"], "end_date": records[-1]["date"]})
            result = await executor.execute("get_exercises", args)
            assert [row["date"] for row in json.loads(result.content)["data"]] == [row["date"] for row in records]
            assert [item["$gt"] for item in called[1:]] == [records[1]["date"], records[3]["date"]]
        else:
            result = await executor.execute("get_recent_periods", '{"limit": 1}')
            assert json.loads(result.content)["data"][0]["end_date"] == records[1]["date"]
            assert [item["$lt"] for item in called[1:]] == [records[3]["date"], records[1]["date"]]


@pytest.mark.parametrize(
    ("name", "args", "status", "payload", "error"),
    [
        ("get_recent_periods", '{"limit": 1}', 401, {"message": "private"}, "tool_access_denied"),
        ("get_recent_periods", '{"limit": 1}', 403, {"message": "private"}, "tool_access_denied"),
        ("get_recent_periods", '{"limit": 1}', 502, {"message": "private"}, "tool_failure"),
        ("get_recent_periods", '{"limit": 1}', 307, {"message": "private"}, "tool_failure"),
        (
            "get_recent_periods", '{"limit": 1}', 200,
            {"list": [{**START, "_openid": "private-other"}]}, "tool_access_denied",
        ),
        ("get_recent_periods", '{"limit": 1}', 200, {"result": "private"}, "tool_failure"),
        ("get_recent_periods", '{"limit": 1}', 200, {"list": [{**START, "date": "2025-02-29"}]}, "tool_failure"),
        (
            "get_exercises", '{"start_date":"2025-01-01","end_date":"2025-01-03"}',
            200, {"list": [SPORTS[1]]}, "tool_failure",
        ),
        ("get_recent_periods", '{"limit": 1}', 200, {"list": [START, END]}, "tool_failure"),
    ],
)
async def test_cloud_read_errors_discard_records_without_fallback(name, args, status, payload, error, caplog):
    async def respond(request):
        query(request)
        return httpx.Response(status, json=payload, headers={"Location": "https://other.test.invalid/"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        result = await ToolExecutor(build_wechat_registry(http, WECHAT, openid=OPENID)).execute(name, args)
    assert result.error_code == error
    assert "private" not in result.content + caplog.text
    assert OPENID not in result.content + caplog.text


async def test_cloud_timeouts_keep_tool_timeout_status():
    async def respond(request):
        raise httpx.ReadTimeout("private details", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        result = await ToolExecutor(build_wechat_registry(http, WECHAT, openid=OPENID)).execute(
            "get_recent_periods", '{"limit": 1}'
        )
    assert result.error_code == "tool_timeout"
    assert "private" not in result.content


@pytest.mark.parametrize("env_id", ["", "https://host/", "a.evil.test"])
def test_database_configuration_uses_environment_id_not_arbitrary_url(monkeypatch, env_id):
    monkeypatch.setenv("CLOUDBASE_ENV_ID", env_id)
    with pytest.raises(ValueError, match="CLOUDBASE_ENV_ID"):
        WechatSettings.from_env()


def test_check_mode_only_checks_database_access(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLOUDBASE_ENV_ID", WECHAT.env_id)
    monkeypatch.setenv("WECHAT_HISTORY_OPENID", OPENID)
    monkeypatch.setenv("CLOUDBASE_ACCESS_TOKEN", WECHAT.token)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr("sys.argv", ["history-agent", "--check-wechat"])

    async def respond(request):
        filters, projection = query(request)
        assert filters == {"_openid": OPENID}
        assert projection == {"_id": 0, "_openid": 1, "date": 1}
        assert request.url.params["limit"] == "1"
        return httpx.Response(200, json={"list": [START]})

    client_class = httpx.AsyncClient
    monkeypatch.setattr(
        "app.cli.httpx.AsyncClient",
        lambda **kwargs: client_class(transport=httpx.MockTransport(respond), **kwargs),
    )
    assert cli.main() == 0
    output = capsys.readouterr()
    assert "授权账号有记录" in output.out
    assert OPENID not in output.out and START["date"] not in output.out
    assert not output.err
