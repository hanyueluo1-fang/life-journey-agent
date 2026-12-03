import json
from contextlib import contextmanager
from datetime import date

import httpx
import pytest

from app.agent.llm_client import LLMClient
from scripts.tag_collect_events import MAX_BODY_CHARS, run_tagging


class FakeCursor:
    def __init__(self, db):
        self.db = db
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def execute(self, sql, params=None):
        normalized = " ".join(sql.split())
        if normalized.startswith("SELECT"):
            self.rows = self.db.select(normalized)
            return
        if normalized.startswith(
            "UPDATE collect_event SET tags = %s WHERE event_id = %s"
        ):
            if self.db.forbid_writes:
                raise AssertionError("dry-run 不应执行 UPDATE")
            self.db.updates.append((normalized, params))
            return
        raise AssertionError(f"未预期的 SQL：{normalized}")

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, db):
        self.db = db

    def cursor(self):
        return FakeCursor(self.db)


class FakeDB:
    def __init__(self, rows, *, honor_tag_filter=True, forbid_writes=False):
        self.rows = list(rows)
        self.honor_tag_filter = honor_tag_filter
        self.forbid_writes = forbid_writes
        self.queries = []
        self.updates = []

    def select(self, sql):
        self.queries.append(sql)
        if self.honor_tag_filter and "tags IS NULL" in sql:
            return [row for row in self.rows if row[5] is None]
        return list(self.rows)


class FakePool:
    def __init__(self, db):
        self.db = db

    @contextmanager
    def borrow(self):
        yield FakeConnection(self.db)


def event_row(event_id, article_id, text, *, tags=None, body="正文", event_date=None):
    return (
        event_id,
        article_id,
        event_date or date(2026, 11, 23),
        text,
        f"{text}的证据",
        tags,
        body,
    )


async def run_with_llm(db, contents, **kwargs):
    requests = []
    responses = iter(contents)

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop",
            "message": {"role": "assistant", "content": next(responses)},
        }]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        model = LLMClient(
            http, base_url="https://example.test/v1", model="mock", api_key="test"
        )
        stats = await run_tagging(FakePool(db), model, **kwargs)
    return stats, requests


@pytest.mark.asyncio
async def test_tags_events_and_writes_json_updates():
    body = "怀柔徒步" + "甲" * (MAX_BODY_CHARS + 10)
    db = FakeDB([
        event_row(11, "article-a", "去怀柔徒步", body=body),
        event_row(12, "article-a", "回家吃火锅", body=body),
    ])
    response = json.dumps([
        {"event_id": 11, "tags": ["出行"]},
        {"event_id": 12, "tags": ["饮食"]},
    ], ensure_ascii=False)

    stats, requests = await run_with_llm(db, [response])

    assert stats.as_dict() == {
        "articles": 1, "tagged": 2, "empty": 0, "failed": 0, "skipped": 0,
    }
    assert len(requests) == 1
    system_prompt = requests[0]["messages"][0]["content"]
    assert "怀柔=出行" in system_prompt
    assert "廊坊=出行" in system_prompt
    user_payload = json.loads(requests[0]["messages"][-1]["content"])
    assert len(user_payload["body"]) == MAX_BODY_CHARS
    assert [item["event_id"] for item in user_payload["events"]] == [11, 12]
    assert [params[1] for _, params in db.updates] == [11, 12]
    assert json.loads(db.updates[0][1][0]) == ["出行"]
    assert json.loads(db.updates[1][1][0]) == ["饮食"]


@pytest.mark.asyncio
async def test_illegal_tags_are_filtered_and_empty_tags_are_written():
    db = FakeDB([
        event_row(21, "article-a", "去怀柔徒步"),
        event_row(22, "article-a", "在家休息"),
    ])
    response = json.dumps([
        {"event_id": 21, "tags": ["出行", "购物", 3, "出行", "饮食"]},
        {"event_id": 22, "tags": ["购物"]},
    ], ensure_ascii=False)

    stats, _ = await run_with_llm(db, [response])

    assert stats.as_dict() == {
        "articles": 1, "tagged": 1, "empty": 1, "failed": 0, "skipped": 0,
    }
    assert json.loads(db.updates[0][1][0]) == ["出行", "饮食"]
    assert "购物" not in db.updates[0][1][0]
    assert json.loads(db.updates[1][1][0]) == []
    assert db.updates[1][1][0] == "[]"


@pytest.mark.asyncio
async def test_bad_json_skips_article_and_continues_batch():
    db = FakeDB([
        event_row(31, "article-a", "去怀柔徒步"),
        event_row(32, "article-b", "投简历"),
    ])
    response = json.dumps([{"event_id": 32, "tags": ["工作"]}], ensure_ascii=False)

    stats, requests = await run_with_llm(db, ["这不是 JSON", response])

    assert stats.as_dict() == {
        "articles": 2, "tagged": 1, "empty": 0, "failed": 1, "skipped": 0,
    }
    assert len(requests) == 2
    assert [params[1] for _, params in db.updates] == [32]


@pytest.mark.asyncio
async def test_dry_run_never_executes_update():
    db = FakeDB(
        [event_row(41, "article-a", "去怀柔徒步")], forbid_writes=True
    )
    response = json.dumps([{"event_id": 41, "tags": ["出行"]}], ensure_ascii=False)

    stats, _ = await run_with_llm(db, [response], dry_run=True)

    assert stats.tagged == 1
    assert db.updates == []


@pytest.mark.asyncio
async def test_already_tagged_events_are_skipped_by_default():
    db = FakeDB([
        event_row(51, "article-a", "去怀柔徒步", tags='["出行"]'),
        event_row(52, "article-a", "投简历"),
    ], honor_tag_filter=False)
    response = json.dumps([{"event_id": 52, "tags": ["工作"]}], ensure_ascii=False)

    stats, requests = await run_with_llm(db, [response])

    assert any("tags IS NULL" in sql for sql in db.queries)
    assert stats.skipped == 1
    assert stats.tagged == 1
    user_payload = json.loads(requests[0]["messages"][-1]["content"])
    assert [item["event_id"] for item in user_payload["events"]] == [52]
    assert [params[1] for _, params in db.updates] == [52]


@pytest.mark.asyncio
async def test_limit_only_processes_first_n_articles():
    db = FakeDB([
        event_row(61, "article-a", "去怀柔徒步"),
        event_row(62, "article-b", "投简历"),
    ])
    response = json.dumps([{"event_id": 61, "tags": ["出行"]}], ensure_ascii=False)

    stats, requests = await run_with_llm(db, [response], limit=1)

    assert stats.articles == 1
    assert len(requests) == 1
    assert [params[1] for _, params in db.updates] == [61]


@pytest.mark.asyncio
async def test_force_reprocesses_already_tagged_events():
    db = FakeDB([
        event_row(71, "article-a", "去怀柔徒步", tags='["出行"]'),
    ], honor_tag_filter=False)
    response = json.dumps([{"event_id": 71, "tags": ["饮食"]}], ensure_ascii=False)

    stats, _ = await run_with_llm(db, [response], force=True)

    assert stats.skipped == 0
    assert stats.tagged == 1
    assert json.loads(db.updates[0][1][0]) == ["饮食"]
