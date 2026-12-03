import logging
from dataclasses import dataclass
from datetime import date, timedelta
from time import monotonic
from typing import Any, Protocol

from app.agent.context import ContextLimitExceeded, ContextManager, InvalidToolCallIDs
from app.agent.llm_client import ModelError, ModelTurn
from app.agent.prompts import SYSTEM_PROMPT
from app.config import DEFAULT_CONTEXT_CHARS, MAX_MODEL_STEPS
from app.dates import today_in_shanghai
from app.tools.executor import ToolExecutor

logger = logging.getLogger(__name__)
_WEEKDAY_LABELS = ("一", "二", "三", "四", "五", "六", "日")
_WEEK_OFFSETS = (("上上", -2), ("上", -1), ("本", 0))


def _date_anchor_text(today: date) -> str:
    this_monday = today - timedelta(days=today.weekday())
    weeks = []
    for label, offset in _WEEK_OFFSETS:
        monday = this_monday + timedelta(weeks=offset)
        weekdays = "、".join(
            f"{label}周{_WEEKDAY_LABELS[index]} {(monday + timedelta(days=index)).isoformat()}"
            for index in range(7)
        )
        weeks.append(weekdays)
    return (
        "日期锚点（周一为一周起点）："
        + "；".join(weeks)
        + f"；前天 {(today - timedelta(days=2)).isoformat()}"
        + f"；昨天 {(today - timedelta(days=1)).isoformat()}。"
    )


class ChatModel(Protocol):
    async def chat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ModelTurn: ...


@dataclass(frozen=True)
class AgentResult:
    status: str
    answer: str
    steps: int
    tool_calls: tuple[str, ...] = ()
    tokens: int = 0


def _usage_tokens(usage: dict[str, Any] | None) -> int:
    '''从单轮 usage 中取总 token 数；缺失或异常时按 0 处理。'''
    if not isinstance(usage, dict):
        return 0

    total = usage.get('total_tokens')
    if isinstance(total, int) and not isinstance(total, bool) and total >= 0:
        return total

    prompt = usage.get('prompt_tokens')
    completion = usage.get('completion_tokens')
    if (
        isinstance(prompt, int) and not isinstance(prompt, bool) and prompt >= 0
        and isinstance(completion, int) and not isinstance(completion, bool)
        and completion >= 0
    ):
        return prompt + completion
    return 0


class AgentRunner:
    def __init__(
        self,
        llm: ChatModel,
        executor: ToolExecutor,
        *,
        max_steps: int = MAX_MODEL_STEPS,
        max_context_chars: int = DEFAULT_CONTEXT_CHARS,
        system_prompt: str = SYSTEM_PROMPT,
    ) -> None:
        if not 1 <= max_steps <= MAX_MODEL_STEPS:
            raise ValueError(f"max_steps 必须在 1 至 {MAX_MODEL_STEPS} 之间。")
        self._llm = llm
        self._executor = executor
        self._max_steps = max_steps
        self._max_context_chars = max_context_chars
        self._system_prompt = system_prompt

    async def run(
        self, question: str, history: list[dict[str, str]] | None = None
    ) -> AgentResult:
        if not question.strip():
            return AgentResult("invalid_question", "请输入查询问题。", 0)

        today = today_in_shanghai()
        weekday = _WEEKDAY_LABELS[today.weekday()]
        prompt = (
            f"本次请求的当前日期为 {today.isoformat()}"
            f"（星期{weekday}，Asia/Shanghai）。\n{self._system_prompt}"
            f"\n{_date_anchor_text(today)}"
        )
        context = ContextManager(
            prompt, question, max_chars=self._max_context_chars, history=history
        )
        schemas = self._executor.registry.schemas()
        had_tool_error = False
        tool_calls: list[str] = []
        total_tokens = 0

        for step in range(1, self._max_steps + 1):
            try:
                messages = context.messages_for_model()
            except ContextLimitExceeded as error:
                return self._stop(
                    "context_limit", str(error), step - 1, tokens=total_tokens
                )

            action = "调用模型" if step == 1 else "把工具结果交给模型"
            logger.info("第 %d 轮 · %s", step, action)
            started = monotonic()
            try:
                turn = await self._llm.chat(messages, schemas)
                total_tokens += _usage_tokens(turn.usage)
                context.append_assistant(turn)
                tool_calls.extend(call.name for call in turn.tool_calls)
            except ModelError as error:
                logger.warning("第 %d 轮 · 模型调用失败（%s）", step, error.code)
                return self._stop(error.code, str(error), step, tokens=total_tokens)
            except InvalidToolCallIDs as error:
                logger.warning("第 %d 轮 · 工具调用 ID 配对失败", step)
                return self._stop(
                    "model_protocol_error", str(error), step, tokens=total_tokens
                )

            duration = monotonic() - started
            if turn.tool_calls:
                logger.info("第 %d 轮 · 模型请求执行 %d 个工具（%.2f 秒）", step, len(turn.tool_calls), duration)
            else:
                if not turn.content or not turn.content.strip():
                    return self._stop(
                        "model_protocol_error",
                        "模型没有返回可用的回答。",
                        step,
                        tokens=total_tokens,
                    )
                logger.info("第 %d 轮 · 模型返回回答（%.2f 秒）", step, duration)
                status = "completed_with_tool_errors" if had_tool_error else "completed"
                return self._stop(status, turn.content, step, tool_calls, total_tokens)

            # First store the assistant's request, then one tool message per call ID.
            # The next model call can read these results and decide its next action.
            for call in turn.tool_calls:
                result = await self._executor.execute(call.name, call.arguments)
                context.append_tool_result(call.id, result.content)
                had_tool_error = had_tool_error or result.error_code is not None

        return self._stop(
            "step_limit",
            "已达到模型调用轮次上限，查询未完成。",
            self._max_steps,
            tokens=total_tokens,
        )

    @staticmethod
    def _stop(
        status: str,
        answer: str,
        steps: int,
        tool_calls: list[str] | tuple[str, ...] = (),
        tokens: int = 0,
    ) -> AgentResult:
        logger.debug("agent_status=%s steps=%d tokens=%d", status, steps, tokens)
        return AgentResult(status, answer, steps, tuple(tool_calls), tokens)
