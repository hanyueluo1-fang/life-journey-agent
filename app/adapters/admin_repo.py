'''运营管理后台的 MySQL 数据访问层。'''

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Any, Iterator

import pymysql

from app.adapters.mysql_pool import ConnectionSource
from app.adapters.wechat_history import validate_openid
from app.dates import SHANGHAI_TIMEZONE

_ADMIN_PAGE_SIZE = 20
_ADMIN_MAX_PAGE_SIZE = 100
_INTERNAL_FIELDS = {'_openid', 'createdAt', 'updatedAt', '_createdAt'}
_SETTINGS_COLUMNS = (
    '_openid', 'lastPeriodStart', 'avgCycleDays', 'avgPeriodDays',
    'remindBeforeDays', 'reminderTime', 'silentMode', 'quietStart',
    'quietEnd', 'sportsPreference', 'createdAt', 'updatedAt',
)


class AdminRepo:
    '''实现管理后台四个 action 的 SQL 查询。'''

    def __init__(self, connection_source: ConnectionSource) -> None:
        self._connection_source = connection_source

    @contextmanager
    def _borrow(self) -> Iterator[Any]:
        try:
            with self._connection_source.borrow() as connection:
                yield connection
        except pymysql.MySQLError as error:
            raise RuntimeError('MySQL 数据访问失败，请检查配置和权限。') from error

    def stats(self) -> dict[str, Any]:
        '''返回管理大盘统计和最近 30 天按天记录数。'''
        today = datetime.now(SHANGHAI_TIMEZONE).date()
        start_date = today - timedelta(days=29)
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                user_count = self._count(cursor, 'users')
                record_count = self._count(cursor, 'records')
                settings_count = self._count(cursor, 'settings')
                cursor.execute(
                    'SELECT COUNT(*) FROM records WHERE isPeriodStart = %s', (True,)
                )
                period_start_count = self._scalar(cursor.fetchone())
                cursor.execute(
                    'SELECT date, sportsDetail FROM records '
                    'WHERE date >= %s ORDER BY date ASC LIMIT %s',
                    (start_date, 1000),
                )
                recent_rows = cursor.fetchall()

        self._validate_rows(recent_rows, 'records')
        by_day: dict[str, int] = {}
        sport_minutes = 0.0
        for row in recent_rows:
            day = _date_value(row[0])
            by_day[day] = by_day.get(day, 0) + 1
            sport_minutes += _sport_minutes(_json_field(row[1], 'sportsDetail'))

        last_30 = []
        for offset in range(29, -1, -1):
            day = (today - timedelta(days=offset)).isoformat()
            last_30.append({'date': day, 'count': by_day.get(day, 0)})
        return {
            'userCount': user_count,
            'recordCount': record_count,
            'settingsCount': settings_count,
            'periodStartCount': period_start_count,
            'last30RecordCount': len(recent_rows),
            'last30SportMinutes': sport_minutes,
            'last30': last_30,
        }

    def list_users(
        self, limit: int = _ADMIN_PAGE_SIZE, offset: int = 0
    ) -> dict[str, Any]:
        '''按注册时间倒序分页返回用户列表，并附每人记录数。'''
        page_size = _page_size(limit)
        skip = _offset(offset)
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute('SELECT COUNT(*) FROM users')
                total = self._scalar(cursor.fetchone())
                cursor.execute(
                    '''
                    SELECT u._openid, u.nickName, u.createdAt,
                           COUNT(r._openid) AS recordCount
                    FROM users AS u
                    LEFT JOIN records AS r ON r._openid = u._openid
                    GROUP BY u._openid, u.nickName, u.createdAt
                    ORDER BY u.createdAt DESC, u._openid DESC
                    LIMIT %s OFFSET %s
                    ''',
                    (page_size, skip),
                )
                rows = cursor.fetchall()

        self._validate_rows(rows, 'users')
        users = []
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) != 4:
                raise ValueError('MySQL 未返回有效的用户行。')
            record_count = row[3]
            if not isinstance(record_count, int):
                raise ValueError('MySQL 用户记录数不是整数。')
            users.append(
                {
                    'openid': row[0],
                    'nickName': row[1] or '微信用户',
                    'createdAt': _datetime_value(row[2]),
                    'recordCount': record_count,
                }
            )
        return {'pageSize': page_size, 'skip': skip, 'total': total, 'users': users}

    def user_detail(self, openid: str) -> dict[str, Any]:
        '''返回指定用户的设置和最近 100 条记录。'''
        owner = validate_openid(openid)
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    '''
                    SELECT _openid, lastPeriodStart, avgCycleDays, avgPeriodDays,
                           remindBeforeDays, reminderTime, silentMode, quietStart,
                           quietEnd, sportsPreference, createdAt, updatedAt
                    FROM settings
                    WHERE settings._openid = %s
                    LIMIT 1
                    ''',
                    (owner,),
                )
                settings_row = cursor.fetchone()
                cursor.execute(
                    '''
                    SELECT date, isPeriodStart, isPeriodEnd, flowLevel, pain, sportsDetail
                    FROM records
                    WHERE records._openid = %s
                    ORDER BY records.date DESC
                    LIMIT 100
                    ''',
                    (owner,),
                )
                record_rows = cursor.fetchall()

        self._validate_rows(record_rows, 'records')
        for row in record_rows:
            if not isinstance(row, (list, tuple)) or len(row) != 6:
                raise ValueError('MySQL 未返回有效的记录行。')
        settings = None
        if settings_row is not None:
            if not isinstance(settings_row, tuple) or len(settings_row) != len(
                _SETTINGS_COLUMNS
            ):
                raise ValueError('MySQL 未返回有效的设置行。')
            settings = dict(zip(_SETTINGS_COLUMNS, settings_row, strict=True))
            settings['silentMode'] = bool(settings['silentMode'])
            settings['sportsPreference'] = _json_field(
                settings['sportsPreference'], 'sportsPreference'
            )
            settings = _strip_internal_fields(settings)

        records = [
            {
                'date': _date_value(row[0]),
                'isPeriodStart': bool(row[1]),
                'isPeriodEnd': bool(row[2]),
                'flowLevel': row[3] or '',
                'pain': row[4],
                'sports': _sports(_json_field(row[5], 'sportsDetail')),
            }
            for row in record_rows
        ]
        return {'settings': settings, 'records': records}

    def wipe_user(self, openid: str) -> dict[str, Any]:
        '''清空指定用户的记录和设置，保留用户档案。'''
        owner = validate_openid(openid)
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute('DELETE FROM records WHERE _openid = %s', (owner,))
                deleted_records = self._rowcount(cursor)
                cursor.execute('DELETE FROM settings WHERE _openid = %s', (owner,))
                deleted_settings = self._rowcount(cursor)
        return {
            'wiped': owner,
            'deletedRecords': deleted_records,
            'deletedSettings': deleted_settings,
        }

    @staticmethod
    def _count(cursor: Any, table: str) -> int:
        statements = {
            'users': 'SELECT COUNT(*) FROM users',
            'records': 'SELECT COUNT(*) FROM records',
            'settings': 'SELECT COUNT(*) FROM settings',
        }
        statement = statements.get(table)
        if statement is None:
            raise ValueError('无效的管理统计表。')
        cursor.execute(statement)
        return AdminRepo._scalar(cursor.fetchone())

    @staticmethod
    def _scalar(value: Any) -> int:
        if not isinstance(value, tuple) or len(value) != 1:
            raise ValueError('MySQL 未返回有效的统计结果。')
        result = value[0]
        if not isinstance(result, int):
            raise ValueError('MySQL 统计结果不是整数。')
        return result

    @staticmethod
    def _rowcount(cursor: Any) -> int:
        result = cursor.rowcount
        if not isinstance(result, int) or result < 0:
            raise ValueError('MySQL 未返回有效的删除行数。')
        return result

    @staticmethod
    def _validate_rows(rows: Any, name: str) -> None:
        if not isinstance(rows, (list, tuple)):
            raise ValueError(f'MySQL 未返回有效的{name}行。')


def _page_size(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError('listUsers limit 必须是整数。')
    if not 1 <= value <= _ADMIN_MAX_PAGE_SIZE:
        raise ValueError('listUsers limit 必须在 1 到 100 之间。')
    return value


def _offset(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError('listUsers offset 必须是整数。')
    if value < 0:
        raise ValueError('listUsers offset 不能为负。')
    return value


def _strip_internal_fields(document: dict[str, Any]) -> dict[str, Any]:
    return {
        name: value
        for name, value in document.items()
        if name not in _INTERNAL_FIELDS
    }


def _date_value(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return value
    raise ValueError('MySQL 日期字段无效。')


def _datetime_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat(timespec='seconds')
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _json_field(value: Any, name: str) -> Any:
    if isinstance(value, (bytes, bytearray)):
        try:
            value = value.decode('utf-8')
        except UnicodeDecodeError:
            raise ValueError(f'MySQL {name} 字段不是有效 UTF-8。') from None
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            raise ValueError(f'MySQL {name} 字段不是有效 JSON。') from None
    return value


def _sports(value: Any) -> list[dict[str, Any]]:
    return value if isinstance(value, list) else []


def _sport_minutes(value: Any) -> float:
    if not isinstance(value, list):
        return 0.0
    total = 0.0
    for item in value:
        if not isinstance(item, dict):
            continue
        minutes = item.get('minutes')
        try:
            total += float(minutes)
        except (TypeError, ValueError):
            continue
    return total
