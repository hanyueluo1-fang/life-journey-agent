import argparse
import asyncio
import json
import logging
import os
from contextlib import ExitStack, closing
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

import httpx
import pymysql
from dotenv import load_dotenv

from app.adapters.dataxapi import API_URL, DataXAPI, DataXAPIError
from app.adapters.mysql_collect import CollectError, MySQLCollect, connect_collect
from app.article_events import run_index
from app.config import Settings
from app.dates import today_in_shanghai

logger = logging.getLogger(__name__)


def sync(
    source: DataXAPI, account_id: str, start: date | None, end: date | None, collect: MySQLCollect | None,
) -> dict[str, int]:
    listings = source.list_articles(account_id, start, end)
    counts = {"matched": len(listings), "saved": 0, "skipped": 0, "failed": 0, "previewed": 0}
    for listing in listings:
        article_id = sha256(listing.source_url.encode()).hexdigest()
        if collect is not None and collect.contains(article_id):
            counts["skipped"] += 1
            continue
        try:
            article = source.get_article(listing)
        except DataXAPIError as error:
            counts["failed"] += 1
            logger.error("文章 %s 发表日 %s · %s", listing.id, listing.publish_time.date(), error)
            continue
        if collect is None:
            print(json.dumps({
                "id": listing.id, "title": article.title, "url": article.source_url,
                "publish_time": article.publish_time, "body_chars": len(article.body),
                "image_count": len(article.images),
            }, ensure_ascii=False))
            counts["previewed"] += 1
        else:
            collect.save(article_id, article)
            counts["saved"] += 1
    return counts


def date_range(
    start: date | None, end: date | None, mode: str | None, today: date,
) -> tuple[date | None, date | None]:
    if mode is not None and (start is not None or end is not None):
        raise ValueError("请选择手动日期范围、定时模式或最近一页模式。日期和模式不能同时使用。")
    if mode == "recent":
        return None, None
    if mode == "daily":
        return today - timedelta(days=1), today
    if mode == "weekly":
        monday = today - timedelta(days=today.weekday())
        return monday - timedelta(days=7), monday - timedelta(days=1)
    if start is None or end is None or start > end:
        raise ValueError("请提供有效的 --start 和 --end，或选择最近一页或定时模式。")
    return start, end


def main() -> int:
    parser = argparse.ArgumentParser(description="按公众号和发表日期从 DataXAPI 同步文章。")
    parser.add_argument("account", nargs="?", help="公众号名称、微信号或原始 ID。")
    parser.add_argument("--start", type=date.fromisoformat, help="起始日期，包含当天。")
    parser.add_argument("--end", type=date.fromisoformat, help="结束日期，包含当天。")
    cadence = parser.add_mutually_exclusive_group()
    cadence.add_argument("--daily", dest="mode", action="store_const", const="daily", help="同步昨天和今天。")
    cadence.add_argument("--weekly", dest="mode", action="store_const", const="weekly", help="同步上一自然周。")
    cadence.add_argument("--recent", dest="mode", action="store_const", const="recent", help="同步最近一页全部文章。")
    parser.add_argument("--preview", action="store_true", help="查询清单和正文，输出对账摘要。")
    parser.add_argument("--with-events", action="store_true", help="文章入库后提取待处理文章的事件。")
    args = parser.parse_args()
    if args.preview and args.with_events:
        parser.error("--preview 和 --with-events 不能同时使用。")
    try:
        start, end = date_range(args.start, args.end, args.mode, today_in_shanghai())
    except ValueError as error:
        parser.error(str(error))

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    load_dotenv(Path.cwd() / ".env")
    configured_account = os.getenv("WECHAT_ARTICLE_ACCOUNT", "").strip()
    account = (args.account or configured_account).strip()
    key = os.getenv("DATAXAPI_API_KEY", "").strip()
    if not account:
        parser.error("请提供公众号，或配置 WECHAT_ARTICLE_ACCOUNT。")
    if not key:
        parser.error("请配置 DATAXAPI_API_KEY。")

    try:
        event_settings = Settings.from_env() if args.with_events else None
        with ExitStack() as stack:
            collect = None
            if not args.preview:
                connection = stack.enter_context(closing(connect_collect()))
                collect = MySQLCollect(connection)
                collect.acquire()
            http = stack.enter_context(httpx.Client(
                base_url=API_URL, timeout=30, headers={"Authorization": f"Bearer {key}"},
            ))
            source = DataXAPI(http)
            pinned_id = os.getenv("WECHAT_ARTICLE_ACCOUNT_ID", "").strip() if account == configured_account else ""
            account_id = pinned_id or source.resolve_account(account)
            window = "最近一页" if start is None else f"{start} 至 {end}"
            logger.info("开始同步 · 公众号 ID %s · %s", account_id, window)
            counts = sync(source, account_id, start, end, collect)
        report: dict[str, int | dict[str, int]] = dict(counts)
        failed = counts["failed"]
        if event_settings is not None:
            event_counts = asyncio.run(run_index(event_settings))
            report["event_index"] = event_counts
            failed += event_counts["failed"]
    except (DataXAPIError, CollectError) as error:
        logger.error("同步中止 · %s", error)
        return 1
    except pymysql.MySQLError as error:
        code = error.args[0] if error.args and isinstance(error.args[0], int) else "unknown"
        logger.error("MySQL 操作失败 · %s。请检查连接配置和 collect 表。", code)
        return 1
    except (OSError, ValueError) as error:
        logger.error("配置错误 · %s", error)
        return 2
    print(json.dumps(report, ensure_ascii=False))
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
