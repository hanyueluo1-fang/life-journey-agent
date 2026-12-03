import json
from types import SimpleNamespace

import httpx

from app.agent.llm_client import LLMClient, ModelTurn
from scripts.agent_eval import (
    EvalRun,
    RecordedToolCall,
    RecordedToolResult,
    _fact_matches,
    _print_results,
    judge_case,
    judge_params,
    judge_stability,
    judge_tools,
    question_turns,
    run_question,
)


async def test_llm_client_passes_usage_when_present():
    responses = iter((
        httpx.Response(200, json={
            "choices": [{
                "message": {"role": "assistant", "content": "回答"},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
        }),
        httpx.Response(200, json={
            "choices": [{
                "message": {"role": "assistant", "content": "回答"},
                "finish_reason": "stop",
            }],
        }),
    ))

    async def handle(request):
        return next(responses)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = LLMClient(
            http, base_url="https://test.invalid/v1", model="test-model", api_key="key"
        )
        assert (await client.chat([], [])).usage == {
            "prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10,
        }
        assert (await client.chat([], [])).usage is None


async def test_llm_client_payload_defaults_to_temperature_zero():
    async def handle(request):
        payload = json.loads(request.content)
        assert payload["temperature"] == 0.0
        assert payload["top_p"] == 1.0
        return httpx.Response(200, json={
            "choices": [{
                "message": {"role": "assistant", "content": "回答"},
                "finish_reason": "stop",
            }],
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = LLMClient(
            http, base_url="https://test.invalid/v1", model="test-model", api_key="key"
        )
        await client.chat([], [])


async def test_llm_client_payload_uses_temperature_override():
    async def handle(request):
        payload = json.loads(request.content)
        assert payload["temperature"] == 0.3
        assert payload["top_p"] == 1.0
        return httpx.Response(200, json={
            "choices": [{
                "message": {"role": "assistant", "content": "回答"},
                "finish_reason": "stop",
            }],
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = LLMClient(
            http,
            base_url="https://test.invalid/v1",
            model="test-model",
            api_key="key",
            temperature=0.3,
        )
        await client.chat([], [])


async def test_llm_client_payload_uses_top_p_override():
    async def handle(request):
        payload = json.loads(request.content)
        assert payload["temperature"] == 0.0
        assert payload["top_p"] == 0.8
        return httpx.Response(200, json={
            "choices": [{
                "message": {"role": "assistant", "content": "回答"},
                "finish_reason": "stop",
            }],
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = LLMClient(
            http,
            base_url="https://test.invalid/v1",
            model="test-model",
            api_key="key",
            top_p=0.8,
        )
        await client.chat([], [])


async def test_llm_client_payload_omits_optional_sampling_parameters():
    async def handle(request):
        payload = json.loads(request.content)
        assert "temperature" not in payload
        assert "top_p" not in payload
        return httpx.Response(200, json={
            "choices": [{
                "message": {"role": "assistant", "content": "回答"},
                "finish_reason": "stop",
            }],
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = LLMClient(
            http,
            base_url="https://test.invalid/v1",
            model="test-model",
            api_key="key",
            temperature=None,
            top_p=None,
        )
        await client.chat([], [])


def make_question() -> dict:
    return {
        "id": "Q1",
        "question": "上个月运动了多少？",
        "source": "manual",
        "expect_tools": ["get_exercises"],
        "expect_params": {"start_date": "2026-11-01", "end_date": "2026-11-30"},
        "expect_facts": ["12 次", "718 分钟", "2026-11 区间"],
        "forbidden": ["数组", "空值", "null", "字段", "接口"],
        "stability": "L1",
    }
def make_run(answer: str, call: RecordedToolCall | None = None) -> EvalRun:
    default_call = RecordedToolCall(
        "get_exercises",
        '{"start_date": "2026-11-01", "end_date": "2026-11-30"}',
    )
    selected_call = call or default_call
    data = [{"minutes": 50}] * 11 + [{"minutes": 168}]
    return EvalRun(
        answer=answer,
        status="completed",
        steps=1,
        elapsed_ms=10,
        tool_calls=(selected_call,),
        tool_results=(
            RecordedToolResult(
                selected_call.name,
                {"start_date": "2026-11-01", "end_date": "2026-11-30"},
                data,
                True,
            ),
        ) if selected_call.name == "get_exercises" else (),
        usages=({"total_tokens": 20},),
        executed_at="12:34:56",
    )


def test_eval_run_executed_at_has_default_value():
    run = EvalRun(
        answer="回答",
        status="completed",
        steps=1,
        elapsed_ms=1,
        tool_calls=(),
        tool_results=(),
        usages=(),
    )

    assert run.executed_at == ""


def make_limit_question() -> dict:
    return {
        "id": "Q3",
        "question": "下次月经大概什么时候来？",
        "source": "manual",
        "expect_tools": ["get_recent_periods"],
        "expect_params": {"limit": 2, "limit_is_minimum": True},
        "expect_facts": [],
        "forbidden": [],
        "stability": "L2",
        "manual_check": True,
        "manual_reason": "参数单元测试",
    }


def make_limit_run(limit: int) -> EvalRun:
    return EvalRun(
        answer="回答",
        status="completed",
        steps=1,
        elapsed_ms=1,
        tool_calls=(
            RecordedToolCall(
                "get_recent_periods", json.dumps({"limit": limit}, ensure_ascii=False)
            ),
        ),
        tool_results=(),
        usages=(),
    )


def make_week_question() -> dict:
    return {
        "id": "Q4",
        "question": "上周我都有哪些活动？",
        "source": "manual",
        "expect_tools": ["get_exercises"],
        "expect_params": {"start_date": "2026-11-23", "end_date": "2026-11-29"},
        "expect_facts": ["2 条", "骑行 50 分钟", "徒步 300 分钟", "合计 350"],
        "forbidden": ["数组", "来源行"],
        "stability": "L1",
    }


def make_week_run(answer: str) -> EvalRun:
    arguments = {"start_date": "2026-11-23", "end_date": "2026-11-29"}
    return EvalRun(
        answer=answer,
        status="completed",
        steps=1,
        elapsed_ms=1,
        tool_calls=(
            RecordedToolCall("get_exercises", json.dumps(arguments, ensure_ascii=False)),
        ),
        tool_results=(
            RecordedToolResult(
                "get_exercises",
                arguments,
                [
                    {"date": "2026-11-26", "type": "骑行", "minutes": 50},
                    {"date": "2026-11-29", "type": "徒步", "minutes": 300},
                ],
                True,
            ),
        ),
        usages=(),
    )


def test_print_results_includes_executed_at_column(capsys):
    question = make_question()
    run = make_run("回答")
    gates = judge_case(question, run)

    passed = _print_results(
        [question], [[question]], [[[run]]], [[gates]], repeat=1, total_elapsed_ms=100
    )

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "题号 | 工具 | 参数 | 事实 | 干净 | 稳定 | 状态 | 耗时ms | tokens | 时刻"
    assert lines[2].endswith("| 12:34:56")
    assert passed is False


def test_print_results_excludes_unscored_stability_from_denominator(capsys):
    question = make_question()
    answer = "上个月11月共12次，总计718分钟。"
    run = make_run(answer)
    gates = judge_case(question, run, repeat_answers=[answer, answer])

    manual_question = make_limit_question()
    manual_run = make_limit_run(2)
    manual_gates = judge_case(
        manual_question,
        manual_run,
        repeat_answers=["预计 12 月初", "大概 12 月上旬"],
    )

    _print_results(
        [question, manual_question],
        [[question], [manual_question]],
        [[[run]], [[manual_run]]],
        [[gates], [manual_gates]],
        repeat=3,
        total_elapsed_ms=100,
    )

    output = capsys.readouterr().out
    assert gates["stability"].passed is True
    assert manual_gates["stability"].passed is None
    assert "稳定性通过率：1/1" in output


def test_print_results_marks_stability_disabled_without_scored_cases(capsys):
    question = make_limit_question()
    run = make_limit_run(2)
    gates = judge_case(
        question,
        run,
        repeat_answers=["预计 12 月初", "大概 12 月上旬"],
    )

    _print_results(
        [question],
        [[question]],
        [[[run]]],
        [[gates]],
        repeat=3,
        total_elapsed_ms=100,
    )

    output = capsys.readouterr().out
    assert gates["stability"].passed is None
    assert "稳定性通过率：未启用" in output


def test_wrong_tool_fails_tool_gate():
    wrong_call = RecordedToolCall("get_recent_periods", '{"limit": 1}')
    gates = judge_case(make_question(), make_run("回答", wrong_call))
    assert gates["tools"].passed is False
    assert gates["params"].passed is False


def test_tool_superset_passes_when_all_expected_tools_called():
    question = make_question()
    run = EvalRun(
        answer="回答",
        status="completed",
        steps=2,
        elapsed_ms=1,
        tool_calls=(
            RecordedToolCall("get_recent_periods", '{"limit": 1}'),
            RecordedToolCall(
                "get_exercises",
                '{"start_date": "2026-11-01", "end_date": "2026-11-30"}',
            ),
        ),
        tool_results=(),
        usages=(),
    )

    assert judge_tools(question, run).passed is True
    assert judge_params(question, run).passed is True


def test_tool_subset_missing_expected_tool_fails():
    question = {
        "expect_tools": ["get_recent_periods", "get_exercises"],
        "expect_params": {},
    }
    run = EvalRun(
        answer="回答",
        status="completed",
        steps=1,
        elapsed_ms=1,
        tool_calls=(RecordedToolCall("get_exercises", "{}"),),
        tool_results=(),
        usages=(),
    )

    assert judge_tools(question, run).passed is False


def test_exact_tools_rejects_extra_tool_call():
    question = {**make_question(), "exact_tools": True}
    run = EvalRun(
        answer="回答",
        status="completed",
        steps=2,
        elapsed_ms=1,
        tool_calls=(
            RecordedToolCall("get_recent_periods", '{"limit": 1}'),
            RecordedToolCall(
                "get_exercises",
                '{"start_date": "2026-11-01", "end_date": "2026-11-30"}',
            ),
        ),
        tool_results=(),
        usages=(),
    )

    assert judge_tools(question, run).passed is False
    assert judge_params(question, run).passed is False


def test_relative_end_date_with_context_matches():
    assert _fact_matches("上次月经到 20 号。", "2026-11-20 结束") is True


def test_relative_date_without_matching_context_does_not_match():
    assert _fact_matches("到 20 号。", "2026-11-17 开始") is False
def test_wrong_params_fails_param_gate():
    wrong_call = RecordedToolCall(
        "get_exercises",
        '{"start_date": "2026-11-02", "end_date": "2026-11-30"}',
    )
    gates = judge_case(make_question(), make_run("回答", wrong_call))
    assert gates["tools"].passed is True
    assert gates["params"].passed is False


def test_limit_is_minimum_accepts_actual_limit_four():
    gates = judge_params(make_limit_question(), make_limit_run(4))
    assert gates.passed is True


def test_limit_is_minimum_rejects_actual_limit_one():
    gates = judge_params(make_limit_question(), make_limit_run(1))
    assert gates.passed is False
def test_missing_fact_fails_fact_gate():
    gates = judge_case(make_question(), make_run("上个月的数据我没法确认。"))
    assert gates["tools"].passed is True
    assert gates["params"].passed is True
    assert gates["facts"].passed is False
def test_forbidden_answer_fails_clean_gate():
    answer = "上个月11月共12次，总计718分钟，但这里有一个数组。"
    gates = judge_case(make_question(), make_run(answer))
    assert gates["facts"].passed is True
    assert gates["clean"].passed is False
def test_all_auto_gates_pass():
    answer = "上个月11月共12次，总计718分钟。"
    gates = judge_case(make_question(), make_run(answer))
    assert gates["tools"].passed is True
    assert gates["params"].passed is True
    assert gates["facts"].passed is True
    assert gates["clean"].passed is True
    assert gates["stability"].passed is None


def test_q4_uses_actual_last_week_range_and_recorded_results():
    answer = "上周有骑行 50 分钟、徒步 300 分钟。"
    gates = judge_case(make_week_question(), make_week_run(answer))
    assert gates["tools"].passed is True
    assert gates["params"].passed is True
    assert gates["facts"].passed is True
    assert gates["clean"].passed is True
    assert "聚合判定" in gates["facts"].detail


def test_aggregate_count_requires_at_least_expected_records():
    answer = "上周只有骑行 50 分钟。"
    gates = judge_case(make_week_question(), make_week_run(answer))
    assert gates["facts"].passed is False


def test_q4_real_answer_passes_fact_gate_with_semantic_totals():
    answer = (
        "周四晚上骑车，骑了差不多 10 公里（9.5 公里，50 分钟）"
        "……周日一个人去白浮泉……这天徒步 5 小时、10 公里"
    )

    gates = judge_case(make_week_question(), make_week_run(answer))

    assert gates["facts"].passed is True, gates["facts"].detail
    assert "聚合判定" in gates["facts"].detail


def test_inconsistent_repeat_answers_fail_stability_gate():
    first = "上个月11月共12次，总计718分钟。"
    second = "上个月11月共12次，总计719分钟。"
    gates = judge_case(
        make_question(),
        make_run(first),
        repeat_answers=[first, second],
    )
    assert gates["stability"].passed is False


def test_manual_check_question_skips_stability_gate_with_repeat_answers():
    question = make_limit_question()

    gates = judge_stability(question, ["预计 12 月初", "大概 12 月上旬"])

    assert gates.passed is None
    assert gates.detail == "人工核对题，稳定性不参与判定"


def make_multi_turn_question() -> dict:
    return {
        "id": "M1",
        "type": "multi_turn",
        "source": "manual",
        "preset_history": [
            {"role": "user", "content": "11月1号我都干了些什么呢"},
            {"role": "assistant", "content": "没记录"},
        ],
        "turns": [
            {
                "q": "那11月2号呢",
                "expect_tools": ["get_exercises"],
                "expect_params": {"start_date": "2026-11-02", "end_date": "2026-11-02"},
                "expect_facts": ["骑行 50 分钟"],
                "forbidden": ["数组"],
                "stability": "L1",
            },
            {
                "q": "那11月3号呢",
                "expect_tools": ["get_exercises"],
                "expect_params": {"start_date": "2026-11-03", "end_date": "2026-11-03"},
                "expect_facts": ["骑行 50 分钟"],
                "forbidden": ["数组"],
                "stability": "L1",
                "manual_check": True,
                "manual_reason": "参数单元测试",
            },
        ],
    }


def test_question_turns_parses_multi_turn_schema():
    turns = question_turns(make_multi_turn_question())

    assert [turn["id"] for turn in turns] == ["M1-T1", "M1-T2"]
    assert [turn["question"] for turn in turns] == ["那11月2号呢", "那11月3号呢"]
    assert turns[1]["manual_check"] is True
    assert turns[1]["manual_reason"] == "参数单元测试"


def test_multi_turn_case_passes_only_when_all_turns_pass():
    turns = question_turns(make_multi_turn_question())
    passing = make_run("11月2号骑行 50 分钟。")
    failing = make_run(
        "回答",
        RecordedToolCall("get_recent_periods", '{"limit": 1}'),
    )
    results = [
        judge_case(turns[0], passing),
        judge_case(turns[1], failing),
    ]

    assert results[0]["tools"].passed is True
    assert results[1]["tools"].passed is False
    assert not all(
        gate.passed is not False
        for gates in results
        for gate in gates.values()
    )


class HistoryRecordingLLM:
    def __init__(self, answers: list[str]) -> None:
        self.answers = iter(answers)
        self.requests: list[list[dict[str, str]]] = []

    async def chat(self, messages: list[dict], tools: list[dict]) -> ModelTurn:
        self.requests.append([dict(message) for message in messages])
        return ModelTurn(next(self.answers))


class EmptyToolExecutor:
    def __init__(self) -> None:
        self.registry = SimpleNamespace(schemas=lambda: [])

    async def execute(self, name: str, raw_arguments: str) -> None:
        raise AssertionError("本测试不应调用工具")


async def test_run_question_injects_preset_and_actual_history():
    question = make_multi_turn_question()
    llm = HistoryRecordingLLM(["11月2号没记录", "11月3号没记录"])
    settings = SimpleNamespace(max_steps=2, max_context_chars=10000)

    turns, turn_runs = await run_question(
        question, llm, EmptyToolExecutor(), settings, repeat=1
    )

    assert [run.answer for run in turn_runs[0] + turn_runs[1]] == [
        "11月2号没记录", "11月3号没记录",
    ]
    first_messages = llm.requests[0]
    second_messages = llm.requests[1]
    assert first_messages[1:4] == [
        {"role": "user", "content": "11月1号我都干了些什么呢"},
        {"role": "assistant", "content": "没记录"},
        {"role": "user", "content": "那11月2号呢"},
    ]
    assert second_messages[1:6] == [
        {"role": "user", "content": "11月1号我都干了些什么呢"},
        {"role": "assistant", "content": "没记录"},
        {"role": "user", "content": "那11月2号呢"},
        {"role": "assistant", "content": "11月2号没记录"},
        {"role": "user", "content": "那11月3号呢"},
    ]


def test_zero_tool_call_fails_multi_turn_gates():
    turn = question_turns(make_multi_turn_question())[0]
    run = EvalRun(
        answer="没记录",
        status="completed",
        steps=1,
        elapsed_ms=1,
        tool_calls=(),
        tool_results=(),
        usages=(),
    )

    gates = judge_case(turn, run)

    assert gates["tools"].passed is False
    assert gates["params"].passed is False
