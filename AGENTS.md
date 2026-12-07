# AGENTS.md

> 给所有在本仓库工作的编码 agent（Codex / DSH / 其他）的入场须知。
> 进度与需求以 [plan.md](plan.md) 为唯一来源；本文件只放稳定不变的工作规则。

## 项目一句话

个人生活记录 AI Agent：Function Calling + Agent Loop 查询经期、运动和公众号文章数据。FastAPI 后端 + 微信小程序前端 + MySQL。

## 铁律（违反即打回）

1. **不擅自 `git commit` / `push`**——提交前必须问用户。
2. **身份只从 token 取**——请求体里的 `openid` / `role` / `accountType` 等身份字段一律忽略。
3. **新增数据访问方法必须连真库冒烟**——假件只能防回归，不能证明可用；DDL 必须真执行。
4. **不改 `.env`，不硬编码凭证，不新增第三方依赖**（确需新增先问用户）。
5. **不续费 CloudBase**，迁移方向是自有服务器（见 plan.md）。
6. 注释、文档字符串、commit 信息用**中文**；保持现有代码风格。
7. 可能有多个会话并行改这个仓库——**动手前先 `git status`**，发现他人未提交改动时不要覆盖、不要顺手"整理"。
8. 不要启动/停止/重启任何已在运行的服务或进程（本地 8099 后端、服务器 systemd 服务），除非用户明确要求。

## 验收标准

- 全量测试必须默认配置、无参数跑通，**只增不减**：`.venv\Scripts\python.exe -m pytest -q`
- 不许用改 pytest 配置、换 cache_dir、调环境变量等方式把红的变绿；环境问题要解决根因。
- 报告改动时给出：改了哪些文件、测试真实输出、关键功能的实测证据（CLI 真跑 / 真库查询）。

## Bad case 必须进测试集

- 用户报告的**每一个 bad case，修复时必须同时补回归测试**；只修代码不补测试视为未完成。
- 层级对应：逻辑 bug → 对应域的单测（`tests/` 下按域分目录）；数据边界/权限 → 必须补 **HTTP 接线层断言**（例如"非管理员 → include_articles=False"），只测底层组件不够；prompt/模型行为 → 评测题库（`tests/agent_eval/`）或 CLI 真跑冒烟。
- `scripts/smoke_*.py` 是可复跑的人工验证入口，不是自动化测试的替代品。

## 评测工作流

- **跑评测前先跑 `tests/agent_eval/verify_bank.py`**，并人工核对题库里写死的相对日期期望参数（verify_bank 只核事实不核参数，Q8 类腐烂它看不见）。采样用 repeat 3（repeat 1 偏乐观）。
- 完整评测流程见 [tests/docs/agent-metrics-eval.md](tests/docs/agent-metrics-eval.md) §1.1 前置检查，本节只留入口提醒。

## 常用命令

```powershell
# 后端全量测试
.venv\Scripts\python.exe -m pytest -q

# 小程序测试（Node）
cd miniprogram; node tests\<file>.test.js

# 起本地后端（端口 8099，本地 MySQL 在 3307）
$env:API_PORT='8099'; .venv\Scripts\python.exe -X utf8 -m app.api.main

# CLI 真跑验证（消耗一次真实 LLM 调用）
.venv\Scripts\python.exe -X utf8 -m app.cli --source local "上周我拍了什么照片？"

# Agent 评测
.venv\Scripts\python.exe -X utf8 scripts\agent_eval.py

# 测试报告生成（生成 tests/docs/test-report.html）
.venv\Scripts\python.exe scripts\build_test_report.py
```

## 结构速览

| 目录 | 内容 |
|---|---|
| `app/api/` | FastAPI 路由与业务层（聊天、记录、设置、洞察） |
| `app/agent/` | Agent Loop：runner、context、prompts、llm_client |
| `app/tools/` | 工具定义（period / exercise / articles / events） |
| `app/adapters/` | MySQL 池、各 repo、文章/事件存储 |
| `miniprogram/` | 微信小程序（开发者工具直接打开此目录） |
| `scripts/` | `agent_eval.py` 评测入口、`build_test_report.py` 报告生成、`smoke_*.py` 人工验证、`link-skills.*` 为各 harness 建 skill 链接 |
| `skills/` | Agent skill 权威目录（如 `agent-eval/`）；`.dsh/.claude/.agents/skills` 均为指向它的链接 |
| `sql/` | 建表与迁移脚本 |
| `tests/` | pytest，按领域分目录：`api/` `agent/` `adapters/` `articles/` `tools/` `core/`；`agent_eval/` 是评测题库与 harness；`docs/` 是测试文档 |

## 文档索引

| 文件 | 内容 |
|---|---|
| [plan.md](plan.md) | 唯一进度来源 + 环境速查（13 节） |
| [deployment.md](deployment.md) / [deploy/readme.md](deploy/readme.md) | 服务器部署与运维 |
| [debugging.md](debugging.md) | 调试手册与已知坑 |
| [tests/docs/report-spec.md](tests/docs/report-spec.md) | 测试报告生成规范（数据源/命名/校验/历史坑），改评测文档后必须重生成并跑守卫测试 |
| [tests/docs/](tests/docs/) | 测试文档体系：`functional-test-strategy.md` 功能测试、`agent-link-test.md` 链路功能、`agent-metrics-eval.md` 效果评估、`eval-runs/` 各轮明细、`test-report.html` 可视化报告 |

## 协作分工（本项目惯例）

代码由 Codex 桥（`codex-bridge` skill）派发实现；DSH 侧负责写任务书、审 `git diff`、亲跑测试、连真库验收、打回重写。DSH 不直接改项目代码。
