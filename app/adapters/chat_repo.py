'''聊天额度、用户 API Key 与调用日志的 MySQL 数据访问层。'''

from __future__ import annotations

import base64
import binascii
import os
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pymysql
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dotenv import load_dotenv

from app.adapters.mysql_pool import ConnectionSource
from app.adapters.wechat_history import validate_openid
from app.dates import SHANGHAI_TIMEZONE


load_dotenv(Path(__file__).resolve().parents[2] / '.env')

_PERIOD_PATTERN = re.compile(r'^\d{4}-(?:0[1-9]|1[0-2])$')
_HEX_32_BYTES_PATTERN = re.compile(r'^[0-9a-fA-F]{64}$')
_NONCE_SIZE = 12


def _now() -> str:
    from datetime import datetime

    return datetime.now(SHANGHAI_TIMEZONE).strftime('%Y-%m-%d %H:%M:%S.%f')


def _secret_key() -> bytes:
    value = os.getenv('CHAT_KEY_SECRET', '').strip()
    if not value:
        raise RuntimeError('CHAT_KEY_SECRET 未配置，无法加密或解密聊天 API Key。')
    try:
        if _HEX_32_BYTES_PATTERN.fullmatch(value):
            key = bytes.fromhex(value)
        else:
            encoded = value.replace('-', '+').replace('_', '/')
            key = base64.b64decode(encoded + '=' * (-len(encoded) % 4), validate=True)
    except (ValueError, binascii.Error) as error:
        raise RuntimeError('CHAT_KEY_SECRET 格式无效，必须是 32 字节随机值的 base64 或 hex。') from error
    if len(key) != 32:
        raise RuntimeError('CHAT_KEY_SECRET 无效，必须是 32 字节随机值的 base64 或 hex。')
    return key


def _encrypt_api_key(api_key: str) -> str:
    nonce = os.urandom(_NONCE_SIZE)
    encrypted = AESGCM(_secret_key()).encrypt(nonce, api_key.encode('utf-8'), None)
    return base64.b64encode(nonce + encrypted).decode('ascii')


def _decrypt_api_key(cipher: str, secret_key: bytes) -> str:
    try:
        payload = base64.b64decode(cipher.encode('ascii'), validate=True)
    except (ValueError, binascii.Error) as error:
        raise RuntimeError('聊天 API Key 解密失败，请重新保存 API Key。') from error
    if len(payload) <= _NONCE_SIZE:
        raise RuntimeError('聊天 API Key 密文无效，请重新保存 API Key。')
    nonce, encrypted = payload[:_NONCE_SIZE], payload[_NONCE_SIZE:]
    try:
        return AESGCM(secret_key).decrypt(nonce, encrypted, None).decode('utf-8')
    except Exception as error:
        raise RuntimeError('聊天 API Key 解密失败，请重新保存 API Key。') from error


class ChatRepo:
    '''按微信 OpenID 隔离读写聊天额度、Key 与日志。'''

    def __init__(self, connection_source: ConnectionSource) -> None:
        self._connection_source = connection_source

    @contextmanager
    def _borrow(self) -> Iterator[object]:
        try:
            with self._connection_source.borrow() as connection:
                yield connection
        except pymysql.MySQLError as error:
            raise RuntimeError('MySQL 数据访问失败，请检查配置和权限。') from error

    def quota_status(self, openid: str, period: str) -> dict[str, int]:
        '''返回当前周期额度；不存在时自动创建默认额度行。'''
        owner = validate_openid(openid)
        cycle = self._validate_period(period)
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    '''
                    INSERT INTO chat_quota (_openid, period, used, limit_, updatedAt)
                    VALUES (%s, %s, 0, 5, %s)
                    ON DUPLICATE KEY UPDATE _openid = _openid
                    ''',
                    (owner, cycle, _now()),
                )
                cursor.execute(
                    '''
                    SELECT used, limit_
                    FROM chat_quota
                    WHERE _openid = %s AND period = %s
                    ''',
                    (owner, cycle),
                )
                row = cursor.fetchone()
                if row is None:
                    raise RuntimeError('聊天额度数据读取失败。')
        used, quota_limit = int(row[0]), int(row[1])
        return {
            'used': used,
            'limit': quota_limit,
            'remaining': max(0, quota_limit - used),
        }

    def try_consume(self, openid: str, period: str, limit: int = 5) -> bool:
        '''原子扣减一次额度；已有行按行内 limit_ 判断，limit 仅用于初始化新行。'''
        owner = validate_openid(openid)
        cycle = self._validate_period(period)
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError('聊天额度上限必须是大于 0 的整数。')
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    '''
                    INSERT INTO chat_quota (_openid, period, used, limit_, updatedAt)
                    VALUES (%s, %s, 0, %s, %s)
                    ON DUPLICATE KEY UPDATE _openid = _openid
                    ''',
                    (owner, cycle, limit, _now()),
                )
                cursor.execute(
                    '''
                    UPDATE chat_quota
                    SET used = used + 1, updatedAt = %s
                    WHERE _openid = %s AND period = %s AND used < limit_
                    ''',
                    (_now(), owner, cycle),
                )
        return cursor.rowcount == 1

    def refund(self, openid: str, period: str) -> None:
        '''调用失败时退回一次额度。'''
        owner = validate_openid(openid)
        cycle = self._validate_period(period)
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    '''
                    UPDATE chat_quota
                    SET used = used - 1
                    WHERE _openid = %s AND period = %s AND used > 0
                    ''',
                    (owner, cycle),
                )

    def save_key(self, openid: str, provider: str, api_key: str) -> None:
        '''AES-256-GCM 加密保存或更新用户 API Key。'''
        owner = validate_openid(openid)
        if not isinstance(provider, str) or not provider.strip() or len(provider) > 32:
            raise ValueError('API Key 提供方必须是 1 至 32 个字符的字符串。')
        if not isinstance(api_key, str) or not api_key.strip():
            raise ValueError('API Key 不能为空。')
        cipher = _encrypt_api_key(api_key)
        now = _now()
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    '''
                    INSERT INTO chat_api_key
                        (_openid, provider, cipher, createdAt, updatedAt)
                    VALUES (%s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        provider = %s, cipher = %s, updatedAt = %s
                    ''',
                    (owner, provider, cipher, now, now, provider, cipher, now),
                )

    def get_key(self, openid: str) -> dict[str, str] | None:
        '''读取并解密用户 API Key。'''
        owner = validate_openid(openid)
        secret_key = _secret_key()
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    '''
                    SELECT provider, cipher
                    FROM chat_api_key
                    WHERE _openid = %s
                    ''',
                    (owner,),
                )
                row = cursor.fetchone()
        if row is None:
            return None
        try:
            api_key = _decrypt_api_key(str(row[1]), secret_key)
        except RuntimeError as error:
            from app.api.auth import ApiError

            raise ApiError(
                400, '你的 API Key 无法读取，请重新配置。', 'INVALID_API_KEY'
            ) from error
        return {'provider': str(row[0]), 'apiKey': api_key}

    def delete_key(self, openid: str) -> None:
        '''删除用户 API Key。'''
        owner = validate_openid(openid)
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute('DELETE FROM chat_api_key WHERE _openid = %s', (owner,))

    def log_call(
        self,
        openid: str,
        question: str,
        answer: str,
        source: str,
        account_type: str,
        tokens: int | None = None,
    ) -> None:
        '''写入一次聊天调用日志。'''
        owner = validate_openid(openid)
        if not all(isinstance(value, str) for value in (question, answer, source, account_type)):
            raise ValueError('聊天日志的文本字段必须是字符串。')
        if tokens is not None and (isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0):
            raise ValueError('聊天日志 token 数必须是非负整数或 None。')
        with self._borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    '''
                    INSERT INTO chat_log
                        (_openid, question, answer, source, accountType, tokens, createdAt)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ''',
                    (owner, question, answer, source, account_type, tokens, _now()),
                )

    @staticmethod
    def _validate_period(period: str) -> str:
        if not isinstance(period, str) or not _PERIOD_PATTERN.fullmatch(period):
            raise ValueError('无效的额度周期：应为 yyyy-mm。')
        return period
