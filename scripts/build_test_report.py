"""从已归档测试文档生成单文件 HTML 测试数据报告。"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parents[1]
FUNCTIONAL_DOC = ROOT / "tests" / "docs" / "functional-test-strategy.md"
AGENT_LINK_DOC = ROOT / "tests" / "docs" / "agent-link-test.md"
METRICS_DOC = ROOT / "tests" / "docs" / "agent-metrics-eval.md"
EVAL_RUN_DIR = ROOT / "tests" / "docs" / "eval-runs"
QUESTION_BANK = ROOT / "tests" / "agent_eval" / "question_bank.json"
OUTPUT_PATH = ROOT / "tests" / "docs" / "test-report.html"


@dataclass(frozen=True)
class Table:
    headers: list[str]
    rows: list[list[str]]


@dataclass(frozen=True)
class Section:
    level: int
    title: str
    body: str


def read_text(path: Path) -> str:
    """读取 UTF-8 文档；源文件缺失时返回空串，保证报告骨架仍可生成。"""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def parse_sections(text: str) -> list[Section]:
    """按 ## / ### 标题切块，块范围截止到同级或更高级标题。"""
    matches = list(re.finditer(r"^(#{2,3})\s+(.+?)\s*$", text, re.MULTILINE))
    sections: list[Section] = []
    for index, match in enumerate(matches):
        level = len(match.group(1))
        end = len(text)
        for following in matches[index + 1 :]:
            if len(following.group(1)) <= level:
                end = following.start()
                break
        sections.append(Section(level, match.group(2).strip(), text[match.end() : end].strip()))
    return sections


def find_section(sections: Iterable[Section], prefix: str) -> Section | None:
    """按标题前缀查找章节，避免中文标题或括号变化影响定位。"""
    for section in sections:
        if section.title.startswith(prefix):
            return section
    return None


def split_row(line: str, expected_columns: int | None = None) -> list[str]:
    """拆分管道行；列数不足时补空，列数超出时合并到末列。"""
    value = line.strip()
    if value.startswith("|"):
        value = value[1:]
    if value.endswith("|"):
        value = value[:-1]
    cells = [cell.strip() for cell in value.split("|")]
    if expected_columns is not None:
        if len(cells) < expected_columns:
            cells.extend([""] * (expected_columns - len(cells)))
        elif len(cells) > expected_columns:
            cells = cells[: expected_columns - 1] + [" | ".join(cells[expected_columns - 1 :])]
    return cells


def is_separator(line: str) -> bool:
    """识别 Markdown 表格分隔行，允许冒号对齐标记。"""
    cells = split_row(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells if cell)


def parse_tables(text: str) -> list[Table]:
    """解析连续管道行中的表格，跳过非表格代码块和不成对结构。"""
    lines = text.splitlines()
    tables: list[Table] = []
    index = 0
    while index < len(lines):
        if "|" not in lines[index]:
            index += 1
            continue
        block_start = index
        while index < len(lines) and "|" in lines[index].strip():
            index += 1
        block = lines[block_start:index]
        row_index = 0
        while row_index < len(block) - 1:
            header_line = block[row_index]
            if not is_separator(block[row_index + 1]):
                row_index += 1
                continue
            headers = split_row(header_line)
            if not any(headers):
                row_index += 1
                continue
            data_rows: list[list[str]] = []
            for raw_row in block[row_index + 2 :]:
                if not raw_row.strip() or is_separator(raw_row):
                    continue
                data_rows.append(split_row(raw_row, len(headers)))
            tables.append(Table(headers, data_rows))
            row_index = len(block)
    return tables


def first_table(text: str) -> Table | None:
    tables = parse_tables(text)
    return tables[0] if tables else None


def safe_href(href: str) -> bool:
    """只允许相对链接和页内锚点，避免把外部依赖写进单文件报告。"""
    return href.startswith("#") or (not href.startswith(("http:", "https:", "//")) and "://" not in href)


def inline_markdown(value: str) -> str:
    """在已转义文本上还原链接、加粗与行内代码。"""
    escaped = escape(value)

    def replace_link(match: re.Match[str]) -> str:
        href = match.group(2)
        if not safe_href(href):
            return match.group(0)
        return f'<a href="{escape(href, quote=True)}">{match.group(1)}</a>'

    escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", replace_link, escaped)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    return escaped


def badge_fragment(symbol: str) -> str:
    """把状态符号渲染为统一胶囊。"""
    classes = {
        "✅": "pass",
        "⚠️": "warn",
        "❌": "fail",
        "⬜": "todo",
        "—": "none",
    }
    css_class = classes.get(symbol, "none")
    return f'<span class="badge b-{css_class}">{escape(symbol)}</span>'


def status_cell(value: str) -> str:
    """识别行首状态符号；避免把正文中的破折号误当状态。"""
    stripped = value.strip()
    if stripped in {"✅", "⚠️", "❌", "⬜", "—"}:
        return badge_fragment(stripped)
    for symbol in ("✅", "⚠️", "❌", "⬜"):
        if stripped.startswith(symbol):
            remainder = stripped[len(symbol) :].strip()
            return badge_fragment(symbol) + (f" {inline_markdown(remainder)}" if remainder else "")
    if stripped.startswith("—") and not stripped.startswith("——"):
        remainder = stripped[1:].strip()
        return badge_fragment("—") + (f" {inline_markdown(remainder)}" if remainder else "")
    return inline_markdown(stripped)


def render_table(
    table: Table | None,
    *,
    status_columns: Iterable[str] = (),
    token_column: str | None = None,
    token_max: int = 0,
) -> str:
    """渲染通用数据表；缺表时输出稳定降级文案。"""
    if table is None or not table.rows:
        return '<div class="empty">该区块暂无数据</div>'
    status_set = {name.strip() for name in status_columns}
    parts = ['<div class="table-wrap"><table><thead><tr>']
    for header in table.headers:
        parts.append(f"<th>{inline_markdown(header)}</th>")
    parts.append("</tr></thead><tbody>")
    for row in table.rows:
        parts.append("<tr>")
        for header, cell in zip(table.headers, row):
            content = status_cell(cell) if header in status_set else inline_markdown(cell)
            if token_column and header == token_column and token_max > 0:
                number_match = re.search(r"\d+", cell.replace(",", ""))
                if number_match:
                    width = round(int(number_match.group()) / token_max * 100, 1)
                    content = (
                        f'<span class="token-value">{escape(cell)}</span>'
                        f'<span class="token-bar" role="img" aria-label="token 占比">'
                        f'<span style="width:{width}%"></span></span>'
                    )
            parts.append(f"<td>{content}</td>")
        parts.append("</tr>")
    parts.append("</tbody></table></div>")
    return "".join(parts)


def parse_functional(text: str) -> dict[str, object]:
    """解析 L0-L5 场景、问题、汇总以及 L1 断言数。"""
    sections = parse_sections(text)
    heading_matches = list(re.finditer(r"^##\s+(\d)\.\s+(.+)$", text, re.MULTILINE))
    layers: list[dict[str, object]] = []
    for match in heading_matches:
        level_match = re.search(r"L([0-5])", match.group(2))
        if level_match is None:
            continue
        chapter_number = match.group(1)
        scenario_section = find_section(sections, f"{chapter_number}.2")
        problem_section = find_section(sections, f"{chapter_number}.3")
        layers.append(
            {
                "level": int(level_match.group(1)),
                "title": match.group(2).strip(),
                "scenario": first_table(scenario_section.body if scenario_section else ""),
                "problem": first_table(problem_section.body if problem_section else ""),
            }
        )
    strategy_section = find_section(sections, "1. 总体测试策略")
    layer_meta: dict[str, dict[str, str]] = {}
    if strategy_section:
        for line in strategy_section.body.splitlines():
            match = re.match(r"^\s*(L[0-5])\s{2,}(.+?)\s{2,}(.+?)\s{2,}(.+?)\s{2,}(.+?)\s*$", line)
            if match:
                layer_meta[match.group(1)] = {
                    "name": match.group(2).strip(),
                    "scope": match.group(3).strip(),
                    "time": match.group(4).strip(),
                    "tool": match.group(5).strip(),
                }
    summary_section = find_section(sections, "8. 测试汇总")
    summary_table = first_table(summary_section.body if summary_section else "")
    l1_assertions = 0
    l1 = next((layer for layer in layers if layer["level"] == 1), None)
    if l1 and l1["scenario"]:
        scenario_table = l1["scenario"]
        result_index = scenario_table.headers.index("测试结果") if "测试结果" in scenario_table.headers else -1
        if result_index >= 0:
            for row in scenario_table.rows:
                l1_assertions += sum(int(value) for value in re.findall(r"(\d+)\s*断言", row[result_index]))
    return {
        "layers": sorted(layers, key=lambda layer: int(layer["level"])),
        "layer_meta": layer_meta,
        "summary": summary_table,
        "l1_assertions": l1_assertions,
    }


def empty_metric_row(label: str, code: str) -> dict[str, object]:
    """生成未跑实验的占位数据。"""
    return {
        "label": label,
        "code": code,
        "intent": None,
        "hallucination": None,
        "repeat": None,
        "latency": None,
        "cost": None,
        "baseline": False,
    }


def model_code(cell: str) -> str | None:
    """从模型单元格开头解析 R/K/G 编码，例如 R<n>。"""
    match = re.match(r"^([A-Z]\d+)\b", cell.replace("**", "").strip())
    return match.group(1) if match else None


def selection_baseline_code(table: Table | None) -> str | None:
    """读取 §2.1 DeepSeek 行开头的当前基线编码。"""
    if table is None or "模型" not in table.headers:
        return None
    index = table.headers.index("模型")
    row = next((item for item in table.rows if "DeepSeek" in item[index]), None)
    return model_code(row[index]) if row else None


def selection_metric_rows(table: Table | None) -> list[dict[str, object]]:
    """提取模型选型数据；编码一律从“模型”单元格开头解析。"""
    if table is None or "模型" not in table.headers:
        return []
    index = table.headers.index("模型")
    rows = []
    for model in ("DeepSeek", "Kimi", "GPT"):
        row = next((item for item in table.rows if model in item[index]), None)
        code = model_code(row[index]) if row else None
        result = metric_row_values(table, row, model) if row else None
        result = result or empty_metric_row(model, model)
        result.update(code=code or model, baseline=model == "DeepSeek")
        rows.append(result)
    return rows

def functional_kpi(rates: list[dict[str, object]]) -> str:
    """按含未测场景的完整口径计算基础功能通过率。"""
    passed = sum(int(rate["passed"] or 0) for rate in rates)
    total = sum(int(rate["verified"] or 0) for rate in rates)
    if total == 0:
        return "--"
    percent = round(passed / total * 100, 1)
    return f"{passed}/{total} · {format_percent(percent)}%"


def parse_percent(value: str) -> float | None:
    """从表格单元格解析百分比数值。"""
    match = re.search(r"(\d+(?:\.\d+)?)\s*%", value)
    return float(match.group(1)) if match else None


def parse_number(value: str) -> float | None:
    """从表格单元格解析数值，兼容加粗和千分位。"""
    cleaned = value.replace("**", "")
    match = re.search(r"\d+(?:,\d{3})*(?:\.\d+)?", cleaned)
    return float(match.group().replace(",", "")) if match else None


def parse_metric_percent(value: str) -> float | None:
    """优先解析百分比，其次把 a/b 转为百分比。"""
    percent = parse_percent(value)
    if percent is not None:
        return percent
    fraction = re.search(r"(\d+)\s*/\s*(\d+)", value)
    if fraction:
        numerator = int(fraction.group(1))
        denominator = int(fraction.group(2))
        if denominator:
            return round(numerator / denominator * 100, 1)
    return None


def format_chart_number(value: float) -> str:
    """图表数值标签去掉多余的 .0。"""
    return f"{value:g}"


def format_percent(value: float) -> str:
    """百分比统一保留最多 1 位小数。"""
    return f"{value:.1f}".rstrip("0").rstrip(".")


def functional_layer_rates(
    summary_table: Table | None,
    layers: list[dict[str, object]],
) -> list[dict[str, object]]:
    """按 L0-L5 提取通过数，并把场景表中的未测行并入总数。"""
    scenario_tables = {
        int(layer["level"]): layer["scenario"] for layer in layers
    }
    rates: list[dict[str, object]] = []
    for level in range(6):
        row = None
        if summary_table:
            row = next((item for item in summary_table.rows if f"L{level}" in item[0]), None)
        scenario_table = scenario_tables.get(level)
        untested = 0
        if scenario_table is not None and "是否测试" in scenario_table.headers:
            test_index = scenario_table.headers.index("是否测试")
            untested = sum(
                1
                for scenario_row in scenario_table.rows
                if scenario_row[test_index].strip().startswith("⬜")
            )
        if row is None or len(row) < 3:
            rates.append({"level": level, "passed": None, "verified": untested})
            continue
        passed_match = re.search(r"\d+", row[2].replace(",", ""))
        verified_match = re.search(r"\d+", row[1].replace(",", ""))
        passed = int(passed_match.group()) if passed_match else None
        verified = int(verified_match.group()) if verified_match else None
        rates.append(
            {
                "level": level,
                "passed": passed,
                "verified": (verified or 0) + untested,
            }
        )
    return rates


def agent_status_totals(chapters: list[dict[str, object]]) -> dict[str, int]:
    """汇总 Agent 链路全部状态计数。"""
    totals = {symbol: 0 for symbol in ("✅", "⚠️", "⬜", "—", "❌")}
    for chapter in chapters:
        counts: dict[str, int] = chapter["counts"]
        for symbol, count in counts.items():
            totals[symbol] = totals.get(symbol, 0) + count
    return totals


def experiment_key(group: str) -> str | None:
    """把实验组名称映射为稳定键；§2.2 采样组按 D<n> 命名。"""
    cleaned = group.replace("**", "").strip()
    match = re.match(r"(D\d+)\b", cleaned)
    return match.group(1) if match else None


def metric_row_values(table: Table, row: list[str], label: str) -> dict[str, object] | None:
    """从评测表行提取三张图共用的核心指标与成本数据。"""
    headers = table.headers
    if not {
        "意图准确率",
        "幻觉率",
        "重复执行通过率",
        "平均耗时",
        "平均成本",
    }.issubset(headers):
        return None
    intent = parse_percent(row[headers.index("意图准确率")])
    if intent is None:
        return None
    return {
        "label": label,
        "intent": intent,
        "hallucination": parse_percent(row[headers.index("幻觉率")]),
        "repeat": parse_percent(row[headers.index("重复执行通过率")]),
        "latency": parse_number(row[headers.index("平均耗时")]),
        "cost": parse_number(row[headers.index("平均成本")]),
        "baseline": False,
    }

def metric_trend_rows(
    trend_table: Table | None,
    baseline_code: str | None = None,
) -> list[dict[str, object]]:
    """提取 §2.3 迭代轮次表，按 R 编号排序；参数扫描组不进入本图。"""
    if trend_table is None:
        return []
    required_headers = {
        "轮次",
        "意图",
        "回答",
        "幻觉",
        "稳定",
        "平均 token",
        "平均时延",
    }
    if not required_headers.issubset(trend_table.headers):
        return []
    headers = trend_table.headers
    row_map: dict[int, list[str]] = {}
    for row in trend_table.rows:
        round_match = re.fullmatch(r"R(\d+)", row[headers.index("轮次")].replace("**", "").strip())
        if round_match:
            row_map[int(round_match.group(1))] = row
    rows: list[dict[str, object]] = []
    for round_number in sorted(row_map):
        row = row_map[round_number]
        intent = parse_metric_percent(row[headers.index("意图")])
        if intent is None:
            continue
        rows.append(
            {
                "label": f"R{round_number}",
                "intent": intent,
                "hallucination": parse_metric_percent(row[headers.index("幻觉")]),
                "answer": parse_metric_percent(row[headers.index("回答")]),
                "repeat": parse_metric_percent(row[headers.index("稳定")]),
                "cost": parse_number(row[headers.index("平均 token")]),
                "latency": parse_number(row[headers.index("平均时延")]),
                "baseline": f"R{round_number}" == baseline_code,
            }
        )
    return rows


def latency_baseline_value(
    rows: list[dict[str, object]],
    baseline_label: str | None = None,
) -> float | None:
    """解析耗时基线：优先调用方指定标签，其次 baseline 行，最后一行兜底。"""
    if not rows:
        return None
    target: dict[str, object] | None = None
    if baseline_label:
        label = str(baseline_label)
        target = next((row for row in rows if str(row.get("label")) == label), None)
        if target is None:
            baseline_match = re.search(r"R\d+", label, re.IGNORECASE)
            if baseline_match:
                baseline_code = baseline_match.group(0).upper()
                target = next(
                    (row for row in rows if str(row.get("label")) == baseline_code),
                    None,
                )
    if target is None:
        target = next((row for row in rows if row.get("baseline")), None)
    if target is None:
        target = rows[-1]
    value = target.get("latency")
    return float(value) if value is not None else None


def trend_round_range(trend_rows: list[dict[str, object]]) -> str:
    """按实际解析出的轮次生成展示范围，例如 R1–Rn。"""
    labels = [str(row["label"]) for row in trend_rows]
    return f"{labels[0]}–{labels[-1]}" if labels else "未解析"


def validate_trend_rounds(labels: list[str], baseline_code: str | None = None) -> None:
    """校验迭代趋势为连续的 R1..Rn（n ≥ 9），且包含文档声明的当前基线。"""
    numbers: list[int] = []
    for label in labels:
        match = re.fullmatch(r"R(\d+)", label)
        if match is None:
            raise RuntimeError(f"迭代趋势自检失败：非法轮次 {label!r}")
        numbers.append(int(match.group(1)))
    expected = list(range(1, len(numbers) + 1))
    if numbers != expected:
        raise RuntimeError(f"迭代趋势自检失败：轮次应为连续的 R1–R{len(numbers)}，实际 {labels}")
    if len(numbers) < 9:
        raise RuntimeError(f"迭代趋势自检失败：至少需要 9 个轮次，实际 {len(numbers)} 个")
    if baseline_code and baseline_code not in labels:
        raise RuntimeError(f"迭代趋势自检失败：未包含当前基线 {baseline_code}，实际 {labels}")


def sampling_metric_rows(table: Table | None) -> list[dict[str, object]]:
    """提取 §2.2 参数扫描数据；首行 D 组为当前采样基线。"""
    if table is None or "实验组" not in table.headers:
        return []
    headers = table.headers
    index = headers.index("实验组")
    row_map: dict[str, list[str]] = {}
    for row in table.rows:
        key = experiment_key(row[index])
        if key:
            row_map[key] = row
    keys = sorted(row_map, key=lambda key: int(key[1:]))
    baseline_key = keys[0] if keys else None
    rows = []
    for key in keys:
        row = row_map[key]
        values = metric_row_values(table, row, key)
        if values is not None:
            temperature = row[headers.index("Temperature")].replace("**", "").strip()
            top_p = row[headers.index("Top_p")].replace("**", "").strip()
            values["code"] = f"t={temperature} / p={top_p}"
            values["baseline"] = key == baseline_key
            rows.append(values)
    return rows

def baseline_metric_rows(metrics_table: Table | None) -> list[dict[str, object]]:
    """提取当前基线的核心指标百分比。"""
    metric_names = ("意图识别", "参数准确率", "回答准确率", "合规", "多轮整例", "幻觉率")
    rows: list[dict[str, object]] = []
    for name in metric_names:
        value = metric_value(metrics_table, name)
        rows.append({"name": name, "value": parse_metric_percent(value)})
    return rows


def svg_text(
    x: float,
    y: float,
    text: str,
    *,
    anchor: str = "middle",
    fill: str = "#374151",
    size: int = 12,
    weight: int = 400,
    transform: str | None = None,
) -> str:
    """生成统一样式的 SVG 文本节点。"""
    transform_attr = f' transform="{escape(transform, quote=True)}"' if transform else ""
    return (
        f'<text x="{x:g}" y="{y:g}" text-anchor="{anchor}" fill="{fill}" '
        f'font-size="{size}" font-weight="{weight}"{transform_attr}>{escape(text)}</text>'
    )


def chart_svg(width: int, height: int, title: str, body: str, class_name: str | None = None) -> str:
    """生成响应式内联 SVG 外壳。"""
    return (
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title, quote=True)}"'
        + (f' class="{escape(class_name, quote=True)}"' if class_name else "")
        + ">"
        f"<title>{escape(title)}</title>{body}</svg>"
    )


def render_donut_chart(
    entries: list[tuple[str, int, str]],
    *,
    title: str,
    center_top: str,
    center_bottom: str,
    center_top_color: str = "#16a34a",
    width: int = 540,
    height: int = 240,
    center_x: int = 115,
    center_y: int = 120,
    radius: int = 82,
    center_top_size: int = 23,
    center_bottom_size: int = 12,
    legend_start_y: int = 52,
    legend_gap: int = 32,
    legend_size: int = 12,
    legend_x: int = 235,
    legend_text_x: int = 258,
    show_legend: bool = True,
    empty_ring: bool = False,
    svg_class: str | None = None,
    body_shift_x: int = 0,
) -> str:
    """按统一环形图样式渲染饼图；0 值只保留在图例。"""
    circumference = 2 * math.pi * radius
    total = sum(count for _, count, _ in entries)
    if total == 0:
        if empty_ring:
            body = (
                f'<circle cx="{center_x}" cy="{center_y}" r="{radius}" fill="none" '
                f'stroke="#e5e7eb" stroke-width="32" stroke-dasharray="{circumference:g} {circumference:g}" '
                f'transform="rotate(-90 {center_x} {center_y})"/>'
                + svg_text(
                    center_x,
                    center_y,
                    center_top,
                    fill="#6b7280",
                    size=center_top_size,
                    weight=650,
                )
            )
        else:
            body = svg_text(center_x, center_y, "暂无数据", fill="#6b7280", size=14)
        if body_shift_x:
            body = f'<g transform="translate({body_shift_x:g}, 0)">{body}</g>'
        return chart_svg(width, height, title, body, svg_class)
    parts = []
    offset = 0.0
    for _, count, color in entries:
        if count == 0:
            continue
        length = circumference * count / total
        parts.append(
            f'<circle cx="{center_x}" cy="{center_y}" r="{radius}" fill="none" '
            f'stroke="{color}" stroke-width="32" stroke-linecap="butt" '
            f'stroke-dasharray="{length:g} {circumference - length:g}" '
            f'stroke-dashoffset="{-offset:g}" transform="rotate(-90 {center_x} {center_y})"/>'
        )
        offset += length
    parts.append(svg_text(center_x, center_y - 2, center_top, fill=center_top_color, size=center_top_size, weight=700))
    parts.append(svg_text(center_x, center_y + 24, center_bottom, fill="#374151", size=center_bottom_size, weight=650))
    if show_legend:
        for index, (label, count, color) in enumerate(entries):
            y = legend_start_y + index * legend_gap
            parts.append(f'<rect x="{legend_x}" y="{y - 10}" width="14" height="14" rx="4" fill="{color}"/>')
            legend_text = f"{label}（{count}）"
            parts.append(svg_text(legend_text_x, y, legend_text, anchor="start", fill="#374151", size=legend_size))
    body = "".join(parts)
    if body_shift_x:
        body = f'<g transform="translate({body_shift_x:g}, 0)">{body}</g>'
    return chart_svg(width, height, title, body, svg_class)


def render_status_donut(counts: dict[str, int]) -> str:
    """渲染 Agent 链路全量状态环形图。"""
    colors = {"✅": "#16a34a", "⚠️": "#d97706", "⬜": "#6b7280", "—": "#9ca3af", "❌": "#dc2626"}
    symbols = ("✅", "⚠️", "⬜", "—", "❌")
    status_names = {"✅": "通过", "⚠️": "部分通过", "⬜": "待做", "—": "不适用", "❌": "缺陷确认"}
    entries = [(f"{symbol} {status_names[symbol]}", counts.get(symbol, 0), colors[symbol]) for symbol in symbols]
    total = sum(counts.values())
    pass_count = counts.get("✅", 0)
    pass_percent = pass_count / total * 100 if total else 0
    return render_donut_chart(
        entries,
        title="全链路状态分布",
        center_top=format_percent(pass_percent) + "%",
        center_bottom=f"✅ {pass_count}/{total}",
        width=540,
        height=440,
        center_x=166,
        center_y=220,
        radius=150,
        center_top_size=30,
        center_bottom_size=15,
        legend_start_y=130,
        legend_gap=38,
        legend_size=14,
        legend_x=345,
        legend_text_x=368,
        svg_class="status-donut",
    )


DEFAULT_TREND_SERIES = (
    ("意图准确率", "intent", "#2563eb", "none", -12),
    ("幻觉率", "hallucination", "#dc2626", "6 5", -12),
    ("重复执行通过率", "repeat", "#16a34a", "9 5 2 5", 20),
)

SELECTION_SERIES = (
    ("意图准确率", "intent", "#2563eb", "none", -12),
    ("幻觉率", "hallucination", "#dc2626", "6 5", -12),
)

ITERATION_SERIES = (
    ("意图准确率", "intent", "#2563eb", "none", -12),
    ("幻觉率", "hallucination", "#dc2626", "6 5", -12),
    ("回答准确率", "answer", "#16a34a", "9 5 2 5", 20),
)


def render_trend_chart(
    rows: list[dict[str, object]],
    *,
    title: str = "迭代轮次趋势",
    detailed_axis: bool = False,
    series: tuple[tuple[str, str, str, str, int], ...] = DEFAULT_TREND_SERIES,
    baseline_label: str | None = None,
) -> str:
    """渲染折线比例 + 灰色耗时柱的双轴组合图。"""
    width = max(820, 110 * len(rows))
    height = 420
    left, right, top, bottom = 64, width - 82, 46, 300
    parts = [
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{bottom}" stroke="#94a3b8"/>',
        f'<line x1="{right}" y1="{top}" x2="{right}" y2="{bottom}" stroke="#94a3b8"/>',
        f'<line x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}" stroke="#94a3b8"/>',
    ]
    for percent in range(0, 101, 20):
        y = bottom - (bottom - top) * percent / 100
        parts.append(f'<line x1="{left}" y1="{y:g}" x2="{right}" y2="{y:g}" stroke="#e5e7eb"/>')
        parts.append(svg_text(left - 8, y + 4, f"{percent}%", anchor="end", fill="#6b7280", size=11))
    parts.append(
        svg_text(
            left - 30,
            (top + bottom) / 2,
            "比例",
            fill="#6b7280",
            size=12,
            transform=f"rotate(-90 {left - 30} {(top + bottom) / 2:g})",
        )
    )
    latency_values = [
        float(row["latency"])
        for row in rows
        if row.get("latency") is not None
    ]
    latency_max = max(200, int(math.ceil(max(latency_values, default=0) / 200) * 200))
    for index in range(5):
        value = latency_max * index / 4
        y = bottom - (bottom - top) * index / 4
        parts.append(
            svg_text(
                right + 8,
                y + 4,
                f"{format_chart_number(value)}ms",
                anchor="start",
                fill="#6b7280",
                size=11,
            )
        )
    parts.append(
        svg_text(
            width - 18,
            (top + bottom) / 2,
            "耗时（ms）",
            fill="#6b7280",
            size=12,
            transform=f"rotate(90 {width - 18} {(top + bottom) / 2:g})",
        )
    )
    if not rows:
        parts.append(svg_text((left + right) / 2, (top + bottom) / 2, "暂无数据", fill="#6b7280", size=14))
        return chart_svg(width, height, title, "".join(parts))

    plot_left, plot_right = left + 18, right - 18
    group_step = (plot_right - plot_left) / len(rows)
    x_positions = [plot_left + group_step * (index + 0.5) for index in range(len(rows))]
    bar_width = min(56.0, group_step * 0.4)
    bar_width = max(12.0, bar_width)

    for x, row in zip(x_positions, rows):
        latency = row.get("latency")
        if latency is None:
            parts.append(svg_text(x, bottom - 8, "未跑", fill="#9ca3af", size=10, weight=650))
            continue
        bar_height = (bottom - top) * float(latency) / latency_max
        parts.append(
            f'<rect class="latency-bar" x="{x - bar_width / 2:g}" y="{bottom - bar_height:g}" '
            f'width="{bar_width:g}" height="{bar_height:g}" rx="4" fill="#9ca3af" fill-opacity="0.34">'
            f'<title>{escape(str(row["label"]))} 平均耗时 {format_chart_number(float(latency))}ms</title>'
            "</rect>"
        )
        if row.get("baseline"):
            parts.append(
                f'<line x1="{x - bar_width / 2:g}" y1="{bottom - bar_height:g}" '
                f'x2="{x + bar_width / 2:g}" y2="{bottom - bar_height:g}" '
                'stroke="#4b5563" stroke-width="1.5" stroke-dasharray="4 3"/>'
            )

    baseline_latency = latency_baseline_value(rows, baseline_label)
    if baseline_latency is not None:
        baseline_y = bottom - (bottom - top) * baseline_latency / latency_max
        parts.append(
            f'<line class="latency-baseline" x1="{plot_left:g}" y1="{baseline_y:g}" '
            f'x2="{plot_right:g}" y2="{baseline_y:g}" stroke="#f59e0b" '
            'stroke-width="1.5" stroke-dasharray="6 4"/>'
        )
        parts.append(
            svg_text(
                plot_right - 4,
                max(top + 12, baseline_y - 6),
                f"基线 {format_chart_number(baseline_latency)}ms",
                anchor="end",
                fill="#b45309",
                size=11,
                weight=650,
            )
        )

    for x, row in zip(x_positions, rows):
        if not detailed_axis:
            axis_label = str(row["label"])
            if row.get("baseline"):
                axis_label = f"{axis_label}（基线）"
            parts.append(svg_text(x, 326, axis_label, fill="#4b5563", size=11))
            continue
        axis_label = str(row["label"])
        code = row.get("code")
        if code:
            parts.append(svg_text(x, 320, axis_label, fill="#1f2937", size=12, weight=650))
            baseline_suffix = " · 基线" if row.get("baseline") else ""
            parts.append(svg_text(x, 338, f"{code}{baseline_suffix}", fill="#6b7280", size=10, weight=600))
        else:
            if row.get("baseline"):
                axis_label = f"{axis_label}（基线）"
            parts.append(svg_text(x, 326, axis_label, fill="#1f2937", size=12, weight=650))
    for name, key, color, dash, label_offset in series:
        point_groups: list[list[tuple[float, float]]] = []
        current: list[tuple[float, float]] = []
        for x, row in zip(x_positions, rows):
            value = row[key]
            if value is None:
                if current:
                    point_groups.append(current)
                    current = []
                continue
            y = bottom - (bottom - top) * float(value) / 100
            current.append((x, y))
        if current:
            point_groups.append(current)
        dash_attr = "" if dash == "none" else f' stroke-dasharray="{dash}"'
        for points in point_groups:
            point_text = " ".join(f"{x:g},{y:g}" for x, y in points)
            parts.append(f'<polyline points="{point_text}" fill="none" stroke="{color}" stroke-width="2.5"{dash_attr}/>')
        for x, row in zip(x_positions, rows):
            value = row[key]
            if value is None:
                continue
            y = bottom - (bottom - top) * float(value) / 100
            parts.append(f'<circle cx="{x:g}" cy="{y:g}" r="3.6" fill="#fff" stroke="{color}" stroke-width="2"/>')
            parts.append(
                svg_text(
                    x,
                    y + label_offset,
                    format_percent(float(value)) + "%",
                    fill=color,
                    size=10,
                    weight=650,
                )
            )
    legend_y = 382
    parts.append(f'<line x1="{left}" y1="{legend_y}" x2="{left + 20}" y2="{legend_y}" stroke="#2563eb" stroke-width="2.5"/>')
    legend_x = left + 24
    parts.append(
        f'<rect x="{legend_x}" y="{legend_y - 6}" width="18" height="12" rx="2" '
        'fill="#9ca3af" fill-opacity="0.34"/>'
    )
    parts.append(svg_text(legend_x + 24, legend_y + 4, "折线=比例、柱=平均耗时", anchor="start", fill="#374151", size=11))
    legend_x += 220
    for index, (name, _, color, dash, _) in enumerate(series):
        x = legend_x + index * 155
        dash_attr = "" if dash == "none" else f' stroke-dasharray="{dash}"'
        parts.append(
            f'<line x1="{x}" y1="{legend_y}" x2="{x + 20}" y2="{legend_y}" '
            f'stroke="{color}" stroke-width="2.5"{dash_attr}/>'
        )
        parts.append(svg_text(x + 25, legend_y + 4, name, anchor="start", fill="#374151", size=11))
    return chart_svg(width, height, title, "".join(parts))


def render_grouped_metric_chart(rows: list[dict[str, object]], title: str) -> str:
    """兼容旧入口；采样扫描统一渲染为双轴组合图。"""
    return render_trend_chart(rows, title=title, detailed_axis=True)


def render_baseline_chart(rows: list[dict[str, object]]) -> str:
    """渲染当前基线核心指标柱状图。"""
    width, height = 720, 330
    left, right, top, bottom = 62, 690, 48, 248
    parts = [
        '<line x1="62" y1="48" x2="62" y2="248" stroke="#94a3b8"/>',
        '<line x1="62" y1="248" x2="690" y2="248" stroke="#94a3b8"/>',
    ]
    for percent in range(0, 101, 20):
        y = bottom - (bottom - top) * percent / 100
        parts.append(f'<line x1="62" y1="{y:g}" x2="690" y2="{y:g}" stroke="#e5e7eb"/>')
        parts.append(svg_text(50, y + 4, f"{percent}%", anchor="end", fill="#6b7280", size=11))
    parts.append(svg_text(28, 148, "百分比", fill="#6b7280", size=12, transform="rotate(-90 28 148)"))
    step = (right - left) / max(len(rows), 1)
    for index, row in enumerate(rows):
        value = row["value"]
        x = left + index * step + 25
        color = "#dc2626" if row["name"] == "幻觉率" else "#16a34a"
        if value is None:
            parts.append(svg_text(x, top - 5, "—", fill="#9ca3af", size=11))
        else:
            bar_height = (bottom - top) * float(value) / 100
            parts.append(f'<rect x="{x:g}" y="{bottom - bar_height:g}" width="54" height="{bar_height:g}" rx="5" fill="{color}"/>')
            parts.append(
                svg_text(
                    x + 27,
                    bottom - bar_height - 8,
                    format_percent(float(value)) + "%",
                    fill=color,
                    size=11,
                    weight=650,
                )
            )
        parts.append(svg_text(x + 27, 276, str(row["name"]), fill="#4b5563", size=11, transform=f"rotate(-18 {x + 27:g} 276)"))
    parts.append('<rect x="62" y="300" width="13" height="13" rx="3" fill="#16a34a"/>')
    parts.append(svg_text(81, 311, "通过类指标（越高越好）", anchor="start", fill="#374151", size=11))
    parts.append('<rect x="275" y="300" width="13" height="13" rx="3" fill="#dc2626"/>')
    parts.append(svg_text(294, 311, "幻觉率（越低越好）", anchor="start", fill="#374151", size=11))
    return chart_svg(width, height, "当前基线五关通过率", "".join(parts))


def render_functional_donuts(rates: list[dict[str, object]]) -> str:
    """渲染基础功能左侧场景分布与右侧各层通过率。"""
    names = {0: "单元测试", 1: "组件测试", 2: "接口测试", 3: "传输层", 4: "UI 端到端", 5: "真机"}
    colors = {0: "#2563eb", 1: "#0ea5e9", 2: "#14b8a6", 3: "#8b5cf6", 4: "#f97316", 5: "#9ca3af"}
    entries = []
    for rate in rates:
        level = int(rate["level"])
        count = int(rate["verified"] or 0)
        label = f"L{level} {names[level]}" + (" · 未开展" if count == 0 else "")
        entries.append((label, count, colors[level]))
    total = sum(count for _, count, _ in entries)
    layer_chart = render_donut_chart(
        entries,
        title="各层场景数分布",
        center_top=str(total),
        center_bottom="总场景数",
        center_top_color="#2563eb",
        body_shift_x=77,
    )
    rate_cards = "".join(render_layer_rate_card(rate, names[level], colors[level]) for level, rate in enumerate(rates))
    return (
        '<section class="chart-grid">'
        '<section class="panel chart-card"><h2>各层场景数分布</h2>'
        '<div class="chart-scroll chart-narrow chart-center">' + layer_chart + "</div></section>"
        '<section class="panel chart-card"><h2>各层通过率</h2>'
        '<div class="rate-grid">' + rate_cards + "</div></section>"
        "</section>"
    )


def render_layer_rate_card(rate: dict[str, object], name: str, color: str) -> str:
    """渲染单个测试层的通过率小环形图。"""
    level = int(rate["level"])
    passed = int(rate["passed"] or 0)
    total = int(rate["verified"] or 0)
    if total:
        percent = round(passed / total * 100, 1)
        center_top = f"{format_percent(percent)}%"
        caption = f"通过 {passed}/{total}"
        entries = [("通过", passed, "#16a34a" if passed == total else color)]
        if passed < total:
            entries.append(("未做", total - passed, "#9ca3af"))
    else:
        center_top = "未开展"
        caption = "未开展"
        entries = []
    chart = render_donut_chart(
        entries,
        title=f"L{level} {name} 通过率",
        center_top=center_top,
        center_bottom="",
        center_top_color="#16a34a" if total and passed == total else "#374151",
        width=170,
        height=112,
        center_x=85,
        center_y=56,
        radius=36,
        center_top_size=11,
        show_legend=False,
        empty_ring=True,
    )
    return (
        '<article class="rate-card">'
        + chart
        + f'<div class="rate-caption"><strong>L{level} {escape(name)}</strong><span>{escape(caption)}</span></div>'
        + "</article>"
    )


def render_functional(functional: dict[str, object], rates: list[dict[str, object]]) -> str:
    """渲染基础功能 Tab。"""
    layers = functional["layers"]
    parts = [
        render_functional_donuts(rates),
    ]
    for layer in layers:
        scenario_table: Table | None = layer["scenario"]
        problem_table: Table | None = layer["problem"]
        scenario_count = len(scenario_table.rows) if scenario_table else 0
        problem_count = len(problem_table.rows) if problem_table else 0
        parts.append(
            '<details class="layer-card" open><summary>'
            f'<strong>{escape(str(layer["title"]))}</strong>'
            f"<span>{scenario_count} 个场景 · {problem_count} 个问题</span></summary>"
            "<h3>场景表</h3>"
            + render_table(scenario_table, status_columns=("是否测试", "测试结果"))
            + "<h3>问题表</h3>"
            + render_table(problem_table)
            + "</details>"
        )
    parts.append('<section class="panel"><h2>测试汇总</h2>')
    parts.append(render_table(functional["summary"]))
    parts.append("</section>")
    return "".join(parts)


def parse_agent_link(text: str) -> list[dict[str, object]]:
    """解析 Agent 链路 11 个编号章节及其场景表。"""
    chapters: list[dict[str, object]] = []
    for section in parse_sections(text):
        match = re.match(r"^(\d+)\.\s+(.+)$", section.title)
        if section.level != 2 or match is None:
            continue
        table = first_table(section.body)
        counts = {"✅": 0, "⚠️": 0, "⬜": 0, "—": 0, "❌": 0}
        if table and "是否测试" in table.headers:
            index = table.headers.index("是否测试")
            for row in table.rows:
                value = row[index].strip()
                if value in counts:
                    counts[value] += 1
        chapters.append(
            {
                "number": int(match.group(1)),
                "title": match.group(2),
                "table": table,
                "counts": counts,
            }
        )
    return chapters


def clean_chapter_title(title: str) -> str:
    """清理章节标题中的重点或横切面展示注解。"""
    return re.sub(r"\s*[（(](?:重点(?:[：:][^）)]*)?|横切面)[）)]$", "", title).strip()


def render_agent_link(chapters: list[dict[str, object]]) -> str:
    """渲染 Agent 链路总览与章节明细。"""
    pass_count = sum(chapter["counts"]["✅"] for chapter in chapters)
    total_count = sum(sum(chapter["counts"].values()) for chapter in chapters)
    status_counts = agent_status_totals(chapters)
    parts = [
        '<section class="panel"><h2>11 章总览</h2>',
        f'<p class="muted">当前链路功能状态：{pass_count}/{total_count} 个 ✅ 场景。</p>',
        '<div class="overview-grid"><div class="overview-chart">',
        '<h3>全链路状态分布</h3>',
        '<div class="chart-scroll chart-narrow status-chart">' + render_status_donut(status_counts) + "</div>",
        '</div><div class="overview-table">',
        "<h3>章节状态分布</h3>",
        '<div class="table-wrap"><table><thead><tr><th>章</th><th>章节</th><th>状态分布</th><th>计数</th></tr></thead><tbody>',
    ]
    for chapter in chapters:
        counts: dict[str, int] = chapter["counts"]
        chapter_title = clean_chapter_title(str(chapter["title"]))
        chapter_total = sum(counts.values())
        segments = []
        for symbol in ("✅", "⚠️", "⬜", "—", "❌"):
            count = counts.get(symbol, 0)
            if count:
                width = round(count / chapter_total * 100, 1)
                css_class = {"✅": "pass", "⚠️": "warn", "⬜": "todo", "—": "none", "❌": "fail"}[symbol]
                segments.append(f'<span class="seg s-{css_class}" style="width:{width}%"></span>')
        count_text = " / ".join(f"{symbol} {counts.get(symbol, 0)}" for symbol in ("✅", "⚠️", "⬜", "—", "❌"))
        parts.append(
            "<tr>"
            f'<td class="num">{int(chapter["number"])}</td>'
            f"<td>{escape(chapter_title)}</td>"
            f'<td><span class="progress">{"".join(segments)}</span></td>'
            f'<td class="counts">{escape(count_text)}</td></tr>'
        )
    parts.append("</tbody></table></div></div></div></section>")
    for chapter in chapters:
        chapter_title = clean_chapter_title(str(chapter["title"]))
        parts.append(
            '<section class="panel chapter">'
            f'<h2>{int(chapter["number"])}. {escape(chapter_title)}</h2>'
            + render_table(chapter["table"], status_columns=("是否测试", "测试结果"))
            + "</section>"
        )
    return "".join(parts)


def parse_metrics(text: str) -> dict[str, object]:
    """解析评测主文档中的图例、对照表、结论与题库。"""
    sections = parse_sections(text)
    legend_section = find_section(sections, "1.2 逐题明细表怎么读")
    legend_table = first_table(legend_section.body if legend_section else "")
    legend_rows = []
    if legend_table:
        for row in legend_table.rows:
            if row[0] in {"工具", "参数", "事实", "干净", "稳定"}:
                legend_rows.append([row[0], row[1]])
    selection_section = find_section(sections, "2.1 模型选型评测")
    selection_table = first_table(selection_section.body if selection_section else "")
    model_section = find_section(sections, "2.2 模型参数评测")
    model_table = first_table(model_section.body if model_section else "")
    trend_section = find_section(sections, "2.3 迭代轮次趋势")
    trend_table = first_table(trend_section.body if trend_section else "")
    conclusion_section = find_section(sections, "2.4 结论") or find_section(sections, "2.3 结论")
    conclusion_items = []
    if conclusion_section:
        conclusion_items = [
            line.strip() for line in conclusion_section.body.splitlines() if re.match(r"^\d+\.", line.strip())
        ]
    question_section = find_section(sections, "3. 题库")
    question_table = first_table(question_section.body if question_section else "")
    return {
        "legend": Table(["关卡", "解释"], legend_rows) if legend_rows else None,
        "selection": selection_table,
        "model": model_table,
        "trend": trend_table,
        "conclusions": conclusion_items,
        "questions": question_table,
    }


def is_complete_baseline_run(path: Path) -> bool:
    """判断 run 的指标明细是否为完整基线表格。"""
    sections = parse_sections(read_text(path))
    metrics_section = find_section(sections, "指标明细")
    metrics_table = first_table(metrics_section.body if metrics_section else "")
    if metrics_table is None:
        return False
    metric_names = {row[0].strip() for row in metrics_table.rows if row}
    return {"意图识别", "幻觉率"} <= metric_names


def find_latest_baseline_run() -> Path | None:
    """按文件名选择最新的完整基线评测 run。"""
    if not EVAL_RUN_DIR.exists():
        return None
    run_files = sorted(path for path in EVAL_RUN_DIR.glob("*.md") if path.is_file())
    return next((path for path in reversed(run_files) if is_complete_baseline_run(path)), None)


def parse_run(path: Path | None) -> dict[str, object]:
    """解析最新 run 的元信息、逐题明细、指标与总结。"""
    text = read_text(path) if path else ""
    sections = parse_sections(text)
    detail_section = find_section(sections, "逐题明细")
    detail_table = first_table(detail_section.body if detail_section else "")
    metrics_section = find_section(sections, "指标明细")
    metrics_table = first_table(metrics_section.body if metrics_section else "")
    meta_section = find_section(sections, "元信息")
    meta_table = first_table(meta_section.body if meta_section else "")
    summary_paragraph = ""
    summary_source = "未找到"
    for section_name in ("总结", "结论"):
        summary_section = find_section(sections, section_name)
        if summary_section is None:
            continue
        meaningful = [line.strip() for line in summary_section.body.splitlines() if line.strip()]
        if meaningful:
            summary_paragraph = meaningful[0]
            summary_source = section_name
            break
    summary_line = ""
    if detail_section:
        for line in detail_section.body.splitlines():
            if line.strip().startswith("汇总："):
                summary_line = line.strip()
                break
    token_max = 0
    if detail_table and "tokens" in detail_table.headers:
        index = detail_table.headers.index("tokens")
        for row in detail_table.rows:
            match = re.search(r"\d+", row[index].replace(",", ""))
            if match:
                token_max = max(token_max, int(match.group()))
    return {
        "path": path,
        "meta": meta_table,
        "details": detail_table,
        "summary_line": summary_line,
        "metrics": metrics_table,
        "summary": summary_paragraph,
        "summary_source": summary_source,
        "token_max": token_max,
    }


def metric_value(metrics_table: Table | None, metric_name: str) -> str:
    """按指标名提取最新 run 的值。"""
    if metrics_table is None:
        return "--"
    for row in metrics_table.rows:
        if metric_name in row[0]:
            return row[1] if len(row) > 1 else "--"
    return "--"


def parse_question_added_at() -> tuple[dict[str, str], int]:
    """读取机器可读题库，返回入库时间索引与实际题数。"""
    try:
        bank = json.loads(QUESTION_BANK.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}, 0
    if not isinstance(bank, list):
        return {}, 0
    added_at = {
        str(item.get("id", "")).strip(): str(item.get("added_at", "—"))
        for item in bank
        if isinstance(item, dict)
    }
    return added_at, len(bank)


def render_metrics(
    metrics: dict[str, object],
    run: dict[str, object],
    added_at: dict[str, str],
    question_count: int,
) -> str:
    """渲染 Agent 评测 Tab。"""
    parts = ['<section class="panel"><h2>五关判定图例</h2><div class="legend-grid">']
    legend_table: Table | None = metrics["legend"]
    if legend_table:
        for row in legend_table.rows:
            parts.append(
                '<div class="legend-item">'
                f'<span class="badge b-pass">{escape(row[0])}</span>'
                f"<p>{inline_markdown(row[1])}</p></div>"
            )
    else:
        parts.append('<div class="empty">该区块暂无数据</div>')
    parts.append("</div></section>")

    selection_rows = selection_metric_rows(metrics["selection"])
    selection_baseline = next(
        (str(row.get("code")) for row in selection_rows if row.get("baseline")),
        "未解析",
    )
    sampling_rows = sampling_metric_rows(metrics["model"])
    sampling_labels = [str(row["label"]) for row in sampling_rows]
    sampling_baseline = next(
        (str(row["label"]) for row in sampling_rows if row.get("baseline")),
        "未解析",
    )
    sampling_range = f"{sampling_labels[0]}–{sampling_labels[-1]}" if sampling_labels else "未解析"
    sampling_scan_range = (
        f"{sampling_labels[1]}–{sampling_labels[-1]}"
        if len(sampling_labels) > 1
        else "未解析"
    )

    parts.append('<section class="panel"><h2>模型参数评测对照</h2>')
    parts.append(render_table(metrics["model"]))
    parts.append(
        '<p class="muted">'
        f'采样参数实验组 {sampling_range}，基线为 {sampling_baseline}；'
        f'模型选型当前基线 {selection_baseline}。'
        '</p>'
    )
    parts.append("</section>")

    parts.append(
        '<section class="panel chart-card"><h2>模型选型对比</h2>'
        f'<p class="muted">固定：prompt、工具、题库（{question_count} 题）、采样参数（t=0 / top_p=1.0）；变量：模型。</p>'
        '<div class="chart-scroll chart-wide">'
        + render_trend_chart(
            selection_rows,
            title="模型选型对比",
            detailed_axis=True,
            series=SELECTION_SERIES,
        )
        + "</div></section>"
    )

    parts.append(
        '<section class="panel chart-card"><h2>采样参数扫描</h2>'
        f'<p class="muted">{sampling_baseline} 为当前基线（{selection_baseline}，t=0 / top_p=1.0），{sampling_scan_range} 为采样扫描组。</p>'
        f'<p class="muted">解析依赖 §2.2 表头：实验组、Temperature、Top_p、意图准确率、幻觉率、重复执行通过率、平均耗时、平均成本；实验组按 {sampling_range} 命名。</p>'
        '<div class="chart-scroll chart-wide">'
        + render_trend_chart(sampling_rows, title="采样参数扫描", detailed_axis=True)
        + "</div></section>"
    )

    trend_rows = metric_trend_rows(metrics["trend"], selection_baseline)
    trend_range = trend_round_range(trend_rows)
    parts.append(
        '<section class="panel chart-card"><h2>迭代轮次趋势</h2>'
        f'<p class="muted">数据来自 §2.3 迭代轮次趋势（{trend_range}）；不同轮次题库规模不同，百分比不跨规模直接比较。</p>'
        f'<p class="muted">解析依赖 §2.3 表头：轮次（{trend_range}）、意图、回答、幻觉、稳定、平均 token、平均时延。</p>'
        '<div class="chart-scroll chart-wide">'
        + render_trend_chart(trend_rows, series=ITERATION_SERIES, baseline_label=selection_baseline)
        + "</div></section>"
    )

    run_path: Path | None = run["path"]
    run_name = run_path.name if run_path else "未找到评测明细"
    parts.append(
        '<section class="panel baseline"><h2>当前基线 Run</h2>'
        f'<p class="muted">数据文件：<code>{escape(run_name)}</code></p><h3>元信息</h3>'
        + render_table(run["meta"])
        + "<h3>逐题明细</h3>"
        + render_table(
            run["details"],
            status_columns=("工具", "参数", "事实", "干净", "稳定"),
            token_column="tokens",
            token_max=int(run["token_max"]),
        )
    )
    if run["summary_line"]:
        parts.append(f'<p class="summary-line">{inline_markdown(str(run["summary_line"]))}</p>')
    else:
        parts.append('<div class="empty">该区块暂无数据</div>')
    parts.append(
        '<h3>当前基线五关通过率</h3>'
        '<div class="chart-scroll chart-wide">' + render_baseline_chart(baseline_metric_rows(run["metrics"])) + "</div>"
    )
    parts.append("<h3>指标明细</h3>" + render_table(run["metrics"]))
    parts.append("<h3>总结</h3>")
    if run["summary"]:
        parts.append(f'<p class="run-summary">{inline_markdown(str(run["summary"]))}</p>')
    else:
        parts.append('<div class="empty">该区块暂无数据</div>')
    parts.append("</section>")

    question_table: Table | None = metrics["questions"]
    if question_table:
        enriched_headers = question_table.headers + ["JSON 入库时间校对"]
        enriched_rows = []
        for row in question_table.rows:
            question_id = row[0].replace("*", "").strip()
            json_time = added_at.get(question_id, "—")
            original_time = row[1] if len(row) > 1 else ""
            same = json_time == original_time.strip()
            mark = "✅ 一致" if same else ("⚠️ 不一致" if json_time != "—" else "— 未找到")
            enriched_rows.append(row + [mark])
        question_table = Table(enriched_headers, enriched_rows)
    parts.append(f'<section class="panel"><h2>题库 {question_count} 题总表</h2>')
    parts.append(render_table(question_table, status_columns=("状态", "JSON 入库时间校对")))
    parts.append("</section>")

    parts.append('<section class="panel"><h2>评测结论</h2><ol class="conclusions">')
    if metrics["conclusions"]:
        for item in metrics["conclusions"]:
            conclusion = re.sub(r"^\d+\.\s*", "", str(item))
            parts.append(f"<li>{inline_markdown(conclusion)}</li>")
    else:
        parts.append('<li class="empty">该区块暂无数据</li>')
    parts.append("</ol></section>")
    return "".join(parts)


def render_kpis(
    functional_rate: str,
    l1_assertions: int,
    agent_pass: int,
    agent_total: int,
    run: dict[str, object],
) -> str:
    """渲染四张 KPI 卡片。"""
    metrics_table: Table | None = run["metrics"]
    hallucination = metric_value(metrics_table, "幻觉率")
    intent = metric_value(metrics_table, "意图识别")
    cards = [
        ("基础功能测试通过率", functional_rate),
        ("小程序组件断言数", str(l1_assertions)),
        ("Agent 链路 ✅ 场景", f"{agent_pass}/{agent_total}"),
        ("最新评测指标", f"幻觉 {hallucination} · 意图 {intent}"),
    ]
    parts = ['<section class="kpi-grid">']
    for label, value in cards:
        parts.append(f'<article class="kpi-card"><p>{escape(label)}</p><strong>{escape(value)}</strong></article>')
    parts.append("</section>")
    return "".join(parts)


CSS = """
:root{--primary:#2563eb;--ink:#1f2937;--muted:#6b7280;--line:#e5e7eb;--pass:#16a34a;--warn:#d97706;--fail:#dc2626;--todo:#6b7280;--none:#9ca3af}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:#fff;color:var(--ink);font:14px/1.65 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
.container{max-width:1120px;margin:0 auto;padding:18px 16px 48px}.hero{padding:8px 0 16px;border-bottom:1px solid var(--line)}.hero h1{margin:0;font-size:24px;color:#111827}
.kpi-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:18px 0}.kpi-card{border:1px solid var(--line);border-radius:12px;padding:14px;background:#fff;box-shadow:0 1px 2px rgba(15,23,42,.04)}.kpi-card p{margin:0;color:var(--muted);font-size:12px}.kpi-card strong{display:block;margin:8px 0 0;font-size:21px;color:var(--primary)}
.tabs{position:sticky;top:0;z-index:20;display:flex;gap:6px;overflow:auto;padding:10px 0;background:rgba(255,255,255,.97);border-bottom:1px solid var(--line);backdrop-filter:blur(6px)}.tab-button{border:1px solid var(--line);background:#fff;color:var(--ink);border-radius:999px;padding:8px 14px;white-space:nowrap;cursor:pointer;font:inherit}.tab-button[aria-selected="true"]{border-color:var(--primary);color:#fff;background:var(--primary)}
.tab-panel,.panel h2,.panel h3,.layer-card summary{scroll-margin-top:80px}.tab-panel{display:none;margin-top:18px}.tab-panel.active{display:block}.panel{border:1px solid var(--line);border-radius:12px;padding:16px;margin:14px 0;background:#fff}.panel h2{margin:0 0 10px;font-size:18px}.panel h3{margin:18px 0 8px;font-size:15px}.muted{color:var(--muted);font-size:13px}
.chart-card{display:flex;flex-direction:column;gap:10px}.chart-scroll{overflow-x:auto}.chart-scroll svg{display:block;width:100%;height:auto}.chart-wide svg{min-width:720px}.chart-narrow svg{min-width:360px}
.chart-narrow svg{width:540px;min-width:540px}
.chart-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.chart-grid>.panel{margin:0}.chart-grid .chart-narrow svg,.overview-grid .chart-narrow svg{width:100%;min-width:360px}
.chart-center{display:flex;justify-content:center;overflow:visible}.chart-grid .chart-center svg{width:100%;height:auto;max-width:540px;min-width:0}
.status-chart{display:flex;justify-content:center;overflow:visible}.chart-scroll svg.status-donut{width:100%;height:auto;max-width:540px;min-width:0;flex:0 1 auto}
.rate-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.rate-card{display:flex;flex-direction:column;align-items:center;gap:6px;border:1px solid var(--line);border-radius:10px;padding:10px;background:#fff}.rate-card svg{display:block;width:100%;height:auto}.rate-caption{display:flex;flex-direction:column;align-items:center;gap:2px;text-align:center}.rate-caption strong{font-size:13px}.rate-caption span{color:var(--muted);font-size:12px}
.overview-grid{display:grid;grid-template-columns:minmax(0,480px) minmax(0,1fr);gap:14px;align-items:stretch}.overview-chart{display:flex;flex-direction:column;align-items:center;justify-content:center;min-width:0}.overview-chart .chart-scroll{display:flex;width:100%;align-items:center;justify-content:center}.overview-table{min-width:0}.overview-table table{min-width:560px}.overview-table th,.overview-table td{padding:4px 5px;line-height:1.35}.overview-table .progress{width:150px}.overview-table td.counts{font-size:11px;white-space:nowrap}
.table-wrap{overflow:auto;border:1px solid var(--line);border-radius:10px}table{width:100%;border-collapse:collapse;min-width:720px}th{position:sticky;top:0;z-index:2;background:#f1f5f9;text-align:left;color:#334155;font-weight:650}th,td{padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:top}tbody tr:nth-child(even){background:#fafafa}tbody tr:hover{background:#eff6ff}td.num,th.num{font-variant-numeric:tabular-nums;white-space:nowrap}
.badge{display:inline-flex;align-items:center;min-width:24px;height:22px;padding:0 8px;border-radius:999px;font-size:12px;font-weight:650;color:#fff}.b-pass{background:var(--pass)}.b-warn{background:var(--warn)}.b-fail{background:var(--fail)}.b-todo{background:var(--todo)}.b-none{background:var(--none)}
.empty{padding:12px;border:1px dashed var(--line);border-radius:10px;background:#fafafa;color:var(--muted);font-size:13px}
.layer-card{border:1px solid var(--line);border-radius:12px;margin:12px 0;background:#fff}.layer-card summary{display:flex;justify-content:space-between;gap:12px;align-items:center;padding:13px 15px;cursor:pointer}.layer-card summary span{color:var(--muted);font-size:12px}.layer-card[open] summary{border-bottom:1px solid var(--line)}.layer-card h3{margin:14px 14px 8px}
.progress{display:flex;overflow:hidden;width:min(240px,42vw);height:10px;border-radius:999px;background:#e5e7eb}.seg{display:block;height:100%}.s-pass{background:var(--pass)}.s-warn{background:var(--warn)}.s-todo{background:var(--todo)}.s-none{background:var(--none)}.s-fail{background:var(--fail)}
.legend-grid{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px}.legend-item{border:1px solid var(--line);border-radius:10px;padding:12px}.legend-item p{margin:9px 0 0;color:var(--muted);font-size:12px}.summary-line,.run-summary{margin:10px 0;padding:11px 13px;border-left:3px solid var(--primary);background:#f8fafc;border-radius:0 8px 8px 0}
.token-value{display:block;min-width:58px}.token-bar{display:block;width:110px;height:8px;margin-top:4px;border-radius:999px;background:#e5e7eb}.token-bar span{display:block;height:100%;border-radius:999px;background:var(--primary)}
.conclusions{margin:0;padding-left:20px}.conclusions li{margin:6px 0}code{padding:2px 5px;border-radius:5px;background:#eff6ff;color:#1d4ed8;font-size:12px}a{color:var(--primary);text-decoration:none}a:hover{text-decoration:underline}
@media (max-width:760px){.container{padding:12px 10px 36px}.hero h1{font-size:21px}.kpi-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.legend-grid{grid-template-columns:1fr}.panel{padding:12px}.chart-grid,.overview-grid{grid-template-columns:1fr}.rate-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.overview-table table{min-width:520px}.progress{width:48vw}}
"""


JAVASCRIPT = """
(() => {
  const buttons = Array.from(document.querySelectorAll('.tab-button'));
  const panels = Array.from(document.querySelectorAll('.tab-panel'));
  const activate = (hash) => {
    const button = buttons.find((item) => item.dataset.target === hash);
    if (!button) return;
    buttons.forEach((item) => item.setAttribute('aria-selected', String(item === button)));
    panels.forEach((item) => item.classList.toggle('active', item.id === hash));
  };
  buttons.forEach((button) => button.addEventListener('click', () => {
    history.replaceState(null, '', `#${button.dataset.target}`);
    activate(button.dataset.target);
  }));
  window.addEventListener('hashchange', () => activate(location.hash.slice(1)));
  activate(location.hash.slice(1) || 'functional');
})();
"""


def build_report() -> tuple[str, dict[str, int | str]]:
    """组装完整 HTML，并返回解析统计。"""
    functional = parse_functional(read_text(FUNCTIONAL_DOC))
    functional_rates = functional_layer_rates(functional["summary"], functional["layers"])
    agent_chapters = parse_agent_link(read_text(AGENT_LINK_DOC))
    metrics = parse_metrics(read_text(METRICS_DOC))
    latest_run_path = find_latest_baseline_run()
    run = parse_run(latest_run_path)
    added_at, question_count = parse_question_added_at()
    agent_pass = sum(chapter["counts"]["✅"] for chapter in agent_chapters)
    agent_total = sum(sum(chapter["counts"].values()) for chapter in agent_chapters)
    sampling_rows = sampling_metric_rows(metrics["model"])
    selection_rows = selection_metric_rows(metrics["selection"])
    selection_baseline = selection_baseline_code(metrics["selection"])
    trend_rows = metric_trend_rows(metrics["trend"], selection_baseline)
    trend_labels = [str(row["label"]) for row in trend_rows]
    if metrics["trend"] is not None:
        validate_trend_rounds(trend_labels, selection_baseline)
    actual_sampling_groups = tuple(str(row["label"]) for row in sampling_rows)
    if metrics["model"] is not None:
        if not actual_sampling_groups:
            raise RuntimeError("参数扫描自检失败：§2.2 未解析到 D 实验组")
        expected_groups = tuple(f"D{index}" for index in range(1, len(actual_sampling_groups) + 1))
        if actual_sampling_groups != expected_groups:
            raise RuntimeError(
                f"参数扫描自检失败：实验组应为连续的 D1–D{len(expected_groups)}，实际 {list(actual_sampling_groups)}"
            )
        baseline_groups = [str(row["label"]) for row in sampling_rows if row.get("baseline")]
        if baseline_groups != [actual_sampling_groups[0]]:
            raise RuntimeError(
                f"参数扫描自检失败：采样基线应为首个实验组 {actual_sampling_groups[0]}，实际 {baseline_groups}"
            )
    if metrics["selection"] is not None:
        if not selection_baseline:
            raise RuntimeError("模型选型自检失败：§2.1 DeepSeek 行未解析到基线编码")
        if not any(str(row.get("code")) == selection_baseline for row in selection_rows):
            raise RuntimeError(f"模型选型自检失败：未找到 {selection_baseline} 标签")

    report = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>个人历史查询 Agent · 测试数据报告</title>
<style>{CSS}</style>
</head>
<body>
<main class="container">
<header class="hero">
<h1>个人历史查询 Agent · 测试数据报告</h1>
</header>
    {render_kpis(functional_kpi(functional_rates), int(functional["l1_assertions"]), agent_pass, agent_total, run)}
<nav class="tabs" aria-label="报告分区">
<button class="tab-button" type="button" data-target="functional" aria-selected="true">基础功能测试</button>
<button class="tab-button" type="button" data-target="agent-link" aria-selected="false">Agent 链路功能</button>
<button class="tab-button" type="button" data-target="agent-eval" aria-selected="false">Agent 评测</button>
</nav>
    <section id="functional" class="tab-panel" aria-label="基础功能测试">{render_functional(functional, functional_rates)}</section>
<section id="agent-link" class="tab-panel" aria-label="Agent 链路功能测试">{render_agent_link(agent_chapters)}</section>
<section id="agent-eval" class="tab-panel" aria-label="Agent 评测">{render_metrics(metrics, run, added_at, question_count)}</section>
</main>
<script>{JAVASCRIPT}</script>
</body>
</html>
"""
    summary_match = re.search(r'<h3>总结</h3>\s*<p class="run-summary">(.+?)</p>', report, re.DOTALL)
    if summary_match is None or not summary_match.group(1).strip():
        raise RuntimeError(f"当前基线总结自检失败：来源 {run['summary_source']} 为空")
    question_title_match = re.search(r"<h2>题库 (\d+) 题总表</h2>", report)
    if question_title_match is None:
        raise RuntimeError("题库标题自检失败：未找到动态题数标题")
    if int(question_title_match.group(1)) != question_count:
        raise RuntimeError(
            f"题库标题自检失败：标题 {question_title_match.group(1)} 题，JSON {question_count} 题"
        )
    scenario_rows = sum(len(layer["scenario"].rows) if layer["scenario"] else 0 for layer in functional["layers"])
    problem_rows = sum(len(layer["problem"].rows) if layer["problem"] else 0 for layer in functional["layers"])
    stats: dict[str, int | str] = {
        "基础功能 L0-L5 场景表行数": scenario_rows,
        "基础功能 L0-L5 问题表行数": problem_rows,
        "基础功能测试汇总表行数": len(functional["summary"].rows) if functional["summary"] else 0,
        "Agent 链路章节数": len(agent_chapters),
        "Agent 链路场景表行数": agent_total,
        "Agent 评测五关图例行数": len(metrics["legend"].rows) if metrics["legend"] else 0,
        "Agent 评测模型参数对照行数": len(metrics["model"].rows) if metrics["model"] else 0,
        "迭代趋势数据点数": len(trend_rows),
        "迭代趋势轮次": "、".join(trend_labels) or "未解析",
        "参数扫描数据点数": len(sampling_rows),
        "参数扫描组": "、".join(str(row["label"]) for row in sampling_rows) or "未解析",
        "参数扫描基线": next(
            (str(row["label"]) for row in sampling_rows if row.get("baseline")),
            "未找到",
        ),
        "模型选型标签": "、".join(str(row.get("code")) for row in selection_rows) or "未解析",
        "模型选型基线": next(
            (str(row.get("code")) for row in selection_rows if row.get("baseline")),
            "未找到",
        ),
        "Agent 评测题库总表行数": len(metrics["questions"].rows) if metrics["questions"] else 0,
        "当前基线元信息行数": len(run["meta"].rows) if run["meta"] else 0,
        "当前基线逐题明细行数": len(run["details"].rows) if run["details"] else 0,
        "当前基线指标明细行数": len(run["metrics"].rows) if run["metrics"] else 0,
        "当前基线总结来源": run["summary_source"],
        "当前基线总结字数": len(str(run["summary"])),
        "question_bank.json 题目数": question_count,
        "题库标题": f"题库 {question_count} 题总表",
        "报告自检": "通过（总结非空、题库题数一致）",
        "当前基线文件": latest_run_path.name if latest_run_path else "未找到",
    }
    return report, stats


def resolve_output_path(argv: list[str] | None = None) -> Path:
    """解析报告输出路径：REPORT_OUTPUT 优先，其次 --output，最后使用默认路径。"""
    env_output = os.environ.get("REPORT_OUTPUT")
    if env_output:
        return Path(env_output).expanduser()
    parser = argparse.ArgumentParser(description="从测试文档生成单文件 HTML 报告")
    parser.add_argument("--output", type=Path, help="报告输出路径")
    args = parser.parse_args(argv)
    return args.output.expanduser() if args.output else OUTPUT_PATH


def main(argv: list[str] | None = None) -> int:
    """生成报告并输出路径与解析统计。"""
    sys.stdout.reconfigure(encoding="utf-8")
    report, stats = build_report()
    output_path = resolve_output_path(argv)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report, encoding="utf-8", newline="\n")
    print(f"输出文件：{output_path}")
    print("解析统计：")
    for name, value in stats.items():
        print(f"- {name}：{value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
