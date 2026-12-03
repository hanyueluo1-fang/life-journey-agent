import asyncio
import json
from datetime import date, datetime
from typing import Any

from app.adapters.mysql_pool import ConnectionSource


_EXCERPT_CHARS = 200
_LATEST_DEFAULT = 10
_RESULT_LIMIT = 20

_LIKE_ESCAPE = "\\"


def _escape_like(value: str) -> str:
    return value.replace(_LIKE_ESCAPE, _LIKE_ESCAPE * 2).replace("%", _LIKE_ESCAPE + "%").replace(
        "_", _LIKE_ESCAPE + "_"
    )


class ArticleStore:
    """Read-only access to WeChat official-account articles in MySQL collect."""

    def __init__(self, connection_source: ConnectionSource) -> None:
        self._connection_source = connection_source

    async def search(
        self,
        *,
        keyword: str | None,
        start_date: str | None,
        end_date: str | None,
        offset: int = 0,
    ) -> dict[str, Any]:
        if offset < 0:
            raise ValueError("offset must be non-negative")
        return await asyncio.to_thread(self._search_sync, keyword, start_date, end_date, offset)

    async def get(self, source_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._get_sync, source_id)

    def _search_sync(
        self, keyword: str | None, start_date: str | None, end_date: str | None, offset: int,
    ) -> dict[str, Any]:
        limit = _LATEST_DEFAULT if keyword is None and start_date is None else _RESULT_LIMIT
        pattern = f"%{_escape_like(keyword)}%" if keyword is not None else None
        clause, params = [], []
        if pattern is not None:
            clause.append("(title LIKE %s ESCAPE '\\\\' OR body LIKE %s ESCAPE '\\\\')")
            params += [pattern, pattern]
        if start_date is not None:
            clause.append("DATE(publish_time) BETWEEN %s AND %s")
            params += [start_date, end_date]
        where = f"WHERE {' AND '.join(clause)}" if clause else ""
        with self._connection_source.borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(f"SELECT COUNT(*) AS total FROM collect {where}", params)
                total_row = cursor.fetchone()
                cursor.execute(
                    f"""SELECT article_id, title, publish_time, source_url,
                               substr(body, 1, {_EXCERPT_CHARS}) AS excerpt
                        FROM collect {where}
                        ORDER BY publish_time DESC
                        LIMIT %s OFFSET %s""",
                    (*params, limit, offset),
                )
                rows = cursor.fetchall()
        items = [
            {
                "source_id": row[0],
                "title": row[1],
                "publish_date": _publish_date(row[2]),
                "url": row[3],
                "excerpt": row[4],
            }
            for row in rows
        ]
        total = int(total_row[0])
        return {"items": items, "total": total, "truncated": total > offset + len(items)}

    def _get_sync(self, source_id: str) -> dict[str, Any] | None:
        with self._connection_source.borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT article_id, title, publish_time, source_url, body, images"
                    " FROM collect WHERE article_id = %s",
                    (source_id,),
                )
                row = cursor.fetchone()
        if row is None:
            return None
        try:
            images = json.loads(row[5])
        except (ValueError, TypeError):
            images = []
        return {
            "source_id": row[0],
            "title": row[1],
            "publish_date": _publish_date(row[2]),
            "url": row[3],
            "body": row[4],
            "images": images if isinstance(images, list) else [],
        }


def _publish_date(publish_time: Any) -> str | None:
    if isinstance(publish_time, datetime):
        return publish_time.date().isoformat()
    if isinstance(publish_time, date):
        return publish_time.isoformat()
    if isinstance(publish_time, str) and len(publish_time) >= 10:
        return publish_time[:10]
    return None
