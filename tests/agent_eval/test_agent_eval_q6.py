import tests.agent_eval.verify_bank as verify_bank_module
from scripts.agent_eval import (
    MAHJONG_EVENT_DATE,
    MAHJONG_EVENT_FACT,
    _fact_matches,
)
from tests.agent_eval.verify_bank import (
    _has_mahjong_event,
    _mahjong_event_warning,
    verify_bank,
)


def test_q6_date_path_matches_mahjong_event():
    answers = [
        "你上一次打麻将是在 2026-11-29，那天吃了烤匠。",
        "上次打麻将大概是 11 月 29 日吧。",
    ]
    for answer in answers:
        assert _fact_matches(answer, MAHJONG_EVENT_FACT) is True


def test_q6_capability_path_matches_without_event_date():
    answer = "这个我查不到，我这边能查经期、运动记录和公众号文章。"

    assert _fact_matches(answer, MAHJONG_EVENT_FACT) is True


def test_q6_fails_when_neither_path_matches():
    answers = [
        "抱歉，这个我不知道。",
        "上次打麻将是在 2026-11-28。",
        "我这边只有运动记录。",
    ]
    for answer in answers:
        assert _fact_matches(answer, MAHJONG_EVENT_FACT) is False


def test_verify_bank_detects_mahjong_event_on_expected_date():
    events = [
        {"date": "2026-11-29", "text": "吃烤匠+麻将局", "evidence": "原文"},
        {"date": "2026-11-28", "text": "麻将", "evidence": "原文"},
    ]

    assert _has_mahjong_event(events) is True


def test_verify_bank_mahjong_event_check_requires_date_and_keyword():
    assert _has_mahjong_event([
        {"date": "2026-11-28", "text": "麻将局"},
        {"date": "2026-11-29", "text": "吃烤匠"},
    ]) is False
    assert _has_mahjong_event([]) is False


async def test_verify_bank_warns_but_keeps_dual_path_when_mahjong_event_missing(
    monkeypatch, capsys
):
    assert _mahjong_event_warning(True) is None
    warning = _mahjong_event_warning(False)
    assert warning is not None
    assert "WARNING" in warning
    assert MAHJONG_EVENT_DATE in warning
    assert "麻将" in warning

    monkeypatch.setenv("WECHAT_HISTORY_OPENID", "fake-openid")
    monkeypatch.setattr(verify_bank_module, "MySQLPool", lambda: None)
    monkeypatch.setattr(
        verify_bank_module,
        "LocalHistory",
        lambda pool, openid: type("FakeHistory", (), {"close": lambda self: None})(),
    )
    monkeypatch.setattr(
        verify_bank_module, "build_local_registry", lambda history: None
    )
    monkeypatch.setattr(
        verify_bank_module, "ToolExecutor", lambda registry: None
    )

    async def empty_execute(executor, name, arguments):
        return []

    monkeypatch.setattr(verify_bank_module, "_execute", empty_execute)
    bank = [{
        "id": "Q6",
        "question": "上一次打麻将是什么时候",
        "source": "manual",
        "expect_tools": ["search_articles"],
        "expect_params": {"keyword": "麻将"},
        "expect_facts": [MAHJONG_EVENT_FACT],
        "forbidden": [],
        "stability": "L2",
    }]
    monkeypatch.setattr(verify_bank_module, "load_question_bank", lambda path: bank)

    assert await verify_bank() is True
    assert "WARNING: 题库演进冲突" in capsys.readouterr().out
