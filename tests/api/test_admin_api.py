'''POST /admin 的接口测试：鉴权、action 路由与响应形状。'''

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.adapters.admin_repo import AdminRepo
from app.api import main as api_main
from app.api.main import create_app


ADMIN_KEY = 'admin-test-key'
OPENID = 'admin-openid'
INTERNAL_FIELDS = {'_openid', 'createdAt', 'updatedAt', '_createdAt'}


class FakeAdminRepo:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def stats(self) -> dict:
        self.calls.append(('stats',))
        return {
            'userCount': 2,
            'recordCount': 3,
            'settingsCount': 2,
            'periodStartCount': 1,
            'last30RecordCount': 2,
            'last30SportMinutes': 60,
            'last30': [{'date': '2026-11-30', 'count': 2}],
        }

    def list_users(self, limit: int, offset: int) -> dict:
        self.calls.append(('listUsers', limit, offset))
        return {
            'pageSize': limit,
            'skip': offset,
            'total': 2,
            'users': [
                {
                    'openid': OPENID,
                    'nickName': '微信用户',
                    'createdAt': '2026-11-01T00:00:00',
                    'recordCount': 3,
                }
            ],
        }

    def user_detail(self, openid: str) -> dict:
        self.calls.append(('userDetail', openid))
        return {
            'settings': {'avgCycleDays': 29, 'avgPeriodDays': 6},
            'records': [
                {
                    'date': '2026-11-30',
                    'isPeriodStart': True,
                    'isPeriodEnd': False,
                    'flowLevel': '中',
                    'pain': 2,
                    'sports': [{'type': 'run', 'minutes': 30}],
                }
            ],
        }

    def wipe_user(self, openid: str) -> dict:
        self.calls.append(('wipeUser', openid))
        return {'wiped': openid, 'deletedRecords': 3, 'deletedSettings': 1}


class StubRecordsRepo:
    pass


@pytest.fixture
def admin_api(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, FakeAdminRepo]:
    monkeypatch.setenv('API_TOKEN_SECRET', 'test-secret')
    monkeypatch.setenv('ADMIN_KEY', ADMIN_KEY)
    repo = FakeAdminRepo()
    client = TestClient(
        create_app(repo=StubRecordsRepo(), admin_repo=repo, health_probe=lambda: True)
    )
    return client, repo


def test_admin_key_missing_returns_503(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv('API_TOKEN_SECRET', 'test-secret')
    monkeypatch.delenv('ADMIN_KEY', raising=False)
    client = TestClient(create_app(admin_repo=FakeAdminRepo()))
    response = client.post('/admin', json={'action': 'stats'})
    assert response.status_code == 503
    assert response.json() == {'error': '管理口令未配置'}


def test_admin_wrong_key_returns_401(admin_api: tuple[TestClient, FakeAdminRepo]):
    client, repo = admin_api
    response = client.post(
        '/admin', json={'action': 'stats'}, headers={'x-admin-key': 'wrong'}
    )
    assert response.status_code == 401
    assert response.json() == {'error': '管理口令无效'}
    assert repo.calls == []


def test_admin_correct_key_and_stats_return_200(
    admin_api: tuple[TestClient, FakeAdminRepo],
):
    client, repo = admin_api
    response = client.post('/admin', json={'action': 'stats'}, headers=_headers())
    assert response.status_code == 200
    assert response.json()['ok'] is True
    assert response.json()['data']['last30RecordCount'] == 2
    assert repo.calls == [('stats',)]


def test_admin_list_users_ok(admin_api: tuple[TestClient, FakeAdminRepo]):
    client, repo = admin_api
    response = client.post(
        '/admin',
        json={'action': 'listUsers', 'limit': 5, 'offset': 10},
        headers=_headers(),
    )
    assert response.status_code == 200
    assert response.json()['data']['pageSize'] == 5
    assert response.json()['data']['skip'] == 10
    assert response.json()['data']['total'] == 2
    assert repo.calls == [('listUsers', 5, 10)]


def test_admin_user_detail_ok(admin_api: tuple[TestClient, FakeAdminRepo]):
    client, repo = admin_api
    response = client.post(
        '/admin', json={'action': 'userDetail', 'openid': OPENID}, headers=_headers()
    )
    assert response.status_code == 200
    data = response.json()['data']
    assert data['settings']['avgCycleDays'] == 29
    assert data['records'][0]['sports'][0]['minutes'] == 30
    assert repo.calls == [('userDetail', OPENID)]
    assert_no_internal_fields(data)


def test_admin_wipe_user_ok(admin_api: tuple[TestClient, FakeAdminRepo]):
    client, repo = admin_api
    response = client.post(
        '/admin', json={'action': 'wipeUser', 'openid': OPENID}, headers=_headers()
    )
    assert response.status_code == 200
    assert response.json()['data'] == {
        'wiped': OPENID,
        'deletedRecords': 3,
        'deletedSettings': 1,
    }
    assert repo.calls == [('wipeUser', OPENID)]


def test_admin_unknown_action_returns_400(admin_api: tuple[TestClient, FakeAdminRepo]):
    client, repo = admin_api
    response = client.post('/admin', json={'action': 'nope'}, headers=_headers())
    assert response.status_code == 400
    assert response.json() == {'error': 'unknown action: nope'}
    assert repo.calls == []


def test_admin_wipe_user_missing_openid_returns_400(
    admin_api: tuple[TestClient, FakeAdminRepo],
):
    client, repo = admin_api
    response = client.post('/admin', json={'action': 'wipeUser'}, headers=_headers())
    assert response.status_code == 400
    assert response.json() == {'error': '缺少 openid。'}
    assert repo.calls == []


def test_admin_key_comparison_uses_constant_time(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv('API_TOKEN_SECRET', 'test-secret')
    monkeypatch.setenv('ADMIN_KEY', ADMIN_KEY)
    calls = []

    def fake_compare(left: str, right: str) -> bool:
        calls.append((left, right))
        return True

    monkeypatch.setattr(api_main.hmac, 'compare_digest', fake_compare)
    client = TestClient(create_app(admin_repo=FakeAdminRepo()))
    response = client.post('/admin', json={'action': 'stats'}, headers=_headers())
    assert response.status_code == 200
    assert calls == [(ADMIN_KEY, ADMIN_KEY)]


def test_admin_repo_user_detail_strips_internal_fields():
    connection = FakeAdminConnection()
    repo = AdminRepo(FakeConnectionSource(connection))
    result = repo.user_detail(OPENID)
    assert_no_internal_fields(result)
    assert len(result['records']) == 2
    assert result['records'][0]['sports'] == [{'type': 'run', 'minutes': 30}]


def test_admin_repo_list_users_reads_mysql_result_shapes():
    connection = FakeAdminConnection()
    repo = AdminRepo(FakeConnectionSource(connection))

    result = repo.list_users(limit=20, offset=0)

    assert result == {
        'pageSize': 20,
        'skip': 0,
        'total': 1,
        'users': [
            {
                'openid': OPENID,
                'nickName': '微信用户',
                'createdAt': '2026-11-01T00:00:00',
                'recordCount': 38,
            }
        ],
    }


def _headers() -> dict[str, str]:
    return {'x-admin-key': ADMIN_KEY}


def assert_no_internal_fields(value) -> None:
    if isinstance(value, dict):
        for name, child in value.items():
            assert name not in INTERNAL_FIELDS
            assert_no_internal_fields(child)
    elif isinstance(value, list):
        for child in value:
            assert_no_internal_fields(child)


class FakeAdminCursor:
    def __init__(self, connection: 'FakeAdminConnection') -> None:
        self._connection = connection
        self._result = None
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql: str, params: tuple | None = None):
        if sql == 'SELECT COUNT(*) FROM users':
            self._result = self._connection.user_total_row
        elif 'COUNT(r._openid)' in sql:
            self._result = self._connection.user_rows
        elif 'FROM settings' in sql:
            self._result = self._connection.settings_row
        elif 'records.date DESC' in sql:
            self._result = self._connection.record_rows

    def fetchone(self):
        return self._result

    def fetchall(self):
        return self._result if self._result is not None else []


class FakeAdminConnection:
    def __init__(self) -> None:
        self.user_total_row = (1,)
        self.user_rows = (
            (OPENID, '微信用户', datetime(2026, 11, 1), 38),
        )
        self.settings_row = (
            OPENID, '2026-11-01', 29, 6, 2, '21:00', True,
            '22:30', '07:30', '["run"]', None, None,
        )
        self.record_rows = [
            ('2026-11-29', False, False, None, None, '[]'),
            ('2026-11-30', True, False, '中', 2, '[{"type":"run","minutes":30}]')
        ]
        self.record_rows.reverse()
        self.record_rows = tuple(self.record_rows)

    def cursor(self):
        return FakeAdminCursor(self)


class FakeConnectionSource:
    def __init__(self, connection: FakeAdminConnection) -> None:
        self._connection = connection

    def borrow(self):
        @contextmanager
        def _borrow():
            yield self._connection

        return _borrow()
