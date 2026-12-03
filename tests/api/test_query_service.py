'''Agent 查询服务接线层测试：管理员身份决定文章工具注册。'''

from __future__ import annotations

import pytest

from app.agent.prompts import WECHAT_SYSTEM_PROMPT_ADMIN, WECHAT_SYSTEM_PROMPT_NORMAL
from app.agent.runner import AgentResult
from app.api import query_service


ADMIN_OPENID = 'query-admin-openid'
ORDINARY_OPENID = 'query-ordinary-openid'


class FakeConnectionSource:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeAgentRunner:
    def __init__(self, *_args, **_kwargs) -> None:
        pass

    async def run(self, _question, _history=None) -> AgentResult:
        return AgentResult('completed', '接线测试完成', 0)


class FakeLLM:
    async def chat(self, _messages, _tools):
        raise AssertionError('接线测试不应调用模型')


@pytest.mark.parametrize(
    ('openid', 'expected_include_articles'),
    [
        (ORDINARY_OPENID, False),
        (ADMIN_OPENID, True),
    ],
)
async def test_run_query_binds_admin_openid_to_article_tool_visibility(
    monkeypatch: pytest.MonkeyPatch,
    openid: str,
    expected_include_articles: bool,
) -> None:
    monkeypatch.setenv('LLM_BASE_URL', 'https://test.invalid/v1')
    monkeypatch.setenv('LLM_MODEL', 'test-model')
    monkeypatch.setenv('LLM_API_KEY', 'test-key')
    monkeypatch.setenv('ADMIN_OPENIDS', ADMIN_OPENID)
    captured_include_articles = []

    def capture_build_local_registry(_history, include_articles):
        captured_include_articles.append(include_articles)
        return object()

    monkeypatch.setattr(query_service, 'build_local_registry', capture_build_local_registry)
    monkeypatch.setattr(query_service, 'AgentRunner', FakeAgentRunner)
    source = FakeConnectionSource()

    result = await query_service.run_query(
        openid,
        '上周天拍了啥照片',
        connection_source=source,
        llm_override=FakeLLM(),
    )

    assert result['answer'] == '接线测试完成'
    assert captured_include_articles == [expected_include_articles]


@pytest.mark.parametrize(
    ('openid', 'expected_prompt'),
    [
        (ORDINARY_OPENID, WECHAT_SYSTEM_PROMPT_NORMAL),
        (ADMIN_OPENID, WECHAT_SYSTEM_PROMPT_ADMIN),
    ],
)
async def test_run_query_selects_system_prompt_by_account_type(
    monkeypatch: pytest.MonkeyPatch,
    openid: str,
    expected_prompt: str,
) -> None:
    monkeypatch.setenv('LLM_BASE_URL', 'https://test.invalid/v1')
    monkeypatch.setenv('LLM_MODEL', 'test-model')
    monkeypatch.setenv('LLM_API_KEY', 'test-key')
    monkeypatch.setenv('ADMIN_OPENIDS', ADMIN_OPENID)
    captured_system_prompts = []

    class CaptureAgentRunner(FakeAgentRunner):
        def __init__(self, *_args, **kwargs) -> None:
            captured_system_prompts.append(kwargs['system_prompt'])

    monkeypatch.setattr(query_service, 'build_local_registry', lambda *_args, **_kwargs: object())
    monkeypatch.setattr(query_service, 'AgentRunner', CaptureAgentRunner)

    result = await query_service.run_query(
        openid,
        '最近一次经期是什么时候？',
        connection_source=FakeConnectionSource(),
        llm_override=FakeLLM(),
    )

    assert result['answer'] == '接线测试完成'
    assert captured_system_prompts == [expected_prompt]


async def test_run_query_returns_runner_token_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('LLM_BASE_URL', 'https://test.invalid/v1')
    monkeypatch.setenv('LLM_MODEL', 'test-model')
    monkeypatch.setenv('LLM_API_KEY', 'test-key')
    monkeypatch.setenv('ADMIN_OPENIDS', '')

    class UsageAgentRunner(FakeAgentRunner):
        async def run(self, _question, _history=None) -> AgentResult:
            return AgentResult('completed', '接线测试完成', 1, tokens=321)

    monkeypatch.setattr(query_service, 'build_local_registry', lambda *_args, **_kwargs: object())
    monkeypatch.setattr(query_service, 'AgentRunner', UsageAgentRunner)

    result = await query_service.run_query(
        ORDINARY_OPENID,
        '你好',
        connection_source=FakeConnectionSource(),
        llm_override=FakeLLM(),
    )

    assert result['tokens'] == 321


async def test_run_query_counts_tokens_from_hard_check_rerun(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('LLM_BASE_URL', 'https://test.invalid/v1')
    monkeypatch.setenv('LLM_MODEL', 'test-model')
    monkeypatch.setenv('LLM_API_KEY', 'test-key')
    monkeypatch.setenv('ADMIN_OPENIDS', '')

    class RerunUsageAgentRunner(FakeAgentRunner):
        def __init__(self, *_args, **_kwargs) -> None:
            self.calls = 0

        async def run(self, _question, _history=None) -> AgentResult:
            self.calls += 1
            if self.calls == 1:
                return AgentResult('completed', '第一次未调用工具', 1, tokens=42)
            return AgentResult(
                'completed', '重跑后调用工具', 2, ('get_recent_periods',), tokens=58
            )

    monkeypatch.setattr(query_service, 'build_local_registry', lambda *_args, **_kwargs: object())
    monkeypatch.setattr(query_service, 'AgentRunner', RerunUsageAgentRunner)

    result = await query_service.run_query(
        ORDINARY_OPENID,
        '最近一次经期是什么时候？',
        connection_source=FakeConnectionSource(),
        llm_override=FakeLLM(),
    )

    assert result['answer'] == '重跑后调用工具'
    assert result['tokens'] == 100
