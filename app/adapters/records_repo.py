'''服务端 API 使用的经期记录 MySQL 数据访问层。

该仓储只复用连接池，不参与 Agent 工具契约；LocalHistory 仍保持原有职责。
'''

from __future__ import annotations

import json
import logging
import re
from calendar import monthrange
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Iterator, Mapping

import pymysql

from app.adapters.mysql_pool import ConnectionSource
from app.adapters.wechat_history import validate_openid
from app.dates import SHANGHAI_TIMEZONE

logger = logging.getLogger(__name__)

RECORD_ALLOWED_FIELDS = (
    'periodPhase', 'isPeriod', 'isPeriodStart', 'isPeriodEnd', 'flowLevel',
    'pain', 'note', 'symptoms', 'sportsDetail', 'temperature', 'mood',
    'moodLabel', 'sports',
)
SETTINGS_ALLOWED_FIELDS = (
    'lastPeriodStart', 'avgCycleDays', 'avgPeriodDays', 'remindBeforeDays',
    'reminderTime', 'silentMode', 'quietStart', 'quietEnd', 'sportsPreference',
)

_PHASE_MAP = {'开始': 'start', '进行中': 'ongoing', '结束': 'end'}
_DATE_PATTERN = re.compile(r'\d{4}-\d{2}-\d{2}')
_MONTH_PATTERN = re.compile(r'\d{4}-\d{2}')
_RECORD_COLUMNS = (
    '_openid', 'date', 'isPeriod', 'isPeriodStart', 'isPeriodEnd', 'periodPhase',
    'sports', 'sportsDetail', 'symptoms', 'note', 'flowLevel', 'pain',
    'temperature', 'mood', 'moodLabel', 'createdAt', 'updatedAt',
)
_RECORD_DEFAULTS = {
    'periodPhase': '', 'isPeriod': False, 'isPeriodStart': False,
    'isPeriodEnd': False, 'symptoms': [], 'sports': [], 'sportsDetail': [],
    'note': None, 'flowLevel': None, 'pain': None, 'temperature': None,
    'mood': None, 'moodLabel': None,
}
_SETTINGS_DEFAULTS = {
    'lastPeriodStart': '', 'avgCycleDays': 29, 'avgPeriodDays': 6,
    'remindBeforeDays': 2, 'reminderTime': '21:00', 'silentMode': True,
    'quietStart': '22:30', 'quietEnd': '07:30',
    'sportsPreference': ['run', 'yoga', 'swim', 'walk'],
}


class RecordsRepo:
    '''按微信 OpenID 隔离读写 records、users 和 settings。'''

    def __init__(self, connection_source: ConnectionSource) -> None:
        self._connection_source = connection_source

    @contextmanager
    def _borrow(self) -> Iterator[Any]:
        '''借用连接并把 MySQL 异常转换为仓储错误。'''
        try:
            with self._connection_source.borrow() as connection:
                yield connection
        except pymysql.MySQLError as error:
            raise RuntimeError('MySQL 数据访问失败，请检查配置和权限。') from error

    def get_month(self, openid: str, month_key: str | None) -> dict[str, Any]:
        '''返回查看月前后各一个月的记录，以及当前设置。'''
        owner = validate_openid(openid)
        month = self._resolve_month_key(month_key)
        previous_month = _shift_month_key(month, -1)
        next_month = _shift_month_key(month, 1)
        range_start = f'{previous_month}-01'
        range_end = f'{next_month}-{monthrange(*_parse_month_key(next_month))[1]:02d}'
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    '''
                    SELECT _openid, date, isPeriod, isPeriodStart, isPeriodEnd, periodPhase,
                           sports, sportsDetail, symptoms, note, flowLevel, pain,
                           temperature, mood, moodLabel, createdAt, updatedAt
                    FROM records
                    '''
                    'WHERE _openid = %s AND date BETWEEN %s AND %s '
                    'ORDER BY date ASC LIMIT %s',
                    (owner, range_start, range_end, 200),
                )
                rows = cursor.fetchall()
                settings = self._read_settings(cursor, owner)
        self._validate_rows(rows, 'records')
        records = [
            _strip_internal_fields(self._record_from_row(row, owner))
            for row in rows
        ]
        logger.debug('读取月数据：%s，%d 条记录。', month, len(records))
        return {
            'settings': _strip_settings(settings),
            'records': records,
            'monthKey': month,
        }

    def get_all_records(self, openid: str, limit: int = 1000) -> dict[str, Any]:
        '''返回该账号的全部记录（按日期升序，上限 limit 条）和当前设置。'''
        owner = validate_openid(openid)
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    '''
                    SELECT _openid, date, isPeriod, isPeriodStart, isPeriodEnd, periodPhase,
                           sports, sportsDetail, symptoms, note, flowLevel, pain,
                           temperature, mood, moodLabel, createdAt, updatedAt
                    FROM records
                    '''
                    'WHERE _openid = %s '
                    'ORDER BY date ASC LIMIT %s',
                    (owner, limit),
                )
                rows = cursor.fetchall()
                settings = self._read_settings(cursor, owner)
        self._validate_rows(rows, 'records')
        records = [
            _strip_internal_fields(self._record_from_row(row, owner))
            for row in rows
        ]
        logger.debug('读取全部记录：%d 条。', len(records))
        return {'settings': _strip_settings(settings), 'records': records}

    def upsert_record(
        self, openid: str, day: str, patch: Mapping[str, Any]
    ) -> dict[str, Any]:
        '''按 (openid, date) 新增或部分更新一条记录。'''
        owner = validate_openid(openid)
        if not isinstance(day, str) or not _DATE_PATTERN.fullmatch(day):
            raise ValueError('无效的记录日期：应为 yyyy-mm-dd。')
        if not isinstance(patch, Mapping):
            raise ValueError('记录更新内容必须是对象。')

        record_patch = _pick_allowed(patch, RECORD_ALLOWED_FIELDS)
        if 'periodPhase' in record_patch:
            record_patch['periodPhase'] = _normalize_period_phase(
                record_patch['periodPhase']
            )
        if 'sportsDetail' in record_patch:
            record_patch['sportsDetail'] = _normalize_sports_detail(
                record_patch['sportsDetail']
            )

        now = _now()
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                existing = self._read_record(cursor, owner, day)
                if existing is None:
                    record = {
                        **_RECORD_DEFAULTS,
                        **record_patch,
                        'date': day,
                        '_openid': owner,
                        'createdAt': now,
                        'updatedAt': now,
                    }
                else:
                    record = {**existing, **record_patch, 'updatedAt': now}
                self._write_record(cursor, record)
                if bool(record_patch.get('isPeriodStart')) or bool(
                    record.get('isPeriodStart')
                ):
                    self._sync_last_period_start(cursor, owner, day, now)
        logger.debug('保存记录：%s。', day)
        return {'record': _strip_internal_fields(record)}

    def reset_records(self, openid: str) -> dict[str, Any]:
        '''清空当前账号的记录和设置，保留用户档案。'''
        owner = validate_openid(openid)
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute('DELETE FROM records WHERE _openid = %s', (owner,))
                cursor.execute('DELETE FROM settings WHERE _openid = %s', (owner,))
        logger.debug('清空记录和设置：openid 已隔离。')
        return {'user': {'openid': owner}, 'settings': None, 'records': []}

    def get_or_create_user(self, openid: str) -> dict[str, str]:
        '''确保用户档案存在，并返回 bootstrap 的 user 形状。'''
        owner = validate_openid(openid)
        now = _now()
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                user = self._read_user(cursor, owner)
                if user is None:
                    self._insert_user(cursor, owner, now)
                    user = {
                        'openid': owner,
                        'nickName': '微信用户',
                        'avatarUrl': '',
                    }
        return user

    def bootstrap(self, openid: str) -> dict[str, Any]:
        '''返回 bootstrap 云函数的完整响应；设置不存在时保持 null。'''
        owner = validate_openid(openid)
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                user = self._read_user(cursor, owner)
                if user is None:
                    self._insert_user(cursor, owner, _now())
                    user = {
                        'openid': owner,
                        'nickName': '微信用户',
                        'avatarUrl': '',
                    }
                settings = self._read_settings(cursor, owner)
        return {'user': user, 'settings': _strip_settings(settings)}

    def get_settings(self, openid: str) -> dict[str, Any] | None:
        '''读取设置；与 bootstrap/getMonthData 一样，缺失时返回 null。'''
        owner = validate_openid(openid)
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                settings = self._read_settings(cursor, owner)
        return _strip_settings(settings)

    def upsert_settings(
        self, openid: str, patch: Mapping[str, Any]
    ) -> dict[str, Any]:
        '''按 saveSettings 语义创建默认值并应用白名单补丁。'''
        owner = validate_openid(openid)
        if not isinstance(patch, Mapping):
            raise ValueError('设置更新内容必须是对象。')
        settings_patch = _pick_allowed(patch, SETTINGS_ALLOWED_FIELDS)
        now = _now()
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                existing = self._read_settings(cursor, owner)
                settings = {
                    **_SETTINGS_DEFAULTS,
                    **(existing or {}),
                    **settings_patch,
                    '_openid': owner,
                    'createdAt': now if existing is None else existing['_createdAt'],
                    'updatedAt': now,
                }
                self._write_settings(cursor, settings)
        logger.debug('保存设置：openid 已隔离。')
        return {'settings': _strip_internal_fields(settings)}

    def _read_record(self, cursor: Any, owner: str, day: str) -> dict[str, Any] | None:
        cursor.execute(
            '''
            SELECT _openid, date, isPeriod, isPeriodStart, isPeriodEnd, periodPhase,
                   sports, sportsDetail, symptoms, note, flowLevel, pain,
                   temperature, mood, moodLabel, createdAt, updatedAt
            FROM records
            '''
            'WHERE _openid = %s AND date = %s LIMIT 1',
            (owner, day),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return self._record_from_row(row, owner)

    def _write_record(self, cursor: Any, record: dict[str, Any]) -> None:
        cursor.execute(
            '''
            INSERT INTO records (
                _openid, date, isPeriod, isPeriodStart, isPeriodEnd, periodPhase,
                sports, sportsDetail, symptoms, note, flowLevel, pain, temperature,
                mood, moodLabel, createdAt, updatedAt
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) AS new
            ON DUPLICATE KEY UPDATE
                isPeriod = new.isPeriod,
                isPeriodStart = new.isPeriodStart,
                isPeriodEnd = new.isPeriodEnd,
                periodPhase = new.periodPhase,
                sports = new.sports,
                sportsDetail = new.sportsDetail,
                symptoms = new.symptoms,
                note = new.note,
                flowLevel = new.flowLevel,
                pain = new.pain,
                temperature = new.temperature,
                mood = new.mood,
                moodLabel = new.moodLabel,
                updatedAt = new.updatedAt
            ''',
            (
                record['_openid'], record['date'],
                _flag(record.get('isPeriod')), _flag(record.get('isPeriodStart')),
                _flag(record.get('isPeriodEnd')), record.get('periodPhase', ''),
                _json_value(record.get('sports', [])),
                _json_value(record.get('sportsDetail', [])),
                _json_value(record.get('symptoms', [])),
                _text_value(record.get('note')), _text_value(record.get('flowLevel')),
                _text_value(record.get('pain')), _text_value(record.get('temperature')),
                _text_value(record.get('mood')), _text_value(record.get('moodLabel')),
                record['createdAt'], record['updatedAt'],
            ),
        )

    def _insert_user(self, cursor: Any, owner: str, now: datetime) -> None:
        cursor.execute(
            '''
            INSERT INTO users (_openid, nickName, avatarUrl, createdAt, updatedAt)
            VALUES (%s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE _openid = _openid
            ''',
            (owner, '微信用户', '', now, now),
        )

    def _read_user(self, cursor: Any, owner: str) -> dict[str, str] | None:
        cursor.execute(
            'SELECT _openid, nickName, avatarUrl FROM users WHERE _openid = %s LIMIT 1',
            (owner,),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        if not isinstance(row, tuple) or len(row) != 3 or row[0] != owner:
            raise PermissionError('MySQL 返回了当前账号之外的用户。')
        return {
            'openid': owner,
            'nickName': row[1] or '微信用户',
            'avatarUrl': row[2] or '',
        }

    def _read_settings(self, cursor: Any, owner: str) -> dict[str, Any] | None:
        cursor.execute(
            '''
            SELECT _openid, lastPeriodStart, avgCycleDays, avgPeriodDays,
                   remindBeforeDays, reminderTime, silentMode, quietStart, quietEnd,
                   sportsPreference, createdAt, updatedAt
            FROM settings
            WHERE _openid = %s
            LIMIT 1
            ''',
            (owner,),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return self._settings_from_row(row, owner)

    def _write_settings(self, cursor: Any, settings: dict[str, Any]) -> None:
        cursor.execute(
            '''
            INSERT INTO settings (
                _openid, lastPeriodStart, avgCycleDays, avgPeriodDays,
                remindBeforeDays, reminderTime, silentMode, quietStart, quietEnd,
                sportsPreference, createdAt, updatedAt
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) AS new
            ON DUPLICATE KEY UPDATE
                lastPeriodStart = new.lastPeriodStart,
                avgCycleDays = new.avgCycleDays,
                avgPeriodDays = new.avgPeriodDays,
                remindBeforeDays = new.remindBeforeDays,
                reminderTime = new.reminderTime,
                silentMode = new.silentMode,
                quietStart = new.quietStart,
                quietEnd = new.quietEnd,
                sportsPreference = new.sportsPreference,
                updatedAt = new.updatedAt
            ''',
            (
                settings['_openid'], settings['lastPeriodStart'],
                settings['avgCycleDays'], settings['avgPeriodDays'],
                settings['remindBeforeDays'], settings['reminderTime'],
                _flag(settings['silentMode']), settings['quietStart'],
                settings['quietEnd'], _json_value(settings['sportsPreference']),
                settings['createdAt'], settings['updatedAt'],
            ),
        )

    def _sync_last_period_start(
        self, cursor: Any, owner: str, day: str, now: datetime
    ) -> None:
        existing = self._read_settings(cursor, owner)
        if existing is None:
            settings = {
                **_SETTINGS_DEFAULTS,
                'lastPeriodStart': day,
                '_openid': owner,
                'createdAt': now,
                'updatedAt': now,
            }
            self._write_settings(cursor, settings)
            return
        previous = existing.get('lastPeriodStart') or ''
        if not previous or day > previous:
            cursor.execute(
                'UPDATE settings SET lastPeriodStart = %s, updatedAt = %s '
                'WHERE _openid = %s',
                (day, now, owner),
            )

    def _record_from_row(self, row: Any, owner: str) -> dict[str, Any]:
        if not isinstance(row, tuple) or len(row) != len(_RECORD_COLUMNS):
            raise ValueError('MySQL 未返回有效的记录行。')
        record = dict(zip(_RECORD_COLUMNS, row, strict=True))
        if record['_openid'] != owner:
            raise PermissionError('MySQL 返回了当前账号之外的记录。')
        day = record['date']
        if not isinstance(day, date):
            raise ValueError('MySQL 记录日期无效。')
        record['date'] = day.isoformat()
        for name in ('isPeriod', 'isPeriodStart', 'isPeriodEnd'):
            record[name] = bool(record[name])
        if not isinstance(record['periodPhase'], str):
            raise ValueError('MySQL 记录周期阶段无效。')
        for name in ('sports', 'sportsDetail', 'symptoms'):
            record[name] = _json_field(record[name], name)
        for name in ('note', 'flowLevel', 'pain', 'temperature', 'mood', 'moodLabel'):
            record[name] = _text_value(record[name])
        return record

    def _settings_from_row(self, row: Any, owner: str) -> dict[str, Any]:
        names = (
            '_openid', 'lastPeriodStart', 'avgCycleDays', 'avgPeriodDays',
            'remindBeforeDays', 'reminderTime', 'silentMode', 'quietStart',
            'quietEnd', 'sportsPreference', 'createdAt', 'updatedAt',
        )
        if not isinstance(row, tuple) or len(row) != len(names):
            raise ValueError('MySQL 未返回有效的设置行。')
        settings = dict(zip(names, row, strict=True))
        if settings['_openid'] != owner:
            raise PermissionError('MySQL 返回了当前账号之外的设置。')
        settings['silentMode'] = bool(settings['silentMode'])
        settings['sportsPreference'] = _json_field(
            settings['sportsPreference'], 'sportsPreference'
        )
        settings['_createdAt'] = settings['createdAt']
        return settings

    @staticmethod
    def _validate_rows(rows: Any, name: str) -> None:
        if not isinstance(rows, (list, tuple)):
            raise ValueError(f'MySQL 未返回有效的{name}行。')

    @staticmethod
    def _resolve_month_key(month_key: str | None) -> str:
        if isinstance(month_key, str) and _MONTH_PATTERN.fullmatch(month_key):
            year, month = _parse_month_key(month_key)
            if 1 <= month <= 12:
                return month_key
        return datetime.now(SHANGHAI_TIMEZONE).strftime('%Y-%m')


def _pick_allowed(
    payload: Mapping[str, Any], allowed_fields: tuple[str, ...]
) -> dict[str, Any]:
    return {name: payload[name] for name in allowed_fields if name in payload}


def _normalize_period_phase(value: Any) -> Any:
    if not isinstance(value, str):
        return value or ''
    return _PHASE_MAP.get(value, value or '')


def _normalize_sports_detail(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    result = []
    for entry in value:
        if not isinstance(entry, Mapping) or not entry.get('type'):
            continue
        normalized = {
            'type': str(entry['type']),
            'minutes': _js_number(entry.get('minutes')) or 0,
        }
        distance = entry.get('distance')
        if distance is not None and distance != '':
            parsed = _js_number(distance)
            if parsed is not None:
                normalized['distance'] = parsed
        result.append(normalized)
    return result


def _js_number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _shift_month_key(month_key: str, delta: int) -> str:
    year, month = _parse_month_key(month_key)
    month_index = year * 12 + month - 1 + delta
    next_year, next_month_zero = divmod(month_index, 12)
    return f'{next_year:04d}-{next_month_zero + 1:02d}'


def _parse_month_key(month_key: str) -> tuple[int, int]:
    year, month = month_key.split('-')
    return int(year), int(month)


def _strip_internal_fields(document: dict[str, Any]) -> dict[str, Any]:
    return {
        name: value
        for name, value in document.items()
        if name not in {'_id', '_openid', 'createdAt', 'updatedAt', '_createdAt'}
    }


def _strip_settings(settings: dict[str, Any] | None) -> dict[str, Any] | None:
    '''剥掉设置里的内部字段；设置不存在时保持 null，与云函数一致。'''
    return None if settings is None else _strip_internal_fields(settings)


def _flag(value: Any) -> int:
    return 1 if value else 0


def _text_value(value: Any) -> str | None:
    return None if value is None else str(value)


def _json_value(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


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


def _now() -> datetime:
    return datetime.now(SHANGHAI_TIMEZONE).replace(tzinfo=None)
