# 评测全流程与角色分工

## 0. 角色边界（必须遵守）

| 角色 | 职责 |
|---|---|
| DSH（本 agent） | 写任务书、审 diff、亲跑测试、连真库验收、打回重写；**不直接改项目代码** |
| Codex 桥 | 按任务书改代码；必须跑全量 pytest 并给真实输出 |
| 用户 | 拍板口径变更、升基线、发布决策；未确认前不 commit/push |

例外：文档（`tests/docs/*.md`、README）与一次性诊断脚本可以 DSH 直接写。

## 1. 环境检查（每次跑评测前）

```powershell
# MySQL 3307 是否在跑；被 XAMPP 3306 占用时项目实例可能没起来
netstat -ano | findstr :3307
# 起项目实例（若停了）
& "D:\softwareinstall\mysql\mysql-8.0.29-winx64\bin\mysqld.exe" --defaults-file="E:\life_agent\data\mysql-3306\my.ini" --port=3307
# 8099（只有在需要 HTTP/前端验证时才起）
$env:API_PORT='8099'; $env:ADMIN_OPENIDS='__nobody__'; .venv\Scripts\python.exe -X utf8 -m app.api.main
```

注意：`ADMIN_OPENIDS` 为空/`__nobody__` 表示普通账户模式；验证管理员额度时用 `ADMIN_OPENIDS=<测试 openid>`，验证完恢复普通模式。

## 2. 前置校验（不可跳过）

```powershell
.venv\Scripts\python.exe -X utf8 tests\agent_eval\verify_bank.py
```

- 事实必须 20/20 一致，否则评测拒绝启动（`--force` 可强制，但只在确认原因后用）。
- **verify_bank 只核事实、不核参数**：必须人工核对题库里写死的相对日期（"这个月""上周"等），Q8/Q10 常见 WARNING。参数腐烂会让评测结果失真。

## 3. 跑评测

```powershell
# 默认核心回归集：17 单元（Q1-Q8 + M1-M5）× repeat 3 = 51 次调用
.venv\Scripts\python.exe -X utf8 scripts\agent_eval.py --repeat 3
# 单题排查
.venv\Scripts\python.exe -X utf8 scripts\agent_eval.py --question Q3 --repeat 3
# 扩展集（发布前）：Q9-Q17 需要手动指定
.venv\Scripts\python.exe -X utf8 scripts\agent_eval.py --question Q12 --repeat 3
```

- 必须 repeat 3：repeat 1 会把偶发正确当成稳定能力。
- 评测走 runner 裸跑，**不经过线上 A2 防线**；A2 效果要另用真实 `/chat` 验证。

## 4. 读结果

输出末尾是汇总；逐题表看五关：

```
题号 | 工具 | 参数 | 事实 | 干净 | 稳定 | 状态 | 耗时ms | tokens | 时刻
Q1 | ✅ | ✅ | ✅ | ✅ | ✅ | completed | 1812 | 6200 | 10:51:05
```

- `—` 表示不适用（manual_check），**不进分母**。
- `completed_with_tool_errors` 表示工具报错但流程完成，要单独看。
- 状态 `step_limit`/`model_unavailable` 是运行失败，不是能力失败，先修环境再跑。

## 5. 归因顺序

1. 看是否环境问题（MySQL/LLM/8099）。
2. 看 ❌ 落在哪一关：工具/参数 → 意图与规划；事实 → 措辞、数字、日期；稳定 → 采样方差或判定签名。
3. **抓回答原文**：临时脚本调用 `run_question` 打印 `answer` + `_fact_matches` 逐条命中，别猜。
4. 对照 `eval-findings.md` 的 flake 台账与历史事故，是否已知。

## 6. 修复与验收

- 改判定器 → 补 `tests/agent_eval/` 测试；全量 pytest 只增不减；复跑相关题。
- 改 prompt/工具 → 跑全量 repeat 3；对比上一基线；归档。
- 任何改动都要在 run 归档写"改了什么、为什么、指标怎么变"。

## 7. 随 skill 脚本

```powershell
powershell -File skills\agent-eval\scripts\env_check.ps1    # 环境检查
powershell -File skills\agent-eval\scripts\run_eval.ps1     # verify_bank + repeat 3 + 日志
powershell -File skills\agent-eval\scripts\check_report.ps1 # 报告 + 守卫测试
.venv\Scripts\python.exe -X utf8 skills\agent-eval\scripts\diag_question.py Q3 --repeat 3
```

> 权威目录 `skills/agent-eval/`；`.dsh/.claude/.agents` 下的 `skills/agent-eval` 都是链接，新机器执行 `scripts/link-skills.ps1`（或 `.sh`）恢复。

## 8. 每日/每次改动后的回归清单

```powershell
.venv\Scripts\python.exe -m pytest -q                                   # 448+ 全绿
.venv\Scripts\python.exe -X utf8 tests\agent_eval\verify_bank.py       # 20/20
.venv\Scripts\python.exe -X utf8 scripts\build_test_report.py          # 报告自检通过
.venv\Scripts\python.exe -m pytest -q tests\scripts\test_report_generation.py
```
