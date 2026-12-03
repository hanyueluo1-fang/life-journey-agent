# 姨妈记录 Agent · 规划与进度

> 最后更新 2026-11-27。
> 本文档是**唯一**的规划与进度来源，由原 `PLAN.md`（计划）与 `PROGRESS.md`（完成记录）合并而来。
> 配套阅读：[readme.md](readme.md)（使用说明与工具契约）。

## 1. 这是什么

个人生活记录 AI Agent：用 Function Calling + Agent Loop 查询经期、运动和公众号文章数据。提供本地 CLI、工具注册/执行、数据同步与事件提取能力，配套微信小程序前端、云函数与测试。

小程序「接姨妈手账小本本」（AppID `wx4352d59b76d2d0bf`）已上线、已备案、类目合规。当前正在把它从微信云开发（CloudBase）迁移到自有服务器。

## 2. 当前状态

| 阶段 | 状态 | 完成条件 |
| --- | --- | --- |
| P0 项目初始化 | ✅ 已完成 | 依赖、配置模板、模拟数据和 10 条基准问题可用。 |
| P1 Agent Core | ✅ 已完成 | 本地 CLI 可运行，连续工具调用和异常路径通过测试。 |
| P2 小程序数据接入 | ✅ 已完成 | 查询结果、来源和边界情况与小程序记录核对一致。 |
| P3 公众号文章检索 | ✅ 真实取数和本机 MySQL 入库通过 | 按公众号和日期范围自动获取文章并写入 MySQL。Agent 可按事件日期或内容查询并引用原文。 |
| 第一阶段 · 本地查询模式 | ✅ 已完成（2026-11-27） | 经期和运动完全脱离 CloudBase，从本地 MySQL 读取；CLI `--source local` 端到端可用，测试自包含。 |
| 第二阶段 · FastAPI 服务端 | 🟡 API 已完成，未部署 | 7 个端点可用（159 项测试通过）；缺 HTTPS 部署与小程序后台合法域名。 |
| 第三阶段 · 小程序端改造 | 🟡 数据层已完成，未切换 | `dataSource` 四态分派已就绪（默认仍为 cloud）；缺 cloudEnvId 清理、隐私弹窗、提审。 |
| P4 小程序集成与加固 | ⏳ 未开始 | 聊天入口可用，真实环境中的认证、权限隔离、日志脱敏和端到端流程通过验证。 |

**一句话**：代码侧后端与小程序数据层都已就绪（7 提交、159 后端测试、62 小程序断言），只差部署与提审两件必须人工完成的事。

## 3. 硬约束与期限

- **CloudBase 免费环境 `<CloudBase环境ID>` 于 2026-12-10 02:52 到期释放，数据不可恢复。**
- ✅ 历史数据已备份：`data/yima_records.sqlite3`（34 条：3 个经期周期、29 天运动记录）。
  到期前需跑**最终导出**补齐新记录：`python scripts/export_yima_records.py`（建议 12-09 执行，也可提前多跑几次）。
- ✅ 小程序前端代码已合并入库 `miniprogram/`，共 72 个文件，含 8 个云函数与 8 个 Node 测试。微信开发者工具直接打开该目录即可（`miniprogramRoot: "./"` 无需改动）。
- 🟡 服务器未购买（2026-11-27 已选型：腾讯云轻量 2核2G / 4M / 40G / 1 年，待下单）。
- ✅ 小程序 AppSecret 已取得并验证（用无效 code 调 code2session 返回 40029，证明密钥正确），已写入本地 `.env`（`WX_APPID` / `WX_APPSECRET`）。
- ❌ API 域名未确认（小程序备案主体是否可复用）。

> 服务器选型的实际约束：`code2session` 必须能访问微信服务器，大陆节点最稳；香港/海外节点可能超时。

## 4. 目标架构

```
小程序前端 ──HTTPS──► FastAPI（自有服务器，systemd 常驻）
                          │
                          ├── LLM API（外部，不变）
                          ├── MySQL：records（经期/运动）+ 文章 + 事件（统一数据面）
                          └── data/*.sqlite3（本地冷备份）
```

CloudBase 降级为可选的"小程序记账同步通道"；查询侧彻底脱离它。

## 5. 合规检查表（非代码层）

| 层级 | 状态 | 待办 |
| --- | --- | --- |
| 工信部小程序备案 | ✅ 已完成 | 无 |
| 类目 / 主体 | ✅ 已上线（工具/手账类） | 提审文案避开"医疗建议"字样 |
| 用户隐私保护指引 | ❓ 大概率已填（已过审） | 确认声明覆盖"健康/经期记录"；收集内容不变则无需修改 |
| 域名 ICP 备案 | ✅ 已有备案域名可用？ | **待确认**：小程序备案用的域名是否可复用为 API 域名（主体一致即可） |
| HTTPS + 服务器域名 | ❌ | certbot 证书 + mp 后台配置 request 合法域名（1 天） |
| CloudBase 数据迁移 | ✅ 已备份 34 条 | 12-09 跑最终导出 |

## 6. 服务器购买指引

| 项目 | 建议 |
| --- | --- |
| 配置 | 2 核 2G（最低 1C1G 也能跑）、40G 磁盘 |
| 产品 | 腾讯云/阿里云轻量应用服务器，¥40–60/月或活动价 ¥99–199/年 |
| 地域 | 与备案一致（大陆节点），离用户近 |
| 系统 | Ubuntu 22.04 / Debian 12 |
| 端口 | 443（HTTPS）+ SSH；MySQL 仅监听内网 |
| 备注 | 若现有跑文章同步的服务器是常规配置，可直接复用，零新增成本 |

## 7. 路线图（未完成部分）

### 第 0 步：开工前准备

- [x] 服务器：<服务器IP>（Ubuntu 24.04 / 4G / 59G），2026-11-30 已部署
- [x] 拿到小程序前端代码，放入仓库 `miniprogram/` 目录（2026-11-27 完成）
- [x] 域名：api.handjournal.com，DNS 已指向服务器（2026-11-30）
- [x] 从小程序后台获取 AppSecret（2026-11-27 完成并验证）

### 第二阶段：FastAPI 服务端

- [x] 扫描所有 `wx.cloud` / 云函数调用点，输出接口清单（2026-11-27，见下表）
- [x] 补 schema 缺口（2026-11-27）：`records` 补 `note` / `flowLevel` / `pain` / `temperature` / `mood` / `moodLabel` 六列；新建 `users`、`settings` 两表；提供 `ALTER TABLE` 迁移脚本。
  > 这六个字段是 `pages/editor` 能录入、`pages/record` 会展示的**实际在用**字段。原表没有它们，照现状迁移会静默丢弃用户填的流量/疼痛/体温/心情。
- [x] 重构 `LocalHistory`：连接池 + 按需借还 + 每请求绑定 openid（`app/adapters/mysql_pool.py`）
- [x] 实现 FastAPI 骨架与 8 个路由：`/health`、`/login`、`/bootstrap`、`POST /records`、`GET /records`、`POST /records/reset`、`POST /settings`、`GET /insights`
- [x] 签名 token 鉴权（HMAC-SHA256，30 天，`API_TOKEN_SECRET` 缺失即启动失败）
- [x] 部署：uvicorn + systemd + nginx 反代（2026-11-30 完成，HTTPS 待备案）
- [ ] 小程序后台配置 request 合法域名
- [ ] 把 `miniprogram/utils/config.js` 的 `apiBase` 从 `127.0.0.1:8099` 改为线上域名

### 接口清单（已确认，来自小程序 8 个云函数）

小程序端只有一个数据层入口 `miniprogram/utils/api.js`（82 行），所有调用都经过 `callCloud(name, data)`。改造时只需把该函数换成 `wx.request`，上层 6 个方法（`bootstrap` / `saveRecord` / `saveSettings` / `getMonthData` / `getInsights` / `resetRecords`）无需改动。

| 云函数 | 行数 | 对应 FastAPI 端点 |
| --- | --- | --- |
| `login` | 22 | `POST /login`（`code` → `code2session` → openid） |
| `bootstrap` | 44 | `GET /bootstrap`（user + settings） |
| `getMonthData` | 58 | `GET /records?month=` |
| `getInsights` | 36 | `GET /insights` |
| `saveRecord` | 133 | `POST /records` |
| `saveSettings` | 69 | `POST /settings` |
| `resetRecords` | 18 | `POST /records/reset` |
| `adminApi` | 132 | 管理接口 |

合计 512 行已在线运行的业务逻辑。迁移即翻译，无需重新设计。

### 第三阶段：小程序端改造与发布

- [x] `utils/config.js` 增加 `dataSource` 开关（`cloud` / `http` / `dual` / `demo`）、`apiBase`、token 存储键（2026-11-27，默认仍 `cloud`）
- [x] `utils/api.js` 的 `callCloud` 按 `dataSource` 分派，并新增 `login()`（2026-11-27）
- [x] 登录流程改为 `wx.login()` → code → 后端换 openid，服务端签发 token（2026-11-27）
- [x] 删除 `miniprogram/utils/config.js` 中的 `cloudEnvId`
- [x] `dataSource` 默认已切 `http`（2026-11-30），模拟器已验证；真机待部署后
- [x] 隐私授权弹窗：**不需要**（2026-11-27 核查，全程未使用任何隐私接口）
- [ ] 提审 → 发布（个人工具类通常 1–7 天，**这段不可压缩**）
- [x] 决策：不续费 CloudBase，等备案通过后切换（2026-11-30）
- [x] 决定 CloudBase 去留（2026-11-27：**不续费**，12-10 到期即退出）

### 时间线与风险

```
11-27（已完成）  第一阶段：本地查询模式
11-27（已完成）  第二阶段代码：schema、连接池、8 个路由、签名 token
11-27（已完成）  第三阶段数据层：dataSource 四态分派、api.login()
11-28            第二阶段部署：服务器 + MySQL + systemd + nginx + HTTPS
11-28 ~ 11-29    小程序后台配合法域名，dataSource 切 http，模拟器 + 真机验一遍
11-29 ~ 12-09    提审 → 发布（1–7 天，不可压缩）
12-09            CloudBase 最终数据导出（硬截止前一天）
12-10 02:52      CloudBase 环境释放（已决定不续费）
```

**风险判断（2026-11-27 22:30 更新）**：代码侧已无阻塞，剩余时间全花在「部署 + 提审」上。两个硬风险：

1. **域名**：若 `api.你的域名.com` 不能复用已有备案，新备案 1–3 周，12-10 必然赶不上。
2. **提审**：1–7 天不可压缩；被驳回一次就要重来。

**已决策不续费 CloudBase。** 这意味着 12-10 之后旧版本小程序若还没更新，会直接不可用（云函数全失效），不是降级而是中断。

## 8. 已完成记录

### P0 项目初始化 / P1 Agent Core

- [x] 创建 Python 3.11+ 项目、安装说明、环境变量模板和 CLI。
- [x] 实现 `AgentRunner`、`LLMClient`、`ToolRegistry`、`ToolExecutor` 和 `ContextManager`，通过环境变量配置 Function Calling 模型。
- [x] 实现模拟工具 `get_latest_period` 和 `get_exercises`。验证经期日期可作为下一轮运动查询的参数，并按 `tool_call_id` 回传结果。
- [x] 实现白名单、参数校验、模型与工具超时、最多 6 次模型调用和上下文长度限制。运行日志记录状态、耗时和 Token 用量。
- [x] 本地 pytest **37 项通过**，覆盖连续调用、异常、参数错误、超时、循环超限和 CLI 配置。

测试资料见 [模拟数据](app/tools/mock_history.json) 和 [基准问题与预期答案](fixtures/benchmark_questions.json)。

### P2 小程序数据接入

- [x] 从 ImageLoader 源码核实 `yima_records` 的日期、经期开始和结束标记、`sportsDetail` 及运动单位。预测和缺失结束日期分别处理。
- [x] 接入 CloudBase 官方文档数据库只读查询，按配置的账号和日期分页。验证数字字段映射、分页、授权失败和跨账号结果拒绝。
- [x] 将直查连接到 CLI 的 `--source wechat`，验证模型请求只接收工具字段。新增 `--check-wechat` 单独验证数据库读取权限。
- [x] 数据源按每次查询传入的 OpenID 绑定账号。环境变量中的 OpenID 仅用于本地 CLI，并发查询已验证账号隔离。
- [x] 使用已配置的授权账号和 CloudBase 凭证运行 `--check-wechat`，真实读取成功。
- [x] 验证 `get_latest_period` 查到实际经期，`get_exercises` 使用该经期完整日期区间查询成功。验证直接执行工具，输出仅含状态。
- [x] 确认真实记录可以发送给哪个模型供应商，再验收真实数据的 CLI 查询。2026-11-25 用户确认按 .env 当前配置验收。
- [x] 与小程序中的记录核对最近一次实际经期及区间运动。用户已核对一致。验证空结果、日期边界、权限和查询失败。

### P3 公众号文章检索

#### 已实现和实测

- [x] `app.articles` 提供按公开链接拉取和浏览器保存 HTML 导入两个命令，支持 SQLite 按原文链接去重。默认输出路径为 `data/wechat_articles.sqlite3`。真实样本走隔离测试流程。
- [x] 微信公众平台自带的「导出文章内容」可以手动生成 ZIP。实测 ZIP 包含 `导出记录.csv` 和 PNG 长图，CSV 含标题、发布时间、内容链接和导出状态。
- [x] 在本机隔离运行自托管 `wechat-download-api`，扫码后按已知链接取得正文。按公众号请求文章列表及复测均返回 `200013 (freq control)`。工具的整号导出来自其本地库，日期筛选只能筛选已入库文章。
- [x] 从微信导出清单取链接，复用开源工具的正文读取和解析逻辑，把 11 月 17 日、22 日、23 日各一篇真实文章保存到 `data/wechat-download-eval/verified_articles.sqlite3`。测试服务已关闭，临时登录凭据已清理。三条记录可按日期和正文关键词查询。
- [x] 人工对账发现 11 月 17 日这一篇的网页时间比微信 CSV 晚 57 秒。11 月 23 日发表的两篇文章中，有一篇正文讲的是周末，人工查询时按文中时间线区分。
- [x] 用户实测 DataXAPI 列出 10 篇文章。换算为上海时间后，11 月 22 日的一篇命中，标题与链接标识和已有本地样本一致，发表时间相差 2 秒。另一条详情请求成功取得 11 月 23 日文章的纯文本正文。一次列表和一次详情共计 0.04 美元。
- [x] 11 月 23 日同一篇文章的 DataXAPI `view=full` 响应通过正文和图片对账。纯文本忽略空白后与本地样本一致，`ext.markdown` 内的 13 个正文图片链接及顺序与样本完全一致。本次详情扣费 0.02 美元。
- [x] 使用项目配置的 DataXAPI Key，仅通过公众号原始 ID 和日期验收 11 月 22 日。标题、规范化链接、纯文本（忽略空白）和 15 个正文图片链接及顺序与本地样本一致。列表发表时间为 14:41:44，样本为 14:41:46。一次清单和一次详情合计扣费 0.04 美元。
- [x] 实现 `app.article_sync` 的日期范围、日同步、周同步和预览入口。使用模拟 DataXAPI 响应连接隔离 MySQL 8，核对 6 个字段、上海发表时间、重复运行去重和跳过已入库正文请求。全量 pytest 77 项和云函数测试 6 项通过。
- [x] 增加 `--recent` 同步最近一页全部文章。真实下载 11 月 15 日至 23 日的 10 篇，暂存到 `data/dataxapi-recent.sqlite3`。6 个字段完整，共 111 个正文图片引用，失败 0 篇。一次清单和十次详情合计扣费 0.22 美元。全量 pytest 78 项通过。
- [x] 在项目本机 MySQL 8 实例 `127.0.0.1:3306` 创建 `weichat_articles.collect`，从暂存库导入 10 篇。重新连接后核对 10 个唯一主键、10 个唯一链接、全文及 111 个图片引用。
- [x] 在本机创建 `collect_event`，逐篇核对首批 10 篇文章，写入 35 条事件。其中一篇回顾周末，正文无法确定具体哪天，保留为文章记录。每条事件的证据均通过正文逐字校验。

#### 文章清单来源与历史覆盖

- 自动同步的验收输入是「公众号＋起止发表日期」。任务自己找到该范围的文章并下载，日常使用无需逐篇提供链接或手动导出。已知链接下载通过只能作为其中一步的验收。
- 用户账号为个人主体、未认证。微信公开发布列表和已发布详情接口有权限限制。草稿适合备份未发表稿件。用户确认永久素材库为空，日常发表的文章没有同步进去。
- 官方后台导出可以提供日期范围内的清单。只确认过网页的导出状态查询，创建导出和文件下载未找到公开的 API，浏览器自动导出尚未跑通。
- 用户将本次真实验收范围调整为最新一页。2026 年 10 月 1 日的历史覆盖已移出本次验收。
- 微信知社的 `mp-article-subscription` 支持按日期查订阅内已收录的文章，首次订阅需要一篇原文链接并消耗积分。订阅前的历史覆盖尚未验证。正式数据源已选 DataXAPI。

#### 服务端技术路线

- 服务端 Python 任务复用项目的 `httpx` 直接调用 DataXAPI REST API。部署时通过环境变量 `DATAXAPI_API_KEY` 注入凭证，覆盖账号查找、列表和详情调用。公众号名称首次解析为原始 ID 后复用，日常任务的输入仍是公众号和起止发表日期。[鉴权文档](https://dataxapi.com/docs/authentication/)
- 按文章列表的游标从新到旧读取。用列表 `published_at` 换算上海日期后筛选起止日，翻到范围之前或列表结束才确认查询完成。微信导出包只用于验收对账。[文章列表文档](https://dataxapi.com/zh/apis/wechat_mp/accounts/articles/list/)
- 用清单返回的 `url` 请求文章详情的 `view=full`，校验详情与列表的文章 ID 一致。从 `text` 取得纯文本正文，从 `ext.markdown` 提取正文图片链接。只对新增或待补全的文章请求详情。[文章详情文档](https://dataxapi.com/zh/apis/wechat_mp/articles/get/)
- 同步任务、MySQL 写入和查询 API 都部署在常在线服务端。首版建议每周同步上一自然周，支持改为每日同步。历史回填和失败补跑复用同一日期范围入口。正文失败记入任务日志，保留已有正文；同一范围补跑时跳过已完整入库的文章。
- `collect` 保留文章主键、原文链接、标题、发表日期、正文和图片链接。按规范化原文链接去重。独立的写作日期可以省略，下载状态、下载时间、错误及时间来源按目前约定留在任务日志或固定在规则中。
- 文章发表日期用于确定采集范围和作为相对日期的参照。事件检索使用事件发生日期。默认记在文章发表当天，正文明确写到其他日期时，以文中证据为准。`collect_event` 用事件 ID 作主键，关联文章 ID，并保存事件日期、事项和原文证据。
- `app.article_events` 可从已入库文章提取事件并补跑，文章同步可在提交后通过 `--with-events` 执行该步骤。`collect.event_source_hash` 记录已成功处理的文章版本。模型返回的事件在校验证据后按文章事务化写入，失败可补跑。外部模型的真实提取需先获得文章数据授权。
- 查询事件照片时，先确定事件发生日，再汇总当天发表的文章和明确记录当天事件的文章，从 `collect.images` 取全部图片并按 URL 去重，附上来源文章。结果按文章记录的日期归集，拍摄时间以原文能确认的范围为准。
- 检索先实现日期和关键词。向量索引在真实问题出现语义漏检时再评估。首批文章的事件索引已写入 MySQL。公众号文章检索工具已接入 Agent（`c8019a5`），并在 `eba9272` 中统一改为读取真实文章库。
- `sql/collect.sql` 提供表结构，README 提供服务端日/周定时命令。本机 MySQL 写入配置已验证，项目实例使用 `data/mysql-3306/my.ini`，数据保存在 `data/mysql-3306/db`。旧 Windows 服务 `mysql` 和 `mysqlzt` 已按用户确认停止，启动类型仍为自动。重启 Windows 后需确认 `3306` 的实例归属。正式服务器定时调度与查询 API 尚未接入。

#### 接续优先级

1. 在正式服务器配置选定的定时频率，验证实际部署环境的定期同步和失败补跑。
2. 接入文章和事件检索。用「11 月 22 日发了什么」和「某件事是哪天发生的」分别验收发表日期、事件日期和原文证据。

### 第一阶段 · 本地查询模式

完成日期 2026-11-27。目标是让经期和运动数据完全脱离 CloudBase，改从自有 MySQL 读取。

- [x] `sql/records.sql` 建 `records` 表：`_openid CHAR(64) ascii_bin`、`date`、三个周期标记、`periodPhase`、`sports` / `sportsDetail` / `symptoms`（JSON）、`createdAt` / `updatedAt`，唯一键 `(_openid, date)`。
- [x] `scripts/import_yima_records.py` 导入 `data/yima_records.sqlite3` 的 34 条。幂等实现为 `ON DUPLICATE KEY UPDATE _openid = _openid`，重复执行既不新增也不覆盖已有行。
- [x] `app/adapters/local_history.py` 提供 `LocalHistory`，工具契约与 `WechatHistory` 逐字段一致（3 个经期、30 条运动、latest 已实测对齐），唯一差异是 `source_id` 前缀为 `local-period` / `local-exercise`。
- [x] `app/cli.py` 增加 `--source local`：经期和运动走 MySQL，文章仍走本地文章库。
- [x] 测试补齐至 114 项，覆盖建表、导入幂等（用 `tmp_path` 自建备份，不依赖 `data/`）、外部修改不被覆盖、LocalHistory 契约、CLI 真接线。

### 代码和测试

- 远端 `main` 的本地跟踪提交是 `f5107bb`，对应 P0 至 P2。P3 与第一阶段的工作已随 `eba9272` 及后续本地改动落在 `main`。
- 2026-11-27 复测通过，pytest **114 项**（默认配置、无参数、干净环境）。新增测试不依赖真实网络、CloudBase、MySQL，也不依赖 `data/` 下的本地文件。
- `data/` 和 `.env` 已被 Git 忽略。新窗口交接用本文档和样本库路径即可，访问凭证仍留在本地配置中。

## 8.5 剩余开发工作

**功能缺口**

- [x] `POST /query`：已实现（2026-11-30），返回 {answer, steps, elapsedMs}，实测 1.8 秒
- [x] `adminApi` 管理接口：已迁移为 `POST /admin`（2026-11-30），`x-admin-key` + 常量时间比较，口令来自 `ADMIN_KEY`
- [x] 文章同步定时任务：已实现（2026-11-30），每周一 03:00 + Persistent 补跑

**部署相关**

- 见第 7 节路线图：服务器、域名、部署、`apiBase`、`cloudEnvId`、合法域名、提审，均未完成
- [ ] 真机验收（可用 IP + 调试模式提前做，正式版等 HTTPS）

**测试补强**

- [x] L4 补 3 条必做用例：标记经期开始（跨 `records` + `settings` 两表）、同一天二次编辑、清空数据（2026-12-02 GUI 验证通过——devtools Console + 页面方法，测试号 l4-test-user 隔离，真实用户 38 行未动；写入 computer-use 会话许可后同 thread 续跑成功）

**技术债（不阻塞上线）**

- [x] `ON DUPLICATE KEY UPDATE col = VALUES(col)` 改为 `AS new … col = new.col`（2026-11-30 完成，真库验证无弃用告警）
- [x] `LocalHistory` 查询分页：已在 2026-11-27 的连接池改造中实现（`LIMIT`/`OFFSET`）

## 9. 已知边界

- 导入脚本只保证同一 `(openid, date)` 不被重复插入或覆盖；**不清理日期变更后遗留的旧行**，需人工核对。
- 本地库是 2026-11-19 的快照，比微信源落后约一周；服务端上线前必须重新导出并导入。
- `CREATE TABLE IF NOT EXISTS` 不会迁移旧结构，换库时需按 `sql/records.sql` 手工建表；本机已应用 `sql/migrations/2026-11-27_add_record_fields.sql`。
- `LocalHistory` 的查询无 SQL 分页（`get_recent_periods` 有 200 行上限，`get_latest_exercise` 按 50 行分批）。当前 34 行无风险，数据量增长后需评估。
- `miniprogram/utils/config.js` 仍指向待释放的 `<CloudBase环境ID>`，迁移后必须删除该配置。
- **`miniprogram/utils/config.js` 的 `apiBase` 目前是 `http://127.0.0.1:8099`**：模拟器可用，真机连不上，部署前必须改成线上域名。
- **`POST /query` 与 `adminApi` 未迁移**：它们不在小程序临界路径上（`utils/api.js` 只用到 6 个方法），但 12-10 云函数失效后这两个功能会不可用。需要时再补。
- `ON DUPLICATE KEY UPDATE col = VALUES(col)` 在 MySQL 8.0.20 起已废弃；8.0/8.4 仍可用，升级大版本前需改成 `AS new ... col = new.col`。

## 10. 待决策事项

1. **CloudBase 续费与否**：✅ 已定（2026-11-27）——**不续费**。12-10 到期即退出，此前必须完成部署与提审。
2. **小程序登录会话方案**：✅ 已定（2026-11-27）——**签名 token，不存库**。有效期 30 天，小程序启动时静默续期；不用 session 表。若以后需要多设备管理或封号能力，再升级为 session 表。
3. **文章同步与 Agent 查询是否共用同一 MySQL 实例**（倾向：是，都在 `connect_collect` 那个库）。

## 11. 更新记录

| 日期 | 变更与验收 |
| --- | --- |
| 2026-11-23 | 完成 P0、P1。pytest 37 项通过，用户确认 CLI 可以运行。 |
| 2026-11-23 | 完成 P2 早期云函数方案的本地验证。pytest 48 项、云函数单测 6 项通过。 |
| 2026-11-23 | 根据用户选择切换至 CloudBase 数据库按需直查。pytest 55 项通过，等待真实读取权限验证。 |
| 2026-11-23 | 将微信账号绑定到单次查询。本地 pytest 57 项通过，覆盖并发账号隔离和缺少身份时拒绝发起请求。 |
| 2026-11-23 | CloudBase 真实账号只读检查通过。实际经期和对应区间的运动工具连续查询成功。 |
| 2026-11-24 | 修复当前日期和最近一次运动查询，加入两条 bad case。pytest 61 项通过，最新运动工具通过 CloudBase 真实库只读验证。 |
| 2026-11-24 | CLI 运行日志改为中文步骤，开头显示实际数据源和切换提示。 |
| 2026-11-24 | 完成 P3 文章链接拉取、HTML 导入和 SQLite 入库。pytest 72 项、云函数测试 6 项通过。 |
| 2026-11-24 | 验证自托管工具可按官方导出清单的链接下载两篇本人文章正文。公众号列表两次返回 `200013 (freq control)`。 |
| 2026-11-24 | 补存 11 月 22 日真实文章，测试库共三篇。核对自动同步的验收条件、MySQL 设计、事件日期规则及 `mp-article-subscription` 的接入限制。 |
| 2026-11-24 | 用户确认采用 DataXAPI。记录服务端 REST API 同步路线和后续验收顺序。 |
| 2026-11-24 | 实现 DataXAPI 到 MySQL 的日期范围同步。用模拟取数和隔离 MySQL 8 联调，通过重复同步和 SQL 字段对账。 |
| 2026-11-24 | 用 DataXAPI 最近一页完成 11 月 22 日真实正例，正文和 15 个正文图片链接对账通过。 |
| 2026-11-24 | 增加最近一页同步入口。补齐并暂存首批 10 篇，等待目标 MySQL 写入配置。 |
| 2026-11-24 | 在本机 3306 启动项目 MySQL 实例，建库建表并导入首批 10 篇。重新连接对账通过。 |
| 2026-11-25 | 新增 `tests/verify_cli.ps1` CLI 端到端验证（11 条用例，含微信真实数据）。11 条全部通过：真实经期 2026-10-23 至 10-27、经期内 2 条骑行、最新运动 2026-11-19 力量训练。用户确认与小程序记录核对一致，P2 完成。pytest 复测 84 项通过。 |
| 2026-11-25 | 记录环境注意：`C:\Users\86155\AppData\Local\Temp\pytest-of-86155` 曾为管理员进程残留，导致 pytest 出现 5 项 fixture 权限错误；当日已用管理员权限删除，普通权限复测 90 项通过。发现 README 工具契约表缺少模型实际可调用的 `get_recent_periods`，已在 11-27 补上。 |
| 2026-11-27 | 完成「本地查询模式」：`sql/records.sql` 建表、`scripts/import_yima_records.py` 幂等导入 34 条、`app/adapters/local_history.py`、CLI `--source local`。pytest 114 项通过。 |
| 2026-11-27 | 独立审查发现并修复两个阻塞问题：`LocalHistory` 误判 PyMySQL 返回类型，导致真库查询恒为空而测试全绿；导入脚本 `ON DUPLICATE KEY UPDATE` 会用备份覆盖已有行。已补回归测试，把 bug 改回后测试会失败。 |
| 2026-11-27 | 小程序前端代码合并入库 `miniprogram/`（72 个文件，含 8 个云函数与 8 个 Node 测试）。确认 `utils/api.js` 是客户端唯一数据层入口，8 个云函数即服务端接口清单。 |
| 2026-11-27 | 文档整理：`PROGRESS.md` 并入 `PLAN.md`，单一来源，避免同一批勾选框要改两处。 |
| 2026-11-27 | 新增 `DEBUGGING.md`：三层调试（Node 测试 57 断言 / 开发者工具 / 真机）、迁移期 `dataSource` 开关与双跑对比、五个已知坑、上线前检查清单。 |
| 2026-11-27 | `LocalHistory` 改连接池（`mysql_pool.py`，无新依赖，异常也归还）；CLI 行为不变。测试 114 → 119。 |
| 2026-11-27 | 补 schema 缺口：`records` 加 6 列、新建 `users` / `settings`、提供 ALTER 迁移脚本、新增 `records_repo.py`。测试 119 → 127。 |
| 2026-11-27 | 独立验证发现 `sql/settings.sql` 的 JSON 默认值非法（真库 INSERT 报 3140）；改为合法表达式并补真实 MySQL 集成测试，临时库自建自删。 |
| 2026-11-27 | FastAPI 骨架 + `/health`、`/bootstrap`、`POST /records`、`POST /settings`；签名 token（HMAC-SHA256 / 30 天 / 密钥缺失即启动失败）。测试 127 → 144。 |
| 2026-11-27 | 补 `GET /records`、`POST /records/reset`、`GET /insights`；`/docs` 改由 `API_ENABLE_DOCS` 控制；脚本启动自动加载 `.env` 并读 `API_HOST` / `API_PORT`。 |
| 2026-11-27 | AppSecret 取得并验证（无效 code 返回 40029）；实现 `POST /login`，含 code2session 错误码映射；读接口剥离 `_openid` / `createdAt` / `updatedAt`。测试 144 → 159。 |
| 2026-11-27 | 小程序数据层支持 HTTP：`dataSource` 四态（cloud/http/dual/demo，默认 cloud）、`utils/http.js`、`api.login()`、401 换 token 重试一次；7 个测试文件 62 断言全过。 |
| 2026-11-27 | 部署选型：腾讯云轻量 2核2G / 4M / SSD 40G / 1 年，大陆节点（备案与 code2session 都要求）。 |
| 2026-12-02 | 普通账户专用 system prompt（去文章/事件/照片规则 + 边界话术「看不到」），按账户类型选择；pytest 407 全绿；冒烟 5/5（照片/文章均自然回绝）。 |
| 2026-12-02 | L4 三条必做用例（标记经期开始跨两表 / 同日二次编辑 / 清空数据只删自己）——GUI 版验证通过（devtools Console + 页面方法），测试号 `l4-test-user` 隔离，真实用户 38 行数据未受影响；5 张截图存 `data/e2e-shots/l4-*.png`。 |
| 2026-12-02 | L4 剩余三项（改设置/翻月/token 续期）GUI 走查通过；抓到 2 个缺陷并已修复：401 刷新无并发去重、bootstrap 缓存不随 token 失效；小程序断言 78→82 全绿。 |
| 2026-12-02 | 前端聊天输入测试：乱码/emoji、错别字、四轮多轮（意图切换/需求修改/污染）、间接注入（普通账户边界）全部通过；发现聊天配额展示与执行不一致（硬编码 5 vs DB limit）等待修项，已入测试问题记录。 |
| 2026-12-03 | 吊销全部旧 token（更换 API_TOKEN_SECRET）：旧 token 401、新签发 200；小程序 401 自动重登。间接注入 admin 路径验证通过（8098 管理员实例）；Q12 记录更新为已通过；聊天成本落库任务在途。 |
| 2026-12-03 | 聊天成本落库完成：runner 聚合 usage → chat_log.tokens（真实 /chat 冒烟 3026）；稳定性复跑 12/17（M5-T1 flake，已归档）。 |
| 2026-12-03 | 评测判定器日期等价修复（ISO/斜杠/中文数字/号日互认 + 18 测试，全量 432 绿）；M5 单题五关全过；全量稳定性 11/17，剩余 flake 根因定位为时长单位写法不统一。 |
| 2026-12-03 | 评测判定器时长/数量归一（_normalized_numbers：350 分钟 ↔ 5 小时 50 分钟；4 测试，全量 437 绿）；全量 repeat 3 稳定性 16/17、多轮 5/5（R10 候选，见 run 归档）。 |
| 2026-12-03 | **R10 升为当前基线**（稳定 16/17、多轮 5/5，其余与 R9 持平）；报告生成器支持 R1–R10 动态；Q3/Q5 事实失败原因已定位（免责词表误计「大概/可能」、否定词表缺「看不到」）。 |
| 2026-12-03 | 词表修复（免责词/否定词）完成：Q3/Q5 五关全过；全量 repeat 3 达回答 16/16、幻觉 0%、稳定 16/17、多轮 5/5；**R11 升为当前基线**（全量 444 测试通过）。 |
| 2026-12-03 | 稳定性分母修复（manual_check 的 None 不再计入分母）；R9–R11 稳定性按有效分母修正；评测主文档新增 §2.5 演进路线（R1→R11 问题与升级）；全量 446 测试通过。 |
| 2026-12-03 | 用 R11 判定器重跑温度/top_p 扫描：t=0/p=1.0 恢复最优（16/16、0%、16/16、5/5），撤回「改 t=0.2」建议；R9 vs R11 同参数对比 + 3 张 SVG 图已归档。 |
| 2026-12-03 | 报告生成规范落地：	ests/docs/report-spec.md + 守卫测试（文档与生成器不一致即 pytest 红灯）；生成器支持 REPORT_OUTPUT/--output；全量 448 测试通过。 |
| 2026-12-03 | 报告图改版：三张评测图统一「折线=比例、柱状=耗时」双轴组合图；§2.2 文案只解释 D1（当前基线 R11），删除历史组描述；守卫测试同步。 |
| 2026-12-03 | L4 新增 6 条用例并 GUI 验证通过：新增开始/结束、取消开始/结束、普通额度 429、管理员不限额度（6×200）；观察项：取消开始后 settings.lastPeriodStart 未回退。 |

- 部署时 uvicorn 必须由 systemd 拉起（EnvironmentFile 提供环境变量）；直接命令行跑 `uvicorn --factory` 会因缺 API_TOKEN_SECRET / MYSQL_* 启动失败。deploy/readme.md 有完整步骤。

## 12. 关键文件索引

| 用途 | 文件 |
| --- | --- |
| 数据备份 | `data/yima_records.sqlite3`（含全字段原始 JSON） |
| 备份导出脚本 | `scripts/export_yima_records.py`（可重复执行，幂等覆盖） |
| 备份导入 MySQL | `scripts/import_yima_records.py` |
| 本地 MySQL 读取 | `app/adapters/local_history.py` |
| 微信云数据库读取 | `app/adapters/wechat_history.py`（`LocalHistory` 的仿写对象） |
| 表结构 | `sql/records.sql`、`sql/collect.sql`、`sql/collect_event.sql` |
| Agent 工具层 | `app/tools/period.py`、`exercise.py`、`articles.py` |
| 小程序端 | `miniprogram/`（开发者工具打开此目录） |
| 小程序数据层入口 | `miniprogram/utils/api.js` |
| 调试与测试指南 | `debugging.md`（三层调试、迁移期数据源开关、已知坑） |
| 约定 | 完成任务时勾选对应条目，并在「更新记录」写一行验收结果。 |

## 8.6 P4 聊天功能（进行中）

交互 demo 见 [demo/chat-demo.html](demo/chat-demo.html)。

已确认的决策（2026-12-01）：

| 项 | 决定 |
| --- | --- |
| 免费额度 | **5 次 / 月** |
| 重置方式 | 自然月（`YYYY-MM`） |
| 管理员白名单 | `.env` 的 `ADMIN_OPENIDS` |
| 闲聊 | 允许（不涉及数据的一般问题也可问） |
| 账户类型 | 单一字段 `accountType`（`normal` / `admin`），服务端判定，前端只展示 |

实现进度（2026-12-01 全部完成并端到端验证）：

- [x] 表与 `chat_repo`（`chat_quota` / `chat_api_key` / `chat_log`）
- [x] `POST /chat`（账户类型路由 + 工具按角色注册 + 额度）
- [x] `GET /chat/quota`、`POST/DELETE /chat/key`
- [x] 限流与原子扣减
- [x] 小程序 `pages/chat` + `bottom-nav` 加「聊天」
- [x] `pages/profile` 加「AI 聊天」卡片
- [x] 测试：额度耗尽、Key 无效、无数据、越权

**P4 之后同日完成（2026-12-01）**：聊天 UI 美化与顶对齐、消息本地持久化（50 条）、**多轮对话上线**（history ≤20 条，指代链实测通过）、prompt 回答风格修复（禁术语/不解释过程/活泼/正文无 source_id）、`temperature=0` + `top_p` 配置上线、**Agent 评测体系建成**（`scripts/agent_eval.py` 五关判定 + 14 题题库 + verify_bank，文档 `tests/docs/agent-link-test.md` + `tests/docs/agent-metrics-eval.md`）、参数实验（t=0/top_p=1.0 最优）、多轮「历史错误自我强化」缺陷确认与修复（prompt 规则 + 清空聊天记录入口）。

### P4 工具现状核实（2026-12-01）

- Agent 工具已齐全：`get_recent_periods`、`get_exercises`、`get_latest_exercise`、`search_articles`、`get_article`
- `build_local_registry()` 默认 **5 个全挂**
- 文章数据在 SQLite `data/wechat_articles.sqlite3`，与 MySQL 的 `collect` 无关
- 服务器已上传该文件；实测问「我看过哪几个公众号文章」能返回 3 篇真实文章
- 待改：给 `build_local_registry` 加 `include_articles` 开关，普通账户用 `False`

---

## 13. 附录 · 环境与运维速查（原 handoff.md 并入，2026-12-01）

> 本文档是唯一进度来源；本附录放不常变的环境事实与操作规程。handoff.md 已废弃删除。

### 13.1 本地环境

| 项 | 值 |
|---|---|
| 项目 | `E:\life_agent` |
| 后端 | `python -m app.api.main`，`127.0.0.1:8099`（`set API_PORT=8099`） |
| 本地 MySQL | `127.0.0.1:3307`，库 `weichat_articles` |
| 小程序 | `E:\life_agent\miniprogram`，开发者工具 `D:\softwareinstall\webwechat\微信开发者工具.exe`，服务端口 29489 |

### 13.2 codex 桥（多桥并行）

| 项 | 值 |
|---|---|
| 桥1 | `C:\Users\86155\Documents\deepseek-harness\default-workspace\codex-bridge`，`127.0.0.1:8788` |
| 桥2 | 同目录 `codex-bridge2`，`127.0.0.1:8789`（按需可复制出桥3+） |
| 派单 | `python -X utf8 dispatch.py --file tasks/xxx.md --cwd E:\life_agent --profile glm --timeout 1200`；续跑加 `--thread <id>` |
| 规则 | 派单前判断任务文件集：互不干扰→多桥并行；有干扰→同桥串行（详见 skill「并行：按需开桥」） |
| profile | 默认 `glm`（GLM-5.3）；`kimi` 真实任务 0/3 弃用；`chatgpt` 额度 2026-12-07 重置 |
| 台账 | 各桥目录 `runs.jsonl`，`dispatch.py --stats` |

### 13.3 .env 关键键

```
MYSQL_HOST/PORT/DATABASE/USER/PASSWORD     本地 3307 / weichat_articles
WECHAT_HISTORY_OPENID                      用户真实 openid
WX_APPID / WX_APPSECRET                    小程序
API_TOKEN_SECRET                           token 签名
ADMIN_KEY                                  管理后台口令
ADMIN_OPENIDS                              管理员 openid 白名单（逗号分隔）
CHAT_KEY_SECRET                            聊天 Key 加密密钥（32 字节）
LLM_BASE_URL / LLM_MODEL / LLM_API_KEY     DeepSeek
LLM_TEMPERATURE / LLM_TOP_P                采样参数（默认 0.0 / 1.0，2026-12-01 实测最优）
```

### 13.4 硬约束（用户定的，别踩）

1. **不写项目代码**：所有代码由 codex 写，我只写任务书、审 diff、跑测试、打回重写
2. **提交前必须问用户**：不擅自 `git commit`
3. **新增数据访问方法必须连真库冒烟**：假件只能防回归，不能证明可用
4. **身份只从 token 取**：请求体里的 `openid` / `role` / `accountType` 一律忽略
5. **不续费 CloudBase**，等备案

### 13.5 服务器状态（2026-12-01）

```
<服务器IP>      Ubuntu 24.04.5  3.6G 内存  59G 盘
/home/ubuntu/life-agent        代码（tar 上传，无 git）
MySQL 8.0.46  life_agent      5 张表，38 条记录 + settings 锚点 2026-11-17
uvicorn       127.0.0.1:8000  systemd: life-agent.service（active）
nginx         80 → 8000       api.handjournal.com
ufw           22/80/443
```

卡在备案：`handjournal.com` 未备案，DNSPod 对 80 端口 HTTP 拦截（302 到 webblock），443 TLS 被重置，certbot 签不了证书。用户已提交腾讯云备案（审核中）。**12-10 CloudBase 到期后小程序不可用，直到备案通过并切换。**

### 13.6 已知坑

| 坑 | 现象 | 应对 |
|---|---|---|
| 模拟器不吃注入事件 | 坐标点击、SendKeys 无效 | 用开发者工具 Console 调页面方法 |
| 自定义底部导航定位不到 | computer-use 可访问性树读不到 nav 项 | Console 跳页 |
| 窗口被抢前台 | 点击落空 | 先确认 `GetForegroundWindow` 等于目标窗口 |
| automator 不可用 | `--auto-port` 未生效 | 已弃用，改 computer-use 或 Console |
| 真库 DDL 老语法 | `settings.sql` 的 JSON 默认值曾非法 | 改 `JSON_ARRAY(...)` |
| 多轮历史错误自我强化 | 历史里 assistant 的错误回答被当事实复用 | prompt 规则 + 清空聊天记录入口（2026-12-01 修复） |
| PS 5.1 写 JSON 带 BOM | `server.mjs` 的 `JSON.parse` 拒启动 | 用 `[IO.File]::WriteAllText($p,$t,[Text.UTF8Encoding]::new($false))` |

### 13.7 常用命令

```bash
# 本地测试
cd E:\life_agent && .venv\Scripts\python.exe -m pytest -q
cd E:\life_agent\miniprogram && node tests\<file>.test.js

# Agent 评测
.venv\Scripts\python.exe -X utf8 scripts\agent_eval.py [--question Q1] [--repeat 3]
.venv\Scripts\python.exe -X utf8 tests\agent_eval\verify_bank.py

# 起本地后端
cd E:\life_agent && set API_PORT=8099 && .venv\Scripts\python.exe -X utf8 -m app.api.main

# 连服务器
ssh ubuntu@<服务器IP>
sudo journalctl -u life-agent -n 50 --no-pager
```

### 13.8 文档索引

| 文件 | 内容 |
|---|---|
| `plan.md`（本文） | 唯一进度来源 + 本附录 |
| `deployment.md` / `deploy/readme.md` | 服务器部署与备案后切换清单 |
| `tests/docs/functional-test-strategy.md` | 功能测试策略与执行报告 |
| `tests/docs/agent-link-test.md` | Agent 链路功能测试 |
| `tests/docs/agent-metrics-eval.md` | Agent 效果评估（harness/对照表/指标/题库） |
| `tests/docs/test-stard.md` | 测试文档格式模板 |
| `debugging.md` | 调试手册 |
| `demo/chat-demo.html` | 可点交互原型 |
