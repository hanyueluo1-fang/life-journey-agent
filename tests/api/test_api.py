'''FastAPI 服务端骨架的接口测试（使用假 repo，不连真实 MySQL）。'''

import logging
import asyncio
import re
import time
from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from app.api import main as api_main

from app.dates import SHANGHAI_TIMEZONE
from app.api.auth import (
    TOKEN_TTL_SECONDS,
    TokenExpiredError,
    TokenInvalidError,
    sign_token,
    verify_token,
)
from app.api.main import create_app

SECRET = 'test-secret'
OPENID = 'token-openid'


class FakeRepo:
    '''记录调用参数的假 RecordsRepo，返回与真实 repo 相同的响应形状。'''

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.month_records: dict[str, list[dict]] = {}

    def bootstrap(self, openid: str) -> dict:
        self.calls.append(('bootstrap', openid))
        return {
            'user': {'openid': openid, 'nickName': '微信用户', 'avatarUrl': ''},
            'settings': None,
        }

    def get_or_create_user(self, openid: str) -> dict:
        self.calls.append(('get_or_create_user', openid))
        return {'openid': openid, 'nickName': '微信用户', 'avatarUrl': ''}

    def upsert_record(self, openid: str, day: str, patch: dict) -> dict:
        self.calls.append(('upsert_record', openid, day, dict(patch)))
        return {'record': {'date': day, **patch}}

    def upsert_settings(self, openid: str, patch: dict) -> dict:
        self.calls.append(('upsert_settings', openid, dict(patch)))
        return {'settings': dict(patch)}

    def get_month(self, openid: str, month_key: str | None) -> dict:
        self.calls.append(('get_month', openid, month_key))
        month = _resolve_month_key(month_key)
        records = [dict(record) for record in self.month_records.get(month, [])]
        return {'settings': None, 'records': records, 'monthKey': month}

    def reset_records(self, openid: str) -> dict:
        self.calls.append(('reset_records', openid))
        return {'user': {'openid': openid}, 'settings': None, 'records': []}

    def get_all_records(self, openid: str) -> dict:
        self.calls.append(('get_all_records', openid))
        return {
            'settings': None,
            'records': [{'date': '2026-11-01', 'isPeriod': True}],
        }


def _resolve_month_key(month_key: str | None) -> str:
    '''与 RecordsRepo 相同的月份回退：非法输入一律使用当前上海月份。'''
    if isinstance(month_key, str) and re.fullmatch(r'\d{4}-\d{2}', month_key):
        if 1 <= int(month_key[5:7]) <= 12:
            return month_key
    return datetime.now(SHANGHAI_TIMEZONE).strftime('%Y-%m')


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, FakeRepo]:
    monkeypatch.setenv('API_TOKEN_SECRET', SECRET)
    repo = FakeRepo()
    client = TestClient(create_app(repo=repo, health_probe=lambda: True))
    return client, repo


def _auth(openid: str = OPENID) -> dict[str, str]:
    return {'Authorization': f'Bearer {sign_token(openid, secret=SECRET)}'}


def _query_api(
    monkeypatch: pytest.MonkeyPatch, runner
) -> tuple[TestClient, FakeRepo]:
    monkeypatch.setenv('API_TOKEN_SECRET', SECRET)
    repo = FakeRepo()
    client = TestClient(create_app(
        repo=repo, health_probe=lambda: True, query_runner=runner
    ))
    return client, repo


_INTERNAL_FIELDS = {'_id', '_openid', '_createdAt', 'createdAt', 'updatedAt'}


def _assert_no_internal_fields(payload) -> None:
    '''递归断言响应不含云函数 stripInternal 会剥掉的内部字段。'''
    if isinstance(payload, dict):
        assert _INTERNAL_FIELDS.isdisjoint(payload), payload
        for value in payload.values():
            _assert_no_internal_fields(value)
    elif isinstance(payload, list):
        for value in payload:
            _assert_no_internal_fields(value)


def test_token_sign_verify_roundtrip():
    token = sign_token(OPENID, secret=SECRET)
    assert verify_token(token, secret=SECRET) == OPENID


def test_token_tampered_signature_rejected():
    token = sign_token(OPENID, secret=SECRET)
    body, signature = token.split('.')
    tampered = f'{body}.{"A" if signature[0] != "A" else "B"}{signature[1:]}'
    with pytest.raises(TokenInvalidError):
        verify_token(tampered, secret=SECRET)


def test_token_wrong_secret_rejected():
    token = sign_token(OPENID, secret=SECRET)
    with pytest.raises(TokenInvalidError):
        verify_token(token, secret='other-secret')


def test_token_expired_rejected():
    issued_long_ago = time.time() - TOKEN_TTL_SECONDS - 10
    token = sign_token(OPENID, secret=SECRET, now=issued_long_ago)
    with pytest.raises(TokenExpiredError):
        verify_token(token, secret=SECRET)


def test_token_garbage_rejected():
    with pytest.raises(TokenInvalidError):
        verify_token('not-a-token', secret=SECRET)


def test_missing_secret_fails_at_startup(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv('API_TOKEN_SECRET', raising=False)
    with pytest.raises(RuntimeError, match='API_TOKEN_SECRET'):
        create_app(repo=FakeRepo())


def test_health(api: tuple[TestClient, FakeRepo]):
    client, _repo = api
    response = client.get('/health')
    assert response.status_code == 200
    assert response.json() == {'service': 'life-agent-api', 'mysql': True}


def test_bootstrap_ok(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    response = client.get('/bootstrap', headers=_auth())
    assert response.status_code == 200
    body = response.json()
    assert body['user']['openid'] == OPENID
    assert body['settings'] is None
    _assert_no_internal_fields(body)
    assert repo.calls == [('bootstrap', OPENID)]


def test_records_ok(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    response = client.post(
        '/records',
        json={'date': '2026-11-27', 'isPeriod': True, 'unknownField': '忽略我'},
        headers=_auth(),
    )
    assert response.status_code == 200
    assert response.json()['record']['date'] == '2026-11-27'
    name, openid, day, _patch = repo.calls[0]
    assert (name, openid, day) == ('upsert_record', OPENID, '2026-11-27')


def test_records_invalid_date(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    for bad_date in ('2026-11-27T00:00:00', '2026/11/27', '', 42, None):
        response = client.post('/records', json={'date': bad_date}, headers=_auth())
        assert response.status_code == 400, bad_date
        assert 'error' in response.json()
    assert repo.calls == []


def test_records_openid_in_body_is_ignored(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    response = client.post(
        '/records',
        json={'date': '2026-11-27', 'openid': 'evil-openid', '_openid': 'evil-openid'},
        headers=_auth(),
    )
    assert response.status_code == 200
    assert repo.calls[0][1] == OPENID


def test_settings_ok(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    response = client.post(
        '/settings', json={'avgCycleDays': 30}, headers=_auth()
    )
    assert response.status_code == 200
    assert response.json() == {'settings': {'avgCycleDays': 30}}
    assert repo.calls == [('upsert_settings', OPENID, {'avgCycleDays': 30})]


def test_settings_openid_in_body_is_ignored(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    response = client.post(
        '/settings', json={'openid': 'evil-openid'}, headers=_auth()
    )
    assert response.status_code == 200
    assert repo.calls[0][1] == OPENID


def test_query_ok(monkeypatch: pytest.MonkeyPatch):
    calls = []

    async def runner(openid: str, question: str) -> dict:
        calls.append((openid, question))
        return {'answer': '查询回答', 'steps': 2, 'elapsedMs': 0}

    client, _repo = _query_api(monkeypatch, runner)
    response = client.post(
        '/query', json={'question': '最近一次经期是什么时候？'}, headers=_auth()
    )
    assert response.status_code == 200
    body = response.json()
    assert body['answer'] == '查询回答'
    assert body['steps'] == 2
    assert isinstance(body['elapsedMs'], int)
    assert body['elapsedMs'] >= 0
    assert calls == [(OPENID, '最近一次经期是什么时候？')]


def test_query_empty_question_returns_400(monkeypatch: pytest.MonkeyPatch):
    calls = []

    async def runner(openid: str, question: str) -> dict:
        calls.append((openid, question))
        return {'answer': '', 'steps': 0, 'elapsedMs': 0}

    client, _repo = _query_api(monkeypatch, runner)
    for question in (None, '', '   ', 123):
        response = client.post('/query', json={'question': question}, headers=_auth())
        assert response.status_code == 400, question
        assert response.json() == {'error': '问题不能为空。'}
    assert calls == []


def test_query_missing_token_returns_401(monkeypatch: pytest.MonkeyPatch):
    calls = []

    async def runner(openid: str, question: str) -> dict:
        calls.append((openid, question))
        return {'answer': '', 'steps': 0, 'elapsedMs': 0}

    client, _repo = _query_api(monkeypatch, runner)
    response = client.post('/query', json={'question': '查询'})
    assert response.status_code == 401
    assert response.json() == {'error': '缺少访问令牌，请先登录。'}
    assert calls == []


def test_query_runner_error_returns_502(monkeypatch: pytest.MonkeyPatch):
    async def runner(openid: str, question: str) -> dict:
        raise RuntimeError('private model details')

    client, _repo = _query_api(monkeypatch, runner)
    response = client.post('/query', json={'question': '查询'}, headers=_auth())
    assert response.status_code == 502
    assert response.json() == {'error': '查询服务暂时不可用，请稍后重试。'}
    assert 'private model details' not in response.text


def test_query_timeout_returns_504(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(api_main, '_QUERY_TIMEOUT_SECONDS', 0.01)

    async def runner(openid: str, question: str) -> dict:
        await asyncio.sleep(1)
        return {'answer': '', 'steps': 0, 'elapsedMs': 0}

    client, _repo = _query_api(monkeypatch, runner)
    response = client.post('/query', json={'question': '查询'}, headers=_auth())
    assert response.status_code == 504
    assert response.json() == {'error': '查询超时，请稍后重试。'}


def test_query_openid_in_body_is_ignored(monkeypatch: pytest.MonkeyPatch):
    calls = []

    async def runner(openid: str, question: str) -> dict:
        calls.append((openid, question))
        return {'answer': '查询回答', 'steps': 1, 'elapsedMs': 0}

    client, _repo = _query_api(monkeypatch, runner)
    response = client.post(
        '/query',
        json={'question': '查询', 'openid': 'evil-openid', '_openid': 'evil-openid'},
        headers=_auth(),
    )
    assert response.status_code == 200
    assert calls[0][0] == OPENID


def test_missing_token_returns_401(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    for method, path in (
        ('GET', '/bootstrap'), ('POST', '/records'), ('POST', '/settings'),
        ('GET', '/records'), ('POST', '/records/reset'), ('GET', '/insights'),
    ):
        response = client.request(method, path, json={})
        assert response.status_code == 401, path
        assert 'error' in response.json()
    assert repo.calls == []


def test_invalid_token_returns_401(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    headers = {'Authorization': 'Bearer garbage-token'}
    assert client.get('/bootstrap', headers=headers).status_code == 401
    wrong_secret = {'Authorization': f'Bearer {sign_token(OPENID, secret="x")}'}
    assert client.get('/bootstrap', headers=wrong_secret).status_code == 401
    expired = {
        'Authorization': 'Bearer '
        + sign_token(OPENID, secret=SECRET, now=time.time() - TOKEN_TTL_SECONDS - 10)
    }
    assert client.get('/bootstrap', headers=expired).status_code == 401
    assert repo.calls == []


WX_APPID = 'wx-test-appid'
WX_APPSECRET = 'wx-test-secret-value'
WX_CODE = 'wx-login-code-value'
WX_OPENID = 'wx-login-openid'
WX_SESSION_KEY = 'wx-session-key-value'
WX_URL = 'https://api.weixin.qq.com/sns/jscode2session'


def _enable_wx_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('WX_APPID', WX_APPID)
    monkeypatch.setenv('WX_APPSECRET', WX_APPSECRET)


def _patch_wx_get(monkeypatch: pytest.MonkeyPatch, handler) -> list[dict]:
    '''用假 httpx.get 替换真实微信请求，并记录调用参数。'''
    calls: list[dict] = []

    def fake_get(url, params=None, timeout=None):
        calls.append({'url': url, 'params': dict(params or {}), 'timeout': timeout})
        return handler()

    monkeypatch.setattr('app.api.main.httpx.get', fake_get)
    return calls


def test_login_success(api: tuple[TestClient, FakeRepo], monkeypatch: pytest.MonkeyPatch):
    client, repo = api
    _enable_wx_config(monkeypatch)
    calls = _patch_wx_get(monkeypatch, lambda: httpx.Response(
        200, json={'openid': WX_OPENID, 'session_key': WX_SESSION_KEY}
    ))

    response = client.post('/login', json={'code': WX_CODE})

    assert response.status_code == 200
    body = response.json()
    assert body['openid'] == WX_OPENID
    assert body['user'] == {
        'openid': WX_OPENID, 'nickName': '微信用户', 'avatarUrl': '',
    }
    assert verify_token(body['token'], secret=SECRET) == WX_OPENID
    assert WX_SESSION_KEY not in response.text
    assert repo.calls == [('get_or_create_user', WX_OPENID)]
    assert calls == [{
        'url': WX_URL,
        'params': {
            'appid': WX_APPID,
            'secret': WX_APPSECRET,
            'js_code': WX_CODE,
            'grant_type': 'authorization_code',
        },
        'timeout': 10,
    }]


def test_login_missing_code_returns_400(
    api: tuple[TestClient, FakeRepo], monkeypatch: pytest.MonkeyPatch
):
    client, repo = api
    _enable_wx_config(monkeypatch)
    calls = _patch_wx_get(monkeypatch, lambda: httpx.Response(200, json={}))
    for payload in ({}, {'code': ''}, {'code': '   '}, {'code': 123}, {'code': None}):
        response = client.post('/login', json=payload)
        assert response.status_code == 400, payload
        assert response.json() == {'error': '缺少微信登录 code。'}
    assert calls == []
    assert repo.calls == []


def test_login_expired_or_used_code_returns_401(
    api: tuple[TestClient, FakeRepo], monkeypatch: pytest.MonkeyPatch
):
    client, repo = api
    _enable_wx_config(monkeypatch)
    for errcode in (40029, 40163):
        _patch_wx_get(monkeypatch, lambda code=errcode: httpx.Response(
            200, json={'errcode': code, 'errmsg': 'invalid code'}
        ))
        response = client.post('/login', json={'code': WX_CODE})
        assert response.status_code == 401, errcode
        assert response.json() == {'error': '登录凭证已失效，请重新登录。'}
    assert repo.calls == []


def test_login_bad_appid_or_secret_returns_500(
    api: tuple[TestClient, FakeRepo], monkeypatch: pytest.MonkeyPatch
):
    client, repo = api
    _enable_wx_config(monkeypatch)
    for errcode in (40125, 40013):
        _patch_wx_get(monkeypatch, lambda code=errcode: httpx.Response(
            200, json={'errcode': code, 'errmsg': 'invalid credential'}
        ))
        response = client.post('/login', json={'code': WX_CODE})
        assert response.status_code == 500, errcode
        assert response.json() == {'error': '微信登录配置有误，请联系管理员。'}
    assert repo.calls == []


def test_login_unknown_errcode_returns_502(
    api: tuple[TestClient, FakeRepo], monkeypatch: pytest.MonkeyPatch
):
    client, repo = api
    _enable_wx_config(monkeypatch)
    _patch_wx_get(monkeypatch, lambda: httpx.Response(
        200, json={'errcode': 40226, 'errmsg': 'risky user'}
    ))
    response = client.post('/login', json={'code': WX_CODE})
    assert response.status_code == 502
    assert response.json() == {'error': '微信登录服务暂时不可用，请稍后重试。'}
    assert repo.calls == []


def test_login_network_error_returns_502(
    api: tuple[TestClient, FakeRepo], monkeypatch: pytest.MonkeyPatch
):
    client, repo = api
    _enable_wx_config(monkeypatch)

    def raise_timeout():
        raise httpx.ConnectTimeout('private details')

    _patch_wx_get(monkeypatch, raise_timeout)
    response = client.post('/login', json={'code': WX_CODE})
    assert response.status_code == 502
    assert response.json() == {'error': '微信登录服务暂时不可用，请稍后重试。'}
    assert 'private details' not in response.text
    assert repo.calls == []


def test_login_missing_config_returns_500(
    api: tuple[TestClient, FakeRepo], monkeypatch: pytest.MonkeyPatch
):
    client, repo = api
    monkeypatch.delenv('WX_APPID', raising=False)
    monkeypatch.delenv('WX_APPSECRET', raising=False)
    calls = _patch_wx_get(monkeypatch, lambda: httpx.Response(
        200, json={'openid': WX_OPENID}
    ))
    response = client.post('/login', json={'code': WX_CODE})
    assert response.status_code == 500
    assert response.json() == {'error': '服务端缺少微信登录配置。'}
    assert calls == []
    assert repo.calls == []


def test_login_logs_never_contain_sensitive_values(
    api: tuple[TestClient, FakeRepo], monkeypatch: pytest.MonkeyPatch, caplog
):
    client, _repo = api
    _enable_wx_config(monkeypatch)

    def raise_timeout():
        raise httpx.ConnectTimeout('private details')

    scenarios = [
        lambda: httpx.Response(
            200, json={'openid': WX_OPENID, 'session_key': WX_SESSION_KEY}
        ),
        lambda: httpx.Response(200, json={'errcode': 40029, 'errmsg': 'invalid code'}),
        raise_timeout,
    ]
    with caplog.at_level(logging.INFO):
        for scenario in scenarios:
            _patch_wx_get(monkeypatch, scenario)
            client.post('/login', json={'code': WX_CODE})
    for sensitive in (WX_CODE, WX_APPSECRET, WX_SESSION_KEY, 'private details'):
        assert sensitive not in caplog.text


def test_records_month_ok(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    repo.month_records['2026-10'] = [{'date': '2026-10-05', 'isPeriod': True}]
    response = client.get('/records', params={'month': '2026-10'}, headers=_auth())
    assert response.status_code == 200
    assert response.json() == {
        'settings': None,
        'records': [{'date': '2026-10-05', 'isPeriod': True}],
        'monthKey': '2026-10',
    }
    _assert_no_internal_fields(response.json())
    assert repo.calls == [('get_month', OPENID, '2026-10')]


def test_records_month_falls_back_to_current_shanghai_month(
    api: tuple[TestClient, FakeRepo],
):
    client, repo = api
    expected = datetime.now(SHANGHAI_TIMEZONE).strftime('%Y-%m')
    for params in (
        {}, {'month': ''}, {'month': '2026/11'},
        {'month': '2026-13'}, {'month': 'not-a-month'},
    ):
        response = client.get('/records', params=params, headers=_auth())
        assert response.status_code == 200, params
        assert response.json()['monthKey'] == expected, params


def test_records_month_empty_result(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    response = client.get('/records', params={'month': '2020-01'}, headers=_auth())
    assert response.status_code == 200
    assert response.json() == {
        'settings': None, 'records': [], 'monthKey': '2020-01',
    }


def test_reset_records_matches_cloud_function_shape(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    response = client.post('/records/reset', headers=_auth())
    assert response.status_code == 200
    assert response.json() == {
        'user': {'openid': OPENID}, 'settings': None, 'records': [],
    }
    assert repo.calls == [('reset_records', OPENID)]


def test_insights_ok_without_summary(api: tuple[TestClient, FakeRepo]):
    client, repo = api
    response = client.get('/insights', headers=_auth())
    assert response.status_code == 200
    body = response.json()
    assert body == {
        'settings': None,
        'records': [{'date': '2026-11-01', 'isPeriod': True}],
    }
    assert 'summary' not in body
    _assert_no_internal_fields(body)
    assert repo.calls == [('get_all_records', OPENID)]


def test_docs_disabled_by_default(api: tuple[TestClient, FakeRepo]):
    client, _repo = api
    for path in ('/docs', '/redoc', '/openapi.json'):
        assert client.get(path).status_code == 404, path


def test_docs_enabled_by_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv('API_TOKEN_SECRET', SECRET)
    monkeypatch.setenv('API_ENABLE_DOCS', '1')
    client = TestClient(create_app(repo=FakeRepo(), health_probe=lambda: True))
    for path in ('/docs', '/redoc', '/openapi.json'):
        assert client.get(path).status_code == 200, path
