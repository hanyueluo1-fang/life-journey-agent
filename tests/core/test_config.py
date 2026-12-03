from app.config import Settings


def test_llm_temperature_defaults_to_zero(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://test.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.delenv("LLM_TEMPERATURE", raising=False)
    monkeypatch.delenv("LLM_TOP_P", raising=False)

    assert Settings.from_env().llm_temperature == 0.0


def test_llm_temperature_can_be_overridden_by_env(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://test.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_TEMPERATURE", "0.3")
    monkeypatch.delenv("LLM_TOP_P", raising=False)

    assert Settings.from_env().llm_temperature == 0.3


def test_llm_top_p_defaults_to_one(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://test.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.delenv("LLM_TEMPERATURE", raising=False)
    monkeypatch.delenv("LLM_TOP_P", raising=False)

    assert Settings.from_env().llm_top_p == 1.0


def test_llm_top_p_can_be_overridden_by_env(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://test.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_TEMPERATURE", "0")
    monkeypatch.setenv("LLM_TOP_P", "0.8")

    assert Settings.from_env().llm_top_p == 0.8
