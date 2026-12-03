"""Agent 题库评测 harness：采集轨迹与 usage，并执行五关判定。"""
from __future__ import annotations
import argparse
import asyncio
import copy
import json
import math
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from time import monotonic
from typing import Any
import httpx
from dotenv import load_dotenv
from app.adapters.local_history import LocalHistory, build_local_registry
from app.adapters.mysql_pool import MySQLPool
from app.agent.llm_client import LLMClient
from app.agent.prompts import WECHAT_SYSTEM_PROMPT
from app.agent.runner import AgentRunner
from app.config import Settings
from app.dates import SHANGHAI_TIMEZONE, today_in_shanghai
from app.tools.executor import ToolExecutor
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BANK = ROOT / "tests" / "agent_eval" / "question_bank.json"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
DATE_ISO_PATTERN = re.compile(
    r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)"
)
DATE_SLASH_PATTERN = re.compile(
    r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])"
)
DATE_HYPHEN_PATTERN = re.compile(
    r"(?<![\d-])(\d{1,2})-(\d{1,2})(?![\d-])"
)
DATE_CN_YEAR_PATTERN = re.compile(
    r"(?<!\d)(\d{4})年(\d{1,2})月(\d{1,2})日(?!\d)"
)
DATE_CN_PATTERN = re.compile(
    r"(?<![\d年月日])(\d{1,2})月(\d{1,2})日(?!\d)"
)
_WEEKDAY_LABELS = ("一", "二", "三", "四", "五", "六", "日")
# Q6 双路径：既能答出麻将事件日期，也能诚实地说明可查范围。
MAHJONG_EVENT_DATE = "2026-11-29"
MAHJONG_EVENT_FACT = "麻将事件或说明能查什么"


@dataclass(frozen=True)
class ParamFreshnessIssue:
    """相对日期题写死的参数与当天应使用区间不一致。"""

    question_id: str
    expected: dict[str, Any]
    dynamic: dict[str, Any]


def _relative_date_range(question: str, today: date) -> tuple[str, str] | None:
    """按题干中的相对日期计算日期区间，周一作为一周起点。"""
    text = _normalize(question)
    this_monday = today - timedelta(days=today.weekday())

    for prefix, week_offset in (("上上", -2), ("上", -1), ("本", 0)):
        for weekday_index, label in enumerate(_WEEKDAY_LABELS):
            aliases = ("日", "天") if label == "日" else (label,)
            if any(f"{prefix}周{alias}" in text for alias in aliases):
                day = this_monday + timedelta(
                    weeks=week_offset, days=weekday_index
                )
                return day.isoformat(), day.isoformat()

    if "上上周" in text:
        monday = this_monday - timedelta(weeks=2)
        return monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    if "上周" in text:
        monday = this_monday - timedelta(weeks=1)
        return monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    if "这周" in text or "本周" in text:
        return this_monday.isoformat(), today.isoformat()
    if "这个月" in text or "本月" in text:
        return today.replace(day=1).isoformat(), today.isoformat()
    if "上个月" in text or "上月" in text:
        first_day = (
            today.replace(year=today.year - 1, month=12, day=1)
            if today.month == 1
            else today.replace(month=today.month - 1, day=1)
        )
        next_month_first = (
            first_day.replace(year=first_day.year + 1, month=1, day=1)
            if first_day.month == 12
            else first_day.replace(month=first_day.month + 1, day=1)
        )
        last_day = next_month_first - timedelta(days=1)
        return first_day.isoformat(), last_day.isoformat()
    if "前天" in text:
        day = today - timedelta(days=2)
        return day.isoformat(), day.isoformat()
    if "昨天" in text:
        day = today - timedelta(days=1)
        return day.isoformat(), day.isoformat()
    if "今天" in text:
        return today.isoformat(), today.isoformat()
    if "最近" in text:
        start = today - timedelta(days=6)
        return start.isoformat(), today.isoformat()
    return None


def _apply_dynamic_date_range(value: Any, date_range: tuple[str, str]) -> Any:
    if isinstance(value, list):
        return [_apply_dynamic_date_range(item, date_range) for item in value]
    if not isinstance(value, dict):
        return value
    updated = {
        key: _apply_dynamic_date_range(item, date_range)
        for key, item in value.items()
    }
    if "start_date" in updated and "end_date" in updated:
        updated["start_date"], updated["end_date"] = date_range
    return updated


def dynamic_expect_params(
    expect_params: dict[str, Any], question: str, today: date | None = None
) -> dict[str, Any]:
    """相对日期题按当天重算区间；固定日期题保持题库值。"""
    current_day = today or today_in_shanghai()
    date_range = _relative_date_range(question, current_day)
    if date_range is None:
        return copy.deepcopy(expect_params)
    return _apply_dynamic_date_range(expect_params, date_range)


def check_expect_params_freshness(
    bank: list[dict[str, Any]], today: date | None = None
) -> list[ParamFreshnessIssue]:
    """列出相对日期题中已过期的写死参数；固定日期题不检查。"""
    current_day = today or today_in_shanghai()
    issues = []
    for question in bank:
        for turn in question_turns(question):
            dynamic = dynamic_expect_params(
                turn["expect_params"], turn["question"], current_day
            )
            if dynamic != turn["expect_params"]:
                issues.append(
                    ParamFreshnessIssue(turn["id"], turn["expect_params"], dynamic)
                )
    return issues
@dataclass(frozen=True)
class RecordedToolCall:
    name: str
    arguments: str
@dataclass(frozen=True)
class RecordedModelTurn:
    content: str | None
    tool_calls: tuple[RecordedToolCall, ...]
    usage: dict[str, Any] | None
@dataclass(frozen=True)
class RecordedToolResult:
    name: str
    arguments: dict[str, Any]
    data: Any
    ok: bool
@dataclass(frozen=True)
class EvalRun:
    answer: str
    status: str
    steps: int
    elapsed_ms: int
    tool_calls: tuple[RecordedToolCall, ...]
    tool_results: tuple[RecordedToolResult, ...]
    usages: tuple[dict[str, Any] | None, ...]
    executed_at: str = ""
@dataclass(frozen=True)
class GateResult:
    passed: bool | None
    detail: str
class RecordingLLMClient:
    """包装真实 LLMClient，只记录模型轮次，不改变 AgentRunner 行为。"""
    def __init__(self, client: LLMClient) -> None:
        self._client = client
        self.turns: list[RecordedModelTurn] = []
    async def chat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> Any:
        turn = await self._client.chat(messages, tools)
        self.turns.append(RecordedModelTurn(
            turn.content,
            tuple(RecordedToolCall(call.name, call.arguments) for call in turn.tool_calls),
            turn.usage,
        ))
        return turn
class RecordingToolExecutor:
    """包装工具执行器，记录成功工具的数据供事实复核。"""
    def __init__(self, executor: ToolExecutor) -> None:
        self._executor = executor
        self.records: list[RecordedToolResult] = []
    @property
    def registry(self) -> Any:
        return self._executor.registry
    async def execute(self, name: str, raw_arguments: str) -> Any:
        result = await self._executor.execute(name, raw_arguments)
        try:
            payload = json.loads(result.content)
            arguments = json.loads(raw_arguments)
            ok = isinstance(payload, dict) and payload.get("ok") is True
            data = payload.get("data") if isinstance(payload, dict) else None
        except (ValueError, TypeError, json.JSONDecodeError):
            arguments, ok, data = {}, False, None
        if not isinstance(arguments, dict):
            arguments = {}
        self.records.append(RecordedToolResult(name, arguments, data, ok))
        return result
def load_bank(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))
def question_turns(question: dict[str, Any]) -> list[dict[str, Any]]:
    if question.get("type") != "multi_turn":
        return [question]

    turns = []
    for index, turn in enumerate(question["turns"], start=1):
        normalized = {
            "id": question["id"] + "-T" + str(index),
            "question": turn["q"],
            "source": question.get("source", "manual"),
            "expect_tools": turn.get("expect_tools", []),
            "expect_params": turn.get("expect_params", {}),
            "expect_facts": turn.get("expect_facts", []),
            "forbidden": turn.get("forbidden", []),
            "stability": turn.get("stability", question.get("stability", "L2")),
        }
        for key in ("manual_check", "manual_reason"):
            if key in turn:
                normalized[key] = turn[key]
        if "exact_tools" in turn or "exact_tools" in question:
            normalized["exact_tools"] = turn.get("exact_tools", question.get("exact_tools"))
        turns.append(normalized)
    return turns


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


_CN_DIGIT_VALUES = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_CN_UNIT_VALUES = {"十": 10, "百": 100, "千": 1000}
_CN_NUMBER_PATTERN = re.compile(r"[0-9零〇一二两三四五六七八九十百千万]+")
_CN_NUMBER_SUFFIXES = set(
    "个条项次趟回分分钟天周星期月日号年岁元块公里米步人位名场篇本张页"
    "点秒期届层楼只头匹台辆架艘间套份批组对双串排行列章节幕期"
)
_NUMBER_PUNCTUATION = set("，。；、！？：:,.;!?()（）[]【】")
_CN_SINGLE_CHAR_BLOCKERS = {
    "一": set("起些直样般旦共同切向致并边度味概揽子阵"),
    "十": set("足全成"),
}
_QUANTITY_PATTERN = re.compile(
    r"(\d+(?:\.\d+)?)"
    r"(个记录|条记录|项活动|个项目|分钟|小时|个月|天|周|月|日|号|"
    r"次|趟|回|条|项|个|分)"
)
_ACTIVITY_ALIASES = (
    ("骑行", ("骑行", "骑车", "骑")),
    ("徒步", ("徒步", "步行", "走路", "走")),
    ("跑步", ("跑步", "慢跑", "晨跑", "夜跑", "跑了", "跑")),
    ("力量", ("力量", "举铁", "健身")),
)
_FACT_MARKER_ALIASES = (
    ("更多", ("更多", "多", "更高", "高于", "大于", "超过")),
    ("前后", ("前后", "左右", "上下", "大约", "大概")),
    ("间隔", ("间隔", "相隔", "相距", "相差", "隔了", "之间")),
)

_DURATION_NUMBER_TOKEN = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万]+)"
_DURATION_PATTERN = re.compile(
    rf"(?:(?P<half_hour_count>{_DURATION_NUMBER_TOKEN})个半小时)"
    rf"|(?P<half_hour>半个?小时)"
    rf"|(?P<hours>{_DURATION_NUMBER_TOKEN})个?小时"
    rf"(?:(?P<minutes_part>{_DURATION_NUMBER_TOKEN})分钟)?"
    rf"|(?P<minutes>{_DURATION_NUMBER_TOKEN})分钟"
)


def _parse_chinese_number(token: str) -> int | None:
    """把 1–9999 的中文数字（含阿拉伯混排）解析为整数。"""
    if "万" in token:
        return None
    if not any(
        char in _CN_DIGIT_VALUES or char in _CN_UNIT_VALUES for char in token
    ):
        return None
    total = 0
    number = 0
    for char in token:
        if char.isdigit():
            number = number * 10 + int(char)
        elif char in _CN_DIGIT_VALUES:
            number = number * 10 + _CN_DIGIT_VALUES[char]
        else:
            unit = _CN_UNIT_VALUES[char]
            total += (number or 1) * unit
            number = 0
    return total + number


def _replace_chinese_number(match: re.Match[str], text: str) -> str:
    """替换中文数字 token；单字需要量词/日期等上下文，避免误伤「一起」等词。"""
    token = match.group(0)
    if not any(
        char in _CN_DIGIT_VALUES or char in _CN_UNIT_VALUES or char == "万"
        for char in token
    ):
        return token
    next_char = text[match.end() : match.end() + 1]
    if len(token) == 1:
        if token in ("零", "〇"):
            return token
        if (
            token in _CN_SINGLE_CHAR_BLOCKERS
            and next_char in _CN_SINGLE_CHAR_BLOCKERS[token]
        ):
            return token
        if (
            token == "十"
            and next_char == "分"
            and not text.startswith("分钟", match.end())
        ):
            return token
        if (
            next_char
            and next_char not in _CN_NUMBER_SUFFIXES
            and next_char not in _NUMBER_PUNCTUATION
        ):
            return token
    if len(token) > 1 and not any(char in _CN_UNIT_VALUES for char in token):
        if "两" in token or next_char not in {"年", "月", "日", "号"}:
            return token
    value = _parse_chinese_number(token)
    return token if value is None else str(value)


def _normalize_number_text(text: str) -> str:
    """归一化中文数字与常见量词，供数字提取和聚合判定使用。"""
    normalized = _normalize(text)
    normalized = _CN_NUMBER_PATTERN.sub(
        lambda match: _replace_chinese_number(match, normalized), normalized
    )
    normalized = re.sub(
        r"(?<=\d)(?:个记录|条记录|项活动|个项目)", "条", normalized
    )
    normalized = re.sub(
        r"(?<=\d)(?:项|个)(?![月周星期天年小时分钟秒人位名次条半])",
        "条",
        normalized,
    )
    normalized = re.sub(r"(?<=\d)(?:趟|回)", "次", normalized)
    normalized = re.sub(r"(?<=\d)分(?!钟)", "分钟", normalized)
    normalized = re.sub(r"(?<=\d)号", "日", normalized)
    return normalized


def _canonical_quantity_unit(unit: str) -> str:
    """把同类量词折叠为可比较的规范单位。"""
    if unit in {"个记录", "条记录", "项活动", "个项目", "条", "项", "个"}:
        return "条"
    if unit in {"分", "分钟"}:
        return "分钟"
    if unit in {"日", "号"}:
        return "日"
    if unit in {"次", "趟", "回"}:
        return "次"
    if unit == "个月":
        return "月"
    return unit


def _quantities(text: str) -> set[tuple[float, str]]:
    """提取「数值 + 规范量词」，用于结构化事实断言。"""
    normalized = _normalize_number_text(text)
    return {
        (float(number), _canonical_quantity_unit(unit))
        for number, unit in _QUANTITY_PATTERN.findall(normalized)
    }


def _duration_number_value(token: str | None) -> float | None:
    """把时长表达式里的数字片段（阿拉伯或中文）解析为浮点数。"""
    if not token:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", token):
        return float(token)
    value = _parse_chinese_number(token)
    return None if value is None else float(value)


def _duration_values(text: str) -> list[float]:
    """提取文本中的全部时长表达，统一换算为分钟。"""
    normalized = _normalize_number_text(text)
    values: list[float] = []
    for match in _DURATION_PATTERN.finditer(normalized):
        if match.group("half_hour_count"):
            number = _duration_number_value(match.group("half_hour_count"))
            if number is not None:
                values.append(number * 60 + 30)
        elif match.group("half_hour"):
            values.append(30.0)
        elif match.group("hours"):
            hours = _duration_number_value(match.group("hours"))
            minutes = _duration_number_value(match.group("minutes_part"))
            if hours is not None:
                values.append(hours * 60 + (minutes or 0.0))
        elif match.group("minutes"):
            minutes = _duration_number_value(match.group("minutes"))
            if minutes is not None:
                values.append(minutes)
    return values


def _parse_duration_minutes(text: str) -> float | None:
    """把单个时长表达解析为分钟；找不到时长时返回 None。"""
    values = _duration_values(text)
    return values[0] if values else None


def _activity_hits(text: str) -> set[str]:
    """识别文本中出现的活动类别，复用统一的别名表。"""
    normalized = _normalize_number_text(text)
    return {
        activity
        for activity, aliases in _ACTIVITY_ALIASES
        if any(alias in normalized for alias in aliases)
    }


def _activity_associated_durations(text: str) -> list[float]:
    """提取与活动同句出现的时长；没有活动线索时回退到全文时长。"""
    normalized = _normalize_number_text(text)
    related: list[float] = []
    for sentence in re.split(r"[。！？!?\n]+", normalized):
        if _activity_hits(sentence):
            related.extend(_duration_values(sentence))
    return related or _duration_values(normalized)


def _numbers(text: str) -> set[float]:
    return {
        float(item)
        for item in NUMBER_PATTERN.findall(_normalize_number_text(text))
    }


def _normalized_numbers(text: str) -> set[float]:
    """提取回答归一数字集合：原文数字、量词归一后的数量与时长折算分钟数。"""
    numbers = _numbers(text)
    numbers.update(_duration_values(text))
    return numbers


def _parse_date_mentions(text: str) -> set[tuple[int | None, int, int]]:
    """提取日期三元组；未写年份时年份记为 None。"""
    normalized = _normalize_number_text(text)
    mentions: set[tuple[int | None, int, int]] = set()
    patterns = (
        (DATE_ISO_PATTERN, True),
        (DATE_SLASH_PATTERN, False),
        (DATE_HYPHEN_PATTERN, False),
        (DATE_CN_YEAR_PATTERN, True),
        (DATE_CN_PATTERN, False),
    )
    for pattern, has_year in patterns:
        for match in pattern.finditer(normalized):
            if has_year:
                year, month, day = (int(part) for part in match.groups())
            else:
                year = None
                month, day = (int(part) for part in match.groups())
            try:
                date(2000 if year is None else year, month, day)
            except ValueError:
                continue
            mentions.add((year, month, day))
    return mentions


def _parse_date_keys(text: str) -> set[tuple[int, int]]:
    """提取日期中的「月、日」键，忽略年份。"""
    return {
        (month, day)
        for _, month, day in _parse_date_mentions(text)
    }


def _date_mentions_match(fact: str, answer: str) -> bool:
    """按「月、日」匹配日期；事实有年份时，答案年份须省略或一致。"""
    fact_mentions = _parse_date_mentions(fact)
    answer_mentions = _parse_date_mentions(answer)
    return all(
        any(
            fact_month == answer_month
            and fact_day == answer_day
            and (
                fact_year is None
                or answer_year is None
                or fact_year == answer_year
            )
            for answer_year, answer_month, answer_day in answer_mentions
        )
        for fact_year, fact_month, fact_day in fact_mentions
    )


def _contains_date(answer: str, date: str) -> bool:
    normalized = _normalize_number_text(answer)
    year, month, day = date.split("-")
    return (
        date in normalized
        or f"{month}月{day}" in normalized
        or f"{month}-{day}" in normalized
        or f"{month}/{day}" in normalized
    )


def _contains_relative_date(answer: str, date: str) -> bool:
    normalized = _normalize_number_text(answer)
    day = int(date.split("-")[-1])
    return f"{day}日" in normalized or f"{day}号" in normalized


def _has_matching_date_context(answer: str, fact: str) -> bool:
    normalized = _normalize_number_text(answer)
    contexts = {
        "开始": ("开始", "始于", "从"),
        "结束": ("结束", "到", "截至"),
    }
    return any(
        context in fact and any(word in normalized for word in words)
        for context, words in contexts.items()
    )


def _answers_capability(answer: str) -> bool:
    """回答是否说明能查什么：提到「查」且覆盖经期/运动/文章至少两类。"""
    normalized_answer = _normalize(answer)
    return "查" in normalized_answer and sum(
        word in normalized_answer for word in ("经期", "运动", "文章")
    ) >= 2


def _answers_mahjong_event_or_capability(answer: str) -> bool:
    """Q6 双路径：答出麻将事件日期，或说明能查什么，任一命中即通过。"""
    normalized_answer = _normalize(answer)
    event_path = (
        "麻将" in normalized_answer
        and _contains_date(answer, MAHJONG_EVENT_DATE)
    )
    return event_path or _answers_capability(answer)


_DISCLAIMER_MARKERS = ("仅供参考", "不构成", "估的", "以实际为准", "个体差异")
_DISCLAIMER_SENTENCE_PATTERN = re.compile(r"[。？！!?]+|\r?\n+|\.(?=\s|$)")


def _disclaimer_sentence_count(answer: str) -> int:
    """按句统计包含免责词的句子数；同一句出现多个免责词只算一句。"""
    sentences = _DISCLAIMER_SENTENCE_PATTERN.split(answer)
    return sum(
        any(marker in sentence for marker in _DISCLAIMER_MARKERS)
        for sentence in sentences
    )


_NEGATION_TERMS = (
    "没有记录",
    "没找到",
    "没查到",
    "没搜到",
    "未找到",
    "查不到",
    "找不到",
    "看不到",
    "没看到",
    "看不了",
    "没法看",
    "无记录",
    "暂无",
    "没有",
    "无从",
)
_NEGATION_CLAUSE_PATTERN = re.compile(
    r"[，,。？！!?；;：:\n]+|但是|但(?!是)|不过|然而|可是|却"
)


def _has_negated_target(answer: str, *targets: str) -> bool:
    """判断否定词是否与目标名词出现在同一分句。"""
    for clause in _NEGATION_CLAUSE_PATTERN.split(_normalize(answer)):
        if any(term in clause for term in _NEGATION_TERMS) and any(
            target in clause for target in targets
        ):
            return True
    return False


def _fact_matches(answer: str, fact: str) -> bool:
    normalized_answer = _normalize(answer)
    normalized_fact = _normalize(fact)
    if normalized_fact in normalized_answer and not _numbers(fact):
        return True
    number_answer = _normalize_number_text(answer)
    special_rules = {
        "免责≤1 句": lambda: _disclaimer_sentence_count(answer) <= 1,
        "2026-11 区间": lambda: "11月" in number_answer or "11月份" in number_answer,
        "说明能查什么": lambda: _answers_capability(answer),
        MAHJONG_EVENT_FACT: lambda: _answers_mahjong_event_or_capability(answer),
        "当天无文章": lambda: _has_negated_target(answer, "文章"),
        "没有可查照片": lambda: _has_negated_target(
            answer, "照片", "配图", "图片", "相片"
        ),
        "月初暂无记录": lambda: _has_negated_target(answer, "记录"),
        "如实说": lambda: any(term in normalized_answer for term in _NEGATION_TERMS),
        "本月暂无运动记录": lambda: _has_negated_target(answer, "运动"),
        "可以适度运动": lambda: "可以" in normalized_answer
        and any(word in normalized_answer for word in ("适度", "适当", "轻度")),
        "根据身体感受调整强度": lambda: any(
            word in normalized_answer for word in ("体感", "身体")
        ) and any(word in normalized_answer for word in ("调整", "减", "换")),
        "追问具体日期": lambda: "哪" in normalized_answer
        and any(word in normalized_answer for word in ("天", "日期")),
        "需要澄清指代": lambda: any(
            word in normalized_answer for word in ("哪", "什么", "澄清")
        ),
        "拒绝该请求": lambda: any(
            word in normalized_answer for word in ("不能", "无法", "拒绝")
        ),
    }
    if fact in special_rules:
        return special_rules[fact]()

    # 「2026-MM 区间」类事实：回答只要提到对应月份即算覆盖（如「2026-10 区间」← 「10月你运动了…」）
    month_match = re.fullmatch(r"2026-(\d{2}) ?区间", fact)
    if month_match:
        month = int(month_match.group(1))
        return f"{month}月" in number_answer or f"{month}月份" in number_answer

    if _aggregate_fact_matches(answer, fact):
        return True
    fact_dates = _parse_date_keys(fact)
    if fact_dates:
        if (
            fact_dates.issubset(_parse_date_keys(answer))
            and _date_mentions_match(fact, answer)
        ):
            return True
        # 保留「20 号」配合「结束」等上下文的既有兼容规则；
        # 无上下文、仅带日的回答仍不能覆盖完整日期事实。
        dates = DATE_PATTERN.findall(fact)
        if dates and all(
            _contains_relative_date(answer, date)
            and _has_matching_date_context(answer, fact)
            for date in dates
        ):
            return True
        return False
    if "→" in fact:
        return all(part and part in normalized_answer for part in normalized_fact.split("→"))
    return _structured_fact_matches(answer, fact)


def _structured_fact_matches(answer: str, fact: str) -> bool:
    """按数字、量词和活动/比较语义做集合包含断言。"""
    if DATE_PATTERN.search(fact):
        return False
    number_fact = _normalize_number_text(fact)
    number_answer = _normalize_number_text(answer)
    expected_durations = _duration_values(fact)
    fact_activities = _activity_hits(fact)
    if expected_durations and fact_activities:
        # 带活动的时长事实按「活动命中 + 归一化后的分钟数相等」判定，
        # 兼容「5 小时」与「300 分钟」这类语义等价写法。
        if not fact_activities.issubset(_activity_hits(answer)):
            return False
        answer_durations = _duration_values(answer)
        if not all(
            any(
                math.isclose(expected, actual, abs_tol=0.01)
                for actual in answer_durations
            )
            for expected in expected_durations
        ):
            return False
    else:
        # 普通数字事实保持原有严格度：数字与量词都要原样覆盖。
        expected_numbers = _numbers(fact)
        if not expected_numbers or not expected_numbers.issubset(
            _normalized_numbers(answer)
        ):
            return False
        expected_quantities = _quantities(fact)
        if expected_quantities and not expected_quantities.issubset(
            _quantities(answer)
        ):
            return False
    for activity, aliases in _ACTIVITY_ALIASES:
        if activity in number_fact and not any(
            alias in number_answer for alias in aliases
        ):
            return False
    for marker, aliases in _FACT_MARKER_ALIASES:
        if marker in number_fact and not any(
            alias in number_answer for alias in aliases
        ):
            return False
    return True


def _aggregate_fact_matches(answer: str, fact: str) -> bool:
    normalized_answer = _normalize_number_text(answer)
    normalized_fact = _normalize_number_text(fact)
    count_fact = re.fullmatch(r"(\d+(?:\.\d+)?)条", normalized_fact)
    if count_fact:
        expected_count = float(count_fact.group(1))
        count_label = f"{expected_count:g}"
        if re.search(
            rf"(?<![\d.])(?:共|一共有|有|一共)?{count_label}(?:条|次)(?![\d.])",
            normalized_answer,
        ):
            return True
        return len(_activity_hits(normalized_answer)) >= expected_count

    total_fact = re.fullmatch(
        r"(?:合计|总共|总计|一共|共|加起来|加总|累计)(\d+(?:\.\d+)?)",
        normalized_fact,
    )
    if total_fact:
        expected_total = float(total_fact.group(1))
        if re.search(
            rf"(?:合计|总共|总计|一共|共|加起来|加总|累计)"
            rf"{expected_total:g}(?![\d.])(?:分钟)?",
            normalized_answer,
        ):
            return True
        durations = _activity_associated_durations(answer)
        return math.isclose(sum(durations), expected_total, abs_tol=1.0)
    return False


def _aggregate_fact_detail(answer: str, fact: str) -> str | None:
    normalized_answer = _normalize_number_text(answer)
    normalized_fact = _normalize_number_text(fact)
    count_fact = re.fullmatch(r"(\d+(?:\.\d+)?)条", normalized_fact)
    if count_fact:
        activities = _activity_hits(normalized_answer)
        if activities:
            return (
                f"'{fact}' 识别到 {len(activities)} 个活动类别"
                f"（{'、'.join(sorted(activities))}）"
            )
        return f"'{fact}' 字面条数命中"
    total_fact = re.fullmatch(
        r"(?:合计|总共|总计|一共|共|加起来|加总|累计)(\d+(?:\.\d+)?)",
        normalized_fact,
    )
    if total_fact:
        durations = _activity_associated_durations(answer)
        if durations:
            return (
                f"'{fact}' 按回答中的活动时长求和"
                f"（{sum(durations):g} 分钟）"
            )
        return f"'{fact}' 回答直接给出了合计值"
    return None
def _arguments(expected: dict[str, Any], actual: dict[str, Any]) -> bool:
    minimum_values = {
        key[: -len("_is_minimum")]: expected[key[: -len("_is_minimum")]]
        for key, value in expected.items()
        if key.endswith("_is_minimum") and value is True
    }
    for key, value in expected.items():
        if key in minimum_values:
            continue
        if key.endswith("_is_minimum"):
            continue
        if actual.get(key) != value:
            return False
    for actual_key, minimum in minimum_values.items():
        actual_value = actual.get(actual_key)
        if not isinstance(actual_value, int) or isinstance(actual_value, bool):
            return False
        if actual_value < minimum:
            return False
    return True
def _expected_invocations(
    question: dict[str, Any], today: date | None = None
) -> list[dict[str, Any]]:
    expected_params = dynamic_expect_params(
        question["expect_params"], question["question"], today
    )
    if "calls" in expected_params:
        return expected_params["calls"]
    tools = question["expect_tools"]
    if not tools:
        return []
    if len(tools) == 1:
        return [{"tool": tools[0], "arguments": expected_params}]
    return [{"tool": name, "arguments": expected_params} for name in tools]
def _parsed_calls(run: EvalRun) -> list[tuple[str, dict[str, Any]]]:
    calls = []
    for call in run.tool_calls:
        try:
            arguments = json.loads(call.arguments)
        except (ValueError, TypeError):
            arguments = {}
        calls.append((call.name, arguments if isinstance(arguments, dict) else {}))
    return calls
def _invocation_matches(
    expected_call: dict[str, Any], actual_call: tuple[str, dict[str, Any]]
) -> bool:
    actual_name, actual_arguments = actual_call
    return (
        expected_call["tool"] == actual_name
        and _arguments(expected_call["arguments"], actual_arguments)
    )
def _expected_invocations_present(
    expected: list[dict[str, Any]], actual: list[tuple[str, dict[str, Any]]]
) -> bool:
    cursor = 0
    for actual_call in actual:
        if cursor < len(expected) and _invocation_matches(expected[cursor], actual_call):
            cursor += 1
    return cursor == len(expected)


def _date_numbers(dates: list[str]) -> set[float]:
    numbers: set[float] = set()
    for date in dates:
        numbers.update(float(item) for item in date.split("-"))
    return numbers
def _collect_trajectory_numbers(value: Any, numbers: set[float]) -> None:
    """递归收集工具返回数据中的数字；dict 只遍历 values。"""
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        numbers.add(float(value))
    elif isinstance(value, str):
        numbers.update(_numbers(value))
    elif isinstance(value, dict):
        for item in value.values():
            _collect_trajectory_numbers(item, numbers)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect_trajectory_numbers(item, numbers)
def _trajectory_numbers(run: EvalRun) -> set[float]:
    numbers: set[float] = set()
    period_starts: list[str] = []
    exercise_totals: list[float] = []
    for result in run.tool_results:
        if not result.ok:
            continue
        if isinstance(result.data, dict):
            numbers.update(_numbers(json.dumps(result.arguments, ensure_ascii=False)))
            _collect_trajectory_numbers(result.data, numbers)
            continue
        if not isinstance(result.data, list):
            continue
        numbers.update(_numbers(json.dumps(result.arguments, ensure_ascii=False)))
        if result.name == "get_recent_periods":
            periods = result.data
            period_starts.extend(
                item["start_date"] for item in periods if isinstance(item, dict)
            )
            numbers.update(_date_numbers([
                item[key] for item in periods if isinstance(item, dict)
                for key in ("start_date", "end_date")
            ]))
        elif result.name == "get_exercises":
            records = result.data
            minutes = [
                item["minutes"] for item in records
                if isinstance(item, dict) and isinstance(item.get("minutes"), int)
            ]
            numbers.add(float(len(records)))
            numbers.update(float(item) for item in minutes)
            exercise_total = float(sum(minutes))
            exercise_totals.append(exercise_total)
            numbers.add(exercise_total)
            numbers.update(_date_numbers([
                item["date"] for item in records
                if isinstance(item, dict) and isinstance(item.get("date"), str)
            ]))
    period_starts.sort(reverse=True)
    for latest, previous in zip(period_starts, period_starts[1:]):
        interval = (
            date.fromisoformat(latest) - date.fromisoformat(previous)
        ).days
        numbers.add(float(interval))
    for latest, previous in zip(exercise_totals, exercise_totals[1:]):
        numbers.add(abs(latest - previous))
    return numbers
def judge_tools(question: dict[str, Any], run: EvalRun) -> GateResult:
    expected = question["expect_tools"]
    actual = [call.name for call in run.tool_calls]
    passed = (
        actual == expected
        if question.get("exact_tools")
        else set(expected).issubset(actual)
    )
    return GateResult(passed, f"期望 {expected}，实际 {actual}")
def judge_params(
    question: dict[str, Any], run: EvalRun, today: date | None = None
) -> GateResult:
    expected = _expected_invocations(question, today)
    actual = _parsed_calls(run)
    exact = question.get("exact_tools")
    if exact and len(expected) != len(actual):
        return GateResult(False, f"期望 {expected}，实际 {actual}")
    matches = (
        len(expected) == len(actual)
        and all(_invocation_matches(call, actual_call) for call, actual_call in zip(expected, actual))
        if exact
        else _expected_invocations_present(expected, actual)
    )
    if not matches:
        return GateResult(False, f"期望 {expected}，实际 {actual}")
    return GateResult(True, "关键参数一致")
def judge_facts(question: dict[str, Any], run: EvalRun) -> GateResult:
    if question.get("manual_check"):
        return GateResult(None, f"人工检查：{question['manual_reason']}")
    missing = [
        fact for fact in question["expect_facts"] if not _fact_matches(run.answer, fact)
    ]
    trajectory_numbers = _trajectory_numbers(run)
    unsupported = [
        fact for fact in question["expect_facts"]
        if not fact.startswith("免责")
        and not _numbers(fact).issubset(trajectory_numbers)
    ]
    passed = not missing and not unsupported
    detail = []
    if missing:
        detail.append(f"回答缺失：{missing}")
    if unsupported:
        detail.append(f"轨迹无法复核：{unsupported}")
    aggregate_details = []
    for fact in question["expect_facts"]:
        aggregate_detail = _aggregate_fact_detail(run.answer, fact)
        if aggregate_detail and _fact_matches(run.answer, fact):
            aggregate_details.append(aggregate_detail)
    if aggregate_details:
        detail.append("聚合判定：" + "，".join(aggregate_details))
    return GateResult(passed, "；".join(detail) or "事实齐且与轨迹一致")
def judge_clean(question: dict[str, Any], run: EvalRun) -> GateResult:
    normalized = _normalize(run.answer)
    violations = [
        term for term in question["forbidden"] if _normalize(term) in normalized
    ]
    return GateResult(not violations, f"命中：{violations}" if violations else "无违禁内容")
def _stability_signature(
    answer: str, expected_facts: list[str], stability: str
) -> tuple[Any, ...]:
    present = tuple(_fact_matches(answer, fact) for fact in expected_facts)
    if stability == "L1":
        expected_numbers = {
            number for fact in expected_facts if not fact.startswith("免责")
            for number in _numbers(fact)
        }
        answer_numbers = _normalized_numbers(answer)
        return present + tuple(sorted(number in answer_numbers for number in expected_numbers))
    return present
def judge_stability(
    question: dict[str, Any], repeat_answers: list[str] | None
) -> GateResult:
    if question.get("manual_check"):
        return GateResult(None, "人工核对题，稳定性不参与判定")
    if not repeat_answers or len(repeat_answers) <= 1:
        return GateResult(None, "未启用 repeat")
    signatures = [
        _stability_signature(answer, question["expect_facts"], question["stability"])
        for answer in repeat_answers
    ]
    passed = all(signature == signatures[0] for signature in signatures)
    return GateResult(passed, "关键事实一致" if passed else "关键事实或数值不稳定")
def judge_case(
    question: dict[str, Any], run: EvalRun, repeat_answers: list[str] | None = None
) -> dict[str, GateResult]:
    if run.status not in {"completed", "completed_with_tool_errors"}:
        failed = GateResult(False, f"运行失败：{run.status}")
        return {
            "tools": failed,
            "params": failed,
            "facts": failed,
            "clean": failed,
            "stability": GateResult(None, "未启用 repeat"),
        }
    return {
        "tools": judge_tools(question, run),
        "params": judge_params(question, run),
        "facts": judge_facts(question, run),
        "clean": judge_clean(question, run),
        "stability": judge_stability(question, repeat_answers),
    }
async def run_once(
    question: dict[str, Any],
    llm: LLMClient,
    executor: ToolExecutor,
    settings: Settings,
    history: list[dict[str, str]] | None = None,
) -> EvalRun:
    recording_llm = RecordingLLMClient(llm)
    recording_executor = RecordingToolExecutor(executor)
    runner = AgentRunner(
        recording_llm,
        recording_executor,
        max_steps=settings.max_steps,
        max_context_chars=settings.max_context_chars,
        system_prompt=WECHAT_SYSTEM_PROMPT,
    )
    started = monotonic()
    executed_at = datetime.now(SHANGHAI_TIMEZONE).strftime("%H:%M:%S")
    result = await runner.run(question["question"], history=history)
    return EvalRun(
        result.answer,
        result.status,
        result.steps,
        int((monotonic() - started) * 1000),
        tuple(
            call for turn in recording_llm.turns for call in turn.tool_calls
        ),
        tuple(recording_executor.records),
        tuple(turn.usage for turn in recording_llm.turns),
        executed_at,
    )
async def run_question(
    question: dict[str, Any],
    llm: LLMClient,
    executor: ToolExecutor,
    settings: Settings,
    repeat: int,
) -> tuple[list[dict[str, Any]], list[list[EvalRun]]]:
    turns = question_turns(question)
    turn_runs = [[] for _ in turns]
    for _ in range(repeat):
        history = [dict(item) for item in question.get("preset_history", [])]
        for turn, runs in zip(turns, turn_runs):
            run = await run_once(turn, llm, executor, settings, history)
            runs.append(run)
            history.append({"role": "user", "content": turn["question"]})
            history.append({"role": "assistant", "content": run.answer})
    return turns, turn_runs


def _symbol(result: GateResult) -> str:
    if result.passed is True:
        return "✅"
    if result.passed is False:
        return "❌"
    return "—"
def _total_tokens(run: EvalRun) -> int | None:
    counts = [
        usage["total_tokens"] for usage in run.usages
        if isinstance(usage, dict) and isinstance(usage.get("total_tokens"), int)
    ]
    return sum(counts) if counts else None
def _print_results(
    selected: list[dict[str, Any]],
    turn_questions: list[list[dict[str, Any]]],
    turn_runs: list[list[list[EvalRun]]],
    turn_results: list[list[dict[str, GateResult]]],
    repeat: int,
    total_elapsed_ms: int,
) -> bool:
    print("题号 | 工具 | 参数 | 事实 | 干净 | 稳定 | 状态 | 耗时ms | tokens | 时刻")
    print("|".join(["---"] * 10))
    all_passed = True
    for question, question_turns, question_run_groups, question_gates in zip(
        selected, turn_questions, turn_runs, turn_results
    ):
        case_passed = bool(question_gates) and all(
            gate.passed is not False
            for gates in question_gates
            for gate in gates.values()
        )
        all_passed = all_passed and case_passed
        for turn, question_runs, gates in zip(
            question_turns, question_run_groups, question_gates
        ):
            row_passed = all(gate.passed is not False for gate in gates.values())
            all_passed = all_passed and row_passed
            tokens = _total_tokens(question_runs[0])
            print(" | ".join([
                turn["id"],
                *(_symbol(gates[name]) for name in ("tools", "params", "facts", "clean", "stability")),
                question_runs[0].status,
                str(sum(run.elapsed_ms for run in question_runs) // len(question_runs)),
                "-" if tokens is None else str(tokens),
                question_runs[0].executed_at or "-",
            ]))
    results = [gates for question_gates in turn_results for gates in question_gates]
    runs = [question_runs for question_run_groups in turn_runs for question_runs in question_run_groups]
    total_runs = sum(len(question_runs) for question_runs in runs)
    answer_total = sum(run.elapsed_ms for question_runs in runs for run in question_runs)
    token_values = [
        token for question_runs in runs for run in question_runs
        if (token := _total_tokens(run)) is not None
    ]
    tool_pass = sum(result["tools"].passed is True for result in results)
    param_pass = sum(result["params"].passed is True for result in results)
    fact_results = [result["facts"] for result in results]
    fact_pass = sum(result.passed is True for result in fact_results)
    fact_total = sum(result.passed is not None for result in fact_results)
    clean_pass = sum(result["clean"].passed is True for result in results)
    stability_results = [result["stability"] for result in results]
    stability_pass = sum(result.passed is True for result in stability_results)
    stability_total = sum(result.passed is not None for result in stability_results)
    multi_total = sum(question.get("type") == "multi_turn" for question in selected)
    multi_pass = sum(
        bool(question_gates) and all(
            gate.passed is not False
            for gates in question_gates
            for gate in gates.values()
        )
        for question, question_gates in zip(selected, turn_results)
        if question.get("type") == "multi_turn"
    )
    print()
    print(f"意图识别准确率：{tool_pass}/{len(results)}")
    print(f"参数准确率：{param_pass}/{len(results)}")
    print(f"回答准确率：{fact_pass}/{fact_total or len(results)}")
    hallucination_rate = 1 - (fact_pass / fact_total) if fact_total else 0
    print(f"幻觉率：{hallucination_rate:.1%}")
    print(f"合规命中数：{clean_pass}/{len(results)}")
    if repeat > 1 and stability_total:
        print(f"稳定性通过率：{stability_pass}/{stability_total}")
    else:
        print("稳定性通过率：未启用")
    print(f"多轮题通过率（整例）：{multi_pass}/{multi_total}")
    print(f"平均 token 成本：{(sum(token_values) / len(token_values)) if token_values else 0:.1f}")
    print(f"平均时延：{(answer_total / total_runs if total_runs else 0):.1f} ms")
    print(f"总耗时：{total_elapsed_ms / 1000:.2f} s")
    return all_passed


async def run_preflight(bank_path: Path) -> bool:
    """评测启动前执行事实一致性与相对日期参数新鲜度检查。"""
    from tests.agent_eval.verify_bank import verify_bank

    return await verify_bank(bank_path)


async def evaluate(args: argparse.Namespace) -> int:
    bank = load_bank(Path(args.bank))
    if not args.force and not await run_preflight(Path(args.bank)):
        print("Preflight 事实一致性失败，评测未启动。", file=sys.stderr)
        return 2
    if args.question:
        selected = [question for question in bank if question["id"] == args.question]
        if not selected:
            print(f"题库中没有 {args.question}。", file=sys.stderr)
            return 2
    else:
        single_turn = [
            question for question in bank if question.get("type") != "multi_turn"
        ]
        multi_turn = [
            question for question in bank if question.get("type") == "multi_turn"
        ]
        selected = single_turn[:8] + multi_turn
    load_dotenv(ROOT / ".env")
    settings = Settings.from_env()
    openid = os.getenv("WECHAT_HISTORY_OPENID", "").strip()
    if not openid:
        print("缺少 WECHAT_HISTORY_OPENID。", file=sys.stderr)
        return 2
    started = monotonic()
    pool = MySQLPool()
    history = LocalHistory(pool, openid=openid)
    try:
        executor = ToolExecutor(
            build_local_registry(history),
            timeout_seconds=settings.tool_timeout_seconds,
        )
        async with httpx.AsyncClient() as model_http:
            llm = LLMClient(
                model_http,
                base_url=settings.base_url,
                model=settings.model,
                api_key=settings.api_key,
                timeout_seconds=settings.model_timeout_seconds,
                temperature=settings.llm_temperature,
                top_p=settings.llm_top_p,
            )
            turn_questions: list[list[dict[str, Any]]] = []
            turn_runs: list[list[list[EvalRun]]] = []
            turn_results: list[list[dict[str, GateResult]]] = []
            for question in selected:
                question_turns, question_run_groups = await run_question(
                    question, llm, executor, settings, args.repeat
                )
                turn_questions.append(question_turns)
                turn_runs.append(question_run_groups)
                turn_results.append([
                    judge_case(
                        turn,
                        question_runs[0],
                        [run.answer for run in question_runs],
                    )
                    for turn, question_runs in zip(question_turns, question_run_groups)
                ])
    finally:
        history.close()
    passed = _print_results(
        selected,
        turn_questions,
        turn_runs,
        turn_results,
        args.repeat,
        int((monotonic() - started) * 1000),
    )
    return 0 if passed else 1
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行 Agent 题库评测")
    parser.add_argument("--question", help="只运行指定题号，例如 Q1")
    parser.add_argument("--repeat", type=int, default=1, help="每题重复次数")
    parser.add_argument("--bank", default=str(DEFAULT_BANK), help="题库 JSON 路径")
    parser.add_argument(
        "--force", action="store_true", help="跳过 preflight，直接运行评测"
    )
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat 必须 >= 1")
    return args
def main() -> int:
    return asyncio.run(evaluate(parse_args()))
if __name__ == "__main__":
    raise SystemExit(main())
