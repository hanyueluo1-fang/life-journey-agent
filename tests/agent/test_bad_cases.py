import json
from datetime import date
from pathlib import Path

import pytest

from app.agent.llm_client import ModelTurn, ToolCall
from app.agent.runner import AgentRunner
from app.tools.executor import ToolExecutor
from app.tools.mock_history import build_mock_registry

CASES = json.loads(
    (Path(__file__).resolve().parents[2] / "fixtures" / "bad_cases.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
async def test_bad_case_has_the_required_prompt_and_tool_path(case, monkeypatch):
    today = date.fromisoformat(case["reference_date"])
    monkeypatch.setattr("app.agent.runner.today_in_shanghai", lambda: today)
    monkeypatch.setattr("app.tools.exercise.today_in_shanghai", lambda: today)
    expected_first_tool = case["expected_first_tool"]

    class ScriptedModel:
        async def chat(self, messages, tools):
            prompt = messages[0]["content"]
            assert f"当前日期为 {case['reference_date']}（星期" in prompt
            assert "日期锚点（周一为一周起点）" in prompt
            assert messages[1]["content"] == case["question"]
            if expected_first_tool is None:
                assert "回答今天的日期时使用本次请求提供的上海日期" in prompt
                return ModelTurn("今天是" + today.isoformat())

            assert "查询最近一次运动时，用 get_latest_exercise" in prompt
            assert "明确问经期期间的运动时才调用 get_recent_periods" in prompt
            assert expected_first_tool in {tool["function"]["name"] for tool in tools}
            if len(messages) == 2:
                return ModelTurn(None, (ToolCall("latest", expected_first_tool, "{}"),))
            assert messages[-1]["tool_call_id"] == "latest"
            data = json.loads(messages[-1]["content"])["data"]
            assert data["date"] == case["expected_mock_date"]
            assert [record["source_id"] for record in data["records"]] == [
                case["expected_mock_source_id"],
            ]
            return ModelTurn(data["date"])

    runner = AgentRunner(ScriptedModel(), ToolExecutor(build_mock_registry()))
    result = await runner.run(case["question"])
    assert result.status == "completed"
    if expected_first_tool is None:
        assert result.steps == 1
        assert case["reference_date"] in result.answer
        assert result.answer != case["known_bad_answer"]
    else:
        assert result.steps == 2
        assert result.answer == case["expected_mock_date"]
