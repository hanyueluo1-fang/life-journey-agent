import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from time import sleep
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from markdown_it import MarkdownIt

from app.adapters.wechat_articles import WechatArticle, normalize_article_url
from app.dates import SHANGHAI_TIMEZONE

API_URL = "https://api.dataxapi.com/v1/"
logger = logging.getLogger(__name__)
_MARKDOWN = MarkdownIt("commonmark", {"html": False})


class DataXAPIError(ValueError):
    pass


@dataclass(frozen=True)
class ArticleListing:
    id: str
    source_url: str
    publish_time: datetime


def _images(markdown: str) -> tuple[str, ...]:
    links: dict[str, None] = {}
    for token in _MARKDOWN.parse(markdown):
        for child in token.children or ():
            if child.type != "image":
                continue
            src = child.attrGet("src") or ""
            if src.startswith("//"):
                src = "https:" + src
            parts = urlsplit(src)
            if parts.scheme == "https" and parts.hostname:
                links[src] = None
    return tuple(links)


class DataXAPI:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def _get(self, path: str, params: dict[str, str]) -> dict:
        headers = {"Idempotency-Key": uuid4().hex, "X-Max-Price": "0.02"}
        for attempt in range(2):
            try:
                response = self._client.get(path, params=params, headers=headers)
            except httpx.TransportError:
                if attempt:
                    raise DataXAPIError(f"{path} 网络连接或响应超时。") from None
                sleep(1)
                continue

            try:
                payload = response.json()
            except ValueError:
                payload = None
            code = payload.get("code") if isinstance(payload, dict) else None
            if not isinstance(code, str) or not re.fullmatch(r"[a-z_]{1,48}", code):
                code = "invalid_response"
            if not attempt and (
                response.status_code in {502, 503, 504}
                or code in {"call_in_progress", "settlement_unknown"}
            ):
                sleep(1)
                continue
            if not response.is_success or code != "ok":
                raise DataXAPIError(f"{path} 请求失败（HTTP {response.status_code}, {code}）。")

            meta = payload.get("meta")
            if not isinstance(meta, dict) or meta.get("result_status") not in ("complete", "empty"):
                raise DataXAPIError(f"{path} 返回的数据不完整。")
            billing = meta.get("billing")
            if isinstance(billing, dict):
                try:
                    amount = Decimal(str(billing.get("amount")))
                except InvalidOperation:
                    amount = None
                if amount is not None and amount.is_finite():
                    logger.info("DataXAPI %s · 扣费 %s USD", path, amount)
            return payload
        raise DataXAPIError(f"{path} 请求失败。")

    def _pages(self, path: str, params: dict[str, str]) -> Iterator[list[dict]]:
        cursors: set[str] = set()
        while True:
            payload = self._get(path, params)
            data, page = payload.get("data"), payload.get("page")
            items = data.get("items") if isinstance(data, dict) else None
            has_more = page.get("has_more") if isinstance(page, dict) else None
            if (
                not isinstance(items, list)
                or not all(isinstance(item, dict) for item in items)
                or not isinstance(has_more, bool)
            ):
                raise DataXAPIError(f"{path} 返回了无法识别的清单或分页字段。")

            if not has_more:
                yield items
                return
            cursor = page.get("next_cursor")
            if not isinstance(cursor, str) or not cursor or cursor in cursors:
                raise DataXAPIError(f"{path} 返回了缺失或重复的分页游标。")
            cursors.add(cursor)
            yield items
            params = {**params, "cursor": cursor}

    def resolve_account(self, account: str) -> str:
        if re.fullmatch(r"gh_[A-Za-z0-9]+", account):
            return account
        for items in self._pages("wechat/accounts/search", {"query": account}):
            matches = {
                item["id"]
                for item in items
                if account in (item.get("name"), item.get("username"))
                and isinstance(item.get("id"), str) and item["id"]
            }
            if len(matches) > 1:
                raise DataXAPIError("存在同名公众号，请配置原始 ID 后再运行。")
            if matches:
                return matches.pop()
        raise DataXAPIError("未找到名称或微信号完全匹配的公众号，请核对账号。")

    def list_articles(
        self, account_id: str, start: date | None, end: date | None,
    ) -> list[ArticleListing]:
        if (start is None) != (end is None) or (start is not None and end is not None and start > end):
            raise ValueError("请提供有效的起止日期，或只取最近一页。")
        articles: dict[str, ArticleListing] = {}
        previous_time: datetime | None = None
        for items in self._pages("wechat_mp/accounts/articles/list", {"id": account_id}):
            covered_start = False
            for item in items:
                author = item.get("author")
                if not isinstance(author, dict) or author.get("id") != account_id:
                    raise DataXAPIError("文章清单返回了无法核对的公众号 ID。")
                try:
                    timestamp = datetime.fromisoformat(item["published_at"])
                    if timestamp.tzinfo is None:
                        raise ValueError
                    published = timestamp.astimezone(SHANGHAI_TIMEZONE)
                except (KeyError, TypeError, ValueError, OverflowError):
                    raise DataXAPIError("文章清单缺少有效的发表时间。") from None
                if previous_time is not None and published > previous_time:
                    raise DataXAPIError("文章清单未按发表时间倒序，无法确认日期覆盖。")
                previous_time = published
                if start is not None and end is not None:
                    published_date = published.date()
                    if published_date < start:
                        covered_start = True
                    if not start <= published_date <= end:
                        continue

                article_id, url = item.get("id"), item.get("url")
                if not isinstance(article_id, str) or not article_id or not isinstance(url, str):
                    raise DataXAPIError("文章清单缺少文章 ID 或原文链接。")
                if url.startswith("http://"):
                    url = "https://" + url.removeprefix("http://")
                try:
                    source_url = normalize_article_url(url)
                except ValueError:
                    raise DataXAPIError("文章清单返回了无法识别的微信原文链接。") from None
                candidate = ArticleListing(article_id, source_url, published)
                existing = articles.setdefault(source_url, candidate)
                if existing != candidate:
                    raise DataXAPIError("同一文章链接在清单中返回了不同的标识或时间。")
            if start is None or covered_start:
                break
        return list(articles.values())

    def get_article(self, listing: ArticleListing) -> WechatArticle:
        payload = self._get(
            "wechat_mp/articles/get", {"url": listing.source_url, "view": "full"},
        )
        data = payload.get("data")
        item = data.get("item") if isinstance(data, dict) else None
        if not isinstance(item, dict) or item.get("id") != listing.id:
            raise DataXAPIError("详情的文章 ID 与清单不一致。")
        title, body = item.get("title"), item.get("text")
        ext = item.get("ext")
        markdown = ext.get("markdown") if isinstance(ext, dict) else None
        if (
            not isinstance(title, str) or not title.strip()
            or (body is not None and not isinstance(body, str))
            or not isinstance(markdown, str) or not markdown.strip()
        ):
            raise DataXAPIError("详情缺少标题或完整 Markdown。")
        try:
            images = _images(markdown)
        except ValueError:
            raise DataXAPIError("详情返回了无法识别的正文图片链接。") from None
        if not (body and body.strip()) and not images:
            raise DataXAPIError("详情没有可入库的正文或图片。")
        return WechatArticle(
            listing.source_url, title.strip(), listing.publish_time.isoformat(), (body or "").strip(), images,
        )
