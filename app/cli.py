import argparse
import asyncio
import logging
import os
import sys
from contextlib import AsyncExitStack

import httpx
import pymysql

from app.adapters.wechat_history import (
    WechatHistory,
    WechatSettings,
    build_wechat_registry,
    validate_openid,
)
from app.adapters.local_history import LocalHistory, build_local_registry
from app.adapters.mysql_collect import connect_collect
from app.adapters.mysql_pool import MySQLPool, SingleConnectionSource
from app.agent.llm_client import LLMClient
from app.agent.prompts import SYSTEM_PROMPT, WECHAT_SYSTEM_PROMPT
from app.agent.runner import AgentResult, AgentRunner
from app.config import Settings
from app.tools.executor import ToolExecutor
from app.tools.mock_history import build_mock_registry

logger = logging.getLogger(__name__)

_FINISH_LABELS = {
    "completed": "查询完成",
    "completed_with_tool_errors": "查询结束，期间有工具报错",
}


async def run_query(
    question: str,
    settings: Settings,
    *,
    wechat: WechatSettings | None = None,
    openid: str = "",
    local_history: LocalHistory | None = None,
) -> AgentResult:
    if wechat is not None:
        validate_openid(openid)
    if wechat is None and local_history is None:
        source = "经期/运动为本地模拟数据；文章读取 MySQL collect"
    elif wechat is not None:
        source = "微信云数据库（真实记录）+ MySQL collect 文章"
    else:
        source = "本地 MySQL（真实记录 + 文章）"
    logger.info("数据源 · %s", source)
    async with AsyncExitStack() as stack:
        article_pool = MySQLPool() if wechat is not None or local_history is None else None
        model_http = await stack.enter_async_context(httpx.AsyncClient())
        llm = LLMClient(
            model_http,
            base_url=settings.base_url,
            model=settings.model,
            api_key=settings.api_key,
            timeout_seconds=settings.model_timeout_seconds,
            temperature=settings.llm_temperature,
            top_p=settings.llm_top_p,
        )
        if wechat is None and local_history is None:
            registry = build_mock_registry(article_pool)
        elif wechat is not None:
            cloud_http = await stack.enter_async_context(httpx.AsyncClient())
            registry = build_wechat_registry(
                cloud_http, wechat, openid=openid, connection_source=article_pool
            )
        else:
            registry = build_local_registry(local_history)
        executor = ToolExecutor(registry, timeout_seconds=settings.tool_timeout_seconds)
        runner = AgentRunner(
            llm, executor,
            max_steps=settings.max_steps,
            max_context_chars=settings.max_context_chars,
            system_prompt=(
                SYSTEM_PROMPT
                if wechat is None and local_history is None
                else WECHAT_SYSTEM_PROMPT
            ),
        )
        try:
            return await runner.run(question)
        finally:
            if article_pool is not None:
                article_pool.close()


async def check_wechat(settings: WechatSettings, *, openid: str) -> int:
    logger.info("数据源 · 微信云数据库（只读权限检查）")
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            has_records = await WechatHistory(http, settings, openid=openid).has_records()
    except PermissionError:
        print("CloudBase 拒绝查询，请检查令牌和记录访问权限。", file=sys.stderr)
        return 1
    except TimeoutError:
        print("CloudBase 查询超时。", file=sys.stderr)
        return 1
    except (httpx.RequestError, RuntimeError, ValueError):
        print("CloudBase 查询失败，请检查网络、环境 ID 和数据库配置。", file=sys.stderr)
        return 1

    summary = "授权账号有记录" if has_records else "该账号范围内未返回记录"
    print(f"CloudBase 只读查询成功，{summary}。")
    return 0


def _local_openid() -> str:
    try:
        return validate_openid(os.getenv("WECHAT_HISTORY_OPENID", "").strip())
    except ValueError:
        raise ValueError("请将 WECHAT_HISTORY_OPENID 设置为本地联调账号的微信 OpenID。") from None


def main() -> int:
    parser = argparse.ArgumentParser(description="查询个人历史记录，默认使用模拟数据。")
    parser.add_argument("question", nargs="?", help="要查询的问题")
    parser.add_argument(
        "--source", choices=("mock", "wechat", "local"), default="mock",
        help="选择数据源。wechat/local 模式会将查询和工具结果发送给已配置的模型。",
    )
    parser.add_argument(
        "--check-wechat", action="store_true",
        help="直接检查 CloudBase 数据库读取权限，不调用模型。",
    )
    args = parser.parse_args()
    if args.check_wechat and (args.question is not None or args.source == "wechat"):
        parser.error("--check-wechat 必须单独使用。")
    if not args.check_wechat and args.question is None:
        parser.error("请输入查询问题。")

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        if args.check_wechat:
            return asyncio.run(check_wechat(WechatSettings.from_env(), openid=_local_openid()))
        settings = Settings.from_env()
        wechat = WechatSettings.from_env() if args.source == "wechat" else None
        openid = _local_openid() if args.source in ("wechat", "local") else ""
        local_history = None
        if args.source == "local":
            try:
                connection_source = SingleConnectionSource(connect_collect())
            except pymysql.MySQLError:
                print("本地 MySQL 连接失败，请检查 MYSQL_* 配置和网络。", file=sys.stderr)
                return 1
            try:
                local_history = LocalHistory(connection_source, openid=openid)
            except BaseException:
                connection_source.close()
                raise
    except ValueError as error:
        print(f"配置错误：{error}", file=sys.stderr)
        return 2

    try:
        result = asyncio.run(
            run_query(
                args.question,
                settings,
                wechat=wechat,
                openid=openid,
                local_history=local_history,
            )
        )
    finally:
        if local_history is not None:
            local_history.close()
    print(result.answer, flush=True)
    finish = _FINISH_LABELS.get(result.status, "查询未完成")
    print(f"结束 · {finish} [{result.status}, steps={result.steps}]", file=sys.stderr)
    return 0 if result.status == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
