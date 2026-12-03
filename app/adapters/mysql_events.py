import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pymysql.connections import Connection

from app.adapters.mysql_collect import CollectError

_SOURCE_HASH = "SHA2(CONCAT(CAST(DATE(publish_time) AS CHAR), CHAR(10), body), 256)"


@dataclass(frozen=True)
class EventSource:
    article_id: str
    published: date
    body: str
    fingerprint: str


@dataclass(frozen=True)
class ArticleEvent:
    date: date
    text: str
    evidence: str
    tags: tuple[str, ...] = ()


class MySQLEvents:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def acquire(self) -> None:
        with self._connection.cursor() as cursor:
            cursor.execute("SELECT GET_LOCK(SHA2(CONCAT(DATABASE(), '.collect_event'), 256), 0)")
            if cursor.fetchone() != (1,):
                raise CollectError("事件提取任务正在运行，请稍后补跑。")

    def initialize(self) -> None:
        schema = Path(__file__).resolve().parents[2] / "sql" / "collect_event.sql"
        with self._connection.cursor() as cursor:
            cursor.execute(schema.read_text(encoding="utf-8"))
            cursor.execute("SHOW COLUMNS FROM collect WHERE Field = 'event_source_hash'")
            if cursor.fetchone() is None:
                cursor.execute(
                    "ALTER TABLE collect ADD COLUMN event_source_hash "
                    "CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL"
                )

    def pending(self) -> list[EventSource]:
        with self._connection.cursor() as cursor:
            cursor.execute(f"""
                SELECT article_id, DATE(publish_time), body, {_SOURCE_HASH}
                FROM collect
                WHERE event_source_hash IS NULL OR event_source_hash <> {_SOURCE_HASH}
                ORDER BY publish_time, article_id
            """)
            return [EventSource(*row) for row in cursor.fetchall()]

    def replace(self, source: EventSource, events: tuple[ArticleEvent, ...]) -> bool:
        self._connection.begin()
        try:
            with self._connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT {_SOURCE_HASH}, event_source_hash FROM collect WHERE article_id = %s FOR UPDATE",
                    (source.article_id,),
                )
                current = cursor.fetchone()
                if current is None or current[0] != source.fingerprint or current[0] == current[1]:
                    self._connection.rollback()
                    return False
                cursor.execute("DELETE FROM collect_event WHERE article_id = %s", (source.article_id,))
                if events:
                    cursor.executemany(
                        "INSERT INTO collect_event "
                        "(article_id, event_date, event_text, evidence, tags) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        [
                            (
                                source.article_id, event.date, event.text, event.evidence,
                                json.dumps(list(event.tags), ensure_ascii=False),
                            )
                            for event in events
                        ],
                    )
                cursor.execute(
                    "UPDATE collect SET event_source_hash = %s WHERE article_id = %s",
                    (source.fingerprint, source.article_id),
                )
            self._connection.commit()
        except BaseException:
            self._connection.rollback()
            raise
        return True
