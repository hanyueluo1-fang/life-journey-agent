# 个人生活记录 AI Agent

**微信小程序 + FastAPI + MySQL + DeepSeek：记录并查询个人经期、运动、公众号文章和事件数据，用 Function Calling 与 Agent Loop 回答问题。**

![Python](https://img.shields.io/badge/Python-3.11%2B-blue?style=for-the-badge)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=for-the-badge)
![License](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)
![DeepSeek](https://img.shields.io/badge/DeepSeek-Chat%20Completions-4D6BFE?style=for-the-badge)

## 目录

- [一、功能特性](#一功能特性)
- [二、系统介绍](#二系统介绍)
  - [2.1 系统架构](#21-系统架构)
  - [2.2 技术栈](#22-技术栈)
  - [2.3 快速开始](#23-快速开始)
  - [2.4 常用命令](#24-常用命令)
  - [2.5 API 接口](#25-api-接口)
  - [2.6 环境变量](#26-环境变量)
  - [2.7 项目结构](#27-项目结构)
  - [2.8 备份与监控](#28-备份与监控)
- [三、测试与评测](#三测试与评测)
  - [3.1 三个测试模块](#31-三个测试模块)
  - [3.2 测试与评测图表](#32-测试与评测图表)
  - [3.3 运行方式](#33-运行方式)
  - [3.4 当前基线（R11）](#34-当前基线r11)
- [常见问题](#常见问题)
- [文档索引](#文档索引)
- [开源协议](#开源协议)
- [参与贡献](#参与贡献)
- [免责声明](#免责声明)

## 一、功能特性

- 🩸 **经期与运动记录**：按月份读写记录，提供月历、周期推算、数据洞察、提醒设置和统计汇总。
- 🏃 **个人生活查询**：通过本地 CLI 或 HTTP API 查询经期、运动、公众号文章和事件，返回答案与工具调用轨迹。
- 📰 **公众号文章与事件检索**：文章由 DataXAPI 同步管道入库，支持按关键词、日期与事件内容检索，并可引用原文和图片。
- 💬 **多轮对话**：支持上下文指代、意图切换和需求修改，例如「上个月运动了多少？改成 10 月呢？」。
- 🛡️ **A2 运行时防线**：涉记录问题若出现零工具调用，会强制重跑查询，降低复用污染历史答案的风险。
- 🔑 **聊天额度与自备 Key**：普通用户有月度额度与限流，也支持保存并使用 DeepSeek / Kimi / GLM 的个人 API Key。
- ⏰ **提醒与设置**：支持提醒时间、提前天数等个人设置，并按规则触经期提醒。
- 🧑‍💼 **管理后台**：通过独立管理口令查看统计、用户列表、用户详情，或清空指定用户数据。
- 📊 **Agent 评测体系**：22 题题库、五关判定、`repeat` 稳定性采样和真库事实校验，防止「看起来会答」但没查数据。
- 🧪 **HTML 测试报告**：一键生成 `tests/docs/test-report.html`，汇总分层测试与场景覆盖。

### 产品截图

| 记录 | 洞察 | 聊天 | 我的 |
|---|---|---|---|
| ![记录：月历与经期标记](tests/docs/screenshots/product-record.png) | ![洞察：周期趋势与运动统计](tests/docs/screenshots/product-insights.png) | ![聊天：多轮查询 + 图片预览](tests/docs/screenshots/product-chat.png) | ![我的：周期、提醒、自备 Key](tests/docs/screenshots/product-profile.png) |

## 二、系统介绍

### 2.1 系统架构

![系统架构](architecture-life-agent.png)

> 三条主链路：① 在线录入数据；② 在线查询时间；③ 离线写入文档（文章/事件）。右侧 MySQL 为同一实例，贯穿在线记录、聊天额度和离线文档。

<details>
<summary>文字版架构（便于纯文本阅读）</summary>

```text
微信小程序
    │  HTTPS + Bearer Token
    ▼
FastAPI（鉴权、业务路由、错误与日志）
    │
    ▼
Agent Loop（上下文 → 提示词 → LLM Function Calling → 工具执行）
    │                ▲                    │
    │                │                    │
    │       DeepSeek Chat Completions     │
    │                                     ▼
    │                   工具：经期 / 运动 / 文章 / 事件
    ▼                                     │
MySQL 8 ◄────────────────────────────────┘
    ▲
    │ 文章同步管道
DataXAPI
```

</details>

身份只从访问令牌解析，请求体里的 `openid`、`role`、`accountType` 等字段一律忽略。工具只读个人历史数据，写入路径由明确的记录接口承担。

### 2.2 技术栈

| 层 | 技术 |
| --- | --- |
| API | FastAPI、Uvicorn |
| 数据 | MySQL 8、PyMySQL |
| 模型 | DeepSeek Chat Completions、OpenAI-compatible HTTP 接口 |
| 前端 | 微信小程序原生开发 |
| 测试 | pytest、pytest-asyncio、Node.js |
| 评测 | 自研题库、五关判定与轨迹采集 |

### 2.3 快速开始

#### 环境要求

| 依赖 | 版本 / 说明 |
| --- | --- |
| Python | 3.11+ |
| MySQL | 8.x；本地开发端口见 `plan.md` 环境速查 |
| Node.js | 用于运行小程序测试 |
| 微信开发者工具 | 用于打开和调试 `miniprogram/` |

#### 安装

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
Copy-Item .env.example .env
```

#### 配置

编辑 `.env`，至少填写 `LLM_MODEL`、`LLM_API_KEY`、MySQL 连接信息；运行服务端还需 `API_TOKEN_SECRET`，登录功能需 `WX_APPID` / `WX_APPSECRET`。完整说明见 [2.6 环境变量](#26-环境变量)。

#### 启动后端

```powershell
$env:API_PORT='8099'; .venv\Scripts\python.exe -X utf8 -m app.api.main
```

服务默认监听 `127.0.0.1:8099`。如果需要真机访问，请按 [debugging.md](debugging.md) 配置局域网地址或部署 HTTPS 域名。

#### CLI 验证

```powershell
.venv\Scripts\python.exe -X utf8 -m app.cli --source local "上周我拍了什么照片？"
```

该命令会消耗一次真实 LLM 调用，适合安装后做端到端冒烟。

#### 启动小程序

微信开发者工具导入 `miniprogram/` 目录；项目 `miniprogramRoot` 已配置为 `./`，无需额外调整。

### 2.4 常用命令

```powershell
# 后端全量测试（需要本地 MySQL）
.venv\Scripts\python.exe -m pytest -q

# CLI 真跑验证（消耗一次真实 LLM 调用）
.venv\Scripts\python.exe -X utf8 -m app.cli --source local "上周我拍了什么照片？"

# Agent 评测
.venv\Scripts\python.exe -X utf8 scripts\agent_eval.py

# 测试报告生成（生成 tests/docs/test-report.html）
.venv\Scripts\python.exe scripts\build_test_report.py

# 小程序测试（Node）
cd miniprogram; node tests\<file>.test.js
```

### 2.5 API 接口

以下路由均定义在 `app/api/main.py`。除 `GET /health` 与 `POST /login` 外，普通接口使用 `Authorization: Bearer <访问令牌>`；管理接口使用 `x-admin-key` 请求头。**身份只从 token 取，不从请求体或查询参数取。**

| 方法 | 路径 | 说明 | 鉴权方式 |
| --- | --- | --- | --- |
| `GET` | `/health` | 服务与 MySQL 健康检查 | 无 |
| `POST` | `/login` | 用微信登录 `code` 换 `openid` 并签发 30 天访问令牌 | 微信登录 code |
| `GET` | `/bootstrap` | 返回用户档案与设置 | Bearer 访问令牌 |
| `POST` | `/records` | 新增或更新指定日期的记录 | Bearer 访问令牌 |
| `POST` | `/settings` | 更新个人设置补丁 | Bearer 访问令牌 |
| `GET` | `/records` | 查询指定月份的记录与月历数据 | Bearer 访问令牌 |
| `POST` | `/records/reset` | 清空当前用户记录 | Bearer 访问令牌 |
| `GET` | `/insights` | 返回全部记录，供小程序计算洞察 | Bearer 访问令牌 |
| `POST` | `/query` | 执行 Agent 查询并返回答案与步骤 | Bearer 访问令牌 |
| `POST` | `/chat` | 多轮聊天，含额度、自备 Key、图片与调用日志 | Bearer 访问令牌 |
| `GET` | `/chat/quota` | 查询账户类型与额度状态 | Bearer 访问令牌 |
| `POST` | `/chat/key` | 保存并验证用户自备 API Key | Bearer 访问令牌 |
| `DELETE` | `/chat/key` | 删除用户自备 API Key | Bearer 访问令牌 |
| `POST` | `/admin` | 管理统计、用户列表、详情与清空 | `x-admin-key` |

聊天请求示例：

```bash
curl -X POST http://127.0.0.1:8099/chat \
  -H "Authorization: Bearer <访问令牌>" \
  -H "Content-Type: application/json" \
  -d '{"question":"上个月运动了多少？","history":[]}'
```

### 2.6 环境变量

以下变量按用途分组，共 31 项：覆盖 `.env.example` 全部 25 项，另含代码与部署脚本实际读取的 6 项（`ADMIN_KEY`、`ADMIN_OPENIDS`、`API_HOST`、`ARTICLE_SYNC_ACCOUNT`、`CHAT_KEY_SECRET`、`WX_APPID`）。

#### 模型与 Agent

| 变量 | 用途 | 必填 |
| --- | --- | --- |
| `LLM_BASE_URL` | Chat Completions API 根地址；默认 `https://api.openai.com/v1` | 否 |
| `LLM_MODEL` | 模型名称，例如 DeepSeek `deepseek-chat` | 是 |
| `LLM_API_KEY` | 模型 API Key | 是 |
| `LLM_TIMEOUT_SECONDS` | 模型请求超时，默认 30 秒 | 否 |
| `LLM_TEMPERATURE` | 采样温度；当前评测基线为 `0.0` | 否 |
| `LLM_TOP_P` | 核采样参数；当前基线为 `1.0` | 否 |
| `TOOL_TIMEOUT_SECONDS` | 单次工具执行超时，默认 3 秒 | 否 |
| `AGENT_MAX_STEPS` | Agent 最大步数，默认 6 | 否 |
| `AGENT_MAX_CONTEXT_CHARS` | 上下文最大字符数，默认 24000 | 否 |

#### 账号与 CloudBase

| 变量 | 用途 | 必填 |
| --- | --- | --- |
| `ADMIN_OPENIDS` | 聊天管理员 `openid` 白名单，逗号分隔 | 否 |
| `CLOUDBASE_ENV_ID` | CloudBase 环境 ID，仅 `--source wechat` 与检查脚本使用 | 否 |
| `CLOUDBASE_ACCESS_TOKEN` | CloudBase 访问令牌 | 否 |
| `WECHAT_HISTORY_OPENID` | 本地 CLI 查询哪个用户的微信历史数据 | 否 |

#### 文章同步与 MySQL

| 变量 | 用途 | 必填 |
| --- | --- | --- |
| `DATAXAPI_API_KEY` | DataXAPI Key，用于公众号文章同步 | 文章同步时是 |
| `ARTICLE_SYNC_ACCOUNT` | 文章同步的公众号名称、微信号或原始 ID | 文章同步时是 |
| `WECHAT_ARTICLE_ACCOUNT` | 公众号名称或微信号 | 否 |
| `WECHAT_ARTICLE_ACCOUNT_ID` | 公众号原始 ID | 否 |
| `MYSQL_HOST` | MySQL 主机 | 是 |
| `MYSQL_PORT` | MySQL 端口 | 是 |
| `MYSQL_DATABASE` | 数据库名 | 是 |
| `MYSQL_USER` | 数据库用户 | 是 |
| `MYSQL_PASSWORD` | 数据库密码 | 是 |
| `MYSQL_SSL_CA` | MySQL SSL CA 证书路径 | 否 |

#### API、小程序与部署

| 变量 | 用途 | 必填 |
| --- | --- | --- |
| `API_TOKEN_SECRET` | 访问令牌 HMAC-SHA256 签名密钥 | 服务端是 |
| `CHAT_KEY_SECRET` | 用户 API Key 的 AES-256-GCM 加密密钥 | 保存自备 Key 时是 |
| `ADMIN_KEY` | 管理后台口令 | 使用 `/admin` 时是 |
| `WX_APPID` | 微信小程序 AppID | 登录是 |
| `WX_APPSECRET` | 微信小程序 AppSecret | 登录是 |
| `API_ENABLE_DOCS` | 设为 `1` 时开启 `/docs`、`/redoc` 与 OpenAPI | 否 |
| `API_HOST` | API 监听地址 | 否 |
| `API_PORT` | API 监听端口 | 否 |

### 2.7 项目结构

| 目录 / 文件 | 内容 |
| --- | --- |
| `app/api/` | FastAPI 路由与业务层：`main.py`、`auth.py`、`chat_service.py`、`query_service.py` |
| `app/agent/` | Agent Loop：`runner.py`、`context.py`、`prompts.py`、`llm_client.py` |
| `app/tools/` | 工具定义与执行：经期、运动、文章、事件、注册表 |
| `app/adapters/` | MySQL 池、记录 / 聊天 / 管理仓储、文章 / 事件存储、DataXAPI |
| `miniprogram/` | 微信小程序前端、云函数残留与 Node 测试 |
| `scripts/` | Agent 评测、测试报告生成、数据导出与人工冒烟脚本；`link-skills.*` 为各 harness 建 skill 链接 |
| `skills/` | Agent skill 权威目录（如 `agent-eval/`）；`.dsh/.claude/.agents/skills` 均为指向它的链接 |
| `sql/` | 建表与迁移脚本 |
| `tests/` | pytest，按 `api/`、`agent/`、`adapters/`、`articles/`、`tools/`、`core/` 分域 |
| `tests/agent_eval/` | 22 题评测题库、校验器与 harness |
| `tests/docs/` | 分层策略、链路测试、效果评估、评测明细、报告规范与 HTML 报告 |
| `deploy/` | systemd、文章同步与服务器部署运维材料 |

### 2.8 备份与监控

| 项 | 现状 |
|---|---|
| 数据冷备 | CloudBase 全量导出到 `data/yima_records.sqlite3`；`scripts/export_yima_records.py` 可重复导出，`scripts/import_yima_records.py` 幂等导入 MySQL |
| MySQL | 部署文档提供 `mysqldump` 命令；**目前是手工执行，定时备份尚未落地** |
| 代码与配置 | 服务器无 git，`tar` 整目录上传；覆盖前 `cp -r app ~/backup-$(date +%F)-app` 留旧版；`.env` 不进包、权限 `600` |
| 健康检查 | `GET /health` 返回 `{"service":"life-agent-api","mysql":true/false}`；连接池借出时 `ping(reconnect=True)` |
| 日志 | 应用请求日志（方法/路径/状态/耗时）→ systemd journal；Nginx access/error log；微信登录只记 `errcode`，不记 code/secret |
| 质量观测 | 离线五关评测（工具/参数/事实/干净/稳定）+ `repeat 3` + R1–R11 归档 + `tests/docs/test-report.html` |
| 当前边界 | 无定时备份、无恢复演练、无告警、无线上采样/漂移监控；详见 [backup-monitoring.md](backup-monitoring.md) |

常用命令：

```bash
# MySQL 备份（建议加 --single-transaction 拿一致性快照）
mysqldump --single-transaction --routines --triggers \
  -u life_agent -p life_agent | gzip > ~/backup_$(date +%F).sql.gz

# 健康检查
curl -fsS http://127.0.0.1:8000/health

# 应用日志
sudo journalctl -u life-agent -n 100 --no-pager
```

## 三、测试与评测

项目测试分成三个模块：**功能测试（L0–L5 分层）**、**链路测试（Agent 11 章）**、**效果评测（题库 + 五关 + repeat 3）**。三者分别回答「功能对不对」「链路通不通」「答得好不好」。

### 3.1 三个测试模块

| 模块 | 覆盖范围 | 规模 | 入口 |
| --- | --- | --- | --- |
| **功能测试** | 单元、组件、接口、传输、UI 端到端、真机分层，逐层加真实度 | L0–L5 共 **424** 场景（L4 含 14 条 GUI 用例） | `pytest -q`、`node tests/*.test.js`、L4 GUI 用例 |
| **链路测试** | Agent 11 章：输入、意图、规划、工具、Loop、整合、多轮、记忆、安全、性能、兼容 | 11 章场景表 | `tests/docs/agent-link-test.md` |
| **效果评测** | 22 题题库（17 单轮 + 5 多轮）、五关判定、repeat 3 稳定性、真库事实复核 | 17 判定单元 / 51 次调用 | `scripts/agent_eval.py` |

补充说明：

- **功能测试**：`pytest` 覆盖后端业务、数据层、Agent 与 API 接线；小程序测试是项目自带的极简 Node runner，需逐个执行 `node tests/<file>.test.js`，不能用 `node --test tests/`。
- **链路测试**：真实链路逐环验证（如 401 换 token、多轮指代、注入防御），结果记入 `agent-link-test.md`。
- **效果评测**：五关 = 工具对、参数对、事实对、干净、稳定；采样用 `repeat 3`（`repeat 1` 容易把偶发正确当成稳定能力），评测前先跑 `verify_bank.py` 校验题库事实。

### 3.2 测试与评测图表

| 功能测试场景分布（L0–L5） | 链路测试 11 章节总览 |
|---|---|
| ![功能测试场景分布](tests/docs/screenshots/test-coverage.png) | ![链路测试 11 章节总览](tests/docs/screenshots/test-link-overview.png) |

| 采样参数扫描（D1–D5，折线=比例、柱=耗时） | 迭代轮次趋势（R1–R11） |
|---|---|
| ![采样参数扫描](tests/docs/screenshots/test-sampling.png) | ![迭代轮次趋势](tests/docs/screenshots/test-eval-trend.png) |

> 完整可视化报告见 [tests/docs/test-report.html](tests/docs/test-report.html)；评测主文档见 [tests/docs/agent-metrics-eval.md](tests/docs/agent-metrics-eval.md)。

### 3.3 运行方式

```powershell
# 功能测试：后端全量（需要本地 MySQL）
.venv\Scripts\python.exe -m pytest -q

# 功能测试：小程序（逐个文件）
cd miniprogram; node tests\api-http.test.js

# 效果评测：先校验题库事实，再跑 repeat 3
.venv\Scripts\python.exe -X utf8 tests\agent_eval\verify_bank.py
.venv\Scripts\python.exe -X utf8 scripts\agent_eval.py --repeat 3

# 生成 HTML 测试报告（生成后跑守卫测试）
.venv\Scripts\python.exe scripts\build_test_report.py
.venv\Scripts\python.exe -m pytest -q tests\scripts\test_report_generation.py
```

### 3.4 当前基线（R11）

| 指标 | 数值 |
| --- | --- |
| 意图识别 | 17/17（100%） |
| 参数准确率 | 17/17（100%） |
| 回答准确率 | 16/16（100%） |
| 幻觉率 | 0.0% |
| 合规 | 17/17 |
| 稳定性 | 16/16（有效单元全过） |
| 多轮整例 | 5/5（100%） |
| 平均 token / 时延 | 6605.8 tok / 1638.6ms |

采样默认 **t=0 / top_p=1.0**（R9–R11 与采样扫描均确认最优）；同配置轮间存在 ±1 单元方差，评测以 `repeat 3` 平滑。

## 常见问题

### 全量测试突然失败，提示 MySQL 连接错误怎么办？

后端接口与数据访问测试依赖本地 MySQL。先确认 MySQL 服务已启动、端口与 MYSQL_* 环境变量一致；本地开发端口以 plan.md 的环境速查为准。不要用改测试配置的方式掩盖环境问题。

### 为什么「假件测试全绿」但连真库仍失败？

假件只能防回归，不能证明 SQL、DDL 或驱动行为可用。项目要求新增数据访问方法必须连真库冒烟；假游标返回类型也要贴近 PyMySQL 真驱动，例如真实驱动返回 	uple 而不是 list。

### 什么是模型幻觉与 A2 运行时防线？

模型可能复用历史错误答案、直接编造数字，或在涉记录问题时完全不调用工具。A2 防线检测「涉记录问题 + 零工具调用」，触发后强制重跑查询，要求重新取数后再回答；评测侧则把工具轨迹、参数、事实、干净度和稳定性作为独立关卡。

### 小程序 Node 测试为什么不能用 node --test tests/？

这些测试文件使用项目自带 runner，是独立脚本，不是 
ode:test 格式。请逐个执行 
ode tests/cycle.test.js 这类命令；批量执行可参考 [debugging.md](debugging.md)。

### 模拟器能访问本地 API，真机为什么不行？

模拟器里的 127.0.0.1 指向开发机；真机里的 127.0.0.1 指向手机自身。开发期可让手机和电脑处于同一局域网并配置电脑地址；上线则需要 HTTPS、备案域名和微信小程序后台 request 合法域名。

## 文档索引

| 文件 | 内容 |
| --- | --- |
| [plan.md](plan.md) | 唯一进度来源、环境速查与迁移计划 |
| [AGENTS.md](AGENTS.md) | 编码 agent 工作规则、验收标准与命令 |
| [deployment.md](deployment.md) | 服务器部署与环境说明 |
| [debugging.md](debugging.md) | 调试手册、三层调试与已知坑 |
| [tests/docs/functional-test-strategy.md](tests/docs/functional-test-strategy.md) | 功能测试策略（L0–L5）、问题记录与回归命令 |
| [tests/docs/agent-link-test.md](tests/docs/agent-link-test.md) | Agent 链路测试 11 章 |
| [tests/docs/agent-metrics-eval.md](tests/docs/agent-metrics-eval.md) | 效果评测主文档（题库、五关、D1–D5、R1–R11） |
| [tests/docs/eval-findings.md](tests/docs/eval-findings.md) | 评测演进路线、问题记录与 flake 台账 |
| [tests/docs/report-spec.md](tests/docs/report-spec.md) | 测试报告生成规范 |
| [tests/docs/test-report.html](tests/docs/test-report.html) | 可视化测试报告 |

## 开源协议

项目按 **MIT License** 开源。`LICENSE` 文件待补，补齐前请勿直接发布发行版。

## 参与贡献

欢迎通过 Issue 描述问题或建议，通过 Pull Request 提交修复。参与前请阅读 [AGENTS.md](AGENTS.md)，特别是并行改动、身份鉴权、真库冒烟、测试全绿与不擅自提交的工作规则。

## 免责声明

本工具包含经期预测等健康相关内容，所有输出仅供参考，不构成医疗建议。如有疾病或用药问题，请咨询专业医生。个人数据安全、备份与访问控制由部署者自行负责。
