import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import tests.agent_eval.verify_bank as verify_bank_module
from scripts.agent_eval import (
    EvalRun,
    MAHJONG_EVENT_FACT,
    RecordedToolCall,
    _fact_matches,
    check_expect_params_freshness,
    dynamic_expect_params,
    ROOT,
    judge_params,
    parse_args,
    run_preflight,
)


def test_agent_eval_script_can_run_preflight_before_question_lookup():
    result = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            str(ROOT / "scripts" / "agent_eval.py"),
            "--question",
            "NO-SUCH-ID",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )

    output = result.stdout + result.stderr
    assert result.returncode == 2
    assert "题库中没有 NO-SUCH-ID" in output


def test_dynamic_expect_params_recalculates_relative_ranges():
    today = date(2026, 12, 2)
    cases = {
        "这个月运动了多少？": ("2026-12-01", "2026-12-02"),
        "上周我都有哪些活动？": ("2026-11-23", "2026-11-29"),
        "上周天拍了啥照片": ("2026-11-29", "2026-11-29"),
        "昨天运动了吗": ("2026-12-01", "2026-12-01"),
    }

    for question, expected_range in cases.items():
        params = dynamic_expect_params(
            {"start_date": "2000-01-01", "end_date": "2000-01-01"},
            question,
            today,
        )
        assert (params["start_date"], params["end_date"]) == expected_range

    fixed = {"start_date": "2026-11-20", "end_date": "2026-11-20"}
    assert dynamic_expect_params(fixed, "11月20号拍了什么照片", today) == fixed


def test_dynamic_expect_params_updates_nested_calls_only_for_date_arguments():
    expected = {
        "calls": [
            {"tool": "get_recent_periods", "arguments": {"limit": 1}},
            {
                "tool": "get_exercises",
                "arguments": {
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-01",
                },
            },
        ]
    }

    dynamic = dynamic_expect_params(
        expected, "我上次月经什么时候，这个月运动了多少？", date(2026, 12, 2)
    )

    assert dynamic["calls"][0] == expected["calls"][0]
    assert dynamic["calls"][1]["arguments"] == {
        "start_date": "2026-12-01",
        "end_date": "2026-12-02",
    }
    assert expected["calls"][1]["arguments"]["end_date"] == "2026-12-01"


def test_check_expect_params_freshness_detects_rotten_relative_params():
    bank = [
        {
            "id": "Q8",
            "question": "这个月运动了多少？",
            "expect_params": {
                "start_date": "2026-12-01",
                "end_date": "2026-12-01",
            },
        }
    ]

    issues = check_expect_params_freshness(bank, date(2026, 12, 2))

    assert [issue.question_id for issue in issues] == ["Q8"]
    assert issues[0].dynamic == {
        "start_date": "2026-12-01",
        "end_date": "2026-12-02",
    }


async def test_run_preflight_rejects_fact_mismatch(monkeypatch):
    async def mismatch(path: Path) -> bool:
        return False

    monkeypatch.setattr(verify_bank_module, "verify_bank", mismatch)

    assert await run_preflight(Path("question_bank.json")) is False


async def test_run_preflight_allows_stale_relative_params_with_warning(
    monkeypatch, capsys
):
    bank = [
        {
            "id": "Q8",
            "question": "这个月运动了多少？",
            "expect_params": {
                "start_date": "2026-12-01",
                "end_date": "2026-12-01",
            },
        }
    ]

    async def stale_warning(path: Path) -> bool:
        for issue in check_expect_params_freshness(
            bank, date(2026, 12, 2)
        ):
            print(f"WARNING: 题库参数过期：{issue.question_id}")
        return True

    monkeypatch.setattr(verify_bank_module, "verify_bank", stale_warning)

    assert await run_preflight(Path("question_bank.json")) is True
    assert "WARNING: 题库参数过期：Q8" in capsys.readouterr().out


def test_judge_params_uses_dynamic_range_for_relative_questions():
    question = {
        "id": "Q8",
        "question": "这个月运动了多少？",
        "expect_tools": ["get_exercises"],
        "expect_params": {
            "start_date": "2026-12-01",
            "end_date": "2026-12-01",
        },
    }
    arguments = {"start_date": "2026-12-01", "end_date": "2026-12-02"}
    run = EvalRun(
        answer="本月暂无运动记录",
        status="completed",
        steps=1,
        elapsed_ms=1,
        tool_calls=(
            RecordedToolCall(
                "get_exercises", json.dumps(arguments, ensure_ascii=False)
            ),
        ),
        tool_results=(),
        usages=(),
    )

    result = judge_params(question, run, today=date(2026, 12, 2))

    assert result.passed is True


def test_capability_fact_allows_two_of_three_domains():
    answer = "这个我查不到，我这边只有运动记录和公众号文章。"

    assert _fact_matches(answer, "说明能查什么") is True
    assert _fact_matches("我可以查运动记录。", "说明能查什么") is False


def test_question_bank_q6_uses_dual_path_fact():
    bank = json.loads(
        Path("tests/agent_eval/question_bank.json").read_text(encoding="utf-8")
    )
    question = next(item for item in bank if item["id"] == "Q6")

    assert question["expect_facts"] == [MAHJONG_EVENT_FACT]


def test_parse_args_supports_force(monkeypatch):
    monkeypatch.setattr(
        "sys.argv", ["agent_eval.py", "--force", "--repeat", "1"]
    )

    assert parse_args().force is True
