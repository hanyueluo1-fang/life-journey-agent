"""把本地备份 yima_records 导入 MySQL records 表（幂等）。

已知边界：导入只保证同一 (openid, date) 不被重复插入或覆盖；备份中的日期变更后，
旧日期对应的行不会被删除。
"""

import json
import os
import sqlite3
import sys
import logging
from datetime import datetime
from pathlib import Path
from typing import Any
from contextlib import closing

import pymysql
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.adapters.mysql_collect import connect_collect
from app.adapters.wechat_history import validate_openid
from app.dates import SHANGHAI_TIMEZONE
from scripts.backfill_settings import backfill_settings

logger = logging.getLogger(__name__)
SCHEMA = ROOT / "sql" / "records.sql"
BACKUP = ROOT / "data" / "yima_records.sqlite3"


def import_records(connection: Any, sqlite_path: Path, openid: str) -> int:
    """导入备份并返回当前账号的记录行数。重复执行不会覆盖已有行。"""
    documents = _backup_documents(sqlite_path)
    try:
        with connection.cursor() as cursor:
            cursor.execute(SCHEMA.read_text(encoding="utf-8"))
            cursor.executemany(
                """
                INSERT INTO records (
                    _openid, date, isPeriod, isPeriodStart, isPeriodEnd, periodPhase,
                    sports, sportsDetail, symptoms, note, flowLevel, pain,
                    temperature, mood, moodLabel, createdAt, updatedAt
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE _openid = _openid
                """,
                [_record_values(document, openid) for document in documents],
            )
            cursor.execute("SELECT COUNT(*) FROM records WHERE _openid = %s", (openid,))
            row = cursor.fetchone()
    except pymysql.MySQLError as error:
        raise ValueError("无法执行 MySQL 导入，请检查 MYSQL_* 配置和权限。") from error
    if not isinstance(row, tuple) or len(row) != 1:
        raise ValueError("MySQL 未返回有效的行数。")
    count = int(row[0])
    backfill_settings(connection)
    return count


def _backup_documents(sqlite_path: Path) -> list[dict[str, Any]]:
    if not sqlite_path.is_file():
        raise FileNotFoundError(f"备份文件不存在：{sqlite_path}")
    with closing(sqlite3.connect(sqlite_path)) as connection:
        rows = connection.execute("SELECT doc FROM records ORDER BY date").fetchall()
    if not rows:
        raise ValueError(f"备份记录为空：{sqlite_path}")
    logger.info("读取备份记录 %d 条。", len(rows))
    documents = []
    for (doc,) in rows:
        document = json.loads(doc)
        if not isinstance(document, dict):
            raise ValueError("备份中存在无效记录。")
        documents.append(document)
    return documents


def _record_values(document: dict[str, Any], openid: str) -> tuple[Any, ...]:
    day = document["date"]
    if not isinstance(day, str):
        raise ValueError("备份中存在无效日期。")
    flags = []
    for name in ("isPeriod", "isPeriodStart", "isPeriodEnd"):
        value = document[name]
        if not isinstance(value, bool):
            raise ValueError("备份中存在无效周期标记。")
        flags.append(int(value))
    phase = document["periodPhase"]
    if not isinstance(phase, str):
        raise ValueError("备份中存在无效周期阶段。")
    return (
        openid,
        day,
        *flags,
        phase,
        _json_field(document, "sports"),
        _json_field(document, "sportsDetail"),
        _json_field(document, "symptoms"),
        _nullable_text_field(document, "note"),
        _nullable_text_field(document, "flowLevel"),
        _nullable_text_field(document, "pain"),
        _nullable_text_field(document, "temperature"),
        _nullable_text_field(document, "mood"),
        _nullable_text_field(document, "moodLabel"),
        _ejson_datetime(document["createdAt"]),
        _ejson_datetime(document["updatedAt"]),
    )


def _json_field(document: dict[str, Any], name: str) -> str:
    value = document[name]
    if not isinstance(value, list):
        raise ValueError("备份中存在无效 JSON 字段。")
    return json.dumps(value, ensure_ascii=False)


def _nullable_text_field(document: dict[str, Any], name: str) -> str | None:
    value = document.get(name)
    return None if value is None else str(value)


def _ejson_datetime(value: Any) -> datetime:
    try:
        milliseconds = int(value["$date"]["$numberLong"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("备份中存在无效时间。") from None
    seconds, remainder = divmod(milliseconds, 1000)
    return datetime.fromtimestamp(seconds, SHANGHAI_TIMEZONE).replace(
        microsecond=remainder * 1000
    )


def main() -> int:
    load_dotenv(ROOT / ".env")
    try:
        openid = validate_openid(os.getenv("WECHAT_HISTORY_OPENID", "").strip())
    except ValueError:
        print("请将 WECHAT_HISTORY_OPENID 设置为本地联调账号的微信 OpenID。", file=sys.stderr)
        return 2

    try:
        connection = connect_collect()
    except pymysql.MySQLError:
        print("导入失败：无法连接 MySQL，请检查 MYSQL_* 配置。", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"配置错误：{error}", file=sys.stderr)
        return 2
    try:
        count = import_records(connection, BACKUP, openid)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"导入失败：{error}", file=sys.stderr)
        return 1
    finally:
        connection.close()
    print(f"完成 · 当前 OpenID 共 {count} 条 records 记录。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
