import json
from typing import Any

from app.agent.llm_client import ModelTurn


class ContextLimitExceeded(RuntimeError):
    pass


class InvalidToolCallIDs(RuntimeError):
    pass


TOOL_RESULT_LIMIT = 1800
TOOL_RESULT_TRUNCATED = "\n...[工具内容已截断]"


class ContextManager:
    """Keep a complete transcript for one query."""

    def __init__(
        self,
        system_prompt: str,
        question: str,
        *,
        max_chars: int,
        history: list[dict[str, str]] | None = None,
    ) -> None:
        self._max_chars = max_chars
        self._messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            *[{"role": item["role"], "content": item["content"]} for item in history or []],
            {"role": "user", "content": question},
        ]
        self._history_count = len(self._messages) - 2
        self._pending: set[str] = set()

    def messages_for_model(self) -> list[dict[str, Any]]:
        if self._pending:
            raise InvalidToolCallIDs("上一轮工具调用缺少结果。")
        while self._history_count and self._context_chars() > self._max_chars:
            self._messages.pop(1)
            self._history_count -= 1
        for message in reversed(self._messages):
            if self._context_chars() <= self._max_chars:
                break
            if message["role"] != "tool" or len(message["content"]) <= TOOL_RESULT_LIMIT:
                continue
            message["content"] = (
                message["content"][:TOOL_RESULT_LIMIT] + TOOL_RESULT_TRUNCATED
            )
        if self._context_chars() > self._max_chars:
            raise ContextLimitExceeded("消息历史超出配置的上下文长度。")
        return list(self._messages)

    def _context_chars(self) -> int:
        return len(json.dumps(self._messages, ensure_ascii=False))

    def append_assistant(self, turn: ModelTurn) -> None:
        call_ids = {call.id for call in turn.tool_calls}
        if self._pending or len(call_ids) != len(turn.tool_calls):
            raise InvalidToolCallIDs("模型返回了重复或未配对的工具调用 ID。")

        message: dict[str, Any] = {"role": "assistant", "content": turn.content}
        if turn.tool_calls:
            message["tool_calls"] = [call.as_message_item() for call in turn.tool_calls]
        self._messages.append(message)
        self._pending = call_ids

    def append_tool_result(self, call_id: str, content: str) -> None:
        if call_id not in self._pending:
            raise InvalidToolCallIDs("工具结果缺少对应的调用 ID。")
        self._messages.append({"role": "tool", "tool_call_id": call_id, "content": content})
        self._pending.remove(call_id)
