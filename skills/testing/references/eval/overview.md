---
name: agent-eval
description: 运行与迭代「个人生活记录 AI Agent」的效果评测——构造题库、跑五关判定、repeat 3 采样、维护 R 轮次基线、生成并校验 HTML 测试报告。当用户要跑评测、解释分数变化、修判定器误判、加题库、升基线或改报告时使用。
whenToUse: 用户提到评测/跑分/基线/题库/幻觉率/判定器误判/测试报告时；或改完 prompt、工具、判定逻辑后需要验证效果时。
---

# Agent 效果评测工作流

本 skill 面向本仓库的评测体系：`scripts/agent_eval.py` + `tests/agent_eval/question_bank.json` + `tests/docs/agent-metrics-eval.md` + `tests/docs/eval-runs/` + `scripts/build_test_report.py`。

## 先分清三类问题（最重要）

分数变了，先判断属于哪一类，处理方式完全不同：

| 类型 | 表现 | 处理 |
|---|---|---|
| **模型/产品真实变化** | 工具、参数、事实在多次采样中稳定变差/变好 | 改 prompt/工具/数据，补测试 |
| **判定器字面误伤** | 同一事实不同写法被判错（日期 ISO vs 中文、350 分钟 vs 5 小时 50 分钟、号/日、看不到/没有） | **修解析、不改口径**；补回归测试 |
| **口径变化** | 分母、manual_check、repeat 次数、判定标准定义变了 | 记录口径、复跑对比、归档，禁止悄悄改 |

判定标准（五关、分母、稳定性定义）属于**评测契约**：改它必须写进文档并留痕，不能为了"让分数好看"而改。

## 标准流程（8 步）

1. **环境检查**：MySQL 3307 在跑；需要真跑时 8099 在跑；`.env` 的 `LLM_*` 可用。
2. **前置校验**：跑 `tests/agent_eval/verify_bank.py`（事实 20/20）；**人工核对题库里写死的相对日期参数**（verify_bank 只核事实不核参数，Q8/Q10 常见 WARNING）。
3. **跑评测**：`scripts/agent_eval.py --repeat 3`（默认 17 单元 = 51 次调用）。单题调试用 `--question Q3 --repeat 3`。
4. **读结果**：五关（工具/参数/事实/干净/稳定）+ 回答准确率/幻觉率/多轮整例；注意 `None` 不进分母。
5. **归因**：逐题看 ❌ 落在哪一关；抓真实回答原文（必要时临时脚本打印 answer + `_fact_matches`），不要靠猜。
6. **修复**：字面误伤 → 修 `_fact_matches`/词表/归一化 + 补测试；口径 → 写文档 + 复跑；产品 → 改代码 + 真库冒烟。
7. **归档**：写 `tests/docs/eval-runs/YYYY-MM-DD-HHMM-<轮次>.md`（元信息/逐题明细/指标明细/失败归因/结论）；需要时升基线（见 baselines.md）。
8. **报告**：改评测文档后必须重生成报告并跑守卫测试（见 reporting.md）。

## 角色边界（本仓库）

- 代码改动派给 codex（`codex-bridge` skill），DSH 写任务书、审 diff、亲跑测试、连真库验收、打回重写。
- 跑评测前不改 `.env`；不擅自 commit/push；不重启服务除非用户要求。
- 任何"新增数据访问/判定逻辑"都要：单测 + 真库冒烟 + 全量 pytest 只增不减。

## 随 skill 脚本

本 skill 自带 4 个辅助脚本（相对路径基于 skill 目录）：

| 脚本 | 用途 |
|---|---|
| `scripts/env_check.ps1` | MySQL 3307 / 8099 / `.env` 关键项检查 |
| `scripts/run_eval.ps1` | 前置 verify_bank + repeat 3 + 日志落盘（`-Question Q3 -Repeat 3` 可选） |
| `scripts/check_report.ps1` | 生成报告 + 跑守卫测试，一步校验文档与生成器一致 |
| `scripts/diag_question.py` | 跑单题并打印回答、工具轨迹、逐事实命中、稳定性签名（归因必备） |

用法（仓库根目录）：

```powershell
powershell -File skills\testing\scripts\env_check.ps1
powershell -File skills\testing\scripts\run_eval.ps1
powershell -File skills\testing\scripts\check_report.ps1
.venv\Scripts\python.exe -X utf8 skills\testing\scripts\diag_question.py Q3 --repeat 3
```

> **权威目录**：`skills/agent-eval/`（普通目录，git 跟踪，任何 harness 都能读）。
> `.dsh/skills`、`.claude/skills`、`.agents/skills` 三个路径都是指向它的 junction/symlink，由 `scripts/link-skills.ps1`（或 `.sh`）重建；不要复制第二份内容。

## 参考文件

| 文件 | 用途 |
|---|---|
| `workflow.md` | 全流程细节、角色分工、每日回归清单 |
| `data-construction.md` | 如何构造/维护题库：题目 schema、判定单元、相对日期、bad case 入题库 |
| `judging.md` | 五关判定实现、字面误伤修复手册、改口径的判定标准 |
| `baselines.md` | run 归档格式、基线定义与升基线、趋势表与口径注 |
| `reporting.md` | 报告生成规范、单一数据源、守卫测试、图表与命名 |
| `anti-patterns.md` | 历史事故清单（写死基线、分母、日期/时长、词表、编码） |
| `case-r9-r11.md` | R9→R11 案例：测量修正如何让水位从 14/16 回到 16/16 |
