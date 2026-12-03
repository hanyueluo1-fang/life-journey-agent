import json
import logging

import pytest

from app.agent.context import ContextLimitExceeded
from app.agent.llm_client import ModelTurn, ToolCall
from app.agent.runner import AgentRunner
from app.api import query_service
from app.tools.exercise import exercise_spec
from app.tools.registry import ToolRegistry


OPENID = 'hard-check-openid'
QUESTION = '那11月3号呢'
HISTORY = [
    {'role': 'user', 'content': '11月1号有什么运动？'},
    {'role': 'assistant', 'content': '11月1号没有记录。'},
    {'role': 'user', 'content': '11月2号呢？'},
    {'role': 'assistant', 'content': '11月2号也没有记录。'},
]


class ScriptedModel:
    def __init__(self, turns):
        self.turns = iter(turns)
        self.requests = []

    async def chat(self, messages, tools):
        self.requests.append(messages)
        return next(self.turns)


class FakeConnectionSource:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


def _install_query_harness(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv('LLM_BASE_URL', 'https://test.invalid/v1')
    monkeypatch.setenv('LLM_MODEL', 'test-model')
    monkeypatch.setenv('LLM_API_KEY', 'test-key')
    monkeypatch.setenv('ADMIN_OPENIDS', '')
    exercise_calls = []

    async def get_exercises(start_date, end_date):
        exercise_calls.append((start_date, end_date))
        return [{'date': '2026-11-03', 'type': '骑行', 'minutes': 50}]

    registry = ToolRegistry()
    registry.register(exercise_spec(get_exercises))
    monkeypatch.setattr(
        query_service, 'build_local_registry', lambda history, include_articles: registry
    )

    class CountingAgentRunner(AgentRunner):
        instances = []

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.run_count = 0
            type(self).instances.append(self)

        async def run(self, question, history=None):
            self.run_count += 1
            return await super().run(question, history)

    monkeypatch.setattr(query_service, 'AgentRunner', CountingAgentRunner)
    return exercise_calls, CountingAgentRunner


async def _run(model, monkeypatch, question=QUESTION, history=HISTORY):
    exercise_calls, runner_type = _install_query_harness(monkeypatch)
    source = FakeConnectionSource()
    result = await query_service.run_query(
        OPENID,
        question,
        connection_source=source,
        llm_override=model,
        history=history,
    )
    return result, exercise_calls, runner_type.instances[0], source


async def test_polluted_history_zero_tool_answer_is_rerun_once_and_queries_exercises(
    monkeypatch, caplog
):
    caplog.set_level(logging.INFO, logger='app.api.query_service')
    arguments = json.dumps({'start_date': '2026-11-03', 'end_date': '2026-11-03'})
    model = ScriptedModel([
        ModelTurn('11月3号也没记录。'),
        ModelTurn(None, (ToolCall('exercise', 'get_exercises', arguments),)),
        ModelTurn('11月3号有骑行50分钟。'),
    ])

    result, exercise_calls, runner, _ = await _run(model, monkeypatch)

    assert result['answer'] == '11月3号有骑行50分钟。'
    assert exercise_calls == [('2026-11-03', '2026-11-03')]
    assert runner.run_count == 2
    assert len(model.requests) == 3
    assert 'A2 hard check' in caplog.text
    assert model.requests[1][-2] == {
        'role': 'system', 'content': query_service._RERUN_SYSTEM_MESSAGE
    }
    assert model.requests[1][-1] == {'role': 'user', 'content': QUESTION}


async def test_travel_time_query_with_zero_tools_is_rerun(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger='app.api.query_service')
    question = '上一次出北京市啥时候啊'
    history = [
        {'role': 'user', 'content': question},
        {'role': 'assistant', 'content': '查不到。'},
        {'role': 'user', 'content': question},
        {'role': 'assistant', 'content': '还是查不到。'},
    ]
    arguments = json.dumps({'start_date': '2026-11-01', 'end_date': '2026-11-30'})
    model = ScriptedModel([
        ModelTurn('还是查不到。'),
        ModelTurn(None, (ToolCall('exercise', 'get_exercises', arguments),)),
        ModelTurn('上次是 11 月 6 日。'),
    ])

    result, exercise_calls, runner, _ = await _run(
        model, monkeypatch, question=question, history=history
    )

    assert result['answer'] == '上次是 11 月 6 日。'
    assert exercise_calls == [('2026-11-01', '2026-11-30')]
    assert runner.run_count == 2
    assert len(model.requests) == 3
    assert 'A2 hard check' in caplog.text


async def test_generic_health_advice_with_zero_tools_is_not_rerun(monkeypatch):
    model = ScriptedModel([ModelTurn('可以适当运动，注意休息。')])

    result, exercise_calls, runner, _ = await _run(
        model, monkeypatch, question='经期可以运动吗', history=[]
    )

    assert result['answer'] == '可以适当运动，注意休息。'
    assert runner.run_count == 1
    assert len(model.requests) == 1
    assert exercise_calls == []


async def test_context_limit_exception_returns_friendly_answer(monkeypatch, caplog):
    caplog.set_level(logging.WARNING, logger='app.api.query_service')
    _install_query_harness(monkeypatch)

    class ThrowingAgentRunner:
        def __init__(self, *args, **kwargs):
            return None

        async def run(self, question, history=None):
            raise ContextLimitExceeded('消息历史超出配置的上下文长度。')

    monkeypatch.setattr(query_service, 'AgentRunner', ThrowingAgentRunner)
    source = FakeConnectionSource()

    result = await query_service.run_query(
        OPENID,
        '这个问题有点长',
        connection_source=source,
        llm_override=ScriptedModel([]),
    )

    assert result['answer'] == (
        '这个话题聊得有点长啦，点「我的-清空聊天记录」重新开始会更顺畅～'
    )
    assert result['source'] == 'chat'
    assert '消息历史超出配置的上下文长度' in caplog.text


async def test_context_limit_status_returns_friendly_answer(monkeypatch, caplog):
    caplog.set_level(logging.WARNING, logger='app.api.query_service')
    _install_query_harness(monkeypatch)

    class StatusAgentRunner:
        def __init__(self, *args, **kwargs):
            return None

        async def run(self, question, history=None):
            return AgentRunner._stop(
                'context_limit', '消息历史超出配置的上下文长度。', 1
            )

    monkeypatch.setattr(query_service, 'AgentRunner', StatusAgentRunner)

    result = await query_service.run_query(
        OPENID,
        '这个问题有点长',
        connection_source=FakeConnectionSource(),
        llm_override=ScriptedModel([]),
    )

    assert result['answer'] == (
        '这个话题聊得有点长啦，点「我的-清空聊天记录」重新开始会更顺畅～'
    )
    assert '消息历史超出配置的上下文长度' in caplog.text
    assert result['answer'] != '消息历史超出配置的上下文长度。'


async def test_initial_tool_call_prevents_hard_rerun(monkeypatch):
    arguments = json.dumps({'start_date': '2026-11-03', 'end_date': '2026-11-03'})
    model = ScriptedModel([
        ModelTurn(None, (ToolCall('exercise', 'get_exercises', arguments),)),
        ModelTurn('11月3号有骑行50分钟。'),
    ])

    result, exercise_calls, runner, _ = await _run(model, monkeypatch)

    assert result['answer'] == '11月3号有骑行50分钟。'
    assert exercise_calls == [('2026-11-03', '2026-11-03')]
    assert runner.run_count == 1
    assert len(model.requests) == 2


async def test_second_zero_tool_answer_returns_original_without_loop(monkeypatch):
    model = ScriptedModel([
        ModelTurn('第一次也没记录。'),
        ModelTurn('第二次仍没记录。'),
    ])

    result, exercise_calls, runner, _ = await _run(model, monkeypatch)

    assert result['answer'] == '第一次也没记录。'
    assert result['steps'] == 1
    assert exercise_calls == []
    assert runner.run_count == 2
    assert len(model.requests) == 2
