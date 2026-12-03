import asyncio
import json
import logging
from datetime import date, timedelta

import httpx
import pytest

from app.agent.llm_client import LLMClient, ModelTurn, ToolCall
from app.agent.context import ContextLimitExceeded, ContextManager, TOOL_RESULT_TRUNCATED
from app.agent.prompts import SYSTEM_PROMPT
from app.agent.runner import AgentRunner
from app.dates import today_in_shanghai
from app.tools.executor import ToolExecutor
from app.tools.mock_history import build_mock_registry
from app.tools.registry import ToolRegistry, ToolSpec


class ScriptedModel:
    def __init__(self, turns):
        self.turns = iter(turns)
        self.requests = []

    async def chat(self, messages, tools):
        self.requests.append(messages)
        return next(self.turns)


def test_system_prompt_limits_keyword_retry_strategy():
    assert "关键词检索无结果时，改为去掉关键词、按日期范围全量查询" in SYSTEM_PROMPT
    assert "同一语义的换词重试不超过 2 次" in SYSTEM_PROMPT
    assert "total 超过返回条数时用 offset 翻页或缩小日期范围" in SYSTEM_PROMPT


async def test_runner_injects_current_date_with_weekday(monkeypatch):
    monkeypatch.setattr("app.agent.runner.today_in_shanghai", lambda: date(2026, 12, 1))

    class WeekdayCaptureModel:
        def __init__(self) -> None:
            self.prompts = []

        async def chat(self, messages, tools):
            self.prompts.append(messages[0]["content"])
            return ModelTurn("回答")

    model = WeekdayCaptureModel()
    result = await AgentRunner(model, ToolExecutor(build_mock_registry())).run("查询记录")
    today = date(2026, 12, 1)
    this_monday = today - timedelta(days=today.weekday())
    last_monday = this_monday - timedelta(weeks=1)
    last_sunday = last_monday + timedelta(days=6)

    assert result.status == "completed"
    assert model.prompts[0].startswith(
        "本次请求的当前日期为 2026-12-01（星期二，Asia/Shanghai）。"
    )
    assert "日期锚点（周一为一周起点）" in model.prompts[0]
    assert f"本周一 {this_monday.isoformat()}" in model.prompts[0]
    assert f"上周一 {last_monday.isoformat()}" in model.prompts[0]
    assert f"上周日 {last_sunday.isoformat()}" in model.prompts[0]


def completion(*, content=None, calls=(), reason=None):
    message = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = [call.as_message_item() for call in calls]
    return {
        "choices": [{"message": message, "finish_reason": reason or ("tool_calls" if calls else "stop")}],
        "usage": {"prompt_tokens": 123, "completion_tokens": 10, "total_tokens": 133},
    }


async def test_http_protocol_and_dependent_tool_calls(caplog):
    requests = []
    question = "最近一次实际经期期间有哪些运动记录？"
    answer = "模拟数据有 3 条运动记录，共 75 分钟。"
    caplog.set_level(logging.INFO)

    async def handle(request):
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-fake-key"
        body = json.loads(request.content)
        assert body["model"] == "test-model"
        assert body["tool_choice"] == "auto"
        assert {tool["function"]["name"] for tool in body["tools"]} == {
            "get_recent_periods", "get_exercises", "get_latest_exercise",
            "search_articles", "get_article", "get_article_images",
        }
        requests.append(body)
        messages = body["messages"]
        if len(requests) == 1:
            assert [message["role"] for message in messages] == ["system", "user"]
            assert messages[1]["content"] == question
            return httpx.Response(200, json=completion(calls=[ToolCall("period", "get_recent_periods", '{"limit": 1}')]))

        assert messages[-1]["role"] == "tool"
        if len(requests) == 2:
            assert messages[-2]["tool_calls"][0]["id"] == messages[-1]["tool_call_id"] == "period"
            period = json.loads(messages[-1]["content"])["data"][0]
            assert period["actual"] is True
            arguments = {key: period[key] for key in ("start_date", "end_date")}
            return httpx.Response(200, json=completion(calls=[
                ToolCall("exercise", "get_exercises", json.dumps(arguments))
            ]))

        assert len(requests) == 3
        assert [message["role"] for message in messages] == [
            "system", "user", "assistant", "tool", "assistant", "tool"
        ]
        assert messages[-2]["tool_calls"][0]["id"] == messages[-1]["tool_call_id"] == "exercise"
        records = json.loads(messages[-1]["content"])["data"]
        assert [record["date"] for record in records] == ["2026-11-07", "2026-11-09", "2026-11-11"]
        assert sum(record["minutes"] for record in records) == 75
        return httpx.Response(200, json=completion(content=answer))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        model = LLMClient(http, base_url="https://test.invalid/v1", model="test-model", api_key="test-fake-key")
        runner = AgentRunner(model, ToolExecutor(build_mock_registry()))
        result = await runner.run(question)

    assert (result.status, result.answer, result.steps) == ("completed", answer, 3)
    assert result.tokens == 399
    assert "合计 133 Token" in caplog.text
    assert "第 1 轮 · 调用模型" in caplog.text
    assert "第 2 轮 · 把工具结果交给模型" in caplog.text
    assert "模型请求执行 1 个工具" in caplog.text
    assert "查询最近若干次实际经期（get_recent_periods） · 成功" in caplog.text
    for value in (question, answer, "test-fake-key", "2026-11-07", "mock-exercise-07"):
        assert value not in caplog.text


@pytest.mark.parametrize("code", ["tool_failure", "tool_timeout", "invalid_arguments"])
async def test_tool_errors_return_to_model(code, caplog):
    async def bad_tool():
        if code == "tool_timeout":
            await asyncio.sleep(1)
        raise RuntimeError("private exception details")

    registry = ToolRegistry()
    registry.register(ToolSpec(
        "bad_tool", "测试工具", {"type": "object", "additionalProperties": False}, bad_tool,
    ))
    arguments = '{"extra":true}' if code == "invalid_arguments" else "{}"
    model = ScriptedModel([
        ModelTurn(None, (ToolCall("bad", "bad_tool", arguments),)),
        ModelTurn("无法确认记录。"),
    ])
    runner = AgentRunner(model, ToolExecutor(registry, timeout_seconds=0.01))
    result = await runner.run("查询记录")

    feedback = model.requests[1][-1]
    assert feedback["tool_call_id"] == "bad"
    payload = json.loads(feedback["content"])
    assert payload["ok"] is False
    assert payload["error"]["code"] == code
    assert (result.status, result.steps) == ("completed_with_tool_errors", 2)
    assert code in caplog.text
    assert "private exception details" not in feedback["content"]
    assert "private exception details" not in caplog.text


async def test_multi_call_turn_preserves_message_order_and_ids():
    model = ScriptedModel([
        ModelTurn(None, (
            ToolCall("period", "get_recent_periods", '{"limit": 1}'),
            ToolCall("exercise", "get_exercises", '{"start_date":"2026-11-07","end_date":"2026-11-07"}'),
        )),
        ModelTurn("回答"),
    ])
    result = await AgentRunner(model, ToolExecutor(build_mock_registry())).run("查询记录")
    assert result.status == "completed"
    assert [message["tool_call_id"] for message in model.requests[1][-2:]] == ["period", "exercise"]


async def test_max_steps_stops_after_six_model_calls():
    model = ScriptedModel([
        ModelTurn(None, (ToolCall(str(i), "get_recent_periods", '{"limit": 1}'),)) for i in range(6)
    ])
    result = await AgentRunner(model, ToolExecutor(build_mock_registry())).run("查询记录")
    assert (result.status, result.steps, len(model.requests)) == ("step_limit", 6, 6)


async def test_runner_aggregates_usage_across_model_turns():
    model = ScriptedModel([
        ModelTurn(
            None,
            (ToolCall("period", "get_recent_periods", '{"limit": 1}'),),
            {"total_tokens": 100},
        ),
        ModelTurn(
            "回答",
            (),
            {"prompt_tokens": 30, "completion_tokens": 20},
        ),
    ])

    result = await AgentRunner(model, ToolExecutor(build_mock_registry())).run("查询记录")

    assert result.status == "completed"
    assert result.tokens == 150


async def test_final_answer_on_last_step_is_allowed_and_context_is_per_run():
    model = ScriptedModel([ModelTurn("回答一"), ModelTurn("回答二")])
    runner = AgentRunner(model, ToolExecutor(build_mock_registry()), max_steps=1)
    assert (await runner.run("问题一")).status == "completed"
    assert (await runner.run("问题二")).status == "completed"
    assert model.requests[1][1] == {"role": "user", "content": "问题二"}
    assert len(model.requests[1]) == 2


async def test_history_is_placed_between_system_and_current_question():
    history = [
        {"role": "user", "content": "上次月经什么时候来的"},
        {"role": "assistant", "content": "上次月经是 11 月 3 日来的"},
    ]
    model = ScriptedModel([ModelTurn("下次大概 12 月 1 日")])

    await AgentRunner(model, ToolExecutor(build_mock_registry())).run(
        "那下次大概什么时候", history
    )

    messages = model.requests[0]
    assert [message["role"] for message in messages] == ["system", "user", "assistant", "user"]
    assert messages[1:3] == history
    assert messages[-1] == {"role": "user", "content": "那下次大概什么时候"}


async def test_context_limit_drops_oldest_history_first():
    history = [
        {"role": "user", "content": "第一轮"},
        {"role": "assistant", "content": "第一轮回答"},
        {"role": "user", "content": "第二轮"},
    ]
    expected = [{"role": "system", "content": "系统提示"}, *history[1:], {"role": "user", "content": "当前问题"}]
    context = ContextManager(
        "系统提示",
        "当前问题",
        history=history,
        max_chars=len(json.dumps(expected, ensure_ascii=False)),
    )

    assert context.messages_for_model() == expected


async def test_context_limit_truncates_tool_content_after_dropping_history():
    history = [
        {"role": "user", "content": "旧问题"},
        {"role": "assistant", "content": "旧回答"},
    ]
    context = ContextManager(
        "系统提示",
        "当前问题",
        history=history,
        max_chars=10_000,
    )
    context.append_assistant(
        ModelTurn(None, (ToolCall("article", "get_article", '{"source_id": "a"}'),))
    )
    context.append_tool_result("article", "x" * 2000)
    expected = [
        {"role": "system", "content": "系统提示"},
        {"role": "user", "content": "当前问题"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "article", "type": "function", "function": {"name": "get_article", "arguments": '{"source_id": "a"}'}}],
        },
            {"role": "tool", "tool_call_id": "article", "content": "x" * 1800 + TOOL_RESULT_TRUNCATED},
    ]
    context._max_chars = len(json.dumps(expected, ensure_ascii=False))

    messages = context.messages_for_model()

    assert messages == expected
    assert "旧问题" not in messages
    assert messages[-1]["content"] == "x" * 1800 + TOOL_RESULT_TRUNCATED


async def test_context_limit_truncates_newest_tool_content_first():
    context = ContextManager("系统提示", "当前问题", max_chars=10_000)
    context.append_assistant(
        ModelTurn(
            None,
            (
                ToolCall("old", "get_article", '{"source_id": "old"}'),
                ToolCall("new", "get_article", '{"source_id": "new"}'),
            ),
        )
    )
    context.append_tool_result("old", "o" * 2000)
    context.append_tool_result("new", "n" * 2000)
    messages = context.messages_for_model()
    with_new_truncated = [*messages]
    with_new_truncated[-1]["content"] = "n" * 1800 + TOOL_RESULT_TRUNCATED
    context._max_chars = len(json.dumps(with_new_truncated, ensure_ascii=False))

    messages = context.messages_for_model()

    assert messages[-2]["content"] == "o" * 2000
    assert messages[-1]["content"] == "n" * 1800 + TOOL_RESULT_TRUNCATED


async def test_context_preserves_week_of_image_tool_results_within_limit():
    context = ContextManager("系统提示", "当前问题", max_chars=24_000)
    calls = tuple(
        ToolCall(f"image-{index}", "get_article_images", '{"source_id": "a"}')
        for index in range(8)
    )
    context.append_assistant(ModelTurn(None, calls))
    for call in calls:
        context.append_tool_result(call.id, "n" * 1525)

    messages = context.messages_for_model()

    assert len(messages[-8:]) == 8
    assert all(message["content"] == "n" * 1525 for message in messages[-8:])


async def test_context_limit_raises_when_truncated_tool_content_still_exceeds_limit():
    context = ContextManager("系统提示", "当前问题", max_chars=100)
    context.append_assistant(
        ModelTurn(None, (ToolCall("article", "get_article", '{"source_id": "a"}'),))
    )
    context.append_tool_result("article", "x" * 2000)

    with pytest.raises(ContextLimitExceeded, match="消息历史超出配置的上下文长度"):
        context.messages_for_model()


async def test_context_limit_stops_before_sending_oversized_history():
    model = ScriptedModel([
        ModelTurn("a" * 2000, (ToolCall("period", "get_recent_periods", '{"limit": 1}'),))
    ])
    today = today_in_shanghai()
    weekday = ("一", "二", "三", "四", "五", "六", "日")[today.weekday()]
    system_prompt = (
        f"本次请求的当前日期为 {today.isoformat()}"
        f"（星期{weekday}，Asia/Shanghai）。\\n{SYSTEM_PROMPT}"
    )
    context = ContextManager(system_prompt, "查询记录", max_chars=10**9)
    initial_context_chars = len(json.dumps(context.messages_for_model(), ensure_ascii=False))
    runner = AgentRunner(
        model,
        ToolExecutor(build_mock_registry()),
        max_context_chars=initial_context_chars + 1000,
    )
    result = await runner.run("查询记录")
    assert (result.status, result.steps, len(model.requests)) == ("context_limit", 1, 1)


async def test_duplicate_call_ids_in_a_turn_are_protocol_error():
    call = ToolCall("same-id", "get_recent_periods", '{"limit": 1}')
    model = ScriptedModel([ModelTurn(None, (call, call))])
    result = await AgentRunner(model, ToolExecutor(build_mock_registry())).run("查询记录")
    assert result.status == "model_protocol_error"


@pytest.mark.parametrize(
    ("status", "data", "code"),
    [
        (401, {}, "model_auth_error"),
        (429, {}, "model_rate_limited"),
        (503, {}, "model_unavailable"),
        (200, {"choices": []}, "model_protocol_error"),
        (200, completion(content="partial", reason="length"), "model_incomplete"),
    ],
)
async def test_http_error_and_incomplete_responses(status, data, code):
    async def handle(request):
        return httpx.Response(status, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        model = LLMClient(http, base_url="https://test.invalid/v1", model="test-model", api_key="test-key")
        result = await AgentRunner(model, ToolExecutor(build_mock_registry())).run("查询记录")
    assert (result.status, result.steps) == (code, 1)


async def test_model_timeout_is_controlled():
    async def handle(request):
        await asyncio.sleep(1)
        return httpx.Response(200, json=completion(content="回答"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        model = LLMClient(
            http, base_url="https://test.invalid/v1", model="test-model",
            api_key="test-key", timeout_seconds=0.01,
        )
        result = await AgentRunner(model, ToolExecutor(build_mock_registry())).run("查询记录")
    assert (result.status, result.steps) == ("model_timeout", 1)
