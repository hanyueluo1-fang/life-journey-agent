"""临时诊断：跑单题并打印回答、工具轨迹、逐事实命中与稳定性签名。

用法（在仓库根目录）：
    .venv\\Scripts\\python.exe -X utf8 .dsh\\skills\\agent-eval\\scripts\\diag_question.py Q3 --repeat 1
"""
import argparse
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]  # repo root
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT))


async def main() -> None:
    import httpx
    from dotenv import load_dotenv

    import agent_eval as ae
    from app.adapters.local_history import LocalHistory
    from app.adapters.mysql_pool import MySQLPool
    from app.agent.llm_client import LLMClient
    from app.api.query_service import build_local_registry
    from app.config import Settings
    from app.tools.executor import ToolExecutor

    load_dotenv(ROOT / '.env')
    parser = argparse.ArgumentParser()
    parser.add_argument('question_id')
    parser.add_argument('--repeat', type=int, default=1)
    args = parser.parse_args()

    settings = Settings.from_env()
    openid = os.getenv('WECHAT_HISTORY_OPENID', '').strip()
    bank = ae.load_bank(ROOT / 'tests/agent_eval/question_bank.json')
    question = next((q for q in bank if q['id'] == args.question_id), None)
    if question is None:
        raise SystemExit(f'题库中没有 {args.question_id}')

    pool = MySQLPool()
    history = LocalHistory(pool, openid=openid)
    try:
        executor = ToolExecutor(
            build_local_registry(history), timeout_seconds=settings.tool_timeout_seconds
        )
        async with httpx.AsyncClient() as http:
            llm = LLMClient(
                http,
                base_url=settings.base_url,
                model=settings.model,
                api_key=settings.api_key,
                timeout_seconds=settings.model_timeout_seconds,
                temperature=settings.llm_temperature,
                top_p=settings.llm_top_p,
            )
            turns, groups = await ae.run_question(question, llm, executor, settings, args.repeat)
            for turn, runs in zip(turns, groups):
                for index, run in enumerate(runs, 1):
                    print('=' * 60)
                    print(f'{question["id"]} run {index}/{len(runs)} | 状态: {run.status}')
                    print('ANSWER:', run.answer)
                    print('TOOLS:', [(c.name, c.arguments) for c in run.tool_calls])
                    for fact in turn['expect_facts']:
                        print(f'  fact={fact!r} -> {ae._fact_matches(run.answer, fact)}')
                    print('轨迹数字:', sorted(ae._trajectory_numbers(run))[:20])
                    print('回答数字:', sorted(ae._numbers(run.answer))[:20])
                if len(runs) > 1:
                    signature = ae._stability_signature(
                        runs[0].answer, turn['expect_facts'], turn.get('stability', 'L2')
                    )
                    print('稳定性签名(第 1 次):', signature)
    finally:
        history.close()


if __name__ == '__main__':
    asyncio.run(main())
