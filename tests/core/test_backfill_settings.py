from __future__ import annotations

from datetime import date

from scripts.backfill_settings import BackfillResult, backfill_settings


OPENID = "test-owner-openid"
NOW = date(2026, 1, 1)


class BackfillCursor:
    def __init__(self, connection: "BackfillConnection") -> None:
        self._connection = connection
        self._rows: tuple[tuple, ...] = ()
        self._row: tuple | None = None

    def execute(self, sql: str, params: tuple | None = None) -> None:
        if sql.startswith("SELECT DISTINCT _openid"):
            self._rows = tuple((openid,) for openid in self._connection.records)
        elif "FROM settings WHERE" in sql:
            settings = self._connection.settings.get(params[0])
            self._row = None if settings is None else (params[0], settings[1])
        elif "FROM records WHERE" in sql and "ORDER BY date DESC" in sql:
            starts = sorted(
                (day for day, is_start in self._connection.records[params[0]] if is_start),
                reverse=True,
            )
            self._row = (starts[0],) if starts else None
        elif "INSERT INTO settings" in sql:
            assert "ON DUPLICATE KEY UPDATE _openid = _openid" in sql
            assert params[0] not in self._connection.settings
            self._connection.settings[params[0]] = tuple(params)
        elif "UPDATE settings" in sql:
            assert sql.endswith("lastPeriodStart = ''")
            settings = self._connection.settings[params[2]]
            assert settings[1] == ""
            self._connection.settings[params[2]] = (settings[0], params[0], *settings[2:])
            self._connection.updated_at[params[2]] = params[1]

    def fetchall(self) -> tuple[tuple, ...]:
        return self._rows

    def fetchone(self) -> tuple | None:
        return self._row

    def __enter__(self) -> "BackfillCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class BackfillConnection:
    def __init__(self, records: dict[str, list[tuple[date, bool]]]) -> None:
        self.records = records
        self.settings: dict[str, tuple] = {}
        self.updated_at: dict[str, object] = {}

    def cursor(self) -> BackfillCursor:
        return BackfillCursor(self)


def _connection(starts: tuple[date, ...] = ()) -> BackfillConnection:
    return BackfillConnection({OPENID: [(day, True) for day in starts]})


def test_missing_settings_is_created_with_latest_period_start(capsys):
    connection = _connection((date(2026, 10, 1), date(2026, 11, 5)))

    results = backfill_settings(connection)

    assert results == [BackfillResult(OPENID, "新建", "2026-11-05")]
    assert connection.settings[OPENID][1:10] == (
        "2026-11-05", 29, 6, 2, "21:00", 1, "22:30", "07:30",
        '["run", "yoga", "swim", "walk"]',
    )
    assert "新建 · test-owner-openid · lastPeriodStart=2026-11-05" in capsys.readouterr().out


def test_empty_existing_last_period_start_is_backfilled():
    connection = _connection((date(2026, 10, 1), date(2026, 11, 5)))
    connection.settings[OPENID] = (
        OPENID, "", 29, 6, 2, "21:00", 0, "22:30", "07:30", "[]", NOW, NOW,
    )

    results = backfill_settings(connection)

    assert results == [BackfillResult(OPENID, "回填", "2026-11-05")]
    assert connection.settings[OPENID][1] == "2026-11-05"
    assert connection.settings[OPENID][6] == 0


def test_non_empty_last_period_start_is_unchanged():
    connection = _connection((date(2026, 11, 5),))
    original = (
        OPENID, "2026-10-01", 31, 5, 1, "20:00", 0, "23:00", "08:00", "[]", NOW, NOW,
    )
    connection.settings[OPENID] = original

    results = backfill_settings(connection)

    assert results == [BackfillResult(OPENID, "跳过", "2026-10-01")]
    assert connection.settings[OPENID] is original
    assert OPENID not in connection.updated_at


def test_without_period_start_keeps_last_period_start_empty():
    connection = BackfillConnection({OPENID: [(date(2026, 11, 5), False)]})
    original = (OPENID, "", 29, 6, 2, "21:00", 1, "22:30", "07:30", "[]", NOW, NOW)
    connection.settings[OPENID] = original

    results = backfill_settings(connection)

    assert results == [BackfillResult(OPENID, "跳过", "")]
    assert connection.settings[OPENID] is original
    assert OPENID not in connection.updated_at
