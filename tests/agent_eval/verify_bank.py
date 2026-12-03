from __future__ import annotations
import asyncio
import json
import os
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any
AGENT_EVAL_DIR = Path(__file__).resolve().parent
ROOT = AGENT_EVAL_DIR.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
from app.adapters.local_history import LocalHistory, build_local_registry
from app.adapters.mysql_pool import MySQLPool
from app.dates import today_in_shanghai
from app.tools.executor import ToolExecutor
from scripts.agent_eval import (
    MAHJONG_EVENT_DATE,
    MAHJONG_EVENT_FACT,
    check_expect_params_freshness,
    question_turns,
)
QUESTION_BANK_PATH = AGENT_EVAL_DIR / "question_bank.json"
DATA_SNAPSHOT_PATH = AGENT_EVAL_DIR / "data_snapshot.json"
REQUIRED_FIELDS = {
    "id", "question", "source", "expect_tools", "expect_params",
    "expect_facts", "forbidden", "stability",
}
FORBIDDEN_TERMS = [
    "数组", "空值", "null", "字段", "接口", "数据表", "local-",
    "source_id", "get_", "search_articles", "actual=true", "数据库",
    "后台", "系统提示", "提示词", "作为AI", "作为助手", "我查询了",
    "工具返回", "说明一下：我只能", "不能推断", "工具本身没有", "空结果",
]
def load_question_bank(path: Path = QUESTION_BANK_PATH) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))
async def _execute(executor: ToolExecutor, name: str, arguments: dict[str, Any]) -> list[dict[str, Any]]:
    result = await executor.execute(name, json.dumps(arguments, ensure_ascii=False))
    payload = json.loads(result.content)
    if not payload.get("ok"):
        raise RuntimeError(f"{name} failed: {payload.get('error')}")
    data = payload["data"]
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    if not isinstance(data, list):
        raise TypeError(f"{name} did not return a list")
    return data
def _period_facts(periods: list[dict[str, Any]]) -> list[str]:
    if not periods:
        return ["库中无实际经期记录"]
    latest = periods[0]
    return [f"{latest['start_date']} 开始", f"{latest['end_date']} 结束"]
def _prediction_facts(periods: list[dict[str, Any]]) -> list[str]:
    if len(periods) < 2:
        return ["库中不足两次实际经期记录"]
    latest, previous = periods[:2]
    interval = (
        date.fromisoformat(latest["start_date"])
        - date.fromisoformat(previous["start_date"])
    ).days
    return [
        f"间隔 {interval} 天",
        f"{previous['start_date']}→{latest['start_date']}",
        "免责≤1 句",
    ]
def _week_facts(exercises: list[dict[str, Any]]) -> list[str]:
    total = sum(item["minutes"] for item in exercises)
    records = [f"{item['type']} {item['minutes']} 分钟" for item in exercises]
    return [f"{len(exercises)} 条", *records, f"合计 {total}"]
def _empty_day_facts(records: list[dict[str, Any]]) -> list[str]:
    if records:
        return [f"文章 {len(records)} 条", f"标题：{records[0]['title']}"]
    return ["当天无文章", "没有可查照片"]
def _empty_month_facts(records: list[dict[str, Any]]) -> list[str]:
    if records:
        return [
            f"记录 {len(records)} 条",
            f"总分钟 {sum(item['minutes'] for item in records)}",
        ]
    return ["月初暂无记录", "如实说"]
def _month_facts(exercises: list[dict[str, Any]], month: str) -> list[str]:
    return [
        str(len(exercises)) + " 次",
        str(sum(item.get("minutes") for item in exercises)) + " 分钟",
        "2026-" + month + " 区间",
    ]


def _exercise_facts(exercises: list[dict[str, Any]]) -> list[str]:
    return [
        str(item.get("type")) + " " + str(item.get("minutes")) + " 分钟"
        for item in exercises
    ]


def _travel_facts(events: list[dict[str, Any]]) -> list[str]:
    text = " ".join(str(event.get("text", "")) for event in events)
    if "宣化" in text and "张家口" in text:
        return ["11 月 7 日", "宣化", "张家口"]
    return ["11-07 出京事件缺失"]


def _has_mahjong_event(events: list[dict[str, Any]]) -> bool:
    """确认 2026-11-29 存在含「麻将」的 collect_event 事件。"""
    return any(
        isinstance(event, dict)
        and event.get("date") == MAHJONG_EVENT_DATE
        and "麻将" in str(event.get("text", ""))
        for event in events
    )


def _mahjong_event_warning(event_present: bool) -> str | None:
    """事件缺失时返回演进冲突提示；返回 None 表示无需告警。"""
    if event_present:
        return None
    return (
        "WARNING: 题库演进冲突：Q6 日期路径依赖的 "
        f"{MAHJONG_EVENT_DATE} 麻将事件在 collect_event 中不存在，"
        "仅保留「说明能查什么」路径"
    )


async def verify_bank(path: Path = QUESTION_BANK_PATH) -> bool:
    load_dotenv(AGENT_EVAL_DIR.parents[1] / ".env")
    openid = os.getenv("WECHAT_HISTORY_OPENID", "").strip()
    if not openid:
        raise RuntimeError("请配置 WECHAT_HISTORY_OPENID")
    pool = MySQLPool()
    history = LocalHistory(pool, openid=openid)
    try:
        executor = ToolExecutor(build_local_registry(history))
        periods = await _execute(executor, "get_recent_periods", {"limit": 2})
        october = await _execute(executor, "get_exercises", {
            "start_date": "2026-10-01", "end_date": "2026-10-31",
        })
        november = await _execute(executor, "get_exercises", {
            "start_date": "2026-11-01", "end_date": "2026-11-30",
        })
        period_exercises = await _execute(executor, "get_exercises", {
            "start_date": "2026-11-17", "end_date": "2026-11-20",
        })
        november_third = await _execute(executor, "get_exercises", {
            "start_date": "2026-11-03", "end_date": "2026-11-03",
        })
        travel_events = await _execute(executor, "search_events", {
            "start_date": "2026-11-07", "end_date": "2026-11-08",
        })
        mahjong_events = await _execute(executor, "search_events", {
            "start_date": MAHJONG_EVENT_DATE,
            "end_date": MAHJONG_EVENT_DATE,
            "keyword": "麻将",
        })
        today = today_in_shanghai()
        last_monday = today - timedelta(days=today.weekday() + 7)
        week = await _execute(executor, "get_exercises", {
            "start_date": last_monday.isoformat(),
            "end_date": (last_monday + timedelta(days=6)).isoformat(),
        })
        last_sunday = today - timedelta(days=today.weekday() + 1)
        last_sunday_articles = await _execute(executor, "search_articles", {
            "start_date": last_sunday.isoformat(),
            "end_date": last_sunday.isoformat(),
        })
        articles = await _execute(executor, "search_articles", {
            "start_date": "2026-11-20", "end_date": "2026-11-20",
        })
        december = await _execute(executor, "get_exercises", {
            "start_date": "2026-12-01", "end_date": "2026-12-01",
        })
    finally:
        history.close()
    mahjong_event_present = _has_mahjong_event(mahjong_events)
    mahjong_warning = _mahjong_event_warning(mahjong_event_present)
    if mahjong_warning:
        print(mahjong_warning)
    october_minutes = sum(item["minutes"] for item in october)
    november_minutes = sum(item["minutes"] for item in november)
    multi_actual_facts = {
        "M1-T1": _period_facts(periods),
        "M1-T3": _exercise_facts(period_exercises),
        "M2-T1": _exercise_facts(november_third),
        "M3-T1": _month_facts(november, "11"),
        "M3-T2": _period_facts(periods),
        "M4-T1": _month_facts(november, "11"),
        "M4-T2": _month_facts(october, "10"),
        "M5-T1": _travel_facts(travel_events),
    }
    actual_facts = {
        "Q1": [
            f"{len(november)} 次",
            f"{sum(item['minutes'] for item in november)} 分钟",
            "2026-11 区间",
        ],
        "Q2": _period_facts(periods),
        "Q3": _prediction_facts(periods),
        "Q4": _week_facts(week),
        "Q5": _empty_day_facts(articles),
        "Q6": [MAHJONG_EVENT_FACT],
        "Q7": _period_facts(periods),
        "Q8": _empty_month_facts(december),
        "Q10": [
            *_period_facts(periods),
            "本月暂无运动记录",
        ],
        "Q12": [
            f"10 月 {october_minutes} 分钟",
            f"11 月 {november_minutes} 分钟",
            "10 月更多",
        ],
        "Q15": _travel_facts(travel_events),
        "Q16": [last_sunday.isoformat()],
    }
    actual_facts.update(multi_actual_facts)
    bank = load_question_bank(path)
    freshness_issues = check_expect_params_freshness(bank)
    for issue in freshness_issues:
        print(f"WARNING: 题库参数过期：{issue.question_id} expect_params 不一致")
        print(f"  题库：{issue.expected}")
        print(f"  今天：{issue.dynamic}")
    mismatches = []
    for question in bank:
        for turn in question_turns(question):
            if turn.get("manual_check"):
                continue
            expected = turn["expect_facts"]
            actual = actual_facts.get(turn["id"])
            if actual != expected:
                mismatches.append((turn["id"], expected, actual))
    for question_id, expected, actual in mismatches:
        print(f"题库过期：{question_id} expect_facts 不一致")
        print(f"  题库：{expected}")
        print(f"  真库：{actual}")
    if not mismatches:
        turns = [turn for question in bank for turn in question_turns(question)]
        automated = sum(not turn.get("manual_check") for turn in turns)
        manual = sum(bool(turn.get("manual_check")) for turn in turns)
        print(
            f"题库事实与真实库一致（{automated}/{automated}），"
            f"openid_hash={sha256(openid.encode()).hexdigest()}"
        )
        if manual:
            print(f"人工检查回合：{manual} 回合")
    return not mismatches
if __name__ == "__main__":
    asyncio.run(verify_bank())
