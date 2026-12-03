'''Agent 查询服务：按 CLI 的本地 MySQL 链路组装每次请求。'''

from __future__ import annotations

import logging
import re
from time import monotonic
from typing import Any

import httpx

from app.adapters.local_history import LocalHistory, build_local_registry
from app.adapters.mysql_pool import ConnectionSource, MySQLPool
from app.agent.context import ContextLimitExceeded
from app.agent.llm_client import LLMClient
from app.agent.prompts import WECHAT_SYSTEM_PROMPT_ADMIN, WECHAT_SYSTEM_PROMPT_NORMAL
from app.agent.runner import AgentResult, AgentRunner
from app.config import Settings
from app.tools.executor import ToolExecutor


logger = logging.getLogger(__name__)

_RECORD_DATE_PATTERN = re.compile(
    r'\d+月\d+[号日]|今天|昨天|前天|上周|这周|上个月|几号|哪天|什么时候'
)
_RECORD_KEYWORDS = ('月经', '经期', '运动', '照片', '文章', '记录')
_RECORD_QUERY_CUES = ('有哪些', '多少', '有没有', '几次', '最近', '上次', '查询', '查')
_RECORD_QUERY_SIGNALS = ('上次', '上一次', '最近', '最近一次', '啥时候', '何时', '哪次')
_GENERIC_ADVICE_PATTERN = re.compile('可以|能不能|适合|应该|建议|怎么|为什么')
_RERUN_SYSTEM_MESSAGE = (
    '系统硬校验：你还没调用任何工具。涉及历史记录的问题必须先调用工具查证，'
    '不能凭历史对话回答。'
)
_CONTEXT_LIMIT_ANSWER = (
    '这个话题聊得有点长啦，点「我的-清空聊天记录」重新开始会更顺畅～'
)


def _looks_like_record_query(question: str) -> bool:
    '''Conservatively detect questions whose answer should come from a tool.'''
    if _RECORD_DATE_PATTERN.search(question):
        return True
    if any(signal in question for signal in _RECORD_QUERY_SIGNALS):
        return not _GENERIC_ADVICE_PATTERN.search(question)
    if not any(keyword in question for keyword in _RECORD_KEYWORDS):
        return False
    if '记录' in question or any(cue in question for cue in _RECORD_QUERY_CUES):
        return True
    return not _GENERIC_ADVICE_PATTERN.search(question)


async def run_query(
    openid: str,
    question: str,
    *,
    connection_source: ConnectionSource | None = None,
    llm_override: LLMClient | None = None,
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    '''运行一次绑定 openid 的 Agent 查询，并返回 API 响应数据。'''
    started = monotonic()
    try:
        settings = Settings.from_env()
    except ValueError as error:
        logger.warning('模型配置错误：%s', error)
        raise ValueError(f'模型配置错误：{error}') from None

    owns_pool = connection_source is None
    source = connection_source if connection_source is not None else MySQLPool()
    try:
        async with httpx.AsyncClient() as model_http:
            llm = llm_override or LLMClient(
                model_http,
                base_url=settings.base_url,
                model=settings.model,
                api_key=settings.api_key,
                timeout_seconds=settings.model_timeout_seconds,
                temperature=settings.llm_temperature,
                top_p=settings.llm_top_p,
            )
            local_history = LocalHistory(source, openid=openid)
            is_admin = openid in settings.admin_openids
            registry = build_local_registry(
                local_history,
                include_articles=is_admin,
            )
            executor = ToolExecutor(registry, timeout_seconds=settings.tool_timeout_seconds)
            runner = AgentRunner(
                llm,
                executor,
                max_steps=settings.max_steps,
                max_context_chars=settings.max_context_chars,
                system_prompt=(
                    WECHAT_SYSTEM_PROMPT_ADMIN if is_admin
                    else WECHAT_SYSTEM_PROMPT_NORMAL
                ),
            )
            result = None
            tokens = 0
            try:
                result = await runner.run(question, history)
                tokens += result.tokens
                if (
                    result.status == 'completed'
                    and not result.tool_calls
                    and _looks_like_record_query(question)
                ):
                    logger.info('A2 hard check: record-like question had zero tool calls; rerunning')
                    rerun_history = [*(history or []), {
                        'role': 'system',
                        'content': _RERUN_SYSTEM_MESSAGE,
                    }]
                    rerun_result = await runner.run(question, rerun_history)
                    tokens += rerun_result.tokens
                    if rerun_result.tool_calls:
                        result = rerun_result
            except ContextLimitExceeded as error:
                logger.warning('上下文长度超限：%s', error)
                result = AgentResult(
                    'context_limit',
                    _CONTEXT_LIMIT_ANSWER,
                    result.steps if result is not None else 0,
                    tokens=tokens,
                )
            if result.status == 'context_limit':
                logger.warning('上下文长度超限，已返回用户友好提示：%s', result.answer)
                result = AgentResult(
                    'context_limit', _CONTEXT_LIMIT_ANSWER, result.steps, tokens=tokens
                )
    finally:
        if owns_pool:
            source.close()

    if result.status == 'model_timeout':
        raise TimeoutError(result.answer)
    if result.status.startswith('model_'):
        raise RuntimeError(result.status)
    return {
        'answer': result.answer,
        'steps': result.steps,
        'elapsedMs': int((monotonic() - started) * 1000),
        'source': 'chat',
        'tokens': tokens,
    }
