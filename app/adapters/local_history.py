import asyncio
import json
import math
from datetime import date
from typing import Any

import pymysql

from app.adapters.article_store import ArticleStore
from app.adapters.mysql_pool import ConnectionSource
from app.adapters.wechat_history import validate_openid
from app.dates import today_in_shanghai
from app.event_taxonomy import TAGS, sanitize_tags
from app.tools.articles import get_article_images_spec, get_article_spec, search_articles_spec
from app.tools.exercise import exercise_response, exercise_spec, latest_exercise_spec
from app.tools.events import search_events_spec
from app.tools.period import recent_periods_spec
from app.tools.registry import ToolRegistry

_PERIOD_START = ("start", "开始")
_PERIOD_END = ("end", "结束")
_PERIOD_SQL = ",".join(f"'{value}'" for value in (*_PERIOD_START, *_PERIOD_END))
_PERIOD_ROW_LIMIT = 200
_LATEST_BATCH_SIZE = 50
_EVENT_ROW_LIMIT = 20
_LIKE_ESCAPE = "\\"
_SPORTS = {
    "run": "跑步", "walk": "走路", "cycle": "骑行", "hike": "徒步", "swim": "游泳",
    "yoga": "瑜伽", "dance": "跳舞", "gym": "力量", "ball": "球类", "travel": "旅行",
}
_DISTANCE_SPORTS = {"run", "walk", "cycle", "hike"}
_EJSON_NUMBERS = {"$numberInt", "$numberLong", "$numberDouble", "$numberDecimal"}


class LocalHistory:
    """从本地 MySQL 读取已授权账号的经期和运动记录。"""

    def __init__(self, connection_source: ConnectionSource, *, openid: str) -> None:
        self.connection_source = connection_source
        self._openid = validate_openid(openid)

    def close(self) -> None:
        """关闭本地 MySQL 连接来源。"""
        self.connection_source.close()

    async def get_recent_periods(self, limit: int) -> list[dict[str, Any]]:
        today = today_in_shanghai().isoformat()
        periods = []
        end_date = None
        rows = await self._records(
            date.min.isoformat(), today, direction="desc", period_only=True,
            limit=min(limit * 6, _PERIOD_ROW_LIMIT),
        )
        for row in rows:
            if row.get("isPeriodEnd") is True or row.get("periodPhase") in _PERIOD_END:
                end_date = row["date"]
            if row.get("isPeriodStart") is True or row.get("periodPhase") in _PERIOD_START:
                periods.append({
                    "start_date": row["date"],
                    "end_date": end_date,
                    "source_id": f"local-period:{row['date']}",
                    "actual": True,
                })
                if len(periods) >= limit:
                    break
                end_date = None
        return periods

    async def get_exercises(self, start_date: str, end_date: str) -> dict[str, Any]:
        result = []
        rows = await self._records(start_date, end_date, direction="asc")
        for row in rows:
            result.extend(_exercise_records_for_day(row))
        return exercise_response(result)

    async def get_latest_exercise(self) -> dict[str, Any] | None:
        offset = 0
        while True:
            rows = await self._records(
                date.min.isoformat(), today_in_shanghai().isoformat(), direction="desc",
                limit=_LATEST_BATCH_SIZE, offset=offset,
            )
            for row in rows:
                records = _exercise_records_for_day(row)
                if records:
                    return {"date": row["date"], "records": records}
            if len(rows) < _LATEST_BATCH_SIZE:
                return None
            offset += _LATEST_BATCH_SIZE
        return None

    async def get_events(
        self, start_date: str, end_date: str, keyword: str | None = None, offset: int = 0,
        category: str | None = None,
    ) -> dict[str, Any]:
        if offset < 0:
            raise ValueError("offset must be non-negative")
        try:
            rows, total = await asyncio.to_thread(
                self._query_events, start_date, end_date, keyword, offset, category
            )
        except pymysql.MySQLError as error:
            raise RuntimeError("MySQL events query failed") from error
        items = [self._normalize_event_row(row) for row in rows]
        return {"items": items, "total": total, "truncated": total > offset + len(items)}

    async def _records(
        self, start_date: str, end_date: str, *, direction: str, period_only: bool = False,
        limit: int | None = None, offset: int = 0,
    ) -> list[dict[str, Any]]:
        try:
            rows = await asyncio.to_thread(
                self._query_records, start_date, end_date, direction, period_only,
                limit, offset,
            )
        except pymysql.MySQLError as error:
            raise RuntimeError("MySQL records query failed") from error
        return [self._normalize_row(row) for row in rows]

    def _query_records(
        self, start_date: str, end_date: str, direction: str, period_only: bool,
        limit: int | None, offset: int,
    ) -> list[tuple[Any, ...]] | tuple[tuple[Any, ...], ...]:
        if direction not in {"asc", "desc"}:
            raise ValueError("Invalid records query direction")
        if limit is not None and limit <= 0:
            raise ValueError("Invalid records query limit")
        if offset < 0:
            raise ValueError("Invalid records query offset")
        condition = ""
        if period_only:
            condition = (
                "AND (isPeriodStart = 1 OR isPeriodEnd = 1 "
                f"OR periodPhase IN ({_PERIOD_SQL}))"
            )
        pagination = ""
        parameters: tuple[Any, ...] = (self._openid, start_date, end_date)
        if limit is not None:
            pagination = "LIMIT %s OFFSET %s"
            parameters += (limit, offset)
        with self.connection_source.borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT _openid, date, isPeriodStart, isPeriodEnd, periodPhase, sportsDetail
                    FROM records
                    WHERE _openid = %s AND date BETWEEN %s AND %s {condition}
                    ORDER BY date {direction}, _openid
                    {pagination}
                    """,
                    parameters,
                )
                rows = cursor.fetchall()
        if not isinstance(rows, (list, tuple)):
            raise ValueError("MySQL cursor returned invalid records rows")
        return rows

    def _query_events(
        self, start_date: str, end_date: str, keyword: str | None, offset: int,
        category: str | None = None,
    ) -> tuple[list[tuple[Any, ...]] | tuple[tuple[Any, ...], ...], int]:
        if category is not None and category not in TAGS:
            raise ValueError("Invalid event category")
        conditions: list[str] = []
        parameters: tuple[Any, ...] = (start_date, end_date)
        if keyword is not None:
            conditions.append("event_text LIKE %s ESCAPE '\\\\'")
            parameters += (f"%{_escape_like(keyword)}%",)
        keyword_parameters = parameters
        keyword_condition = "".join(f"AND {condition} " for condition in conditions)
        if category is not None:
            conditions.append("JSON_CONTAINS(tags, JSON_QUOTE(%s))")
            parameters += (category,)
        condition_sql = "".join(f"AND {condition} " for condition in conditions)
        try:
            return self._fetch_events(parameters, condition_sql, offset, with_tags=True)
        except pymysql.MySQLError as error:
            if not _missing_event_tags_column(error):
                raise
            if category is not None:
                raise RuntimeError("collect_event.tags 尚未迁移，暂时无法按分类查询事件") from error
            # 代码可能先于迁移上线：老表没有 tags 列时仍按日期/关键词查询，标签返回空。
            return self._fetch_events(
                keyword_parameters, keyword_condition, offset, with_tags=False
            )

    def _fetch_events(
        self, parameters: tuple[Any, ...], condition_sql: str, offset: int, *, with_tags: bool,
    ) -> tuple[list[tuple[Any, ...]] | tuple[tuple[Any, ...], ...], int]:
        columns = (
            "event_date, event_text, evidence, tags"
            if with_tags else "event_date, event_text, evidence"
        )
        with self.connection_source.borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT COUNT(*) AS total
                    FROM collect_event
                    WHERE event_date BETWEEN %s AND %s {condition_sql}
                    """,
                    parameters,
                )
                total_row = cursor.fetchone()
                cursor.execute(
                    f"""
                    SELECT {columns}
                    FROM collect_event
                    WHERE event_date BETWEEN %s AND %s {condition_sql}
                    ORDER BY event_date DESC, event_id DESC
                    LIMIT %s OFFSET %s
                    """,
                    (*parameters, _EVENT_ROW_LIMIT, offset),
                )
                rows = cursor.fetchall()
        if not isinstance(rows, (list, tuple)):
            raise ValueError("MySQL cursor returned invalid events rows")
        if not isinstance(total_row, (list, tuple)) or len(total_row) != 1:
            raise ValueError("MySQL cursor returned invalid events count")
        total = int(total_row[0])
        if not with_tags:
            rows = [tuple(row) + (None,) for row in rows]
        return rows, total

    def _normalize_row(self, row: tuple[Any, ...]) -> dict[str, Any]:
        names = ("_openid", "date", "isPeriodStart", "isPeriodEnd", "periodPhase", "sportsDetail")
        if not isinstance(row, tuple) or len(row) != len(names):
            raise ValueError("Invalid MySQL records row")
        record = dict(zip(names, row, strict=True))
        if record["_openid"] != self._openid:
            raise PermissionError("MySQL returned a record outside the request account")
        value = record["date"]
        if not isinstance(value, date):
            raise ValueError("Invalid date in MySQL record")
        record["date"] = value.isoformat()
        for name in ("isPeriodStart", "isPeriodEnd"):
            if record[name] not in (0, 1, False, True):
                raise ValueError("Invalid period flag in MySQL record")
            record[name] = bool(record[name])
        phase = record["periodPhase"]
        if not isinstance(phase, str):
            raise ValueError("Invalid period phase in MySQL record")
        record["periodPhase"] = phase
        detail = record["sportsDetail"]
        if isinstance(detail, (bytes, bytearray)):
            try:
                detail = detail.decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError("Invalid sports detail in MySQL record") from None
        try:
            record["sportsDetail"] = json.loads(detail) if isinstance(detail, str) else detail
        except json.JSONDecodeError:
            raise ValueError("Invalid sports detail in MySQL record") from None
        if not isinstance(record["sportsDetail"], list):
            raise ValueError("Invalid sports detail in MySQL record")
        return record

    def _normalize_event_row(self, row: tuple[Any, ...]) -> dict[str, Any]:
        names = ("date", "text", "evidence", "tags")
        if not isinstance(row, tuple) or len(row) != len(names):
            raise ValueError("Invalid MySQL event row")
        record = dict(zip(names, row, strict=True))
        if not isinstance(record["date"], date):
            raise ValueError("Invalid date in MySQL event")
        if not isinstance(record["text"], str) or not isinstance(record["evidence"], str):
            raise ValueError("Invalid text in MySQL event")
        record["date"] = record["date"].isoformat()
        raw_tags = record["tags"]
        if isinstance(raw_tags, (bytes, bytearray)):
            try:
                raw_tags = raw_tags.decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError("Invalid tags in MySQL event") from None
        if raw_tags is None:
            parsed_tags: object = []
        elif isinstance(raw_tags, str):
            try:
                parsed_tags = json.loads(raw_tags)
            except json.JSONDecodeError:
                raise ValueError("Invalid tags in MySQL event") from None
        else:
            parsed_tags = raw_tags
        record["tags"] = list(sanitize_tags(parsed_tags))
        return record


def _exercise_records_for_day(row: dict[str, Any]) -> list[dict[str, Any]]:
    records = []
    for index, entry in enumerate(row["sportsDetail"], start=1):
        item = _exercise_record(row["date"], index, entry)
        if item is not None:
            records.append(item)
    return records


def _exercise_record(day: str, index: int, entry: Any) -> dict[str, Any] | None:
    if not isinstance(entry, dict):
        return None
    sport = entry.get("type")
    if not isinstance(sport, str) or sport not in _SPORTS:
        return None
    duration = _positive_number(entry.get("minutes"))
    if duration is None or duration < 0.5:
        return None

    travel = sport == "travel"
    units = math.floor(duration + 0.5)
    record = {
        "date": day,
        "type": _SPORTS[sport],
        "minutes": None if travel else units,
        "source_id": f"local-exercise:{day}:{index}",
    }
    if sport in _DISTANCE_SPORTS:
        distance = _positive_number(entry.get("distance"))
        if distance is not None and math.isfinite(distance * 10):
            distance = math.floor(distance * 10 + 0.5) / 10
        record["distance"] = distance
    if travel:
        record["days"] = units
    return record


def _positive_number(value: Any) -> float | None:
    if isinstance(value, dict) and len(value) == 1:
        name, raw = next(iter(value.items()))
        value = raw if name in _EJSON_NUMBERS and isinstance(raw, str) else None
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _escape_like(value: str) -> str:
    return (
        value.replace(_LIKE_ESCAPE, _LIKE_ESCAPE * 2)
        .replace("%", _LIKE_ESCAPE + "%")
        .replace("_", _LIKE_ESCAPE + "_")
    )


def _missing_event_tags_column(error: pymysql.MySQLError) -> bool:
    """判断错误是否来自尚未迁移的老表缺少 tags 列（MySQL 1054）。"""
    code = error.args[0] if error.args else None
    return code == 1054 and "tags" in str(error).lower()


def build_local_registry(
    history: LocalHistory, *, include_articles: bool = True,
) -> ToolRegistry:
    """经期、运动和文章统一读取本地 MySQL。"""
    registry = ToolRegistry()
    registry.register(recent_periods_spec(history.get_recent_periods))
    registry.register(exercise_spec(history.get_exercises))
    registry.register(latest_exercise_spec(history.get_latest_exercise))
    if include_articles:
        registry.register(search_events_spec(history.get_events))
        store = ArticleStore(history.connection_source)
        registry.register(search_articles_spec(store.search))
        registry.register(get_article_spec(store.get))
        registry.register(get_article_images_spec(store.get))
    return registry

