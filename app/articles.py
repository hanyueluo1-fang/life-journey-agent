import argparse
import json
import sqlite3
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import httpx

from app.adapters.wechat_articles import (
    MAX_HTML_BYTES,
    WechatArticle,
    normalize_article_url,
    parse_article_html,
    pull_article,
)

_DATABASE = Path("data/wechat_articles.sqlite3")


def save_articles(database: Path, articles: list[WechatArticle]) -> None:
    if not articles:
        return
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS articles (
                article_id TEXT PRIMARY KEY,
                source_url TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                publish_time TEXT,
                body TEXT NOT NULL,
                images TEXT NOT NULL
            )
        """)
        connection.executemany("""
            INSERT INTO articles (article_id, source_url, title, publish_time, body, images)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_url) DO UPDATE SET
                title = excluded.title,
                publish_time = COALESCE(excluded.publish_time, articles.publish_time),
                body = excluded.body,
                images = excluded.images
        """, [
            (sha256(article.source_url.encode()).hexdigest(), article.source_url,
             article.title, article.publish_time, article.body, json.dumps(article.images, ensure_ascii=False))
            for article in articles
        ])


def main() -> int:
    parser = argparse.ArgumentParser(description="将本人公众号文章保存到本地 SQLite。")
    commands = parser.add_subparsers(dest="command", required=True)
    pull = commands.add_parser("pull", help="从公开的公众号原文链接拉取文章。")
    pull.add_argument("urls", nargs="*", help="一条或多条公众号原文链接。")
    pull.add_argument("--link-file", type=Path, help="UTF-8 链接清单，每行一条。")
    local = commands.add_parser("import-html", help="导入浏览器保存的公众号文章 HTML。")
    local.add_argument("url", help="保存网页时使用的公众号原文链接。")
    local.add_argument("file", type=Path, help="保存到本地的 HTML 文件。")
    args = parser.parse_args()

    failed = 0
    try:
        if args.command == "pull":
            urls = args.urls
            if args.link_file is not None:
                urls += [line.strip() for line in args.link_file.read_text(encoding="utf-8-sig").splitlines()
                         if line.strip()]
            if not urls:
                pull.error("请提供一条原文链接，或用 --link-file 指定链接清单。")
            by_url = {}
            with httpx.Client(timeout=15) as client:
                for number, url in enumerate(urls, 1):
                    try:
                        source_url = normalize_article_url(url)
                        if source_url not in by_url:
                            by_url[source_url] = pull_article(client, source_url)
                    except ValueError as error:
                        failed += 1
                        print(f"第 {number} 条拉取失败 · {error}", file=sys.stderr)
            articles = list(by_url.values())
        else:
            with args.file.open("rb") as document:
                data = document.read(MAX_HTML_BYTES + 1)
            if len(data) > MAX_HTML_BYTES:
                raise ValueError("文章 HTML 超过 8 MiB，无法导入。")
            articles = [parse_article_html(args.url, data.decode("utf-8-sig"))]
        save_articles(_DATABASE, articles)
    except (OSError, sqlite3.Error):
        print("处理失败 · 请检查输入文件和本地 data 目录的权限。", file=sys.stderr)
        return 1
    except UnicodeError:
        print("处理失败 · 请将输入文件保存为 UTF-8。", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"处理失败 · {error}", file=sys.stderr)
        return 1

    print(f"已新增或更新 {len(articles)} 篇文章 · 失败 {failed} 条。")
    if articles:
        print(f"本地文章库 · {_DATABASE.resolve()}")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
