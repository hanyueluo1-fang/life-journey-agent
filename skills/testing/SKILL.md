---
name: testing
description: 测试：真库数据验收、小程序 GUI 端到端（L4）、模型效果评测（题库/五关/基线/报告）。当要验数据、真点页面或跑分时使用。
whenToUse: 改数据访问或迁移、改小程序页面/接口接线、改 prompt/模型/判定器，或需要发布前全量验证时。
---

# 质量验证（三层）

三种"对不对"分工不同，**先判断要验哪一层**，再进对应 reference。

| 层 | 问的问题 | 手段 | 入口 |
|---|---|---|---|
| **数据** | 写进库了吗？字段/JSON/类型对吗？删到别人了吗？ | 真 MySQL + 测试号隔离 + 前后计数 | `references/database/` |
| **界面** | 真点一遍，页面状态/额度/跨表同步对吗？ | 微信开发者工具 + Console 页面方法 + 真后端 + 真库 | `references/gui/` |
| **模型** | 回答有事实依据吗？工具/参数对吗？ | 22 题题库 + 五关判定 + repeat 3 + 基线归档 | `references/eval/` |

## 通用铁律

1. **假件只能防回归**：数据访问改动必须连真库；UI 改动必须真点。
2. **测试号隔离**：造数只用测试 openid，真实用户数据前后计数不变。
3. **三方取证**：截图/日志 + SQL + 页面状态，缺一不算通过。
4. **有 bug 必补测试**：逻辑 → pytest；UI → 小程序 Node 测试；模型 → 题库或 CLI 冒烟。
5. **不擅自 commit/push**；代码改动派 codex，DSH 审 diff + 亲跑 + 真库验收。

## 快速入口

```powershell
powershell -File skills\testing\scripts\env_check.ps1      # 环境
powershell -File skills\testing\scripts\run_eval.ps1       # 评测 repeat 3
powershell -File skills\testing\scripts\check_report.ps1   # 报告 + 守卫
.venv\Scripts\python.exe -X utf8 skills\testing\scripts\diag_question.py Q3 --repeat 3
```

## References

| 文件 | 内容 |
|---|---|
| `references/database/overview.md` | 真库验收流程与清单 |
| `references/database/patterns.md` | upsert/跨表/额度/reset/成本落库/清理 SQL 模板 |
| `references/database/pitfalls.md` | 事务快照、settings 不回退、JSON 默认值等真实坑 |
| `references/gui/overview.md` | GUI L4 方法与边界 |
| `references/gui/environment.md` | devtools、computer-use 权限、Console 注入、截图 |
| `references/gui/cases.md` | 14 条 L4 用例与期望 |
| `references/gui/evidence.md` | 三方取证、测试号隔离与清理 |
| `references/gui/pitfalls.md` | automator/注入/DPI/截图坑 |
| `references/eval/overview.md` | 评测主流程（三类问题 + 8 步） |
| `references/eval/workflow.md` | 评测环境/流程/角色分工 |
| `references/eval/data-construction.md` | 题库构造与维护 |
| `references/eval/judging.md` | 五关判定、字面误伤修复、改口径红线 |
| `references/eval/baselines.md` | run 归档、R/D 命名、升基线 |
| `references/eval/reporting.md` | 报告生成规范 |
| `references/eval/anti-patterns.md` | 评测历史事故 |
| `references/eval/case-r9-r11.md` | R9→R11 案例 |
