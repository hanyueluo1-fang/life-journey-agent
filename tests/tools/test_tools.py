import json
from contextlib import contextmanager
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Iterator

import pytest

from app.adapters.article_store import ArticleStore
from app.tools.executor import ToolExecutor
from app.tools.exercise import exercise_tool
from app.tools.articles import get_article_images_spec, search_articles_spec
from app.tools.events import search_events_spec
from app.tools.mock_history import build_mock_registry
from app.tools.period import recent_periods_tool
from app.tools.registry import ToolInputError, ToolRegistry

BENCHMARK_CASES = json.loads(
    (Path(__file__).resolve().parents[2] / "fixtures" / "benchmark_questions.json").read_text(
        encoding="utf-8"
    )
)

_FIRST_ARTICLE_ID = sha256(
    b"https://mp.weixin.qq.com/s/mock-article-01"
).hexdigest()
_FIXTURE_ARTICLES = [
    (
        _FIRST_ARTICLE_ID,
        "经期也能轻运动的一周",
        datetime(2026, 11, 17, 8),
        "https://mp.weixin.qq.com/s/mock-article-01",
        "记录 2026-11-07 开始的那次经期。这几天做了瑜伽和散步，强度不大，身体感觉还行。",
        '["https://img.example.test/mock-article-01-yoga.jpg"]',
    ),
    (
        sha256(b"https://mp.weixin.qq.com/s/mock-article-02").hexdigest(),
        "秋日跑步笔记",
        datetime(2026, 10, 31, 18),
        "https://mp.weixin.qq.com/s/mock-article-02",
        "10 月 31 日傍晚跑步 20 分钟，配速一般，主要是放松心情。没有配图。",
        "[]",
    ),
]


class FakeArticleCursor:
    def __init__(self, rows: list[tuple]) -> None:
        self._rows = rows
        self._count = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        pass

    def execute(self, sql: str, params: tuple | None = None) -> None:
        params = params or ()
        if len(params) == 1:
            self._rows = [row for row in _FIXTURE_ARTICLES if row[0] == params[0]]
            return
        rows = _FIXTURE_ARTICLES
        is_select = "LIMIT %s OFFSET %s" in sql
        base_params = params[:-2] if is_select else params
        if len(base_params) == 4:
            keyword = str(base_params[0]).strip("%\\_")
            rows = [row for row in rows if keyword in row[1] or keyword in row[4]]
            start_date, end_date = base_params[2], base_params[3]
            rows = [row for row in rows if start_date <= row[2].date().isoformat() <= end_date]
        elif len(base_params) == 2:
            if str(base_params[0]).startswith("%"):
                keyword = str(base_params[0]).strip("%\\_")
                rows = [row for row in rows if keyword in row[1] or keyword in row[4]]
            else:
                rows = [
                    row for row in rows
                    if base_params[0] <= row[2].date().isoformat() <= base_params[1]
                ]
        if sql.lstrip().startswith("SELECT COUNT"):
            self._count = len(rows)
            self._rows = []
            return
        rows = sorted(rows, key=lambda row: row[2], reverse=True)
        limit = 20
        if is_select:
            offset = params[-1]
            rows = rows[offset:offset + limit]
        else:
            rows = rows[:limit]
        self._rows = rows

    def fetchall(self):
        return tuple(
            (row[0], row[1], row[2], row[3], row[4][:200]) for row in self._rows
        )

    def fetchone(self):
        if len(self._rows) != 1 and self._count:
            return (self._count,)
        return self._rows[0] if self._rows else None


class FakeArticleConnection:
    def cursor(self):
        return FakeArticleCursor(_FIXTURE_ARTICLES)


class FakeArticleConnectionSource:
    @contextmanager
    def borrow(self) -> Iterator[FakeArticleConnection]:
        yield FakeArticleConnection()

    def close(self) -> None:
        pass


@pytest.fixture(scope="module")
def article_source():
    return FakeArticleConnectionSource()


@pytest.mark.parametrize("case", BENCHMARK_CASES, ids=[case["question"] for case in BENCHMARK_CASES])
async def test_benchmark_tool_sources(case, article_source):
    executor = ToolExecutor(build_mock_registry(article_source))
    source_ids = []
    period = None
    for call in case["calls"]:
        if period:
            assert call["arguments"] == {
                "start_date": period["start_date"],
                "end_date": period["end_date"],
            }
        result = await executor.execute(call["name"], json.dumps(call["arguments"]))
        payload = json.loads(result.content)
        assert payload["ok"] is True
        data = payload["data"]
        if call["name"] == "get_recent_periods":
            period = data[0]
            assert period == {
                "start_date": "2026-11-07", "end_date": "2026-11-11",
                "source_id": "mock-period-02", "actual": True,
            }
            source_ids.extend(item["source_id"] for item in data)
        else:
            records = data["items"] if call["name"] == "search_articles" else data
            source_ids.extend(record["source_id"] for record in records)
    assert source_ids == case["expected_source_ids"]


@pytest.mark.parametrize(
    ("name", "arguments", "code"),
    [
        ("get_recent_periods", "{", "invalid_arguments"),
        ("get_recent_periods", "null", "invalid_arguments"),
        ("get_recent_periods", '{"user_id":"other"}', "invalid_arguments"),
        ("get_recent_periods", '{"limit":0}', "invalid_arguments"),
        ("get_recent_periods", '{"limit":11}', "invalid_arguments"),
        ("get_recent_periods", '{"limit":"2"}', "invalid_arguments"),
        ("search_articles", '{"keyword":""}', "invalid_arguments"),
        ("search_articles", '{"start_date":"2026-11-01"}', "invalid_arguments"),
        ("search_articles", '{"keyword":"跑","start_date":"2026-11-02","end_date":"2026-11-01"}', "invalid_arguments"),
        ("search_articles", '{"keyword":17}', "invalid_arguments"),
        ("search_articles", '{"offset":-1}', "invalid_arguments"),
        ("search_events", '{"start_date":"2026-11-01","end_date":"2026-11-02","offset":-1}', "invalid_arguments"),
        ("search_events", '{"start_date":"2026-11-01","end_date":"2026-11-02","category":"购物"}', "invalid_arguments"),
        ("get_article", "{}", "invalid_arguments"),
        ("get_article", '{"source_id":""}', "invalid_arguments"),
        ("get_exercises", '{"start_date":"2026-11-07"}', "invalid_arguments"),
        ("get_exercises", '{"start_date":17,"end_date":"2026-11-11"}', "invalid_arguments"),
        ("get_exercises", '{"start_date":"2026-02-30","end_date":"2026-11-11"}', "invalid_arguments"),
        ("get_exercises", '{"start_date":"20261107","end_date":"2026-11-11"}', "invalid_arguments"),
        ("get_exercises", '{"start_date":"2026-11-12","end_date":"2026-11-11"}', "invalid_arguments"),
        ("unregistered", "{}", "unknown_tool"),
    ],
)
async def test_tool_rejects_invalid_calls(name, arguments, code):
    executor = ToolExecutor(build_mock_registry())
    if name == "search_events":
        async def event_handler(
            start_date: str, end_date: str, keyword: str | None, offset: int,
            category: str | None,
        ) -> dict[str, int]:
            return {"items": [], "total": 0}

        executor.registry.register(search_events_spec(event_handler))
    result = await executor.execute(name, arguments)
    payload = json.loads(result.content)
    assert payload["ok"] is False
    assert result.error_code == payload["error"]["code"] == code


async def test_recent_periods_without_actual_records_returns_empty_data():
    registry = ToolRegistry()
    registry.register(recent_periods_tool([{"start_date": "2027-01-01", "actual": False}]))
    result = await ToolExecutor(registry).execute("get_recent_periods", '{"limit": 2}')
    assert json.loads(result.content) == {"ok": True, "data": []}


async def test_exercise_tool_wraps_data_with_summary():
    records = [
        {"date": "2026-11-01", "type": "散步", "minutes": 15, "source_id": "fake-1"},
        {"date": "2026-11-02", "type": "旅行", "minutes": None, "days": 2, "source_id": "fake-2"},
    ]
    registry = ToolRegistry()
    registry.register(exercise_tool(records))

    result = await ToolExecutor(registry).execute(
        "get_exercises", '{"start_date":"2026-11-01","end_date":"2026-11-02"}'
    )

    assert json.loads(result.content) == {
        "ok": True,
        "data": records,
        "summary": {"count": 2, "total_minutes": 15},
    }


async def test_search_events_tool_passes_keyword_and_returns_data():
    calls = []

    async def handler(
        start_date: str, end_date: str, keyword: str | None, offset: int,
        category: str | None,
    ) -> dict:
        calls.append((start_date, end_date, keyword, offset, category))
        return {"items": [{"date": "2026-11-15", "text": "聚餐", "evidence": "和朋友聚餐"}], "total": 1, "truncated": False}

    registry = ToolRegistry()
    registry.register(search_events_spec(handler))

    missing_start = await ToolExecutor(registry).execute(
        "search_events", '{"end_date":"2026-11-16"}'
    )
    assert json.loads(missing_start.content)["error"]["code"] == "invalid_arguments"

    result = await ToolExecutor(registry).execute(
        "search_events",
        '{"start_date":"2026-11-15","end_date":"2026-11-16","keyword":"聚餐"}',
    )

    assert calls == [("2026-11-15", "2026-11-16", "聚餐", 0, None)]
    assert json.loads(result.content) == {
        "ok": True,
        "data": {
            "items": [{"date": "2026-11-15", "text": "聚餐", "evidence": "和朋友聚餐"}],
            "total": 1,
            "truncated": False,
        },
    }

    travel = await ToolExecutor(registry).execute(
        "search_events",
        '{"start_date":"2026-11-15","end_date":"2026-11-16","category":"出行"}',
    )
    assert calls[-1] == ("2026-11-15", "2026-11-16", None, 0, "出行")
    assert json.loads(travel.content)["ok"] is True


async def test_search_events_rejects_unknown_category_before_calling_handler():
    called = False

    async def handler(*args):
        nonlocal called
        called = True
        return {"items": [], "total": 0, "truncated": False}

    tool = search_events_spec(handler)
    with pytest.raises(ToolInputError):
        await tool.handler("2026-11-01", "2026-11-02", category="购物")
    assert called is False


async def test_search_tools_default_offset_to_zero():
    event_calls = []
    article_calls = []

    async def event_handler(
        start_date: str, end_date: str, keyword: str | None, offset: int,
        category: str | None,
    ):
        event_calls.append((start_date, end_date, keyword, offset, category))
        return {"items": [], "total": 0, "truncated": False}

    async def article_handler(keyword: str | None, start_date: str | None, end_date: str | None, offset: int):
        article_calls.append((keyword, start_date, end_date, offset))
        return {"items": [], "total": 0, "truncated": False}

    registry = ToolRegistry()
    registry.register(search_events_spec(event_handler))
    registry.register(search_articles_spec(article_handler))
    executor = ToolExecutor(registry)

    await executor.execute(
        "search_events", '{"start_date":"2026-11-01","end_date":"2026-11-02"}'
    )
    await executor.execute("search_articles", "{}")

    assert event_calls == [("2026-11-01", "2026-11-02", None, 0, None)]
    assert article_calls == [(None, None, None, 0)]


async def test_recent_periods_return_newest_first_and_skip_predicted():
    registry = build_mock_registry()
    result = await ToolExecutor(registry).execute("get_recent_periods", '{"limit": 5}')
    data = json.loads(result.content)["data"]
    assert [item["source_id"] for item in data] == ["mock-period-02", "mock-period-01"]


async def test_search_articles_matches_title_and_body_newest_first(article_source):
    registry = build_mock_registry(article_source)
    result = await ToolExecutor(registry).execute(
        "search_articles", '{"keyword": "瑜伽", "start_date": "2026-11-01", "end_date": "2026-11-30"}'
    )
    data = json.loads(result.content)["data"]
    assert data["items"][0]["title"] == "经期也能轻运动的一周"
    assert data["total"] == 1
    assert data["truncated"] is False
    item = data["items"][0]
    assert item["publish_date"] == "2026-11-17"
    assert "瑜伽" in item["excerpt"]
    assert item["url"] == "https://mp.weixin.qq.com/s/mock-article-01"

    by_title = await ToolExecutor(registry).execute("search_articles", '{"keyword": "跑步笔记"}')
    assert [
        item["title"] for item in json.loads(by_title.content)["data"]["items"]
    ] == ["秋日跑步笔记"]


async def test_search_articles_without_criteria_returns_latest_articles(article_source):
    registry = build_mock_registry(article_source)
    result = await ToolExecutor(registry).execute("search_articles", "{}")
    data = json.loads(result.content)["data"]
    assert [item["title"] for item in data["items"]] == ["经期也能轻运动的一周", "秋日跑步笔记"]
    assert data["total"] == 2
    assert data["truncated"] is False


async def test_search_articles_reports_truncation_when_results_exceed_limit(article_source, monkeypatch):
    rows = [
        (
            sha256(f"https://mp.weixin.qq.com/s/truncation-{index}".encode()).hexdigest(),
            f"截断测试{index:02d}",
            datetime(2026, 11, 1, 8) + timedelta(days=index),
            f"https://mp.weixin.qq.com/s/truncation-{index}",
            f"截断测试正文{index}",
            "[]",
        )
    for index in range(25)
    ]
    monkeypatch.setitem(globals(), "_FIXTURE_ARTICLES", rows)
    registry = build_mock_registry(article_source)

    result = await ToolExecutor(registry).execute(
        "search_articles",
        '{"start_date":"2026-11-01","end_date":"2026-12-31"}',
    )

    data = json.loads(result.content)["data"]
    assert data["total"] == 25
    assert data["truncated"] is True
    assert len(data["items"]) == 20
    assert data["items"][0]["title"] == "截断测试24"
    assert data["items"][-1]["title"] == "截断测试05"


async def test_article_store_search_paginates_with_offset(monkeypatch):
    rows = [
        (
            sha256(f"https://mp.weixin.qq.com/s/pagination-{index}".encode()).hexdigest(),
            f"分页测试{index:02d}",
            datetime(2026, 11, 1, 8) + timedelta(days=index),
            f"https://mp.weixin.qq.com/s/pagination-{index}",
            f"分页测试正文{index}",
            "[]",
        )
    for index in range(25)
    ]
    monkeypatch.setitem(globals(), "_FIXTURE_ARTICLES", rows)
    store = ArticleStore(FakeArticleConnectionSource())

    first_page = await store.search(
        keyword=None, start_date="2026-11-01", end_date="2026-12-31"
    )
    second_page = await store.search(
        keyword=None, start_date="2026-11-01", end_date="2026-12-31", offset=20
    )
    beyond_end = await store.search(
        keyword=None, start_date="2026-11-01", end_date="2026-12-31", offset=25
    )

    assert first_page["total"] == second_page["total"] == beyond_end["total"] == 25
    assert len(first_page["items"]) == 20
    assert first_page["truncated"] is True
    assert [item["title"] for item in first_page["items"]] == [
        f"分页测试{index:02d}" for index in range(24, 4, -1)
    ]
    assert len(second_page["items"]) == 5
    assert second_page["truncated"] is False
    assert [item["title"] for item in second_page["items"]] == [
        f"分页测试{index:02d}" for index in range(4, -1, -1)
    ]
    assert beyond_end["items"] == []
    assert beyond_end["truncated"] is False


async def test_get_article_returns_full_body_and_images(article_source):
    registry = build_mock_registry(article_source)
    source_id = _FIRST_ARTICLE_ID
    result = await ToolExecutor(registry).execute("get_article", json.dumps({"source_id": source_id}))
    data = json.loads(result.content)["data"]
    assert data["title"] == "经期也能轻运动的一周"
    assert "瑜伽" in data["body"]
    assert data["images"] == ["https://img.example.test/mock-article-01-yoga.jpg"]

    missing = await ToolExecutor(registry).execute("get_article", '{"source_id": "nope"}')
    assert json.loads(missing.content)["data"] is None


async def test_get_article_images_returns_at_most_nine_links_in_order():
    images = [f"https://img.example.test/photo-{index}.jpg" for index in range(12)]

    async def get_article(source_id: str):
        if source_id == "article-with-images":
            return {"images": images}
        if source_id == "article-without-images":
            return {"images": []}
        return None

    registry = ToolRegistry()
    registry.register(get_article_images_spec(get_article))
    executor = ToolExecutor(registry)

    result = await executor.execute(
        "get_article_images", '{"source_id": "article-with-images"}'
    )
    assert json.loads(result.content)["data"] == {"images": images[:9]}
    empty = await executor.execute(
        "get_article_images", '{"source_id": "article-without-images"}'
    )
    assert json.loads(empty.content)["data"] == {"images": []}
    missing = await executor.execute("get_article_images", '{"source_id": "nope"}')
    assert json.loads(missing.content)["data"] is None
