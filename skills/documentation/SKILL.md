---
name: documentation
description: 文档：HTML 测试报告生成与守卫测试、README 截图/图表/结构规范。改报告或 README 时使用。
whenToUse: 改 build_test_report.py / 评测文档表格 / README 截图与结构时；或发现报告显示旧数据（旧基线、旧题数、空区块）时。
---

# 生成物一致性

核心教训：生成器里写死"当时的"标签/数字，文档一改就生产旧报告，而且没人发现。**唯一数据源 + 守卫测试**是唯一可靠解。

## 三条规则

1. **唯一数据源**：报告每个区块只从对应文档解析，生成器不写死数字/标签/文件名。
2. **动态解析**：基线取"最新完整 run"，题数读 JSON，趋势取全部 R 行，采样组取全部 D 行。
3. **守卫测试**：文档与生成器不一致时 pytest 直接红，不靠人肉发现。

## 报告结构（本项目）

| 区块 | 来源 |
|---|---|
| 功能 L0–L5 | `tests/docs/functional-test-strategy.md` |
| 链路 11 章 | `tests/docs/agent-link-test.md` |
| 五关/选型/采样/趋势/题库 | `tests/docs/agent-metrics-eval.md` §2.1–§2.3、§3 |
| 当前基线 Run | `eval-runs/` 最新完整 run（指标明细含意图识别+幻觉率） |
| 总结 | run 的「总结」节，缺失回退「结论」节 |

## 生成流程

```powershell
.venv\Scripts\python.exe -X utf8 scripts\build_test_report.py
.venv\Scripts\python.exe -m pytest -q tests\scripts\test_report_generation.py
```

任一步失败 = 未完成，不得提交。输出路径可用 `REPORT_OUTPUT`/`--output` 覆盖（守卫测试用）。

## References

| 文件 | 内容 |
|---|---|
| `references/guard-tests.md` | 守卫测试断言清单与写法 |
| `references/html-report.md` | 报告结构、三张图约定（折线比例+柱耗时+基线横线）、基线选择 |
| `references/readme-assets.md` | README 截图/图表：纯 Markdown 表格、PNG 优先、外部徽章问题 |

## 反模式

- 生成器里出现 `"R9"`、`"D1"`、`"1431ms"`、`"20 题"` 之类字面量。
- 断言固定"必须 R1–R9"，新增一轮就崩。
- 改完文档不重生成、不跑守卫。
- README 用原生 HTML `<table>`/`<details>`/外链徽章（预览器过滤 → 显示裸标签）。
