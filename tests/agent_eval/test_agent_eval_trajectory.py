"""轨迹数字采集的回归测试：dict 形态工具返回不应被漏掉。"""
from scripts.agent_eval import (
    EvalRun,
    RecordedToolResult,
    _trajectory_numbers,
    judge_facts,
)


def make_run(
    name: str, data: object, ok: bool = True, answer: str = ""
) -> EvalRun:
    """构造只含一次工具返回的最小评测轨迹。"""
    return EvalRun(
        answer=answer,
        status="completed",
        steps=1,
        elapsed_ms=0,
        tool_calls=(),
        tool_results=(
            RecordedToolResult(name=name, arguments={}, data=data, ok=ok),
        ),
        usages=(),
    )


def test_search_events_dict_data_contributes_dates():
    run = make_run(
        "search_events",
        {
            "items": [{"date": "2026-11-07", "text": "从北京出发前往宣化"}],
            "total": 18,
            "truncated": False,
        },
    )

    numbers = _trajectory_numbers(run)

    assert {2026.0, 11.0, 7.0}.issubset(numbers)
    assert 18.0 in numbers


def test_search_articles_dict_data_contributes_numbers():
    run = make_run(
        "search_articles",
        {
            "items": [{"date": "2026-11-08", "title": "宣化一日"}],
            "total": 5,
            "truncated": False,
        },
    )

    numbers = _trajectory_numbers(run)

    assert {2026.0, 11.0, 8.0, 5.0}.issubset(numbers)


def test_nested_list_dict_str_data_contributes_numbers():
    run = make_run(
        "search_events",
        {
            "items": [
                {
                    "date": "2026-11-09",
                    "meta": {"note": "返程 12 月 1 日再出发"},
                }
            ]
        },
    )

    numbers = _trajectory_numbers(run)

    assert {2026.0, 11.0, 9.0, 12.0, 1.0}.issubset(numbers)


def test_failed_dict_result_is_skipped():
    run = make_run(
        "search_events",
        {
            "items": [{"date": "2026-11-07", "text": "从北京出发前往宣化"}],
            "total": 18,
            "truncated": False,
        },
        ok=False,
    )

    assert _trajectory_numbers(run) == set()


def test_judge_facts_accepts_q15_search_events_dict_trajectory():
    run = make_run(
        "search_events",
        {
            "items": [
                {"date": "2026-11-07", "text": "从北京出发前往宣化"},
                {"date": "2026-11-07", "text": "前往张家口"},
            ],
            "total": 18,
            "truncated": False,
        },
        answer="上一次是 11 月 7 日去的宣化、张家口。",
    )
    question = {
        "id": "Q15",
        "expect_facts": ["11 月 7 日", "宣化", "张家口"],
        "manual_check": False,
    }

    result = judge_facts(question, run)

    assert result.passed is True
