'''聊天接口测试：额度、限流、管理员、自带 Key 与错误映射。'''

from __future__ import annotations

import base64
import json
import os
from collections import deque
from pathlib import Path
from uuid import uuid4

import httpx
import pymysql
import pytest
from fastapi.testclient import TestClient

from app.adapters.mysql_pool import MySQLPool
from app.adapters.chat_repo import ChatRepo
from app.agent.llm_client import ModelTurn
from app.api import main as api_main
from app.api import query_service
from app.api import chat_service
from app.api.auth import ApiError, sign_token
from app.api.main import create_app
from app.config import Settings


SECRET = 'chat-api-test-secret'
CHAT_KEY_SECRET = base64.urlsafe_b64encode(bytes(range(32))).decode('ascii')


class StubRecordsRepo:
    pass


class FakeChatRepo:
    def __init__(self) -> None:
        self.key: dict[str, str] | None = None
        self.used = 0
        self.limit = 5
        self.logs: list[tuple] = []
        self.saved_keys: list[tuple[str, str, str]] = []
        self.deleted_keys: list[str] = []

    def get_key(self, openid: str) -> dict[str, str] | None:
        return self.key

    def quota_status(self, openid: str, period: str) -> dict[str, int]:
        return {
            'used': self.used,
            'limit': self.limit,
            'remaining': max(0, self.limit - self.used),
        }

    def try_consume(self, openid: str, period: str, limit: int = 5) -> bool:
        if self.used < self.limit:
            self.used += 1
            return True
        return False

    def refund(self, openid: str, period: str) -> None:
        self.used = max(0, self.used - 1)

    def save_key(self, openid: str, provider: str, api_key: str) -> None:
        self.saved_keys.append((openid, provider, api_key))
        self.key = {'provider': provider, 'apiKey': api_key}

    def delete_key(self, openid: str) -> None:
        self.deleted_keys.append(openid)
        self.key = None

    def log_call(
        self,
        openid: str,
        question: str,
        answer: str,
        source: str,
        account_type: str,
        tokens: int | None = None,
    ) -> None:
        self.logs.append((openid, question, answer, source, account_type, tokens))


class FakeChatKeyCursor:
    def __init__(self, row: tuple[str, str]) -> None:
        self.row = row

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query: str, params: object = None) -> None:
        return None

    def fetchone(self) -> tuple[str, str]:
        return self.row


class FakeChatKeyConnection:
    def __init__(self, row: tuple[str, str]) -> None:
        self.row = row

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def cursor(self) -> FakeChatKeyCursor:
        return FakeChatKeyCursor(self.row)


class FakeChatKeyConnectionSource:
    def __init__(self, row: tuple[str, str]) -> None:
        self.row = row

    def borrow(self) -> FakeChatKeyConnection:
        return FakeChatKeyConnection(self.row)


class FakeRunner:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, object | None]] = []
        self.histories: list[list[dict[str, str]] | None] = []
        self.fail = False
        self.answer = '聊天回答'
        self.tokens: int | None = None

    async def __call__(
        self,
        openid: str,
        question: str,
        *,
        connection_source: object | None = None,
        llm_override: object | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> dict:
        self.calls.append((openid, question, llm_override))
        self.histories.append(history)
        if self.fail:
            raise RuntimeError('model_unavailable')
        return {
            'answer': self.answer,
            'source': '测试来源',
            'steps': 2,
            'elapsedMs': 1,
            'tokens': self.tokens,
        }


@pytest.fixture
def chat_api(monkeypatch: pytest.MonkeyPatch):
    openid = f'chat-{uuid4().hex}'
    monkeypatch.setenv('API_TOKEN_SECRET', SECRET)
    monkeypatch.setenv('CHAT_KEY_SECRET', CHAT_KEY_SECRET)
    monkeypatch.setenv('LLM_BASE_URL', 'https://example.test/v1')
    monkeypatch.setenv('LLM_MODEL', 'test-model')
    monkeypatch.setenv('LLM_API_KEY', 'server-key')
    monkeypatch.setenv('ADMIN_OPENIDS', '')
    repo = FakeChatRepo()
    runner = FakeRunner()
    monkeypatch.setattr(api_main, 'ChatRepo', lambda pool: repo)
    monkeypatch.setattr(chat_service, 'ChatRepo', lambda pool: repo)
    monkeypatch.setattr(chat_service, 'run_query', runner)
    client = TestClient(
        create_app(repo=StubRecordsRepo(), health_probe=lambda: True)
    )
    return client, repo, runner, openid


def _auth(openid: str) -> dict[str, str]:
    return {'Authorization': f'Bearer {sign_token(openid, secret=SECRET)}'}


def test_chat_ok_consumes_once_and_logs(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, runner, openid = chat_api

    response = client.post('/chat', json={'question': '最近运动？'}, headers=_auth(openid))

    assert response.status_code == 200
    body = response.json()
    assert body['answer'] == '聊天回答'
    assert body['images'] == []
    assert body['source'] == '测试来源'
    assert body['accountType'] == 'normal'
    assert body['quota'] == {
        'used': 1, 'limit': 5, 'remaining': 4, 'quotaMode': 'quota'
    }
    assert repo.used == 1
    assert repo.logs == [(openid, '最近运动？', '聊天回答', '测试来源', 'normal', 0)]
    assert runner.calls == [(openid, '最近运动？', None)]
    assert runner.histories == [None]


def test_chat_logs_real_token_usage(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, runner, openid = chat_api
    runner.tokens = 246

    response = client.post('/chat', json={'question': '最近运动？'}, headers=_auth(openid))

    assert response.status_code == 200
    assert repo.logs[0][5] == 246


def test_chat_logs_zero_tokens_when_usage_missing(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, runner, openid = chat_api
    runner.tokens = None

    response = client.post('/chat', json={'question': '最近运动？'}, headers=_auth(openid))

    assert response.status_code == 200
    assert repo.logs[0][5] == 0


def test_chat_history_is_normalized_and_forwarded(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, runner, openid = chat_api
    history = [
        {"role": "user", "content": "被截掉的第一条", "openid": "injected-openid"},
        *[
            {
                "role": "assistant" if index % 2 else "user",
                "content": "长" * 1001 if index == 1 else f"消息{index}",
                "openid": "injected-openid",
            }
            for index in range(1, 21)
        ],
    ]

    response = client.post(
        '/chat', json={'question': '那下次大概什么时候', 'history': history}, headers=_auth(openid)
    )

    assert response.status_code == 200
    forwarded = runner.histories[0]
    assert len(forwarded) == 20
    assert forwarded[0]["content"] == "长" * 1000
    assert forwarded[1]["content"] == "消息2"
    assert all(set(item) == {"role", "content"} for item in forwarded)
    assert repo.used == 1
    assert repo.logs[0][1] == '那下次大概什么时候'


def test_chat_extracts_and_removes_two_image_urls(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, runner, openid = chat_api
    runner.answer = (
        '看到两张照片：\n'
        'https://mmbiz.qpic.cn/sz_mmbiz_jpg/first/640?wx_fmt=jpeg\n'
        'https://example.com/images/second.jpg\n'
    )

    response = client.post('/chat', json={'question': '照片'}, headers=_auth(openid))

    assert response.status_code == 200
    body = response.json()
    assert body['images'] == [
        'https://mmbiz.qpic.cn/sz_mmbiz_jpg/first/640?wx_fmt=jpeg',
        'https://example.com/images/second.jpg',
    ]
    assert body['answer'] == '看到两张照片：'
    assert 'http' not in body['answer']
    assert repo.logs[0][2] == '看到两张照片：'


def test_chat_removes_ordered_list_markers_left_by_image_urls(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, _repo, runner, openid = chat_api
    first_url = 'https://mmbiz.qpic.cn/mmbiz_jpg/first/640?wx_fmt=jpeg'
    second_url = 'https://mmbiz.qpic.cn/mmbiz_jpg/second/640?wx_fmt=jpeg'
    runner.answer = (
        '**《文章标题》**\n'
        f'1. {first_url}\n'
        f'2. {second_url}\n'
    )

    response = client.post('/chat', json={'question': '照片'}, headers=_auth(openid))

    assert response.status_code == 200
    body = response.json()
    assert body['images'] == [first_url, second_url]
    assert body['answer'] == '**《文章标题》**'
    assert 'http' not in body['answer']
    assert '1.' not in body['answer']
    assert '2.' not in body['answer']


def test_chat_keeps_ordered_list_items_with_remaining_text(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, _repo, runner, openid = chat_api
    image_url = 'https://mmbiz.qpic.cn/mmbiz_jpg/photo/640?wx_fmt=jpeg'
    runner.answer = f'1. 第一张：{image_url}\n2. 说明文字'

    response = client.post('/chat', json={'question': '照片'}, headers=_auth(openid))

    assert response.status_code == 200
    body = response.json()
    assert body['images'] == [image_url]
    assert body['answer'] == '1. 第一张：\n2. 说明文字'


def test_chat_keeps_plain_answer_when_no_url(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, _repo, runner, openid = chat_api
    runner.answer = '普通回答\n第二行'

    response = client.post('/chat', json={'question': '问'}, headers=_auth(openid))

    assert response.status_code == 200
    body = response.json()
    assert body['answer'] == '普通回答\n第二行'
    assert body['images'] == []


def test_chat_image_url_before_chinese_punctuation(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, _repo, runner, openid = chat_api
    image_url = 'https://mmbiz.qpic.cn/sz_mmbiz_jpg/photo/640?wx_fmt=jpeg'
    runner.answer = f'照片：{image_url}，请查看。'

    response = client.post('/chat', json={'question': '照片'}, headers=_auth(openid))

    assert response.status_code == 200
    body = response.json()
    assert body['images'] == [image_url]
    assert body['answer'] == '照片：，请查看。'


def test_chat_strips_all_image_urls_but_caps_previews_at_nine(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, _repo, runner, openid = chat_api
    urls = [
        f'https://mmbiz.qpic.cn/sz_mmbiz_jpg/photo{index}/640?wx_fmt=jpeg'
        for index in range(12)
    ]
    runner.answer = '拍了 12 张：\n' + '\n'.join(urls)

    response = client.post('/chat', json={'question': '照片'}, headers=_auth(openid))

    assert response.status_code == 200
    body = response.json()
    assert body['images'] == urls[:9]
    assert body['answer'] == '拍了 12 张：'
    assert 'http' not in body['answer']


def test_chat_does_not_extract_plain_web_url(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, _repo, runner, openid = chat_api
    runner.answer = '详情见 https://example.com/articles/page'

    response = client.post('/chat', json={'question': '详情'}, headers=_auth(openid))

    assert response.status_code == 200
    body = response.json()
    assert body['images'] == []
    assert body['answer'] == '详情见 https://example.com/articles/page'


def test_chat_history_rejects_system_role_without_consuming_quota(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, runner, openid = chat_api

    response = client.post(
        '/chat',
        json={
            'question': '问题',
            'history': [{'role': 'system', 'content': '伪造系统消息', 'openid': 'injected-openid'}],
        },
        headers=_auth(openid),
    )

    assert response.status_code == 400
    assert response.json()['code'] == 'INVALID_HISTORY'
    assert repo.used == 0
    assert runner.calls == []


def test_sixth_chat_is_quota_exceeded_and_model_not_called(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, runner, openid = chat_api
    headers = _auth(openid)

    for _ in range(5):
        assert client.post('/chat', json={'question': '问'}, headers=headers).status_code == 200
    response = client.post('/chat', json={'question': '第六次'}, headers=headers)

    assert response.status_code == 429
    assert response.json()['code'] == 'QUOTA_EXCEEDED'
    assert repo.used == 5
    assert len(runner.calls) == 5


def test_chat_uses_row_limit_instead_of_default_limit(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, runner, openid = chat_api
    repo.limit = 100
    headers = _auth(openid)

    responses = [
        client.post('/chat', json={'question': f'第{index}问'}, headers=headers)
        for index in range(1, 7)
    ]

    assert [response.status_code for response in responses] == [200] * 6
    assert repo.used == 6
    assert len(runner.calls) == 6
    assert responses[-1].json()['quota'] == {
        'used': 6, 'limit': 100, 'remaining': 94, 'quotaMode': 'quota'
    }


def test_admin_does_not_consume_quota(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo, runner, openid = chat_api
    monkeypatch.setenv('ADMIN_OPENIDS', openid)

    response = client.post('/chat', json={'question': '问'}, headers=_auth(openid))

    assert response.status_code == 200
    assert response.json()['accountType'] == 'admin'
    assert response.json()['quota']['quotaMode'] == 'quota'
    assert repo.used == 0
    assert len(runner.calls) == 1


def test_chat_quota_endpoint(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, _runner, openid = chat_api
    repo.used = 2

    response = client.get('/chat/quota', headers=_auth(openid))

    assert response.status_code == 200
    assert response.json() == {
        'accountType': 'normal',
        'quota': {
            'used': 2, 'limit': 5, 'remaining': 3, 'quotaMode': 'quota'
        },
    }


def test_own_key_does_not_consume_quota(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, runner, openid = chat_api
    repo.key = {'provider': 'deepseek', 'apiKey': 'user-key'}

    response = client.post('/chat', json={'question': '问'}, headers=_auth(openid))

    assert response.status_code == 200
    body = response.json()
    assert body['quota']['quotaMode'] == 'ownkey'
    assert repo.used == 0
    assert runner.calls[0][2] is not None


def test_chat_key_full_path_from_quota_to_ownkey_and_back(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo, runner, openid = chat_api
    headers = _auth(openid)

    for index in range(5):
        response = client.post(
            '/chat', json={'question': f'第{index + 1}问'}, headers=headers
        )
        assert response.status_code == 200
        assert response.json()['quota']['used'] == index + 1

    quota_exceeded = client.post(
        '/chat', json={'question': '第6问'}, headers=headers
    )
    assert quota_exceeded.status_code == 429
    assert quota_exceeded.json()['code'] == 'QUOTA_EXCEEDED'
    assert repo.used == 5
    assert len(runner.calls) == 5

    async def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={'choices': []})

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        chat_service.httpx,
        'AsyncClient',
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handle), **kwargs
        ),
    )

    save_key = client.post(
        '/chat/key',
        json={'provider': 'deepseek', 'apiKey': 'valid-key'},
        headers=headers,
    )
    assert save_key.status_code == 200
    assert save_key.json() == {'ok': True, 'quotaMode': 'ownkey'}

    ownkey_chat = client.post(
        '/chat', json={'question': '用自己的 Key 问'}, headers=headers
    )
    assert ownkey_chat.status_code == 200
    assert ownkey_chat.json()['quota'] == {
        'used': 5, 'limit': 5, 'remaining': 0, 'quotaMode': 'ownkey'
    }
    assert repo.used == 5
    assert len(runner.calls) == 6

    delete_key = client.delete('/chat/key', headers=headers)
    assert delete_key.status_code == 200
    assert delete_key.json() == {'ok': True, 'quotaMode': 'quota'}
    assert repo.deleted_keys == [openid]
    assert repo.key is None

    quota = client.get('/chat/quota', headers=headers)
    assert quota.status_code == 200
    assert quota.json()['quota']['quotaMode'] == 'quota'
    assert repo.used == 5


def test_model_error_refunds_each_consumption(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, runner, openid = chat_api
    runner.fail = True
    headers = _auth(openid)

    responses = [client.post('/chat', json={'question': '问'}, headers=headers) for _ in range(5)]

    assert [response.status_code for response in responses] == [502] * 5
    assert {response.json()['code'] for response in responses} == {'LLM_UNAVAILABLE'}
    assert repo.used == 0
    assert repo.quota_status(openid, '2026-12')['remaining'] == 5
    assert len(runner.calls) == 5


def test_eleventh_chat_is_rate_limited(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo, runner, openid = chat_api
    monkeypatch.setenv('ADMIN_OPENIDS', openid)
    headers = _auth(openid)

    for _ in range(10):
        assert client.post('/chat', json={'question': '问'}, headers=headers).status_code == 200
    response = client.post('/chat', json={'question': '第十一次'}, headers=headers)

    assert response.status_code == 429
    assert response.json()['code'] == 'RATE_LIMITED'
    assert repo.used == 0
    assert len(runner.calls) == 10


def test_rate_limit_map_is_cleared_after_all_calls_expire(
    monkeypatch: pytest.MonkeyPatch,
):
    now = 1000.0
    monkeypatch.setattr(chat_service, 'monotonic', lambda: now)
    monkeypatch.setattr(chat_service, '_RATE_LIMIT', 0)
    chat_service._RATE_CALLS.clear()
    chat_service._RATE_CALLS['expired-user'] = deque(
        [now - chat_service._RATE_WINDOW_SECONDS]
    )

    with pytest.raises(ApiError):
        chat_service._consume_rate_limit('expired-user')

    assert chat_service._RATE_CALLS == {}


def test_chat_with_undecryptable_key_returns_invalid_api_key(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, _repo, _runner, openid = chat_api
    repo = ChatRepo(FakeChatKeyConnectionSource(('deepseek', 'not-base64')))
    monkeypatch.setattr(chat_service, 'ChatRepo', lambda pool: repo)

    response = client.post('/chat', json={'question': '问'}, headers=_auth(openid))

    assert response.status_code == 400
    assert response.json()['code'] == 'INVALID_API_KEY'


def test_save_key_without_chat_secret_returns_chat_disabled(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo, _runner, openid = chat_api
    monkeypatch.delenv('CHAT_KEY_SECRET', raising=False)

    response = client.post(
        '/chat/key', json={'provider': 'deepseek', 'apiKey': 'key'}, headers=_auth(openid)
    )

    assert response.status_code == 503
    assert response.json()['code'] == 'CHAT_DISABLED'
    assert repo.saved_keys == []


def test_save_key_rejects_unknown_provider(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
):
    client, repo, _runner, openid = chat_api

    response = client.post(
        '/chat/key', json={'provider': 'unknown', 'apiKey': 'key'}, headers=_auth(openid)
    )

    assert response.status_code == 400
    assert response.json()['code'] == 'INVALID_PROVIDER'
    assert repo.saved_keys == []


def test_save_key_rejects_non_ascii_key_without_network_and_save(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo, _runner, openid = chat_api

    def fail_async_client(**kwargs):
        raise AssertionError('非 ASCII Key 不应发起网络验证')

    monkeypatch.setattr(chat_service.httpx, 'AsyncClient', fail_async_client)

    response = client.post(
        '/chat/key',
        json={'provider': 'deepseek', 'apiKey': 'sk-明显无效的key'},
        headers=_auth(openid),
    )

    assert response.status_code == 400
    assert response.json() == {
        'error': '这个 API Key 无效，请检查后再保存。',
        'code': 'INVALID_API_KEY',
    }
    assert repo.saved_keys == []
    assert repo.key is None


def test_save_key_strips_surrounding_whitespace_before_validation_and_save(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo, _runner, openid = chat_api
    authorizations = []

    async def handle(request: httpx.Request) -> httpx.Response:
        authorizations.append(request.headers['Authorization'])
        return httpx.Response(200, json={'choices': []})

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        chat_service.httpx,
        'AsyncClient',
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handle), **kwargs
        ),
    )

    response = client.post(
        '/chat/key',
        json={'provider': 'deepseek', 'apiKey': '\r\n valid-key \n'},
        headers=_auth(openid),
    )

    assert response.status_code == 200
    assert authorizations == ['Bearer valid-key']
    assert repo.saved_keys == [(openid, 'deepseek', 'valid-key')]
    assert repo.key == {'provider': 'deepseek', 'apiKey': 'valid-key'}


def test_save_key_rejects_invalid_provider_key_and_does_not_save(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo, _runner, openid = chat_api

    async def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={'error': {'type': 'authentication_error', 'message': 'bad key'}},
        )

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        chat_service.httpx,
        'AsyncClient',
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handle), **kwargs
        ),
    )

    response = client.post(
        '/chat/key',
        json={'provider': 'deepseek', 'apiKey': 'invalid-key'},
        headers=_auth(openid),
    )

    assert response.status_code == 400
    assert response.json() == {
        'error': '这个 API Key 无效，请检查后再保存。',
        'code': 'INVALID_API_KEY',
    }
    assert repo.saved_keys == []
    assert repo.key is None


def test_save_key_validates_provider_and_saves(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo, _runner, openid = chat_api

    async def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={'choices': []})

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        chat_service.httpx,
        'AsyncClient',
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handle), **kwargs
        ),
    )

    response = client.post(
        '/chat/key',
        json={'provider': 'deepseek', 'apiKey': 'valid-key'},
        headers=_auth(openid),
    )

    assert response.status_code == 200
    assert response.json() == {'ok': True, 'quotaMode': 'ownkey'}
    assert repo.saved_keys == [(openid, 'deepseek', 'valid-key')]
    assert repo.key == {'provider': 'deepseek', 'apiKey': 'valid-key'}


def test_delete_chat_key_returns_to_quota_and_consumes_again(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo, runner, openid = chat_api
    headers = _auth(openid)

    async def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={'choices': []})

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        chat_service.httpx,
        'AsyncClient',
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handle), **kwargs
        ),
    )

    save_key = client.post(
        '/chat/key',
        json={'provider': 'deepseek', 'apiKey': 'valid-key'},
        headers=headers,
    )
    assert save_key.status_code == 200
    assert save_key.json() == {'ok': True, 'quotaMode': 'ownkey'}

    delete_key = client.delete('/chat/key', headers=headers)
    assert delete_key.status_code == 200
    assert delete_key.json() == {'ok': True, 'quotaMode': 'quota'}
    assert repo.deleted_keys == [openid]

    quota = client.get('/chat/quota', headers=headers)
    assert quota.status_code == 200
    assert quota.json()['quota']['quotaMode'] == 'quota'

    chat = client.post('/chat', json={'question': '问'}, headers=headers)
    assert chat.status_code == 200
    assert chat.json()['quota']['quotaMode'] == 'quota'
    assert repo.used == 1
    assert len(runner.calls) == 1


def test_save_key_kimi_validation_omits_sampling_parameters(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo, _runner, openid = chat_api
    monkeypatch.setenv('LLM_TEMPERATURE', '0.25')
    monkeypatch.setenv('LLM_TOP_P', '0.7')
    payloads = []

    async def handle(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json={'choices': []})

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        chat_service.httpx,
        'AsyncClient',
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handle), **kwargs
        ),
    )

    response = client.post(
        '/chat/key',
        json={'provider': 'kimi', 'apiKey': 'user-key'},
        headers=_auth(openid),
    )

    assert response.status_code == 200
    assert payloads == [{
        'model': 'kimi-for-coding',
        'messages': [{'role': 'user', 'content': 'ping'}],
        'max_tokens': 16,
    }]
    assert repo.saved_keys == [(openid, 'kimi', 'user-key')]


def test_own_key_provider_configuration():
    assert chat_service._PROVIDERS['kimi'] == (
        'https://api.kimi.com/coding/v1',
        'kimi-for-coding',
    )
    assert chat_service._PROVIDERS['glm'] == (
        'https://open.bigmodel.cn/api/paas/v4',
        'glm-4.6',
    )
    assert chat_service.supported_providers() == frozenset(
        {'deepseek', 'kimi', 'glm'}
    )


@pytest.mark.parametrize('provider', ['kimi', 'deepseek', 'glm'])
async def test_own_key_sampling_payload_matches_provider(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
):
    _client, repo, _runner, openid = chat_api
    repo.key = {'provider': provider, 'apiKey': 'user-key'}
    monkeypatch.setenv('LLM_TEMPERATURE', '0.25')
    monkeypatch.setenv('LLM_TOP_P', '0.7')
    payloads = []

    async def handle(request):
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json={
            'choices': [{
                'message': {'role': 'assistant', 'content': '回答'},
                'finish_reason': 'stop',
            }],
        })

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        chat_service.httpx,
        'AsyncClient',
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handle), **kwargs
        ),
    )

    async def capture_run_query(
        _openid: str,
        _question: str,
        *,
        connection_source: object | None = None,
        llm_override: object | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> dict:
        tools = [{'type': 'function', 'function': {'name': 'noop'}}]
        await llm_override.chat([], tools)
        return {
            'answer': '回答',
            'source': '测试来源',
            'steps': 1,
            'elapsedMs': 1,
            'tokens': None,
        }

    monkeypatch.setattr(chat_service, 'run_query', capture_run_query)

    await chat_service.chat(openid, '问', pool=object(), settings=Settings.from_env())

    assert payloads[0]['tools'] == [{'type': 'function', 'function': {'name': 'noop'}}]
    assert payloads[0]['tool_choice'] == 'auto'
    if provider == 'kimi':
        assert 'temperature' not in payloads[0]
        assert 'top_p' not in payloads[0]
    else:
        assert payloads[0]['temperature'] == 0.25
        assert payloads[0]['top_p'] == 0.7


def test_own_key_chat_maps_provider_401_without_quota_refund(
    chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str],
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo, _runner, openid = chat_api
    headers = _auth(openid)
    statuses = [200, 401]

    async def handle(_request: httpx.Request) -> httpx.Response:
        status = statuses.pop(0)
        return httpx.Response(status, json={'error': 'invalid api key'})

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        chat_service.httpx,
        'AsyncClient',
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handle), **kwargs
        ),
    )

    async def capture_run_query(
        _openid: str,
        _question: str,
        *,
        connection_source: object | None = None,
        llm_override: object | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> dict:
        tools = [{'type': 'function', 'function': {'name': 'noop'}}]
        await llm_override.chat([], tools)

    monkeypatch.setattr(chat_service, 'run_query', capture_run_query)

    save_key = client.post(
        '/chat/key',
        json={'provider': 'deepseek', 'apiKey': 'user-key'},
        headers=headers,
    )
    assert save_key.status_code == 200
    assert repo.key == {'provider': 'deepseek', 'apiKey': 'user-key'}

    response = client.post('/chat', json={'question': '问'}, headers=headers)

    assert response.status_code == 400
    assert response.json() == {
        'error': '你的 API Key 无效，请重新配置。',
        'code': 'INVALID_API_KEY',
    }
    assert repo.used == 0


def test_chat_without_token_is_unauthorized(chat_api: tuple[TestClient, FakeChatRepo, FakeRunner, str]):
    client, _repo, runner, _openid = chat_api

    response = client.post('/chat', json={'question': '问'})

    assert response.status_code == 401
    assert runner.calls == []


@pytest.fixture
def real_chat_database(monkeypatch: pytest.MonkeyPatch):
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[2] / '.env')
    # 口令只从环境变量读取：本地 .env 提供，CI 无口令时跳过真库用例
    password = os.getenv('MYSQL_PASSWORD', '').strip()
    if not password:
        pytest.skip('MYSQL_PASSWORD 未配置，跳过真库用例')
    config = {
        'host': os.getenv('MYSQL_HOST', '127.0.0.1'),
        'port': int(os.getenv('MYSQL_PORT', '3307')),
        'user': os.getenv('MYSQL_USER', 'root'),
        'password': password,
    }
    connection = pymysql.connect(**config)
    database = f'life_agent_chat_{uuid4().hex[:12]}'
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE DATABASE {database}')
            cursor.execute(f'USE {database}')
            sql_dir = Path(__file__).resolve().parents[2] / 'sql'
            for filename in ('chat_quota.sql', 'chat_api_key.sql', 'chat_log.sql'):
                cursor.execute((sql_dir / filename).read_text(encoding='utf-8'))
        monkeypatch.setenv('MYSQL_DATABASE', database)
        yield database
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f'DROP DATABASE IF EXISTS {database}')
        connection.close()


async def test_chat_quota_refund_and_log_with_real_mysql(
    real_chat_database: str,
    monkeypatch: pytest.MonkeyPatch,
):
    class FakeLLM:
        def __init__(self, http, **kwargs):
            self.kwargs = kwargs

        async def chat(self, messages, tools):
            return ModelTurn('真实库回答', (), {'total_tokens': 17})

    monkeypatch.setenv('LLM_BASE_URL', 'https://example.test/v1')
    monkeypatch.setenv('LLM_MODEL', 'test-model')
    monkeypatch.setenv('LLM_API_KEY', 'server-key')
    monkeypatch.setenv('CHAT_KEY_SECRET', CHAT_KEY_SECRET)
    monkeypatch.setattr(query_service, 'LLMClient', FakeLLM)
    pool = MySQLPool()
    repo = chat_service.ChatRepo(pool)
    openid = f'mysql-{uuid4().hex}'
    settings = Settings.from_env()
    try:
        first = await chat_service.chat(
            openid, '第一次', pool=pool, settings=settings
        )
        with pool.borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    'SELECT COUNT(*) FROM chat_log WHERE _openid = %s', (openid,)
                )
                first_log_count = cursor.fetchone()[0]
                cursor.execute(
                    'SELECT tokens FROM chat_log WHERE _openid = %s '
                    'ORDER BY id DESC LIMIT 1',
                    (openid,),
                )
                first_log_tokens = cursor.fetchone()[0]

        for index in range(2, 6):
            result = await chat_service.chat(
                openid, f'第{index}次', pool=pool, settings=settings
            )
            assert result['answer'] == '真实库回答'

        with pytest.raises(ApiError) as error:
            await chat_service.chat(openid, '第六次', pool=pool, settings=settings)
        assert error.value.status_code == 429
        assert error.value.code == 'QUOTA_EXCEEDED'

        repo.refund(openid, datetime_period())
        assert repo.try_consume(openid, datetime_period()) is True

        with pool.borrow() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    'SELECT COUNT(*) FROM chat_log WHERE _openid = %s', (openid,)
                )
                final_log_count = cursor.fetchone()[0]
        assert first_log_count == 1
        assert first_log_tokens == 17
        assert final_log_count == 5
    finally:
        pool.close()


def datetime_period() -> str:
    from datetime import datetime
    from app.dates import SHANGHAI_TIMEZONE

    return datetime.now(SHANGHAI_TIMEZONE).strftime('%Y-%m')
