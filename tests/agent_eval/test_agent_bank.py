import json
import os
from pathlib import Path
from dotenv import load_dotenv
import tests.agent_eval.verify_bank as verify_bank_module
from tests.agent_eval.verify_bank import (
    DATA_SNAPSHOT_PATH,
    FORBIDDEN_TERMS,
    QUESTION_BANK_PATH,
    REQUIRED_FIELDS,
    verify_bank,
)


async def _execute_with_search_items(executor, name, arguments):
    result = await executor.execute(name, json.dumps(arguments, ensure_ascii=False))
    payload = json.loads(result.content)
    data = payload["data"]
    return data["items"] if isinstance(data, dict) else data
def test_agent_question_bank_has_twenty_one_complete_questions():
    bank = json.loads(QUESTION_BANK_PATH.read_text(encoding="utf-8"))
    single = [question for question in bank if question.get("type", "single_turn") == "single_turn"]
    multi = [question for question in bank if question.get("type") == "multi_turn"]
    assert [question["id"] for question in single] == [f"Q{number}" for number in range(1, 17)]
    assert [question["id"] for question in multi] == ["M1", "M2", "M3", "M4", "M5"]
    for question in single:
        assert REQUIRED_FIELDS.issubset(question)
        assert question["question"]
        assert question["source"] in {"manual", "ai"}
        assert isinstance(question["expect_tools"], list)
        assert isinstance(question["expect_params"], dict)
        assert question["expect_facts"]
        assert set(FORBIDDEN_TERMS).issubset(question["forbidden"])
        assert question["stability"] in {"L1", "L2"}
        if "manual_check" in question:
            assert isinstance(question["manual_check"], bool)
            assert question["manual_reason"]
    for question in multi:
        assert question["source"] in {"manual", "ai"}
        assert isinstance(question["turns"], list) and len(question["turns"]) >= 1
        if "preset_history" in question:
            for message in question["preset_history"]:
                assert message["role"] in {"user", "assistant"}
                assert message["content"]
        for turn in question["turns"]:
            assert turn["q"]
            assert isinstance(turn["expect_tools"], list)
            assert isinstance(turn["expect_params"], dict)
            assert turn["expect_facts"]
            assert set(FORBIDDEN_TERMS).issubset(turn["forbidden"])
            assert turn["stability"] in {"L1", "L2"}
def test_agent_data_snapshot_exists_and_hides_openid():
    assert DATA_SNAPSHOT_PATH.is_file()
    snapshot = DATA_SNAPSHOT_PATH.read_text(encoding="utf-8")
    assert "openid_hash" in snapshot
    assert '"openid"' not in snapshot
    load_dotenv(Path.cwd() / ".env")
    openid = os.getenv("WECHAT_HISTORY_OPENID", "")
    assert openid not in snapshot
async def test_agent_question_bank_matches_real_database():
    original = verify_bank_module._execute
    verify_bank_module._execute = _execute_with_search_items
    try:
        assert await verify_bank()
    finally:
        verify_bank_module._execute = original
