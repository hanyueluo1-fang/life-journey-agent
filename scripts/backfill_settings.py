"""为已有 records 的用户补齐 settings，修复迁移后误判首次设置的问题。"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pymysql
from dotenv import load_dotenv

from app.adapters.mysql_collect import connect_collect
from app.adapters.records_repo import _SETTINGS_DEFAULTS
from app.adapters.wechat_history import validate_openid
from app.dates import SHANGHAI_TIMEZONE

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "sql" / "settings.sql"


@dataclass(frozen=True)
class BackfillResult:
    openid: str
    action: str
    lastPeriodStart: str


def backfill_settings(connection: Any) -> list[BackfillResult]:
    """按 records 用户补齐 settings；非空 lastPeriodStart 始终保持不变。"""
    try:
        with connection.cursor() as cursor:
            cursor.execute(SCHEMA.read_text(encoding="utf-8"))
            cursor.execute("SELECT DISTINCT _openid FROM records")
            openid_rows = cursor.fetchall()
            results = []
            for openid_row in openid_rows or ():
                openid = _openid_value(openid_row)
                cursor.execute(
                    "SELECT _openid, lastPeriodStart FROM settings "
                    "WHERE _openid = %s LIMIT 1",
                    (openid,),
                )
                settings_row = cursor.fetchone()
                cursor.execute(
                    "SELECT date FROM records "
                    "WHERE _openid = %s AND isPeriodStart = 1 "
                    "ORDER BY date DESC LIMIT 1",
                    (openid,),
                )
                latest_row = cursor.fetchone()
                latest_start = _date_value(latest_row)
                if settings_row is None:
                    _insert_default_settings(cursor, openid, latest_start)
                    action = "新建"
                elif not _text_value(settings_row[1]):
                    if latest_start:
                        cursor.execute(
                            "UPDATE settings SET lastPeriodStart = %s, updatedAt = %s "
                            "WHERE _openid = %s AND lastPeriodStart = ''",
                            (latest_start, _now(), openid),
                        )
                        action = "回填"
                    else:
                        action = "跳过"
                else:
                    latest_start = _text_value(settings_row[1])
                    action = "跳过"
                result = BackfillResult(openid, action, latest_start)
                results.append(result)
                print(
                    f"{result.action} · {openid} · lastPeriodStart={result.lastPeriodStart or '空'}"
                )
    except pymysql.MySQLError as error:
        raise ValueError("无法执行 MySQL 设置回填，请检查 MYSQL_* 配置和权限。") from error
    return results


def _insert_default_settings(cursor: Any, openid: str, latest_start: str) -> None:
    now = _now()
    cursor.execute(
        """
        INSERT INTO settings (
            _openid, lastPeriodStart, avgCycleDays, avgPeriodDays,
            remindBeforeDays, reminderTime, silentMode, quietStart, quietEnd,
            sportsPreference, createdAt, updatedAt
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE _openid = _openid
        """,
        (
            openid,
            latest_start,
            _SETTINGS_DEFAULTS["avgCycleDays"],
            _SETTINGS_DEFAULTS["avgPeriodDays"],
            _SETTINGS_DEFAULTS["remindBeforeDays"],
            _SETTINGS_DEFAULTS["reminderTime"],
            int(_SETTINGS_DEFAULTS["silentMode"]),
            _SETTINGS_DEFAULTS["quietStart"],
            _SETTINGS_DEFAULTS["quietEnd"],
            json.dumps(_SETTINGS_DEFAULTS["sportsPreference"], ensure_ascii=False),
            now,
            now,
        ),
    )


def _openid_value(row: Any) -> str:
    if not isinstance(row, tuple) or len(row) != 1 or not isinstance(row[0], str):
        raise ValueError("MySQL 未返回有效的 OpenID。")
    return validate_openid(row[0])


def _date_value(row: Any) -> str:
    if row is None:
        return ""
    if not isinstance(row, tuple) or len(row) != 1 or not isinstance(row[0], date):
        raise ValueError("MySQL 未返回有效的记录日期。")
    return row[0].isoformat()


def _text_value(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("MySQL 未返回有效的设置日期。")
    return value


def _now() -> datetime:
    return datetime.now(SHANGHAI_TIMEZONE).replace(tzinfo=None)


def main() -> int:
    load_dotenv(ROOT / ".env")
    try:
        connection = connect_collect()
    except pymysql.MySQLError:
        print("回填失败：无法连接 MySQL，请检查 MYSQL_* 配置。", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"配置错误：{error}", file=sys.stderr)
        return 2
    try:
        results = backfill_settings(connection)
    except (OSError, ValueError) as error:
        print(f"回填失败：{error}", file=sys.stderr)
        return 1
    finally:
        connection.close()
    print(f"完成 · 共处理 {len(results)} 个 OpenID。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
