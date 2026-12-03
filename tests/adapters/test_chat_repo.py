import base64
from contextlib import contextmanager
from typing import Iterator

import pytest

from app.adapters.chat_repo import ChatRepo


OPENID = 'openid-a'
PERIOD = '2026-11'
API_KEY = 'sk-test-chat-key'
SECRET = base64.urlsafe_b64encode(bytes(range(32))).decode('ascii')


class ChatCursor:
    def __init__(self, connection: 'ChatConnection') -> None:
        self._connection = connection
        self._rows: tuple[tuple, ...] = ()
        self._row: tuple | None = None
        self.rowcount = 0

    def execute(self, sql: str, params: tuple | None = None) -> None:
        normalized = ' '.join(sql.split())
        if params is None:
            raise AssertionError('每条 SQL 都必须参数化')
        self._connection.queries.append((normalized, params))

        if normalized.startswith('INSERT INTO chat_quota') and 'ON DUPLICATE KEY UPDATE _openid' in normalized:
            self._connection.quota.setdefault(params[0], {'period': params[1], 'used': 0, 'limit': 5})
            self.rowcount = 0
            self._row = (params[0], params[1])
        elif normalized.startswith('SELECT used, limit_ FROM chat_quota'):
            quota = self._connection.quota.get(params[0])
            self._row = None if quota is None else (quota['used'], quota['limit'])
        elif normalized.startswith('UPDATE chat_quota SET used = used + 1'):
            quota = self._connection.quota.get(params[1])
            if quota is not None and quota['used'] < quota['limit']:
                quota['used'] += 1
                self.rowcount = 1
            else:
                self.rowcount = 0
        elif normalized.startswith('UPDATE chat_quota SET used = used - 1'):
            quota = self._connection.quota.get(params[0])
            if quota is not None and quota['used'] > 0:
                quota['used'] -= 1
                self.rowcount = 1
            else:
                self.rowcount = 0
        elif normalized.startswith('INSERT INTO chat_api_key'):
            self._connection.api_keys[params[0]] = (params[1], params[2])
            self.rowcount = 1
        elif normalized.startswith('SELECT provider, cipher FROM chat_api_key'):
            self._row = self._connection.api_keys.get(params[0])
        elif normalized.startswith('DELETE FROM chat_api_key'):
            self.rowcount = int(self._connection.api_keys.pop(params[0], None) is not None)
        elif normalized.startswith('INSERT INTO chat_log'):
            self._connection.logs.append(params)
            self.rowcount = 1
        else:
            raise AssertionError(f'未识别的 SQL：{normalized}')

    def fetchone(self) -> tuple | None:
        return self._row

    def fetchall(self) -> tuple[tuple, ...]:
        return self._rows

    def __enter__(self) -> 'ChatCursor':
        return self

    def __exit__(self, *args: object) -> None:
        return None


class ChatConnection:
    def __init__(self) -> None:
        self.quota: dict[str, dict[str, object]] = {}
        self.api_keys: dict[str, tuple[str, str]] = {}
        self.logs: list[tuple] = []
        self.queries: list[tuple[str, tuple | None]] = []

    def cursor(self) -> ChatCursor:
        return ChatCursor(self)


class CountingSource:
    def __init__(self, connection: ChatConnection) -> None:
        self._connection = connection
        self.borrow_count = 0
        self.active_borrows = 0

    @contextmanager
    def borrow(self) -> Iterator[ChatConnection]:
        self.borrow_count += 1
        self.active_borrows += 1
        try:
            yield self._connection
        finally:
            self.active_borrows -= 1

    def close(self) -> None:
        return None


def _repo(connection: ChatConnection) -> tuple[ChatRepo, CountingSource]:
    source = CountingSource(connection)
    return ChatRepo(source), source


def test_quota_status_creates_default_row(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('CHAT_KEY_SECRET', SECRET)
    connection = ChatConnection()
    repo, source = _repo(connection)

    result = repo.quota_status(OPENID, PERIOD)

    assert result == {'used': 0, 'limit': 5, 'remaining': 5}
    assert connection.quota[OPENID] == {'period': PERIOD, 'used': 0, 'limit': 5}
    assert source.active_borrows == 0
    insert_sql, insert_params = connection.queries[0]
    assert 'ON DUPLICATE KEY UPDATE _openid = _openid' in insert_sql
    assert insert_params == (OPENID, PERIOD, connection.queries[0][1][2])


def test_try_consume_allows_five_then_refunds_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('CHAT_KEY_SECRET', SECRET)
    connection = ChatConnection()
    repo, _ = _repo(connection)

    assert [repo.try_consume(OPENID, PERIOD) for _ in range(5)] == [True] * 5
    assert repo.try_consume(OPENID, PERIOD) is False
    assert connection.quota[OPENID]['used'] == 5

    repo.refund(OPENID, PERIOD)
    assert connection.quota[OPENID]['used'] == 4
    assert repo.try_consume(OPENID, PERIOD) is True
    assert connection.quota[OPENID]['used'] == 5

    consume_sql, consume_params = connection.queries[9]
    assert 'SET used = used + 1' in consume_sql
    assert 'WHERE _openid = %s AND period = %s AND used < limit_' in consume_sql
    assert consume_params[1:] == (OPENID, PERIOD)


def test_try_consume_uses_row_limit_instead_of_passed_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('CHAT_KEY_SECRET', SECRET)
    connection = ChatConnection()
    connection.quota[OPENID] = {'period': PERIOD, 'used': 0, 'limit': 3}
    repo, _ = _repo(connection)

    assert [repo.try_consume(OPENID, PERIOD, 5) for _ in range(3)] == [True] * 3
    assert repo.try_consume(OPENID, PERIOD, 5) is False
    assert connection.quota[OPENID]['used'] == 3

    consume_sql, consume_params = connection.queries[-1]
    assert 'used < limit_' in consume_sql
    assert 'used < %s' not in consume_sql
    assert consume_params[1:] == (OPENID, PERIOD)


def test_save_get_key_roundtrip_and_cipher_is_not_plaintext(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('CHAT_KEY_SECRET', SECRET)
    connection = ChatConnection()
    repo, _ = _repo(connection)

    repo.save_key(OPENID, 'deepseek', API_KEY)
    stored_provider, stored_cipher = connection.api_keys[OPENID]

    assert stored_provider == 'deepseek'
    assert stored_cipher != API_KEY
    assert API_KEY not in stored_cipher
    assert repo.get_key(OPENID) == {'provider': 'deepseek', 'apiKey': API_KEY}


def test_delete_key_returns_none_after_removal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('CHAT_KEY_SECRET', SECRET)
    connection = ChatConnection()
    repo, _ = _repo(connection)
    repo.save_key(OPENID, 'kimi', API_KEY)

    repo.delete_key(OPENID)

    assert repo.get_key(OPENID) is None
    assert OPENID not in connection.api_keys


def test_missing_secret_raises_clear_error_for_key_operations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv('CHAT_KEY_SECRET', raising=False)
    connection = ChatConnection()
    repo, _ = _repo(connection)

    with pytest.raises(RuntimeError, match='CHAT_KEY_SECRET 未配置'):
        repo.save_key(OPENID, 'deepseek', API_KEY)
    with pytest.raises(RuntimeError, match='CHAT_KEY_SECRET 未配置'):
        repo.get_key(OPENID)
