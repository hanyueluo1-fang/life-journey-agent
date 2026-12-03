import json
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Iterator

import pymysql
import pytest

from app.adapters.records_repo import RecordsRepo

OPENID = "openid-a"
OTHER_OPENID = "openid-b"
NOW = datetime(2026, 11, 27, 12, 0, 0)
INTERNAL_FIELDS = {"_id", "_openid", "_createdAt", "createdAt", "updatedAt"}


class RepoCursor:
    def __init__(self, connection: "RepoConnection") -> None:
        self._connection = connection
        self._rows: tuple[tuple, ...] = ()
        self._row: tuple | None = None

    def execute(self, sql: str, params: tuple | None = None) -> None:
        normalized = " ".join(sql.split())
        self._connection.queries.append((normalized, params))
        if self._connection.error is not None:
            raise self._connection.error
        if params is None:
            raise AssertionError("每条 SQL 都必须参数化")
        if normalized.startswith("SELECT _openid, date,") and "FROM records" in normalized:
            self._select_records(normalized, params)
        elif normalized.startswith("SELECT _openid, lastPeriodStart") and "FROM settings" in normalized:
            self._row = self._connection.settings.get(params[0])
        elif normalized.startswith("SELECT _openid, nickName") and "FROM users" in normalized:
            self._row = self._connection.users.get(params[0])
        elif normalized.startswith("INSERT INTO records"):
            key = (params[0], date.fromisoformat(params[1]))
            self._connection.records[key] = tuple(params)
        elif normalized.startswith("INSERT INTO settings"):
            self._connection.settings[params[0]] = tuple(params)
        elif normalized.startswith("UPDATE settings SET lastPeriodStart"):
            row = self._connection.settings[params[2]]
            self._connection.settings[params[2]] = row[:1] + (params[0],) + row[2:11] + (params[1],)
        elif normalized.startswith("DELETE FROM records"):
            self._connection.records = {
                key: row for key, row in self._connection.records.items() if key[0] != params[0]
            }
        elif normalized.startswith("DELETE FROM settings"):
            self._connection.settings.pop(params[0], None)
        elif normalized.startswith("INSERT INTO users"):
            self._connection.users[params[0]] = tuple(params)
        else:
            raise AssertionError(f"未识别的 SQL：{normalized}")

    def _select_records(self, normalized: str, params: tuple) -> None:
        if "date BETWEEN" in normalized:
            owner, start, end, _limit = params
            rows = [
                row for key, row in self._connection.records.items()
                if key[0] == owner and start <= key[1].isoformat() <= end
            ]
            rows.sort(key=lambda row: row[1])
            self._rows = tuple(rows)
        elif 'ORDER BY date ASC LIMIT' in normalized:
            owner, limit = params
            rows = [
                row for key, row in self._connection.records.items()
                if key[0] == owner
            ]
            rows.sort(key=lambda row: row[1])
            self._rows = tuple(rows[:limit])
        else:
            owner, day = params
            self._rows = ()
            self._row = self._connection.records.get((owner, date.fromisoformat(day)))

    def fetchall(self) -> tuple[tuple, ...]:
        return self._rows

    def fetchone(self) -> tuple | None:
        return self._row

    def __enter__(self) -> "RepoCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class RepoConnection:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.records: dict[tuple[str, date], tuple] = {}
        self.settings: dict[str, tuple] = {}
        self.users: dict[str, tuple] = {}
        self.queries: list[tuple[str, tuple | None]] = []
        self.error = error

    def cursor(self) -> RepoCursor:
        return RepoCursor(self)


class CountingSource:
    def __init__(self, connection: RepoConnection) -> None:
        self._connection = connection
        self.borrow_count = 0
        self.active_borrows = 0

    @contextmanager
    def borrow(self) -> Iterator[RepoConnection]:
        self.borrow_count += 1
        self.active_borrows += 1
        try:
            yield self._connection
        finally:
            self.active_borrows -= 1

    def close(self) -> None:
        return None


def _record_row(
    openid: str, day: date, *, phase: str = "", start: bool = False, end: bool = False,
    flow_level: str | None = None, mood_label: str | None = None, note: str | None = None,
) -> tuple:
    return (
        openid, day, int(start), int(start), int(end), phase, "[]", "[]", "[]",
        note, flow_level, None, None, None, mood_label, NOW, NOW,
    )


def _settings_row(openid: str, last_period_start: str = "") -> tuple:
    return (
        openid, last_period_start, 29, 6, 2, "21:00", 1, "22:30", "07:30",
        json.dumps(["run", "yoga", "swim", "walk"]), NOW, NOW,
    )


def _repo(connection: RepoConnection) -> tuple[RecordsRepo, CountingSource]:
    source = CountingSource(connection)
    return RecordsRepo(source), source


def test_get_month_reads_isolated_records_and_settings():
    connection = RepoConnection()
    connection.records[(OPENID, date(2026, 10, 31))] = _record_row(
        OPENID, date(2026, 10, 31), flow_level="少"
    )
    connection.records[(OPENID, date(2026, 11, 2))] = _record_row(
        OPENID, date(2026, 11, 2), phase="start", start=True, mood_label="一般"
    )
    connection.records[(OPENID, date(2026, 12, 1))] = _record_row(
        OPENID, date(2026, 12, 1)
    )
    connection.records[(OTHER_OPENID, date(2026, 11, 3))] = _record_row(
        OTHER_OPENID, date(2026, 11, 3), flow_level="大"
    )
    connection.settings[OPENID] = _settings_row(OPENID)
    repo, source = _repo(connection)

    result = repo.get_month(OPENID, "2026-11")

    assert result["monthKey"] == "2026-11"
    assert [record["date"] for record in result["records"]] == [
        "2026-10-31", "2026-11-02", "2026-12-01",
    ]
    for record in result["records"]:
        assert INTERNAL_FIELDS.isdisjoint(record)
    assert INTERNAL_FIELDS.isdisjoint(result["settings"])
    assert result["records"][0]["flowLevel"] == "少"
    assert result["records"][1]["moodLabel"] == "一般"
    assert result["settings"]["sportsPreference"] == ["run", "yoga", "swim", "walk"]
    assert source.active_borrows == 0
    select_sql, select_params = connection.queries[0]
    assert "_openid = %s AND date BETWEEN %s AND %s" in select_sql
    assert select_params == (OPENID, "2026-10-01", "2026-12-31", 200)
    settings_sql, settings_params = connection.queries[1]
    assert "FROM settings WHERE _openid = %s" in settings_sql
    assert settings_params == (OPENID,)


def test_upsert_sql_uses_row_alias_without_deprecated_values_function():
    connection = RepoConnection()
    repo, _ = _repo(connection)

    repo.upsert_record(OPENID, "2026-11-27", {"note": "first"})
    repo.upsert_settings(OPENID, {"avgCycleDays": 28})

    record_sql = next(sql for sql, _ in connection.queries if "INSERT INTO records" in sql)
    settings_sql = next(sql for sql, _ in connection.queries if "INSERT INTO settings" in sql)
    assert "VALUES(" not in record_sql
    assert "AS new" in record_sql
    assert "VALUES(" not in settings_sql
    assert "AS new" in settings_sql


def test_upsert_record_inserts_normalizes_and_filters_allowed_fields():
    connection = RepoConnection()
    repo, source = _repo(connection)
    patch = {
        "periodPhase": "开始",
        "isPeriod": True,
        "isPeriodStart": True,
        "isPeriodEnd": False,
        "flowLevel": "中",
        "pain": "2",
        "temperature": "36.8",
        "mood": "一般",
        "moodLabel": "一般",
        "note": "有点累",
        "symptoms": ["腹痛"],
        "sports": ["run"],
        "sportsDetail": [
            {"type": "run", "minutes": "30", "distance": "3.2"},
            {"type": "yoga", "minutes": "abc", "distance": "bad"},
            {"type": "", "minutes": 10},
            "invalid",
        ],
        "_openid": OTHER_OPENID,
        "createdAt": "2020-01-01",
        "hack": "should-drop",
    }

    result = repo.upsert_record(OPENID, "2026-11-27", patch)

    record = result["record"]
    assert record == {
        "date": "2026-11-27",
        "periodPhase": "start",
        "isPeriod": True,
        "isPeriodStart": True,
        "isPeriodEnd": False,
        "flowLevel": "中",
        "pain": "2",
        "note": "有点累",
        "symptoms": ["腹痛"],
        "sportsDetail": [
            {"type": "run", "minutes": 30.0, "distance": 3.2},
            {"type": "yoga", "minutes": 0},
        ],
        "temperature": "36.8",
        "mood": "一般",
        "moodLabel": "一般",
        "sports": ["run"],
    }
    stored = connection.records[(OPENID, date(2026, 11, 27))]
    assert stored[0] == OPENID
    assert stored[5] == "start"
    assert stored[6:9] == ('["run"]', '[{"type": "run", "minutes": 30.0, "distance": 3.2}, {"type": "yoga", "minutes": 0}]', '["腹痛"]')
    assert stored[9:15] == ("有点累", "中", "2", "36.8", "一般", "一般")
    assert connection.settings[OPENID][1] == "2026-11-27"
    assert connection.settings[OPENID][9] == '["run", "yoga", "swim", "walk"]'
    assert source.active_borrows == 0
    assert all(params is not None for _, params in connection.queries)


def test_upsert_record_updates_existing_fields_and_keeps_untouched_values():
    connection = RepoConnection()
    connection.records[(OPENID, date(2026, 11, 26))] = _record_row(
        OPENID, date(2026, 11, 26), phase="ongoing", flow_level="中", note="保留备注"
    )
    repo, _ = _repo(connection)

    result = repo.upsert_record(
        OPENID, "2026-11-26", {"periodPhase": "结束", "isPeriodEnd": True, "hack": 1}
    )

    assert result["record"]["periodPhase"] == "end"
    assert result["record"]["isPeriodEnd"] is True
    assert result["record"]["flowLevel"] == "中"
    assert result["record"]["note"] == "保留备注"
    assert "hack" not in result["record"]
    assert connection.records[(OPENID, date(2026, 11, 26))][5] == "end"


def test_upsert_record_syncs_settings_only_when_start_is_newer():
    connection = RepoConnection()
    connection.records[(OPENID, date(2026, 11, 27))] = _record_row(
        OPENID, date(2026, 11, 27), start=True
    )
    connection.settings[OPENID] = _settings_row(OPENID, "2026-11-20")
    repo, _ = _repo(connection)

    repo.upsert_record(OPENID, "2026-11-27", {})

    assert connection.settings[OPENID][1] == "2026-11-27"
    update_sql, update_params = connection.queries[-1]
    assert "UPDATE settings SET lastPeriodStart = %s" in update_sql
    assert update_params[2] == OPENID


def test_upsert_settings_creates_defaults_then_updates_patch():
    connection = RepoConnection()
    repo, _ = _repo(connection)

    first = repo.upsert_settings(
        OPENID, {"avgCycleDays": 28, "sportsPreference": ["run", "walk"], "hack": 1}
    )
    second = repo.upsert_settings(OPENID, {"remindBeforeDays": 3})

    assert first["settings"] == {
        "lastPeriodStart": "",
        "avgCycleDays": 28,
        "avgPeriodDays": 6,
        "remindBeforeDays": 2,
        "reminderTime": "21:00",
        "silentMode": True,
        "quietStart": "22:30",
        "quietEnd": "07:30",
        "sportsPreference": ["run", "walk"],
    }
    assert second["settings"]["avgCycleDays"] == 28
    assert second["settings"]["remindBeforeDays"] == 3
    assert "hack" not in second["settings"]
    assert json.loads(connection.settings[OPENID][9]) == ["run", "walk"]


def test_get_settings_and_bootstrap_keep_missing_settings_null_and_create_user():
    connection = RepoConnection()
    repo, _ = _repo(connection)

    assert repo.get_settings(OPENID) is None
    result = repo.bootstrap(OPENID)

    assert result == {
        "user": {"openid": OPENID, "nickName": "微信用户", "avatarUrl": ""},
        "settings": None,
    }
    assert connection.users[OPENID][1:3] == ("微信用户", "")


def test_read_methods_strip_internal_fields_like_cloud_functions():
    connection = RepoConnection()
    connection.records[(OPENID, date(2026, 11, 27))] = _record_row(
        OPENID, date(2026, 11, 27)
    )
    connection.settings[OPENID] = _settings_row(OPENID)
    repo, _ = _repo(connection)

    month = repo.get_month(OPENID, "2026-11")
    everything = repo.get_all_records(OPENID)
    settings = repo.get_settings(OPENID)
    boot = repo.bootstrap(OPENID)

    for result in (month, everything):
        assert result["records"]
        for record in result["records"]:
            assert INTERNAL_FIELDS.isdisjoint(record)
        assert INTERNAL_FIELDS.isdisjoint(result["settings"])
    assert settings is not None
    assert INTERNAL_FIELDS.isdisjoint(settings)
    assert boot["settings"] is not None
    assert INTERNAL_FIELDS.isdisjoint(boot["settings"])


def test_reset_records_removes_only_requested_openid():
    connection = RepoConnection()
    connection.records[(OPENID, date(2026, 11, 27))] = _record_row(
        OPENID, date(2026, 11, 27)
    )
    connection.records[(OTHER_OPENID, date(2026, 11, 27))] = _record_row(
        OTHER_OPENID, date(2026, 11, 27)
    )
    connection.settings[OPENID] = _settings_row(OPENID)
    connection.settings[OTHER_OPENID] = _settings_row(OTHER_OPENID)
    repo, _ = _repo(connection)

    result = repo.reset_records(OPENID)

    assert result == {"user": {"openid": OPENID}, "settings": None, "records": []}
    assert OPENID not in connection.records
    assert OPENID not in connection.settings
    assert (OTHER_OPENID, date(2026, 11, 27)) in connection.records
    assert OTHER_OPENID in connection.settings


def test_mysql_error_is_wrapped_and_connection_is_returned():
    connection = RepoConnection(
        error=pymysql.err.OperationalError(2003, "private details")
    )
    repo, source = _repo(connection)

    with pytest.raises(RuntimeError, match="MySQL 数据访问失败"):
        repo.get_month(OPENID, "2026-11")

    assert source.borrow_count == 1
    assert source.active_borrows == 0
