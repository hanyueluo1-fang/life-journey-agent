import asyncio
import json
import logging
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import date
from datetime import timedelta
from pathlib import Path
from threading import Barrier, Thread
from typing import Iterator

import httpx
import pymysql
import pytest
from dotenv import load_dotenv

from app import cli
from app.adapters.local_history import LocalHistory, build_local_registry
from app.adapters.mysql_collect import connect_collect
from app.adapters.mysql_events import ArticleEvent, EventSource, MySQLEvents
from app.adapters.mysql_pool import MySQLPool, SingleConnectionSource
from app.config import Settings
from scripts.import_yima_records import SCHEMA, import_records

OPENID = "test-owner-openid"
PERIOD_ROWS = [
    (OPENID, date(2025, 1, 1), 1, 0, "start", "[]"),
    (OPENID, date(2025, 1, 3), 0, 1, "end", "[]"),
    (OPENID, date(2025, 1, 4), 1, 0, "start", "[]"),
]
SPORT_ROWS = [
    (
        OPENID,
        date(2025, 1, 2),
        0,
        0,
        "",
        json.dumps([
            {"type": "travel", "minutes": {"$numberInt": "2"}},
            {"type": "yoga", "minutes": "10"},
        ], ensure_ascii=False),
    ),
    (
        OPENID,
        date(2025, 1, 4),
        0,
        0,
        "",
        json.dumps([
            {"type": "run", "minutes": {"$numberLong": "25"}, "distance": {"$numberDouble": "2.5"}},
        ], ensure_ascii=False),
    ),
]
ALL_ROWS = PERIOD_ROWS + SPORT_ROWS
EVENT_ROWS = tuple(
    (
        event_id,
        f"article-{event_id:02d}",
        date(2025, 1, event_id),
        "聚餐" if event_id % 2 else "理发",
        f"原文{event_id}",
        json.dumps(["社交娱乐", "饮食"], ensure_ascii=False) if event_id % 2 else None,
    )
    for event_id in range(1, 22)
)


class FakeEventCursor:
    def __init__(self, connection: "FakeEventConnection") -> None:
        self._connection = connection
        self._rows: tuple[tuple, ...] = ()
        self._row: tuple | None = None

    def execute(self, sql: str, params: tuple | None = None) -> None:
        self._connection.queries.append((sql, params))
        assert "FROM collect_event" in sql
        assert params is not None
        has_keyword = "event_text LIKE" in sql
        has_category = "JSON_CONTAINS(tags, JSON_QUOTE(%s))" in sql
        is_select = "LIMIT %s OFFSET %s" in sql
        base_params = params[:-2] if is_select else params
        assert len(base_params) == 2 + int(has_keyword) + int(has_category)
        start_date, end_date = base_params[:2]
        index = 2
        keyword = None
        if has_keyword:
            keyword = str(base_params[index]).strip("%")
            index += 1
        category = base_params[index] if has_category else None
        rows = [
            row for row in self._connection.rows
            if start_date <= row[2].isoformat() <= end_date
        ]
        if keyword is not None:
            rows = [row for row in rows if keyword in row[3]]
        if category is not None:
            rows = [row for row in rows if category in json.loads(row[5] or "[]")]
        if sql.lstrip().startswith("SELECT COUNT"):
            self._row = (len(rows),)
            return
        assert "ORDER BY event_date DESC, event_id DESC" in sql
        rows = sorted(rows, key=lambda row: (row[2], row[0]), reverse=True)
        if is_select:
            limit, offset = params[-2:]
            rows = rows[offset:offset + limit]
        self._rows = tuple(
            (row[2], row[3], row[4], row[5]) if "evidence, tags" in sql
            else (row[2], row[3], row[4])
            for row in rows
        )

    def fetchall(self) -> tuple[tuple, ...]:
        return self._rows

    def fetchone(self) -> tuple | None:
        return self._row

    def __enter__(self) -> "FakeEventCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeEventConnection:
    def __init__(self, rows: tuple[tuple, ...] = EVENT_ROWS) -> None:
        self.queries: list[tuple[str, tuple | None]] = []
        self.rows = rows
        self.closed = False

    def cursor(self) -> FakeEventCursor:
        return FakeEventCursor(self)

    def close(self) -> None:
        self.closed = True


class MissingTagsEventCursor(FakeEventCursor):
    def execute(self, sql: str, params: tuple | None = None) -> None:
        if "tags" in sql:
            self._connection.queries.append((sql, params))
            raise pymysql.err.OperationalError(1054, "Unknown column 'tags' in 'field list'")
        super().execute(sql, params)


class MissingTagsEventConnection(FakeEventConnection):
    def cursor(self) -> MissingTagsEventCursor:
        return MissingTagsEventCursor(self)


class FakeReplaceCursor:
    def __init__(self, connection: "FakeReplaceConnection") -> None:
        self._connection = connection
        self._row: tuple | None = None

    def execute(self, sql: str, params: tuple | None = None) -> None:
        self._connection.executions.append((sql, params))
        if sql.startswith("SELECT SHA2"):
            self._row = ("fingerprint", None)

    def executemany(self, sql: str, params: list[tuple]) -> None:
        self._connection.executions.append((sql, list(params)))

    def fetchone(self) -> tuple | None:
        return self._row

    def __enter__(self) -> "FakeReplaceCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeReplaceConnection:
    def __init__(self) -> None:
        self.executions: list[tuple[str, object]] = []
        self.committed = False
        self.rolled_back = False

    def begin(self) -> None:
        pass

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True

    def cursor(self) -> FakeReplaceCursor:
        return FakeReplaceCursor(self)


class FakeCursor:
    def __init__(self, connection: "FakeConnection") -> None:
        self._connection = connection
        self._rows: tuple[tuple, ...] = ()

    def execute(self, sql: str, params: tuple | None = None) -> None:
        self._connection.queries.append((sql, params))
        if self._connection.error is not None:
            raise self._connection.error
        if params is None or len(params) not in (3, 5):
            raise AssertionError("records query must bind account, date range and pagination")
        openid, start_date, end_date = params[:3]
        rows = [
            row for row in self._connection.rows
            if row[0] == openid and start_date <= row[1].isoformat() <= end_date
        ]
        if "periodPhase IN" in sql:
            rows = [
                row for row in rows
                if row[2] or row[3] or row[4] in ("start", "开始", "end", "结束")
            ]
        rows.sort(key=lambda row: (row[1], row[0]))
        if "ORDER BY date desc" in sql:
            rows.reverse()
        if len(params) == 5:
            limit, offset = params[3:]
            rows = rows[offset:offset + limit]
        self._rows = tuple(rows)

    def fetchall(self) -> tuple[tuple, ...]:
        return self._rows

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeConnection:
    def __init__(self, *, error: Exception | None = None, rows: tuple[tuple, ...] = ALL_ROWS) -> None:
        self.queries: list[tuple[str, tuple | None]] = []
        self.error = error
        self.closed = False
        self.rows = rows

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def close(self) -> None:
        self.closed = True


class CountingConnectionSource:
    def __init__(self, connection: FakeConnection) -> None:
        self._connection = connection
        self.borrow_count = 0
        self.active_borrows = 0

    @contextmanager
    def borrow(self) -> Iterator[FakeConnection]:
        self.borrow_count += 1
        self.active_borrows += 1
        try:
            yield self._connection
        finally:
            self.active_borrows -= 1

    def close(self) -> None:
        self._connection.close()


class FakePoolConnection:
    def __init__(self, *, broken: bool = False) -> None:
        self.broken = broken
        self.closed = False
        self.ping_calls = 0

    def ping(self, reconnect: bool) -> None:
        self.ping_calls += 1
        if self.broken:
            raise pymysql.err.OperationalError(2006, "connection closed")

    def close(self) -> None:
        self.closed = True


def test_records_schema_matches_backup_fields_and_unique_key():
    schema = SCHEMA.read_text(encoding="utf-8")

    assert "CREATE TABLE IF NOT EXISTS records" in schema
    for field in (
        "_openid", "date", "isPeriod", "isPeriodStart", "isPeriodEnd", "periodPhase",
        "sports", "sportsDetail", "symptoms", "createdAt", "updatedAt",
    ):
        assert field in schema
    assert "UNIQUE KEY records_openid_date (_openid, date)" in schema


async def test_local_history_returns_wechat_compatible_contract(monkeypatch):
    monkeypatch.setattr(
        "app.adapters.local_history.today_in_shanghai", lambda: date(2026, 11, 27)
    )
    connection = FakeConnection()
    history = LocalHistory(SingleConnectionSource(connection), openid=OPENID)

    periods = await history.get_recent_periods(2)
    exercises = await history.get_exercises("2025-01-01", "2025-01-05")
    latest = await history.get_latest_exercise()

    assert periods == [
        {"start_date": "2025-01-04", "end_date": None, "source_id": "local-period:2025-01-04", "actual": True},
        {"start_date": "2025-01-01", "end_date": "2025-01-03", "source_id": "local-period:2025-01-01", "actual": True},
    ]
    assert exercises["data"] == [
        {"date": "2025-01-02", "type": "旅行", "minutes": None, "source_id": "local-exercise:2025-01-02:1", "days": 2},
        {"date": "2025-01-02", "type": "瑜伽", "minutes": 10, "source_id": "local-exercise:2025-01-02:2"},
        {"date": "2025-01-04", "type": "跑步", "minutes": 25, "source_id": "local-exercise:2025-01-04:1", "distance": 2.5},
    ]
    assert exercises["summary"] == {"count": 3, "total_minutes": 35}
    assert latest == {
        "date": "2025-01-04",
        "records": [
            {"date": "2025-01-04", "type": "跑步", "minutes": 25, "source_id": "local-exercise:2025-01-04:1", "distance": 2.5},
        ],
    }
    for sql, params in connection.queries:
        assert "_openid = %s AND date BETWEEN %s AND %s" in sql
        if len(params) == 3:
            assert params == (OPENID, "2025-01-01", "2025-01-05")
        else:
            assert params in (
                (OPENID, "0001-01-01", "2026-11-27", 12, 0),
                (OPENID, "0001-01-01", "2026-11-27", 50, 0),
            )


async def test_latest_exercise_reads_batches_and_stops_at_first_exercise_day():
    empty_days = tuple(
        (OPENID, date(2025, 1, 1) + timedelta(days=index), 0, 0, "", "[]")
        for index in range(120)
    )
    connection = FakeConnection(rows=empty_days + (SPORT_ROWS[-1],))
    history = LocalHistory(SingleConnectionSource(connection), openid=OPENID)

    latest = await history.get_latest_exercise()

    assert latest is not None
    assert latest["date"] == "2025-01-04"
    assert len(connection.queries) == 3
    assert all("LIMIT %s OFFSET %s" in sql for sql, _ in connection.queries)


async def test_local_history_exercise_summary_counts_minutes_and_skips_travel_days():
    history = LocalHistory(SingleConnectionSource(FakeConnection()), openid=OPENID)

    result = await history.get_exercises("2025-01-01", "2025-01-05")

    assert result["summary"] == {"count": 3, "total_minutes": 35}


async def test_local_history_empty_exercise_range_returns_zero_summary():
    history = LocalHistory(SingleConnectionSource(FakeConnection(rows=())), openid=OPENID)

    result = await history.get_exercises("2025-01-01", "2025-01-05")

    assert result == {"data": [], "summary": {"count": 0, "total_minutes": 0}}


async def test_local_history_get_events_filters_range_and_returns_newest_first():
    history = LocalHistory(SingleConnectionSource(FakeEventConnection()), openid=OPENID)

    events = await history.get_events("2025-01-05", "2025-01-08")

    assert events == {"items": [
        {"date": "2025-01-08", "text": "理发", "evidence": "原文8", "tags": []},
        {
            "date": "2025-01-07", "text": "聚餐", "evidence": "原文7",
            "tags": ["社交娱乐", "饮食"],
        },
        {"date": "2025-01-06", "text": "理发", "evidence": "原文6", "tags": []},
        {
            "date": "2025-01-05", "text": "聚餐", "evidence": "原文5",
            "tags": ["社交娱乐", "饮食"],
        },
    ], "total": 4, "truncated": False}


async def test_local_history_get_events_matches_keyword_and_uses_row_limit():
    connection = FakeEventConnection()
    history = LocalHistory(SingleConnectionSource(connection), openid=OPENID)

    events = await history.get_events("2025-01-01", "2025-01-21", keyword="聚餐")

    assert events["total"] == 11
    assert events["truncated"] is False
    assert len(events["items"]) == 11
    assert all(event["text"] == "聚餐" for event in events["items"])
    assert all(event["tags"] == ["社交娱乐", "饮食"] for event in events["items"])
    assert [event["date"] for event in events["items"]] == [
        f"2025-01-{day:02d}" for day in range(21, 0, -2)
    ]
    assert [params for _, params in connection.queries] == [
        ("2025-01-01", "2025-01-21", "%聚餐%"),
        ("2025-01-01", "2025-01-21", "%聚餐%", 20, 0),
    ]


async def test_local_history_get_events_filters_by_category_and_keyword():
    connection = FakeEventConnection()
    history = LocalHistory(SingleConnectionSource(connection), openid=OPENID)

    by_category = await history.get_events("2025-01-01", "2025-01-10", category="饮食")
    combined = await history.get_events(
        "2025-01-01", "2025-01-10", keyword="聚餐", category="饮食"
    )

    assert by_category["total"] == 5
    assert all("饮食" in event["tags"] for event in by_category["items"])
    assert combined["total"] == 5
    assert [params for _, params in connection.queries] == [
        ("2025-01-01", "2025-01-10", "饮食"),
        ("2025-01-01", "2025-01-10", "饮食", 20, 0),
        ("2025-01-01", "2025-01-10", "%聚餐%", "饮食"),
        ("2025-01-01", "2025-01-10", "%聚餐%", "饮食", 20, 0),
    ]


async def test_local_history_get_events_rejects_unknown_category():
    history = LocalHistory(SingleConnectionSource(FakeEventConnection()), openid=OPENID)

    with pytest.raises(ValueError, match="Invalid event category"):
        await history.get_events("2025-01-01", "2025-01-02", category="购物")


async def test_local_history_get_events_degrades_when_tags_column_is_not_migrated():
    connection = MissingTagsEventConnection()
    history = LocalHistory(SingleConnectionSource(connection), openid=OPENID)

    events = await history.get_events("2025-01-05", "2025-01-05")

    assert events == {"items": [
        {"date": "2025-01-05", "text": "聚餐", "evidence": "原文5", "tags": []},
    ], "total": 1, "truncated": False}
    assert any("tags" in sql for sql, _ in connection.queries)
    assert any("tags" not in sql for sql, _ in connection.queries)


async def test_local_history_category_requires_tags_migration():
    connection = MissingTagsEventConnection()
    history = LocalHistory(SingleConnectionSource(connection), openid=OPENID)

    with pytest.raises(RuntimeError, match="尚未迁移"):
        await history.get_events("2025-01-05", "2025-01-05", category="饮食")


def test_mysql_events_replace_serializes_tags_as_json_arrays():
    connection = FakeReplaceConnection()
    store = MySQLEvents(connection)  # type: ignore[arg-type]
    source = EventSource("article", date(2026, 12, 1), "正文", "fingerprint")
    events = (
        ArticleEvent(date(2026, 12, 1), "去怀柔", "去怀柔", ("出行",)),
        ArticleEvent(date(2026, 12, 1), "打麻将", "打麻将"),
    )

    assert store.replace(source, events) is True

    insert_sql, rows = next(
        (sql, params) for sql, params in connection.executions
        if sql.startswith("INSERT INTO collect_event")
    )
    assert "tags" in insert_sql
    assert rows == [
        ("article", date(2026, 12, 1), "去怀柔", "去怀柔", '["出行"]'),
        ("article", date(2026, 12, 1), "打麻将", "打麻将", "[]"),
    ]
    assert connection.committed is True
    assert connection.rolled_back is False


async def test_local_history_get_events_empty_range_returns_empty_list():
    history = LocalHistory(SingleConnectionSource(FakeEventConnection()), openid=OPENID)

    assert await history.get_events("2024-01-01", "2024-01-31") == {
        "items": [], "total": 0, "truncated": False
    }


async def test_local_history_get_events_without_keyword_uses_twenty_row_limit():
    rows = tuple(
        (
            event_id,
            f"article-{event_id:03d}",
            date(2025, 1, 1) + timedelta(days=event_id - 1),
            "事件",
            f"原文{event_id}",
            json.dumps(["运动"], ensure_ascii=False),
        )
        for event_id in range(1, 26)
    )
    history = LocalHistory(SingleConnectionSource(FakeEventConnection(rows)), openid=OPENID)

    events = await history.get_events("2025-01-01", "2025-12-31")

    assert events["total"] == 25
    assert len(events["items"]) == 20
    assert events["truncated"] is True
    assert events["items"][0]["evidence"] == "原文25"
    assert events["items"][-1]["evidence"] == "原文6"


async def test_local_history_get_events_paginates_with_offset():
    rows = tuple(
        (
            event_id,
            f"article-{event_id:02d}",
            date(2025, 1, event_id),
            "事件",
            f"原文{event_id}",
            json.dumps(["运动"], ensure_ascii=False),
        )
        for event_id in range(1, 26)
    )
    connection = FakeEventConnection(rows)
    history = LocalHistory(SingleConnectionSource(connection), openid=OPENID)

    first_page = await history.get_events("2025-01-01", "2025-01-25")
    second_page = await history.get_events("2025-01-01", "2025-01-25", offset=20)
    beyond_end = await history.get_events("2025-01-01", "2025-01-25", offset=25)

    assert first_page["total"] == second_page["total"] == beyond_end["total"] == 25
    assert len(first_page["items"]) == 20
    assert first_page["truncated"] is True
    assert [item["date"] for item in first_page["items"]] == [
        f"2025-01-{day:02d}" for day in range(25, 5, -1)
    ]
    assert len(second_page["items"]) == 5
    assert second_page["truncated"] is False
    assert [item["date"] for item in second_page["items"]] == [
        f"2025-01-{day:02d}" for day in range(5, 0, -1)
    ]
    assert beyond_end["items"] == []
    assert beyond_end["truncated"] is False
    assert [
        params[-2:] for sql, params in connection.queries if "LIMIT %s OFFSET %s" in sql
    ] == [(20, 0), (20, 20), (20, 25)]


async def test_local_history_real_database_november_exercise_summary():
    load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    required = ("MYSQL_HOST", "MYSQL_USER", "MYSQL_PASSWORD", "WECHAT_HISTORY_OPENID")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        pytest.skip(f"MySQL integration test skipped; missing {', '.join(missing)}")

    source = SingleConnectionSource(connect_collect())
    try:
        history = LocalHistory(source, openid=os.environ["WECHAT_HISTORY_OPENID"])
        result = await history.get_exercises("2026-11-01", "2026-11-30")
    finally:
        source.close()

    assert result["summary"] == {"count": 12, "total_minutes": 718}


async def test_local_history_real_database_event_range_contains_meals_and_haircut():
    load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    required = ("MYSQL_HOST", "MYSQL_USER", "MYSQL_PASSWORD", "WECHAT_HISTORY_OPENID")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        pytest.skip(f"MySQL integration test skipped; missing {', '.join(missing)}")

    source = SingleConnectionSource(connect_collect())
    try:
        with source.borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SHOW COLUMNS FROM collect_event LIKE 'tags'")
                if cursor.fetchone() is None:
                    pytest.skip(
                        "collect_event.tags 尚未迁移；执行 "
                        "sql/migrations/2026-12-02_add_event_tags.sql 后本测试自动启用"
                    )
        history = LocalHistory(source, openid=os.environ["WECHAT_HISTORY_OPENID"])
        events = await history.get_events("2026-11-15", "2026-11-16")
    finally:
        source.close()

    texts = [event["text"] for event in events["items"]]
    assert any("聚餐" in text for text in texts)
    assert any("理发" in text for text in texts)
    assert all(
        set(event) == {"date", "text", "evidence", "tags"}
        and isinstance(event["tags"], list)
        for event in events["items"]
    )


async def test_local_history_keeps_account_and_database_errors_private():
    other_account = FakeConnection()
    other_account.queries = []
    row = (OPENID, date(2025, 1, 1), 1, 0, "start", "[]")
    history = LocalHistory(SingleConnectionSource(other_account), openid="another-owner")
    assert await history.get_recent_periods(1) == []
    with pytest.raises(PermissionError):
        history._normalize_row(row)

    broken = FakeConnection(error=pymysql.err.OperationalError(2003, "private details"))
    history = LocalHistory(SingleConnectionSource(broken), openid=OPENID)
    with pytest.raises(RuntimeError, match="MySQL records query failed"):
        await history.get_recent_periods(1)


async def test_local_history_borrows_connection_once_per_query_and_returns_on_error(monkeypatch):
    monkeypatch.setattr(
        "app.adapters.local_history.today_in_shanghai", lambda: date(2026, 11, 27)
    )
    connection = FakeConnection()
    source = CountingConnectionSource(connection)
    history = LocalHistory(source, openid=OPENID)

    periods = await history.get_recent_periods(2)
    exercises = await history.get_exercises("2025-01-01", "2025-01-05")
    latest = await history.get_latest_exercise()

    assert periods
    assert exercises
    assert latest is not None
    assert source.borrow_count == 3
    assert source.active_borrows == 0
    assert connection.closed is False

    failing = FakeConnection(error=pymysql.err.OperationalError(2003, "private details"))
    failing_source = CountingConnectionSource(failing)
    failing_history = LocalHistory(failing_source, openid=OPENID)
    with pytest.raises(RuntimeError, match="MySQL records query failed"):
        await failing_history.get_recent_periods(1)
    assert failing_source.borrow_count == 1
    assert failing_source.active_borrows == 0


def test_pool_borrow_return_and_error_return_same_connection(monkeypatch):
    connections: list[FakePoolConnection] = []

    def create_connection() -> FakePoolConnection:
        connection = FakePoolConnection()
        connections.append(connection)
        return connection

    monkeypatch.setattr("app.adapters.mysql_pool.connect_collect", create_connection)
    pool = MySQLPool(pool_size=1)

    with pool.borrow() as first:
        assert first is connections[0]
    with pool.borrow() as second:
        assert second is first

    with pytest.raises(ValueError, match="query failed"):
        with pool.borrow() as connection:
            assert connection is first
            raise ValueError("query failed")

    with pool.borrow() as returned:
        assert returned is first
        assert returned.closed is False

    assert len(connections) == 1


def test_pool_replaces_broken_connection(monkeypatch):
    broken = FakePoolConnection(broken=True)
    healthy = FakePoolConnection()
    created = iter((broken, healthy))
    monkeypatch.setattr(
        "app.adapters.mysql_pool.connect_collect", lambda: next(created)
    )
    pool = MySQLPool(pool_size=1)

    with pool.borrow() as connection:
        assert connection is healthy

    assert broken.closed is True
    assert broken.ping_calls == 1
    assert healthy.ping_calls == 1
    assert healthy.closed is False


def test_pool_close_closes_connections_and_rejects_borrow(monkeypatch):
    connection = FakePoolConnection()
    monkeypatch.setattr("app.adapters.mysql_pool.connect_collect", lambda: connection)
    pool = MySQLPool(pool_size=1)
    with pool.borrow() as borrowed:
        assert borrowed is connection

    pool.close()

    assert connection.closed is True
    with pytest.raises(RuntimeError, match="MySQL 连接池已关闭"):
        with pool.borrow():
            pass
    pool.close()


def test_pool_limits_concurrent_borrowed_connections(monkeypatch):
    barrier = Barrier(2)
    connections: list[FakePoolConnection] = []

    def create_connection() -> FakePoolConnection:
        connection = FakePoolConnection()
        connections.append(connection)
        return connection

    monkeypatch.setattr("app.adapters.mysql_pool.connect_collect", create_connection)
    pool = MySQLPool(pool_size=2)
    borrowed_connections: list[FakePoolConnection] = []
    errors: list[BaseException] = []

    def borrow() -> None:
        try:
            with pool.borrow() as connection:
                borrowed_connections.append(connection)
                barrier.wait(timeout=1)
        except BaseException as error:
            errors.append(error)

    threads = [Thread(target=borrow) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=1)

    assert errors == []
    assert len(borrowed_connections) == 2
    assert borrowed_connections[0] is not borrowed_connections[1]
    pool.close()
    assert all(connection.closed for connection in connections)


def test_local_registry_registers_history_tools_and_local_article_tools():
    class History:
        async def get_recent_periods(self, limit: int) -> list[dict]: return []
        async def get_exercises(self, start_date: str, end_date: str) -> list[dict]: return []
        async def get_latest_exercise(self) -> dict | None: return None
        async def get_events(
            self, start_date: str, end_date: str, keyword: str | None = None,
            offset: int = 0, category: str | None = None,
        ) -> dict:
            return {"items": [], "total": 0, "truncated": False}
        connection_source = None

    registry = build_local_registry(History())  # type: ignore[arg-type]
    assert [tool["function"]["name"] for tool in registry.schemas()] == [
        "get_recent_periods", "get_exercises", "get_latest_exercise", "search_events",
        "search_articles", "get_article", "get_article_images",
    ]


def test_local_registry_can_exclude_article_tools_for_normal_users():
    class History:
        async def get_recent_periods(self, limit: int) -> list[dict]: return []
        async def get_exercises(self, start_date: str, end_date: str) -> list[dict]: return []
        async def get_latest_exercise(self) -> dict | None: return None
        async def get_events(
            self, start_date: str, end_date: str, keyword: str | None = None,
            offset: int = 0, category: str | None = None,
        ) -> dict:
            return {"items": [], "total": 0, "truncated": False}

    registry = build_local_registry(
        History(), include_articles=False  # type: ignore[arg-type]
    )
    assert [tool["function"]["name"] for tool in registry.schemas()] == [
        "get_recent_periods", "get_exercises", "get_latest_exercise"
    ]


class ImportCursor:
    def __init__(
        self,
        store: dict[tuple[str, str], tuple],
        settings: dict[str, tuple],
        statements: list[str],
        error: Exception | None = None,
    ) -> None:
        self._store = store
        self._settings = settings
        self._statements = statements
        self._rows: tuple[tuple, ...] = ()
        self._row: tuple | None = None
        self._error = error

    def execute(self, sql: str, params: tuple | None = None) -> None:
        self._statements.append(sql)
        if self._error is not None:
            raise self._error
        if sql.startswith("SELECT COUNT"):
            self._row = (sum(key[0] == params[0] for key in self._store),)
        elif sql.startswith("SELECT DISTINCT _openid"):
            self._rows = tuple((openid,) for openid in sorted({key[0] for key in self._store}))
        elif "FROM settings WHERE" in sql:
            settings = self._settings.get(params[0])
            self._row = None if settings is None else (params[0], settings[1])
        elif "FROM records WHERE" in sql and "ORDER BY date DESC" in sql:
            starts = sorted(
                (date.fromisoformat(key[1]) for key, row in self._store.items()
                 if key[0] == params[0] and row[3]),
                reverse=True,
            )
            self._row = (starts[0],) if starts else None
        elif "INSERT INTO settings" in sql:
            self._settings.setdefault(params[0], tuple(params))

    def executemany(self, sql: str, rows: list[tuple]) -> None:
        self._statements.append(sql)
        assert "ON DUPLICATE KEY UPDATE _openid = _openid" in sql
        for row in rows:
            self._store.setdefault((row[0], row[1]), tuple(row))

    def fetchone(self) -> tuple[int] | None:
        return self._row

    def fetchall(self) -> tuple[tuple, ...]:
        return self._rows

    def __enter__(self) -> "ImportCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class ImportConnection:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.store: dict[tuple[str, str], tuple] = {}
        self.settings: dict[str, tuple] = {}
        self.statements: list[str] = []
        self.error = error

    def cursor(self) -> ImportCursor:
        return ImportCursor(self.store, self.settings, self.statements, self.error)


def _backup_document(day: str) -> dict:
    return {
        "date": day,
        "isPeriod": False,
        "isPeriodStart": False,
        "isPeriodEnd": False,
        "periodPhase": "",
        "sports": [],
        "sportsDetail": [],
        "symptoms": [],
        "createdAt": {"$date": {"$numberLong": "0"}},
        "updatedAt": {"$date": {"$numberLong": "0"}},
    }


def _write_backup(path: Path, count: int = 2) -> Path:
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE records (date TEXT PRIMARY KEY, doc TEXT NOT NULL)")
        connection.executemany(
            "INSERT INTO records (date, doc) VALUES (?, ?)",
            [
                (day, json.dumps(_backup_document(day), ensure_ascii=False))
                for day in (date(2025, 1, index + 1).isoformat() for index in range(count))
            ],
        )
        connection.commit()
    return path


def test_import_is_idempotent_and_creates_records_table(tmp_path, caplog):
    backup = _write_backup(tmp_path / "yima_records.sqlite3")
    mysql_connection = ImportConnection()
    with caplog.at_level(logging.INFO, logger="scripts.import_yima_records"):
        first = import_records(mysql_connection, backup, OPENID)
        second = import_records(mysql_connection, backup, OPENID)

    assert (first, second) == (2, 2)
    assert len(mysql_connection.store) == 2
    assert caplog.text.count("读取备份记录 2 条。") == 2
    assert sum(sql.startswith("CREATE TABLE IF NOT EXISTS records") for sql in mysql_connection.statements) == 2
    assert sum("INSERT INTO records" in sql and "ON DUPLICATE KEY UPDATE" in sql
               for sql in mysql_connection.statements) == 2
    assert all(row[0] == OPENID for row in mysql_connection.store.values())


def test_import_rerun_keeps_externally_modified_existing_rows(tmp_path):
    backup = _write_backup(tmp_path / "yima_records.sqlite3")
    mysql_connection = ImportConnection()
    import_records(mysql_connection, backup, OPENID)
    key = next(iter(mysql_connection.store))
    modified_row = mysql_connection.store[key][:-1] + ("modified externally",)
    mysql_connection.store[key] = modified_row

    count = import_records(mysql_connection, backup, OPENID)

    assert count == 2
    assert mysql_connection.store[key] == modified_row


def test_import_rejects_empty_backup(tmp_path):
    backup = _write_backup(tmp_path / "empty.sqlite3", count=0)

    with pytest.raises(ValueError, match="备份记录为空"):
        import_records(ImportConnection(), backup, OPENID)


def test_import_mysql_error_is_reported_without_private_traceback(tmp_path):
    backup = _write_backup(tmp_path / "yima_records.sqlite3")
    mysql_connection = ImportConnection(
        error=pymysql.err.OperationalError(2003, "private details")
    )

    with pytest.raises(ValueError, match="无法执行 MySQL 导入"):
        import_records(mysql_connection, backup, OPENID)


def test_cli_local_branch_uses_local_history_and_closes_connection(monkeypatch, capsys, caplog):
    caplog.set_level("INFO", logger=cli.__name__)
    model = Settings(
        "https://test.invalid/v1", "local-model", "model-test-key", 30, 3, 6, 24_000,
    )
    monkeypatch.setenv("WECHAT_HISTORY_OPENID", OPENID)
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: model))
    monkeypatch.setattr("sys.argv", ["history-agent", "--source", "local", "查询记录"])

    async def respond(request):
        assert request.url.host == "test.invalid"
        assert request.headers["Authorization"] == "Bearer model-test-key"
        assert b"local-model" in request.content
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop",
            "message": {"role": "assistant", "content": "回答"},
        }]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(cli.httpx, "AsyncClient", lambda: client)

    class FakeHistory:
        def __init__(self, connection_source: SingleConnectionSource, *, openid: str) -> None:
            self.connection = connection_source._connection
            self.connection_source = connection_source
            self.openid = openid
            self.closed = False

        def close(self) -> None:
            self.closed = True
            self.connection_source.close()

    connection = FakeConnection()
    captured: dict[str, object] = {}
    monkeypatch.setattr(cli, "connect_collect", lambda: connection)
    monkeypatch.setattr(cli, "LocalHistory", FakeHistory)
    monkeypatch.setattr(
        cli,
        "build_local_registry",
        lambda history: (captured.__setitem__("history", history), cli.build_mock_registry())[1],
    )

    assert cli.main() == 0
    output = capsys.readouterr()
    assert output.out.strip() == "回答"
    assert "数据源 · 本地 MySQL（真实记录 + 文章）" in caplog.text
    history = captured["history"]
    assert isinstance(history, FakeHistory)
    assert history.openid == OPENID
    assert history.closed and connection.closed


def test_cli_local_mysql_connection_error_returns_1_without_traceback(monkeypatch, capsys):
    model = Settings(
        "https://test.invalid/v1", "local-model", "model-test-key", 30, 3, 6, 24_000,
    )
    monkeypatch.setenv("WECHAT_HISTORY_OPENID", OPENID)
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: model))
    monkeypatch.setattr("sys.argv", ["history-agent", "--source", "local", "查询记录"])
    monkeypatch.setattr(
        cli,
        "connect_collect",
        lambda: (_ for _ in ()).throw(pymysql.err.OperationalError(2003, "private details")),
    )

    assert cli.main() == 1
    output = capsys.readouterr()
    assert output.err.strip() == "本地 MySQL 连接失败，请检查 MYSQL_* 配置和网络。"
    assert "Traceback" not in output.err


def test_cli_local_branch_registers_real_local_history_and_articles(
    monkeypatch, capsys, tmp_path
):
    model = Settings(
        "https://test.invalid/v1", "local-model", "model-test-key", 30, 3, 6, 24_000,
    )
    monkeypatch.setenv("WECHAT_HISTORY_OPENID", OPENID)
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: model))
    monkeypatch.setattr("sys.argv", ["history-agent", "--source", "local", "查询记录"])
    connection = FakeConnection()
    captured: dict[str, object] = {}

    class FakeRunner:
        def __init__(self, llm, executor, **kwargs) -> None:
            captured["registry"] = executor.registry

        async def run(self, question: str) -> cli.AgentResult:
            return cli.AgentResult("completed", "回答", 1)

    monkeypatch.setattr(cli, "connect_collect", lambda: connection)
    monkeypatch.setattr(cli, "AgentRunner", FakeRunner)

    assert cli.main() == 0
    output = capsys.readouterr()
    assert output.out.strip() == "回答"
    assert connection.closed
    registry = captured["registry"]
    assert [tool["function"]["name"] for tool in registry.schemas()] == [
        "get_recent_periods", "get_exercises", "get_latest_exercise", "search_events",
        "search_articles", "get_article", "get_article_images",
    ]
    periods = asyncio.run(registry.get("get_recent_periods").handler(limit=1))
    assert periods == [{
        "start_date": "2025-01-04", "end_date": None,
        "source_id": "local-period:2025-01-04", "actual": True,
    }]
