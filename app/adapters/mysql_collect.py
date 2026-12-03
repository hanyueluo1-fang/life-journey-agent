import json
import os
from datetime import datetime

import pymysql
from pymysql.connections import Connection

from app.adapters.wechat_articles import WechatArticle
from app.dates import SHANGHAI_TIMEZONE


class CollectError(RuntimeError):
    pass


def connect_collect() -> Connection:
    options = {}
    for name in ("database", "user", "password"):
        value = os.getenv(f"MYSQL_{name.upper()}", "")
        if not value.strip():
            raise ValueError(f"请配置 MYSQL_{name.upper()}。")
        options[name] = value
    try:
        port = int(os.getenv("MYSQL_PORT") or "3306")
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise ValueError("MYSQL_PORT 必须是 1 至 65535 的整数。") from None
    ca = os.getenv("MYSQL_SSL_CA", "").strip()
    if ca:
        options.update(ssl_ca=ca, ssl_verify_cert=True, ssl_verify_identity=True)
    return pymysql.connect(
        host=os.getenv("MYSQL_HOST", "").strip() or "127.0.0.1", port=port,
        charset="utf8mb4", connect_timeout=10, read_timeout=15, write_timeout=15,
        autocommit=True, **options,
    )


class MySQLCollect:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def acquire(self) -> None:
        with self._connection.cursor() as cursor:
            cursor.execute("SELECT article_id, source_url, title, publish_time, body, images FROM collect LIMIT 0")
            cursor.execute("SELECT GET_LOCK(SHA2(CONCAT(DATABASE(), '.collect'), 256), 0)")
            if cursor.fetchone() != (1,):
                raise CollectError("已有同步任务正在写入同一个 collect 表，请稍后补跑。")

    def contains(self, article_id: str) -> bool:
        with self._connection.cursor() as cursor:
            cursor.execute("SELECT article_id FROM collect WHERE article_id = %s", (article_id,))
            return cursor.fetchone() is not None

    def save(self, article_id: str, article: WechatArticle) -> None:
        publish_time = datetime.fromisoformat(article.publish_time)
        local_time = publish_time.astimezone(SHANGHAI_TIMEZONE).replace(tzinfo=None)
        with self._connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO collect (article_id, source_url, title, publish_time, body, images)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE article_id = article_id
                """,
                (
                    article_id, article.source_url, article.title, local_time, article.body,
                    json.dumps(article.images, ensure_ascii=False),
                ),
            )
