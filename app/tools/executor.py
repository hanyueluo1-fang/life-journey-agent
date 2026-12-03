import asyncio
import json
import logging
from dataclasses import dataclass
from time import monotonic
from typing import Any

from jsonschema import Draft202012Validator

from app.tools.registry import ToolInputError, ToolRegistry, ToolResultEnvelope

logger = logging.getLogger(__name__)
_ERROR_LABELS = {
    "unknown_tool": "工具未注册",
    "invalid_arguments": "参数校验失败",
    "tool_timeout": "执行超时",
    "tool_access_denied": "数据源授权失败",
    "tool_failure": "执行失败",
}


@dataclass(frozen=True)
class ToolResult:
    content: str
    error_code: str | None = None


class ToolExecutor:
    def __init__(self, registry: ToolRegistry, *, timeout_seconds: float = 3) -> None:
        self.registry = registry
        self.timeout_seconds = timeout_seconds

    async def execute(self, name: str, raw_arguments: str) -> ToolResult:
        tool = self.registry.get(name)
        if tool is None:
            return self._error("模型请求", "unknown_tool", "工具未注册。")

        label = f"{tool.label}（{tool.name}）" if tool.label else tool.name
        try:
            arguments = json.loads(raw_arguments)
        except (ValueError, RecursionError):
            return self._error(label, "invalid_arguments", "工具参数必须是有效的 JSON 对象。")

        validator = Draft202012Validator(
            tool.parameters, format_checker=Draft202012Validator.FORMAT_CHECKER
        )
        if not validator.is_valid(arguments):
            return self._error(label, "invalid_arguments", "工具参数不符合所声明的 JSON Schema。")

        logger.info("工具 · %s · 开始", label)
        started = monotonic()
        try:
            async with asyncio.timeout(self.timeout_seconds):
                data = await tool.handler(**arguments)
            if isinstance(data, ToolResultEnvelope):
                payload = {"ok": True, **data}
            else:
                payload = {"ok": True, "data": data}
            content = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        except ToolInputError as error:
            return self._error(label, "invalid_arguments", str(error))
        except TimeoutError:
            return self._error(label, "tool_timeout", "工具执行超时。")
        except PermissionError:
            return self._error(label, "tool_access_denied", "数据源授权失败。")
        except Exception:
            return self._error(label, "tool_failure", "工具执行失败。")

        logger.info("工具 · %s · 成功（%.2f 秒）", label, monotonic() - started)
        return ToolResult(content)

    @staticmethod
    def _error(label: str, code: str, message: str) -> ToolResult:
        logger.warning("工具 · %s · %s（%s）", label, _ERROR_LABELS[code], code)
        payload: dict[str, Any] = {"ok": False, "error": {"code": code, "message": message}}
        return ToolResult(json.dumps(payload, ensure_ascii=False), code)
