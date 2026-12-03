import json
import os
import uuid
from pathlib import Path

import pymysql
import pytest
from dotenv import load_dotenv


SQL_FILES = (
    "records.sql",
    "users.sql",
    "settings.sql",
)


def _mysql_config() -> dict:
    required = ("MYSQL_HOST", "MYSQL_USER", "MYSQL_PASSWORD")
    if any(not os.getenv(name) for name in required):
        # pytest 不加载 .env，这里回退读取项目根目录的 .env
        load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        pytest.skip(f"MySQL integration test skipped; missing {', '.join(missing)}")

    ssl_ca = os.getenv("MYSQL_SSL_CA", "").strip()
    return {
        "host": os.environ["MYSQL_HOST"],
        "port": int(os.getenv("MYSQL_PORT", "3306")),
        "user": os.environ["MYSQL_USER"],
        "password": os.environ["MYSQL_PASSWORD"],
        "ssl": {"ca": ssl_ca} if ssl_ca else None,
    }


@pytest.fixture
def mysql_database():
    connection = pymysql.connect(**_mysql_config())
    database = f"life_agent_schema_{uuid.uuid4().hex[:12]}"
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE {database}")
            cursor.execute(f"USE {database}")
        yield connection
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f"DROP DATABASE IF EXISTS {database}")
        connection.close()


def test_settings_json_default_is_valid(mysql_database):
    sql_dir = Path(__file__).resolve().parents[2] / "sql"
    openid = "schema-default-test"
    now = "2026-11-27 12:00:00.000000"

    with mysql_database.cursor() as cursor:
        for filename in SQL_FILES:
            cursor.execute((sql_dir / filename).read_text(encoding="utf-8"))

        cursor.execute(
            "INSERT INTO settings (_openid, createdAt, updatedAt) VALUES (%s, %s, %s)",
            (openid, now, now),
        )
        cursor.execute(
            """
            SELECT sportsPreference, JSON_VALID(sportsPreference)
            FROM settings WHERE _openid = %s
            """,
            (openid,),
        )
        stored_default, default_is_valid_json = cursor.fetchone()

        cursor.execute(
            """
            SELECT COLUMN_DEFAULT
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = 'settings'
              AND COLUMN_NAME = 'sportsPreference'
            """
        )
        schema_default = cursor.fetchone()[0]
        cursor.execute(
            """
            SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE, COLUMN_DEFAULT
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME IN ('records', 'users', 'settings')
            """
        )
        json_columns_with_defaults = tuple(
            (table_name, column_name)
            for table_name, column_name, data_type, column_default in cursor.fetchall()
            if data_type.lower() == "json" and column_default is not None
        )

    expected_default = '["run", "yoga", "swim", "walk"]'
    assert default_is_valid_json == 1
    assert json.loads(stored_default) == ["run", "yoga", "swim", "walk"]
    assert expected_default in schema_default
    assert json_columns_with_defaults == (("settings", "sportsPreference"),)
