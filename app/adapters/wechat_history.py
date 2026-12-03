import json
import math
import os
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import httpx
from dotenv import load_dotenv

from app.adapters.article_store import ArticleStore
from app.adapters.mysql_pool import ConnectionSource
from app.dates import today_in_shanghai
from app.tools.articles import get_article_images_spec, get_article_spec, search_articles_spec
from app.tools.exercise import exercise_spec, latest_exercise_spec
from app.tools.period import recent_periods_spec
from app.tools.registry import ToolRegistry

_PAGE_SIZE = 100
_PERIOD_START = ("start", "开始")
_PERIOD_END = ("end", "结束")
_PERIOD_FILTER = {"$or": [
    {"isPeriodStart": True}, {"isPeriodEnd": True},
    {"periodPhase": {"$in": [*_PERIOD_START, *_PERIOD_END]}},
]}
# Values and units follow the mini program's lib/sports.js catalog.
_SPORTS = {
    "run": "跑步", "walk": "走路", "cycle": "骑行", "hike": "徒步", "swim": "游泳",
    "yoga": "瑜伽", "dance": "跳舞", "gym": "力量", "ball": "球类", "travel": "旅行",
}
_DISTANCE_SPORTS = {"run", "walk", "cycle", "hike"}
_EJSON_NUMBERS = {"$numberInt", "$numberLong", "$numberDouble", "$numberDecimal"}


@dataclass(frozen=True)
class WechatSettings:
    env_id: str
    token: str = field(repr=False)

    @classmethod
    def from_env(cls) -> "WechatSettings":
        load_dotenv(".env")
        env_id = os.getenv("CLOUDBASE_ENV_ID", "").strip()
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", env_id):
            raise ValueError("请将 CLOUDBASE_ENV_ID 设置为有效的云开发环境 ID。")
        token = os.getenv("CLOUDBASE_ACCESS_TOKEN", "").strip()
        if not re.fullmatch(r"[!-~]+", token):
            raise ValueError("请将 CLOUDBASE_ACCESS_TOKEN 设置为有效的 CloudBase 访问令牌。")
        return cls(env_id, token)


def validate_openid(openid: str | None) -> str:
    if not isinstance(openid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", openid):
        raise ValueError("需要有效的微信 OpenID 才能查询记录。")
    return openid


class WechatHistory:
    """Bind CloudBase history reads to one caller-supplied account."""

    def __init__(self, http: httpx.AsyncClient, settings: WechatSettings, *, openid: str) -> None:
        self._http = http
        self._openid = validate_openid(openid)
        self._token = settings.token
        self._url = (
            f"https://{settings.env_id}.api.tcloudbasegateway.com"
            "/v1/database/instances/(default)/databases/(default)/collections/yima_records/documents"
        )

    async def has_records(self) -> bool:
        """Check authenticated access without reading period flags or sports details."""
        return bool(await self._find({}, (), direction="desc", limit=1))

    async def get_recent_periods(self, limit: int) -> list[dict[str, Any]]:
        today = today_in_shanghai().isoformat()
        periods = []
        end_date = None
        async for row in self._records(
            date.min.isoformat(), today, ("periodPhase", "isPeriodStart", "isPeriodEnd"),
            direction="desc", extra_filter=_PERIOD_FILTER,
        ):
            if row.get("isPeriodEnd") is True or row.get("periodPhase") in _PERIOD_END:
                end_date = row["date"]
            if row.get("isPeriodStart") is True or row.get("periodPhase") in _PERIOD_START:
                periods.append({
                    "start_date": row["date"],
                    "end_date": end_date,
                    "source_id": f"wechat-period:{row['date']}",
                    "actual": True,
                })
                if len(periods) >= limit:
                    break
                end_date = None
        return periods

    async def get_exercises(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        result = []
        async for row in self._records(start_date, end_date, ("sportsDetail",), direction="asc"):
            result.extend(_exercise_records_for_day(row))
        return result

    async def get_latest_exercise(self) -> dict[str, Any] | None:
        async for row in self._records(
            date.min.isoformat(), today_in_shanghai().isoformat(), ("sportsDetail",),
            direction="desc", extra_filter={"sportsDetail.0": {"$exists": True}},
        ):
            records = _exercise_records_for_day(row)
            if records:
                return {"date": row["date"], "records": records}
        return None

    async def _records(
        self, start_date: str, end_date: str, fields: tuple[str, ...],
        *, direction: str, extra_filter: dict[str, Any] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        dates = {"$gte": start_date, "$lte": end_date}
        cursor_operator = "$gt" if direction == "asc" else "$lt"
        previous = None
        while True:
            page = await self._find(
                {**(extra_filter or {}), "date": dates}, fields,
                direction=direction, limit=_PAGE_SIZE,
            )
            for record in page:
                current = record["date"]
                if not start_date <= current <= end_date:
                    raise ValueError("CloudBase returned a record outside the requested date range")
                if previous is not None and (
                    current <= previous if direction == "asc" else current >= previous
                ):
                    raise ValueError("CloudBase returned records out of order")
                previous = current
            for record in page:
                yield record
            if len(page) < _PAGE_SIZE:
                return
            # Per-account dates are unique in ImageLoader, so the last date is the next cursor.
            dates[cursor_operator] = page[-1]["date"]

    async def _find(
        self, query: dict[str, Any], fields: tuple[str, ...], *, direction: str, limit: int,
    ) -> list[dict[str, Any]]:
        params = {
            "query": json.dumps({**query, "_openid": self._openid}),
            "projection": json.dumps({"_id": 0, "_openid": 1, "date": 1, **dict.fromkeys(fields, 1)}),
            "order": json.dumps([{"field": "date", "direction": direction}]),
            "limit": limit,
        }
        try:
            response = await self._http.get(
                self._url,
                params=params,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Cache-Control": "no-cache, no-store",
                },
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            raise TimeoutError("CloudBase database request timed out") from None
        if response.status_code in (401, 403):
            raise PermissionError("CloudBase database request denied")
        if not response.is_success:
            raise RuntimeError(f"CloudBase database request failed (HTTP {response.status_code})")

        payload = response.json()
        rows = payload.get("list") if isinstance(payload, dict) else None
        if not isinstance(rows, list) or len(rows) > limit:
            raise ValueError("Invalid CloudBase document list")
        for row in rows:
            if not isinstance(row, dict) or row.get("_openid") != self._openid:
                raise PermissionError("CloudBase returned a record outside the request account")
            value = row.get("date")
            if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
                raise ValueError("Invalid date in CloudBase record")
        return rows


def _exercise_records_for_day(row: dict[str, Any]) -> list[dict[str, Any]]:
    entries = row.get("sportsDetail")
    if not isinstance(entries, list):
        return []
    records = []
    for index, entry in enumerate(entries, start=1):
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
        "source_id": f"wechat-exercise:{day}:{index}",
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


def build_wechat_registry(
    http: httpx.AsyncClient, settings: WechatSettings, *, openid: str,
    connection_source: ConnectionSource | None = None,
) -> ToolRegistry:
    history = WechatHistory(http, settings, openid=openid)
    store = ArticleStore(connection_source or _NoArticleConnectionSource())
    registry = ToolRegistry()
    registry.register(recent_periods_spec(history.get_recent_periods))
    registry.register(exercise_spec(history.get_exercises))
    registry.register(latest_exercise_spec(history.get_latest_exercise))
    registry.register(search_articles_spec(store.search))
    registry.register(get_article_spec(store.get))
    registry.register(get_article_images_spec(store.get))
    return registry


class _NoArticleConnectionSource:
    def borrow(self):
        raise RuntimeError("WeChat registry has no article database")

    def close(self) -> None:
        pass
