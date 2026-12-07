# 报告生成规范（tests/docs/test-report.html）

生成器：`scripts/build_test_report.py`。规范原文：`tests/docs/report-spec.md`。守卫测试：`tests/scripts/test_report_generation.py`。

## 唯一数据源

| 报告区块 | 来源 | 禁止 |
|---|---|---|
| 功能 L0–L5 | `functional-test-strategy.md` 表 | 写死场景/数字 |
| 链路 11 章 | `agent-link-test.md` 表 | 写死 |
| 五关/选型/采样/趋势/题库 | `agent-metrics-eval.md` §2.1–§2.3、§3 | 写死 |
| 当前基线 Run | `eval-runs/` 按文件名最新完整 run | 指定固定文件名 |
| 总结 | run 的「总结」节，缺失回退「结论」节 | 写死文字 |

## 生成的检查清单（守卫测试覆盖）

- 当前基线 = `eval-runs/` 最新完整 run
- 趋势轮次 = §2.3 全部 R 行（连续 R1..Rn，n≥9）
- 采样组 = §2.2 全部 D 行，基线 = D1
- 模型选型基线编码 = §2.1 DeepSeek 行（如 R11），不得出现旧编码
- 题库题数 = `question_bank.json` 题数
- 「总结」非空、有「评测结论」
- 三张评测图（模型选型/采样/趋势）均为「折线=比例、柱=耗时」组合图，且有基线耗时横线
- 全文不含过期文案（如「当前采样基线为 R9」）

## 流程

```powershell
.venv\Scripts\python.exe -X utf8 scripts\build_test_report.py
.venv\Scripts\python.exe -m pytest -q tests\scripts\test_report_generation.py
```

任何一步失败都不算完成，不得提交。

## 图表约定

- 三张图：模型选型对比 / 采样参数扫描（D1–D5）/ 迭代轮次趋势（R1–Rn）
- 左轴 %（折线：意图/幻觉/回答等比例），右轴 ms（灰色柱：平均耗时）
- 橙色虚线 = 基线耗时参考线，标注「基线 Nms」
- 未跑组不画柱，标「未跑」

## 旧坑（守卫测试已覆盖，改生成器时注意）

| 坑 | 后果 |
|---|---|
| 生成器写死 `R9`/`D1`/`1431ms` | 图表永远旧基线 |
| 断言"必须正好 R1–R9" | 新增 R10 直接崩 |
| 只认「总结」节 | R9 档叫「结论」→ 总结空白 |
| 题数写死 20 | 与 22 题不符 |
| 说明文案写死旧基线 | 文案过期 |
| 改了文档没重生成 | 报告旧结构 |

## 输出路径覆盖

`REPORT_OUTPUT` 环境变量或 `--output` 参数可改输出路径（守卫测试用它生成到临时文件）。
