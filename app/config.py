import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

MAX_MODEL_STEPS = 6
DEFAULT_CONTEXT_CHARS = 24_000


@dataclass(frozen=True)
class Settings:
    base_url: str
    model: str
    api_key: str = field(repr=False)
    model_timeout_seconds: float
    tool_timeout_seconds: float
    max_steps: int
    max_context_chars: int
    llm_temperature: float = 0.0
    llm_top_p: float = 1.0
    admin_openids: frozenset[str] = frozenset()

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(Path.cwd() / ".env")
        return cls(
            base_url=_base_url(),
            model=_required("LLM_MODEL"),
            api_key=_required("LLM_API_KEY"),
            model_timeout_seconds=_timeout("LLM_TIMEOUT_SECONDS", 30),
            tool_timeout_seconds=_timeout("TOOL_TIMEOUT_SECONDS", 3),
            max_steps=_integer("AGENT_MAX_STEPS", MAX_MODEL_STEPS, MAX_MODEL_STEPS),
            max_context_chars=_integer("AGENT_MAX_CONTEXT_CHARS", DEFAULT_CONTEXT_CHARS),
            llm_temperature=float(os.getenv("LLM_TEMPERATURE", "0.0")),
            llm_top_p=float(os.getenv("LLM_TOP_P", "1.0")),
            admin_openids=frozenset(
                item.strip()
                for item in os.getenv("ADMIN_OPENIDS", "").split(",")
                if item.strip()
            ),
        )


def _base_url() -> str:
    url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/")
    message = "LLM_BASE_URL 应填写 HTTP(S) API 根地址，例如 https://api.openai.com/v1。"
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ValueError(message) from None
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or any(character.isspace() for character in url)
        or port == 0
        or parts.username is not None
        or parts.query
        or parts.fragment
        or parts.path.endswith("/chat/completions")
    ):
        raise ValueError(message)
    return url


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"请设置 {name}。")
    return value


def _timeout(name: str, default: int) -> float:
    message = f"{name} 必须是有限的正数。"
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError:
        raise ValueError(message) from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError(message)
    return value


def _integer(name: str, default: int, maximum: int | None = None) -> int:
    message = f"{name} 必须是 1 至 {maximum} 的整数。" if maximum else f"{name} 必须是正整数。"
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        raise ValueError(message) from None
    if value < 1 or (maximum is not None and value > maximum):
        raise ValueError(message)
    return value
