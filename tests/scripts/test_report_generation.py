"""报告生成守卫测试：文档是唯一数据源，生成器不得写死标签或数字。"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
GENERATOR = ROOT / "scripts" / "build_test_report.py"
METRICS_DOC = ROOT / "tests" / "docs" / "agent-metrics-eval.md"
RUN_DIR = ROOT / "tests" / "docs" / "eval-runs"
QUESTION_BANK = ROOT / "tests" / "agent_eval" / "question_bank.json"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _section_body(text: str, prefix: str) -> str:
    matches = list(re.finditer(r"^(#{2,3})\s+(.+?)\s*$", text, re.MULTILINE))
    for index, match in enumerate(matches):
        if not match.group(2).strip().startswith(prefix):
            continue
        end = len(text)
        for following in matches[index + 1 :]:
            if len(following.group(1)) <= len(match.group(1)):
                end = following.start()
                break
        return text[match.end() : end].strip()
    return ""


def _split_row(line: str) -> list[str]:
    value = line.strip()
    if value.startswith("|"):
        value = value[1:]
    if value.endswith("|"):
        value = value[:-1]
    return [cell.strip() for cell in value.split("|")]


def _is_separator(line: str) -> bool:
    cells = _split_row(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells if cell)


def _first_table(body: str) -> tuple[list[str], list[list[str]]] | None:
    lines = body.splitlines()
    for index in range(len(lines) - 1):
        if "|" not in lines[index] or "|" not in lines[index + 1]:
            continue
        if not _is_separator(lines[index + 1]):
            continue
        headers = _split_row(lines[index])
        rows: list[list[str]] = []
        for raw in lines[index + 2 :]:
            if not raw.strip() or "|" not in raw:
                break
            if _is_separator(raw):
                continue
            cells = _split_row(raw)
            if len(cells) < len(headers):
                cells.extend([""] * (len(headers) - len(cells)))
            elif len(cells) > len(headers):
                cells = cells[: len(headers) - 1] + [" | ".join(cells[len(headers) - 1 :])]
            rows.append(cells)
        return headers, rows
    return None


def _require_table(body: str, context: str) -> tuple[list[str], list[list[str]]]:
    table = _first_table(body)
    assert table is not None, f"{context} 未找到 Markdown 表格，文档结构可能已变化"
    return table


def _expected_baseline_run() -> str:
    for path in sorted(RUN_DIR.glob("*.md"), key=lambda item: item.name, reverse=True):
        table = _first_table(_section_body(_read(path), "指标明细"))
        if table is None:
            continue
        _, rows = table
        metric_names = {row[0].replace("**", "").strip() for row in rows if row}
        if {"意图识别", "幻觉率"} <= metric_names:
            return path.name
    raise AssertionError(
        "tests/docs/eval-runs/ 中没有找到完整基线 run（指标明细需同时包含「意图识别」「幻觉率」）"
    )


def _expected_trend_rounds() -> list[str]:
    body = _section_body(_read(METRICS_DOC), "2.3 迭代轮次趋势")
    headers, rows = _require_table(body, "§2.3 迭代轮次趋势")
    index = headers.index("轮次")
    labels: list[str] = []
    for row in rows:
        match = re.fullmatch(r"R\d+", row[index].replace("**", "").strip())
        if match:
            labels.append(match.group(0))
    expected = [f"R{number}" for number in range(1, len(labels) + 1)]
    assert labels == expected, f"§2.3 轮次必须连续 R1..Rn，实际为 {labels}"
    assert len(labels) >= 9, f"§2.3 至少应有 9 个轮次，实际为 {len(labels)} 个：{labels}"
    return labels


def _expected_sampling_groups() -> list[str]:
    body = _section_body(_read(METRICS_DOC), "2.2 模型参数评测")
    headers, rows = _require_table(body, "§2.2 模型参数评测")
    index = headers.index("实验组")
    groups: list[str] = []
    for row in rows:
        match = re.search(r"D\d+", row[index].replace("**", "").strip())
        if match:
            groups.append(match.group(0))
    expected = [f"D{number}" for number in range(1, len(groups) + 1)]
    assert groups == expected, f"§2.2 实验组必须连续 D1..Dn，实际为 {groups}"
    assert groups and groups[0] == "D1", f"§2.2 采样基线必须是 D1，实际为 {groups}"
    return groups


def _expected_selection_baseline() -> str:
    body = _section_body(_read(METRICS_DOC), "2.1 模型选型评测")
    headers, rows = _require_table(body, "§2.1 模型选型评测")
    index = headers.index("模型")
    for row in rows:
        cell = row[index].replace("**", "").strip()
        if "DeepSeek" not in cell:
            continue
        match = re.match(r"^([A-Z]\d+)\b", cell)
        assert match, f"§2.1 DeepSeek 行开头缺少 R/K/G 编码：{cell!r}"
        return match.group(1)
    raise AssertionError("§2.1 未找到 DeepSeek 行")


def _question_count() -> int:
    bank = json.loads(_read(QUESTION_BANK))
    assert isinstance(bank, list), f"{QUESTION_BANK} 顶层必须是题目数组"
    return len(bank)


def _parse_stats(stdout: str) -> dict[str, str]:
    stats: dict[str, str] = {}
    in_stats = False
    for line in stdout.splitlines():
        if line.strip() == "解析统计：":
            in_stats = True
            continue
        if not in_stats or not line.startswith("- ") or "：" not in line:
            continue
        name, value = line[2:].split("：", 1)
        stats[name.strip()] = value.strip()
    return stats


def _chart_section(html: str, title: str) -> str:
    match = re.search(
        rf'<section class="panel chart-card"><h2>{re.escape(title)}</h2>.*?</section>',
        html,
        re.DOTALL,
    )
    assert match is not None, f"HTML 缺少「{title}」区块"
    return match.group(0)


def _run_generator(*, env_output: Path | None = None, cli_output: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("REPORT_OUTPUT", None)
    if env_output is not None:
        env["REPORT_OUTPUT"] = str(env_output)
    command = [sys.executable, "-X", "utf8", str(GENERATOR)]
    if cli_output is not None:
        command.extend(["--output", str(cli_output)])
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert result.returncode == 0, (
        "报告生成器执行失败：\n"
        f"命令：{command}\n"
        f"stdout：\n{result.stdout}\n"
        f"stderr：\n{result.stderr}"
    )
    return result


def test_report_generation_matches_docs(tmp_path: Path) -> None:
    output = tmp_path / "report.html"
    result = _run_generator(env_output=output)
    assert output.exists(), f"报告未写到 REPORT_OUTPUT 指定路径：{output}"
    assert f"输出文件：{output}" in result.stdout, "生成器未打印 REPORT_OUTPUT 实际路径"

    html = _read(output)
    stats = _parse_stats(result.stdout)
    assert (stats.get("报告自检") or "").startswith("通过"), (
        f"报告生成自检未通过：{stats.get('报告自检')!r}"
    )

    expected_run = _expected_baseline_run()
    actual_run = stats.get("当前基线文件")
    assert actual_run == expected_run, (
        "当前基线文件与 eval-runs 不一致："
        f"生成器输出 {actual_run!r}，按文件名倒序第一个完整基线应为 {expected_run!r}"
    )

    expected_trend = _expected_trend_rounds()
    actual_trend = (stats.get("迭代趋势轮次") or "").split("、")
    assert actual_trend == expected_trend, (
        "趋势轮次与 §2.3 不一致："
        f"生成器输出 {actual_trend}，文档 R 行为 {expected_trend}"
    )

    expected_sampling = _expected_sampling_groups()
    actual_sampling = (stats.get("参数扫描组") or "").split("、")
    assert actual_sampling == expected_sampling, (
        "采样组与 §2.2 不一致："
        f"生成器输出 {actual_sampling}，文档 D 行为 {expected_sampling}"
    )
    assert stats.get("参数扫描基线") == "D1", (
        "采样基线不符合 §2.2："
        f"生成器输出 {stats.get('参数扫描基线')!r}，应为首个 D 组 D1"
    )

    expected_code = _expected_selection_baseline()
    actual_code = stats.get("模型选型基线")
    assert actual_code == expected_code, (
        "模型选型基线与 §2.1 不一致："
        f"生成器输出 {actual_code!r}，DeepSeek 行编码为 {expected_code!r}"
    )
    selection_labels = (stats.get("模型选型标签") or "").split("、")
    assert expected_code in selection_labels, (
        f"模型选型标签缺少 §2.1 基线编码 {expected_code!r}：生成器输出 {selection_labels}"
    )
    assert "D1" not in selection_labels, (
        f"模型选型仍使用旧编码 D1：生成器输出 {selection_labels}"
    )
    for chart_title in ("模型选型对比", "采样参数扫描", "迭代轮次趋势"):
        chart_html = _chart_section(html, chart_title)
        assert "耗时（ms）" in chart_html and re.search(r">\d+ms</text>", chart_html), (
            f"「{chart_title}」缺少耗时右轴 ms 标签"
        )
        assert re.search(r'<rect[^>]*class="latency-bar"', chart_html), (
            f"「{chart_title}」缺少灰色耗时柱"
        )
        assert "折线=比例、柱=平均耗时" in chart_html, (
            f"「{chart_title}」缺少「折线=比例、柱=平均耗时」图例"
        )
        assert re.search(
            r'<line[^>]*stroke="#f59e0b"[^>]*stroke-dasharray="6 4"',
            chart_html,
        ), f"「{chart_title}」缺少耗时基线水平虚线"
        assert re.search(r'<text[^>]*>基线 [^<]+ms</text>', chart_html), (
            f"「{chart_title}」缺少「基线 Nms」线端标注"
        )

    selection_html = _chart_section(html, "模型选型对比")
    assert "D1" not in selection_html, "模型选型对比图仍出现旧编码 D1"
    assert "未跑" in selection_html, "模型选型对比图未标注 K1/G1 未跑"
    assert "重复执行通过率" not in selection_html, "模型选型对比图不应混入重复执行通过率系列"

    expected_questions = _question_count()
    actual_questions = stats.get("question_bank.json 题目数")
    assert actual_questions == str(expected_questions), (
        "题库题数与 question_bank.json 不一致："
        f"生成器输出 {actual_questions!r}，JSON 为 {expected_questions}"
    )
    assert f"<h2>题库 {expected_questions} 题总表</h2>" in html, (
        f"HTML 题库标题不是「题库 {expected_questions} 题总表」"
    )

    summary = re.search(r'<h3>总结</h3>\s*<p class="run-summary">(.*?)</p>', html, re.DOTALL)
    summary_text = re.sub(r"<[^>]+>", "", summary.group(1)).strip() if summary else ""
    assert summary_text, "HTML「总结」区为空：当前基线 run 的总结/结论未渲染"
    assert "<h2>评测结论</h2>" in html, "HTML 缺少「评测结论」区块"
    conclusions = re.search(r'<h2>评测结论</h2><ol class="conclusions">(.*?)</ol>', html, re.DOTALL)
    assert conclusions and re.search(r"<li[^>]*>.+?</li>", conclusions.group(1), re.DOTALL), (
        "HTML「评测结论」区块为空"
    )

    for stale in (
        "当前采样基线为 R9",
        "当前基线为 R9",
        "R9 基准锚点",
        "旧判定器历史组",
        "D1 旧 prompt",
        "旧 prompt 实验组",
    ):
        assert stale not in html, f"HTML 仍含过期文案：{stale}"


def test_output_path_cli_and_env_precedence(tmp_path: Path) -> None:
    cli_output = tmp_path / "cli-report.html"
    cli_result = _run_generator(cli_output=cli_output)
    assert cli_output.exists(), f"--output 未生效：{cli_output} 不存在"
    assert f"输出文件：{cli_output}" in cli_result.stdout, "--output 指定路径未打印"

    env_output = tmp_path / "env-report.html"
    ignored_output = tmp_path / "ignored-report.html"
    _run_generator(env_output=env_output, cli_output=ignored_output)
    assert env_output.exists(), f"REPORT_OUTPUT 未生效：{env_output} 不存在"
    assert not ignored_output.exists(), "REPORT_OUTPUT 应优先于 --output，但 --output 文件被写入"
