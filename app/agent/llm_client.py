import asyncio
import logging
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)
_TOKEN_LABELS = {"prompt_tokens": "输入", "completion_tokens": "输出", "total_tokens": "合计"}


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str

    def as_message_item(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": self.arguments},
        }


@dataclass(frozen=True)
class ModelTurn:
    content: str | None
    tool_calls: tuple[ToolCall, ...] = ()
    usage: dict[str, Any] | None = None


class ModelError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class LLMClient:
    """Translate the OpenAI-compatible Chat Completions wire format."""

    def __init__(
        self, http: httpx.AsyncClient, *, base_url: str, model: str, api_key: str,
        timeout_seconds: float = 30,
        temperature: float | None = 0.0,
        top_p: float | None = 1.0,
    ) -> None:
        self._http = http
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._model = model
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._temperature = temperature
        self._top_p = top_p

    async def chat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ModelTurn:
        payload = {
            "model": self._model,
            "messages": messages,
        }
        if self._temperature is not None:
            payload["temperature"] = self._temperature
        if self._top_p is not None:
            payload["top_p"] = self._top_p
        if tools:
            payload.update(tools=tools, tool_choice="auto")
        try:
            async with asyncio.timeout(self._timeout_seconds):
                response = await self._http.post(
                    self._url,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=payload,
                    timeout=self._timeout_seconds,
                    follow_redirects=False,
                )
        except (TimeoutError, httpx.TimeoutException):
            raise ModelError("model_timeout", "模型请求超时。") from None
        except httpx.HTTPError:
            raise ModelError("model_unavailable", "无法连接模型服务。") from None

        if response.status_code in (401, 403):
            raise ModelError("model_auth_error", "模型服务鉴权失败，请检查配置及访问权限。")
        if response.status_code == 429:
            raise ModelError("model_rate_limited", "模型服务限流或额度不足。")
        if not response.is_success:
            logger.warning("模型服务 · 返回 HTTP %d", response.status_code)
            raise ModelError("model_unavailable", "模型服务返回了 HTTP 错误。")

        try:
            body = response.json()
            usage = body.get("usage")
            turn = self._parse_turn(
                body["choices"][0], usage if isinstance(usage, dict) else None
            )
        except (ValueError, KeyError, IndexError, TypeError, RecursionError):
            raise ModelError("model_protocol_error", "模型返回了无法处理的消息格式。") from None

        if isinstance(usage, dict):
            token_counts = [
                f"{label} {usage[key]}"
                for key, label in _TOKEN_LABELS.items()
                if type(usage.get(key)) is int
            ]
            if token_counts:
                logger.info("模型用量 · %s Token", "，".join(token_counts))
        return turn

    @staticmethod
    def _parse_turn(
        choice: dict[str, Any], usage: dict[str, Any] | None = None
    ) -> ModelTurn:
        finish_reason = choice["finish_reason"]
        if finish_reason in ("length", "content_filter"):
            raise ModelError("model_incomplete", "模型生成被截断或拦截，查询未完成。")

        message = choice["message"]
        if message["role"] != "assistant":
            raise ValueError("Unexpected message role")
        content = message.get("content")
        raw_calls = message.get("tool_calls")
        if content is not None and not isinstance(content, str):
            raise ValueError("Unexpected message content")
        if raw_calls is not None and not isinstance(raw_calls, list):
            raise ValueError("Unexpected tool call list")

        calls = []
        for item in raw_calls or []:
            if item["type"] != "function":
                raise ValueError("Unsupported tool call type")
            function = item["function"]
            call_id, name, arguments = item["id"], function["name"], function["arguments"]
            if not isinstance(call_id, str) or not call_id.strip():
                raise ValueError("Missing tool call ID")
            if not isinstance(name, str) or not name or not isinstance(arguments, str):
                raise ValueError("Unexpected function call")
            calls.append(ToolCall(call_id, name, arguments))

        if calls and finish_reason in ("tool_calls", "stop"):
            return ModelTurn(content, tuple(calls), usage)
        if not calls and finish_reason == "stop" and content and content.strip():
            return ModelTurn(content.strip(), (), usage)
        raise ValueError("Model response has no usable final answer or tool call")
