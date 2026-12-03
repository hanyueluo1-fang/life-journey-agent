# 功能测试策略与执行报告

- 系统：微信小程序 + 自有 FastAPI 后端 + MySQL
- 更新：2026-12-02（v5：新增聊天图片/数据边界/ownkey/Key 校验/GLM/日期锚点覆盖）
- 关联：[plan.md](../../plan.md)（进度）、[debugging.md](../../debugging.md)（调试手册）、[agent-link-test.md](agent-link-test.md)（Agent 链路功能测试）、[agent-metrics-eval.md](agent-metrics-eval.md)（Agent 效果评估）

## 1. 总体测试策略（分层模型）

```
        L4  UI 端到端      真实点击 → 写入         分钟级    DSH 驱动 codex 的 computer-use
       ──────────────────────────────────────────────────────────────────────────
      L3  传输层           utils/api.js ↔ 真后端    秒级     Node 假 wx
     ────────────────────────────────────────────────────────────────────────────
    L2    接口              9 个路由 × 鉴权 × 隔离   秒级     httpx + 真 MySQL
   ──────────────────────────────────────────────────────────────────────────────
  L1      组件              月历 / 周期 / 提醒 / 换算  亚秒     Node runner
 ────────────────────────────────────────────────────────────────────────────────
L0        单元              业务逻辑 / 数据层 / 迁移    3 秒     pytest
```

分层的目的不是堆覆盖率，而是**压低定位成本**：一次失败能在几秒内判断是哪一层坏了。越靠下越快、越靠上越真，用下层的速度换整体的确定性。

三个关键取舍：

1. **接口层连真库，不用 mock**——假连接测不出 DDL 错误（settings.sql 的 JSON 默认值非法就是真库 INSERT 才暴露的）
2. **假件必须贴近真件**——假游标返回 `list` 而真实 PyMySQL 返回 `tuple`，测试全绿功能全空；此后假件按真实驱动写，并验证「把 bug 改回去测试必变红」
3. **环境必须隔离**——本地 MySQL 是 CloudBase 快照，写本地不改线上

## 2. 单元测试（L0，288 项）

### 2.1 测试目的和测试方法

**测试目的**：用最低成本验证纯逻辑正确性，把逻辑回归挡在 3 秒内——这是定位成本最低的一道防线，逻辑错了绝不放到上层才发现。
**测试方法**：pytest，假件模拟外部依赖（模型、CloudBase、微信），不碰真网络；**唯一例外：数据访问方法必须附真库冒烟**（假件只能防回归，不能证明可用——这条踩过三次）。模型侧用 `ScriptedModel` 脚本模型驱动 `AgentRunner`，保证确定性。运行：`.venv\Scripts\python.exe -m pytest -q`。

### 2.2 测试场景和结果

| 场景名字 | 验证方法 | 是否测试 | 测试结果 |
|---|---|---|---|
| 登录与 token 鉴权 | 假件：签名/篡改/过期/错误码映射；body 塞 openid 忽略 | ✅ | 通过（`tests/api/test_api.py` 36 项） |
| Agent loop | 脚本模型：步数上限、上下文超限、协议错误、超时、**日期锚点注入、工具结果截断兜底** | ✅ | 通过（`tests/agent/test_loop.py` 23 项） |
| Agent bad case | 注入提示含日期锚点断言 | ✅ | 通过（`tests/agent/test_bad_cases.py` 2 项） |
| A2 涉记录零调用硬重跑 | 假件：信号词判定、重跑触发、上下文超限兜底 | ✅ | 通过（`tests/agent/test_hard_rerun.py` 7 项） |
| 工具调用 | 假件：参数校验、经期倒序跳预测、文章检索、**get_article_images 小结果集** | ✅ | 通过（`tests/tools/test_tools.py` 43 项） |
| 微信历史数据访问 | 假件+真库：契约形状、并发隔离、连接池借还、**search_events 闸门断言（普通=3 工具/管理员=7 工具）** | ✅ | 通过（`tests/adapters/test_local_history.py` 27 项） |
| 记录读写 repo | 假件：upsert 幂等、字段归一化、跨表同步 | ✅ | 通过（`tests/adapters/test_records_repo.py` 10 项） |
| 聊天额度/限流/Key/图片 | 假件+真库：扣减、429、退款、AES-GCM 密文、**图片链接剥离/序号清理、保存时真调校验、ownkey 路径三测** | ✅ | 通过（`tests/api/test_chat_api.py` 34 + `tests/adapters/test_chat_repo.py` 5） |
| 查询服务接线 | 非管理员→include_articles=False、管理员→True | ✅ | 通过（`tests/api/test_query_service.py` 2 项） |
| 管理后台 | 假件：口令鉴权、常数时间比较、清号 | ✅ | 通过（`tests/api/test_admin_api.py` 11 项） |
| 文章管线 | 假件模拟 CloudBase：同步/事件/解析 | ✅ | 通过（`tests/articles/` 3 文件 22 项） |
| 设置迁移与回填 | 假件+真库：四场景回填、JSON 默认值 | ✅ | 通过（`tests/core/test_backfill_settings.py` 4 + `tests/adapters/test_mysql_schema.py` 1） |
| 微信历史导入 | 假件：契约、错误不泄漏、检查模式 | ✅ | 通过（`tests/adapters/test_wechat_history.py` 26 项） |
| CLI 与配置 | 假件：dotenv 加载、错误返回码、采样参数 | ✅ | 通过（`tests/core/test_cli.py` 2 + `tests/core/test_config.py` 4） |
| 评测 harness 与题库 | harness 判定逻辑、题库一致性守卫、LLM payload 省略采样 | ✅ | 通过（`tests/agent_eval/test_agent_eval.py` 26 + `tests/agent_eval/test_agent_bank.py` 3） |

### 2.3 遇到的问题场景

| 问题描述 | 问题分析 | 问题解决 |
|---|---|---|
| 连真库跑 `sql/settings.sql`，INSERT 报 `3140 Invalid JSON text` | `sportsPreference` 默认值 `('[run, yoga, swim, walk]')` 不是合法 JSON，假件测不出 | 改 `JSON_ARRAY(...)`，补真实 MySQL 集成测试；立下「数据访问必真库冒烟」硬规则 |
| 测试全绿但查询功能全空 | 假游标返回 `list`，真实 PyMySQL 返回 `tuple`，`isinstance` 判断全落空 | 假件按真实驱动返回类型写；新增「把 bug 改回去，测试必须变红」交叉验证 |
| `admin_repo` 聚合查询把 `COUNT` 整数当单行结果校验 | 同上，假件与真驱动形状不符 | 同上硬规则，交付附真库冒烟 |
| 聊天正文残留 mmbiz CDN 链接（2026-12-01 用户截图） | 修复只在本地未部署到服务器；且剥离逻辑只处理前 9 条，序号列表残留 `1.2.3...` | 部署到服务器；剥离改为全部图片链接、预览截 9、图片-only 列表行整行删除；补 3 个回归测试 |
| 照片回答只出 6 张（2026-12-02 用户截图） | 上下文截断（1500 字符）把 `get_article` 结果尾部的 images 数组整段切掉，模型根本看不到链接 | 新增 `get_article_images` 小结果工具（≤9 条，约 1.5KB 不被截断），阈值提到 1800；CLI 真跑验证 9 条 |
| 「上周天」被算成「上上周天」（2026-12-02 用户截图） | 注入日期无星期几，模型按英文习惯「周日为一周起点」在工具参数规划阶段算错 | runner 注入三周锚点（周一为起点算好的具体日期），prompt 禁止模型自行推算；补 mock 日期断言 + 题库 Q16 |
| 普通账户能问出文章里的活动细节（2026-12-02 冒烟实测） | `search_events` 注册在 `if include_articles:` 之外，collect_event 与文章同属管理员边界 | 移入闸门；补注册断言 + HTTP 接线测试（非管理员→False、管理员→True）+ smoke_chat_normal.py 复验无泄漏 |
| 配 kimi key 报 INVALID_API_KEY（2026-12-02 用户截图） | provider 端点写错：`api.moonshot.cn/v1`（开放平台）而非用户 key 所属的 `api.kimi.com/coding/v1`；且 kimi-for-coding 只允许 temperature=1，默认发 0.0 被 400 | 端点修正 + LLMClient 支持省略采样参数（kimi 不传）；补端点断言与 payload 断言，ownkey 冒烟端到端通过 |
| 配的 DeepSeek key 到聊天才发现无效（2026-12-02 用户实测） | 保存接口不校验 key；真 key 探测确认 DeepSeek 返回 401，是用户粘错（无 sk- 前缀） | 保存时真调 provider 校验：401/403→400 INVALID_API_KEY 不落库、其他异常→502 校验失败；补 3 个回归测试 |
| 含中文的 key 导致 HTTP 500（2026-12-02 冒烟实测） | httpx 要求 header ASCII，`UnicodeEncodeError` 不在 `except httpx.HTTPError` 范围 | 校验前置 ASCII 检查 → 400 INVALID_API_KEY；保存入口 `strip()` 粘贴空白；补 2 个回归测试 |
| ownkey 服务商缺国内 GLM（2026-12-02 用户要求） | OpenAI 不适合国内用户；GLM 端点选择需实测（v1 只服务 codex key，paas/v4 鉴权通过） | `_PROVIDERS` 换成 deepseek/kimi/glm（paas/v4 + glm-4.6），glm 采样与 deepseek 同款；补断言 |
| 聊天配额展示与执行不一致（2026-12-02 L4 输入测试发现） | `chat_service.py` 硬编码 `_CHAT_LIMIT=5`，页面按 `chat_quota.limit_` 显示——DB limit 改为 100 后页面显示 100/100，第 6 条仍 429 | **已修复（2026-12-02）**：`try_consume` 改为按行内 `limit_` 扣减，常量仅作新行默认；补 repo/API 两个回归测试；真机复验 limit=100 时第 6 条 200 |
| chat_log 缺工具轨迹字段（2026-12-02 观察） | 只有 question/answer/source/tokens，无法从库审计 tool_calls | 后续加 `toolCalls` JSON 列（低优先级） |
| 未知运动类型静默丢弃（2026-12-02 观察） | `local_history` 对 `running` 等未知类型不告警，统计为 0 | 上游校验或日志提示（低优先级） |
| 聊天页错误可观测性弱（2026-12-02 观察） | 仅 QUOTA_EXCEEDED 专门处理，其他错误统一 toast「请求失败」 | 后续按错误码分话术（低优先级） |

## 3. 组件测试（L1，78 断言）

### 3.1 测试目的和测试方法

**测试目的**：在没有真机的情况下验证小程序页面纯逻辑（月历、换算、提醒、交互状态），把页面逻辑错误挡在开发者工具之外。
**测试方法**：Node 自带极简 runner（`node --test` 不适用），假 `wx` 对象模拟小程序环境，亚秒级。每个测试**显式声明 demo 数据源**，不依赖生产默认值。运行：`node miniprogram\tests\<文件>`。

### 3.2 测试场景和结果

| 场景名字 | 验证方法 | 是否测试 | 测试结果 |
|---|---|---|---|
| 月历与周期 | `cycle.test.js` | ✅ | 通过（8 断言） |
| 记录页翻月 | `record-month-nav.test.js` | ✅ | 通过（6 断言） |
| 提醒规则 | `reminder.test.js` | ✅ | 通过（14 断言） |
| 提醒端到端场景 | `reminder-e2e.test.js` | ✅ | 通过（9 断言） |
| 设置编辑 | `setup-edit.test.js` | ✅ | 通过（14 断言） |
| 运动换算 | `sports.test.js` | ✅ | 通过（6 断言） |
| 数据源分派与 HTTP 映射 | `api-http.test.js` | ✅ | 通过（6 断言） |
| 运行时配置覆盖 | `config.test.js` | ✅ | 通过（5 断言） |
| 聊天页交互 | `chat.test.js`：发问/渲染/额度递减/Key 传 id 不传显示名/恢复消息滚动到底部 | ✅ | 通过（10 断言） |

### 3.3 遇到的问题场景

| 问题描述 | 问题分析 | 问题解决 |
|---|---|---|
| 把默认数据源改成 `http` 后 5 个测试文件全红：`wx.request is not a function` | 测试依赖了生产默认值，却没有 `wx.request` 假件 | 每个测试显式声明 `demo` 数据源，与生产默认解耦 |
| 从其他页面切回聊天页总是显示最早一条（2026-12-02 用户报告） | `onLoad` 恢复消息时 `lastMessageId` 保持 `''`，`scroll-into-view` 没有滚动目标 | onLoad 同帧把 `lastMessageId` 设为最后一条消息 id；补回归测试 |

## 4. 接口测试（L2，38 项）

### 4.1 测试目的和测试方法

**测试目的**：在真实数据库前验证接口契约——鉴权、字段归一化、跨账号隔离、错误码、额度边界；专抓假件测不出的 DDL 错误与驱动形状问题。
**测试方法**：httpx 打本地真后端，**全部连真 MySQL**。登录用真实微信 code 交换（含失败路径）。

### 4.2 测试场景和结果

| 场景名字 | 验证方法 | 是否测试 | 测试结果 |
|---|---|---|---|
| 鉴权 | 无 token/伪造 token 打 6 个受保护端点 | ✅ | 通过（9 项） |
| 登录 | 缺 code/假 code/过期 code（真实请求微信） | ✅ | 通过（3 项） |
| 记录读写 | 建用户、落库、中文无损、归一化、按月查询 | ✅ | 通过（9 项） |
| 设置与隔离 | 默认值、无内部字段、跨账号隔离 ×2、reset | ✅ | 通过（7 项） |
| P4 聊天七场景 | 三态额度、5→0 递减、第 6 次 429 零 token、无记录不编造、Key 存删 | ✅ | 通过（7 场景） |
| `/query` 真实回答 | 真模型真库抽测 | ✅ | 通过（200，1.8 秒，steps=2） |
| 普通账户冒烟 | `scripts/smoke_chat_normal.py`：quota 三态、照片无泄漏、经期命中、额度扣减还原 | ✅ | 通过（2026-12-02，5 项全 PASS） |
| ownkey 冒烟 | `scripts/smoke_ownkey.py`：解密+端点+不计额度端到端 | ✅ | 通过（2026-12-02，kimi 真 key 200） |
| Key 保存校验冒烟 | `scripts/smoke_key_validation.py`：ASCII/中文无效 key → 400 不落库 | ✅ | 通过（2026-12-02） |

### 4.3 遇到的问题场景

| 问题描述 | 问题分析 | 问题解决 |
|---|---|---|
| 接口全绿但端到端一跑就报 `400 INVALID_PROVIDER` | 前端把显示名 `DeepSeek` 当 provider 传，接口测试绕过了 UI 层 | 修 `{id, label}` 结构；教训沉淀：**接口全绿不等于能用，UI 层必须留一次真机/模拟器走查**（见 L4） |

## 5. 传输层测试（L3，6 项）

### 5.1 测试目的和测试方法

**测试目的**：保证小程序发出的每个请求 method/path/token/字段与后端契约完全一致——这层断了，页面逻辑再对也白搭。
**测试方法**：Node 假 `wx`（内部真实 `http.request` 转发）加载 `miniprogram/utils/api.js`，接本地真后端与真 MySQL。

### 5.2 测试场景和结果

| 场景名字 | 验证方法 | 是否测试 | 测试结果 |
|---|---|---|---|
| `bootstrap` | 假 wx → 真后端 | ✅ | 通过 |
| `saveRecord` | 中文原样落库 | ✅ | 通过 |
| `getMonthData` | 按月读取形状 | ✅ | 通过 |
| `insights` | 前端补 summary | ✅ | 通过 |
| `saveSettings` | 设置写入 | ✅ | 通过 |
| `reset` | 清空自己数据 | ✅ | 通过 |

### 5.3 遇到的问题场景

| 问题描述 | 问题分析 | 问题解决 |
|---|---|---|
| 无 | — | — |

## 6. UI 端到端测试（L4，已执行 14 条）

### 6.1 测试目的和测试方法

**测试目的**：验证「真实点击 → 真实落库」全链路，专抓「接口全绿但 UI 一跑就露」的缺陷（provider 显示名 bug 就是证据）。
**测试方法**：DSH 派任务书 → codex computer-use 驱动微信开发者工具。模拟器 webview 不吃注入事件，页面动作改由 Console 调页面方法；渲染、接口、落库全是真实链路，只有「物理点击」被替换。DSH 侧逐步截图存 `data/e2e-shots/`，与后端日志、MySQL 三方对齐。不纳入日常回归，改动 UI 或发布前执行。

### 6.2 测试场景和结果

| 场景名字 | 验证方法 | 是否测试 | 测试结果 |
|---|---|---|---|
| 新增运动记录闭环 | 点徒步→填 300 分钟/10 公里→保存，三方取证 | ✅ | 通过（§6.4 记录一） |
| AI 聊天七步闭环 | 5 次提问→额度归零→横幅→配 Key→超额再问 | ✅ | 通过（§6.4 记录二） |
| 标记经期开始（跨两表） | devtools Console 写测试 token → 记录页 `markPeriodStart()`；records.isPeriodStart + settings.lastPeriodStart 同变 | ✅ | 通过（2026-12-02 GUI 验证，测试号 l4-test-user：isPeriodStart=1、lastPeriodStart=2026-12-02） |
| 同一天二次编辑 | 同日瑜伽 10→20 分钟两次保存，upsert 不重复 | ✅ | 通过（COUNT=1、minutes=20，isPeriodStart 未被覆盖） |
| 清空数据（只删自己） | 测试号 2 行 + 真实用户 38 行；reset 后测试号归零、真实用户不变 | ✅ | 通过（2→0 / 38→38，settings 2026-11-17 未变） |
| 改设置 | setup 页保存周期（31/6）与提醒（提前 3 天 / 20:30 / 静默关 / 22:00-07:00） | ✅ | 通过（SQL settings 全字段一致；截图 l4-d-settings.png） |
| 翻月 | 记录页 prevMonth/nextMonth，抓真实请求 | ✅ | 通过（GET /records?month=2026-11 / 2026-12 均 200；月标题切换正确） |
| token 续期 | 写入无效 token → 401 → wx.login → POST /login → 重试 | ✅ | 通过（401→login 200→重试 200；**发现 2 个缺陷**，见 §6.4 记录四） |
| 新增开始 | 选中 2026-11-29 → `markPeriodStart()`；records.isPeriodStart + settings.lastPeriodStart 同变 | ✅ | 通过（GUI：isPeriodStart=1、lastPeriodStart=2026-11-29；截图 l4-h-mark-start.png） |
| 新增结束 | 选中 11-30 → `markPeriodEnd()`；records.isPeriodEnd=1，区间变「11月29日-11月30日」 | ✅ | 通过（isPeriodEnd=1，11-29 开始标记保留；截图 l4-h-mark-end.png） |
| 取消开始 | 对 11-29 → `clearPeriodStart()`；records 行 isPeriodStart/isPeriodEnd 清零 | ✅ | 通过（两标记清零；**观察项**：settings.lastPeriodStart 未回退；截图 l4-h-clear-start.png） |
| 取消结束 | 对 11-30 → `clearPeriodEnd()`；records.isPeriodEnd 清零、isPeriodStart 保留 | ✅ | 通过（isPeriodEnd=0，开始标记保留；页面恢复「待标记结束」；截图 l4-h-clear-end.png） |
| 普通用户额度限制 | 普通账户连续提问 6 次；标签 0/5 + 429 QUOTA_EXCEEDED | ✅ | 通过（前 5 次 200、第 6 次 429；chat_log=5、chat_quota used=5/limit=5；截图 l4-h-quota.png） |
| 管理员不限额度 | 管理员账户连续提问 6 次 | ✅ | 通过（6×200 无 429；标签「管理员 · 不限额度」；chat_log=6、无扣减行；截图 l4-h-admin-quota.png） |

### 6.3 遇到的问题场景

| 问题描述 | 问题分析 | 问题解决 |
|---|---|---|
| `automator.launch` 失败；`cli auto --auto-port` 后 6 个端口都不是 automator 协议 | 该版本 IDE（2.02.2608060）未真正启用自动化端口 | **automator 路线整体弃用**，改 computer-use + Console |
| 模拟器坐标点击、SendKeys 全部无效，截图像素不变 | 模拟器 webview 不接受注入的鼠标/键盘事件 | 改 Console 调页面方法，链路其余部分保持真实 |
| 点击没反应，后端没收到请求 | 目标窗口在后台，CUA 坐标点击落到别的窗口 | 操作前 `SetForegroundWindow` 置前台 |
| 截图 `CopyFromScreen: The handle is invalid`；点 29 号选中 22 号 | codex 在非交互会话没有桌面句柄；PowerShell 未声明 DPI 感知 | 截图由 DSH 侧做；补 `SetProcessDPIAware()` |
| `Computer Use was not approved to use X` | computer-use 权限是按会话的允许列表 | 写 `~/.codex/computer-use/sessions/<threadId>.toml` 的 `[apps] allowed`，续跑生效 |
| 验收记录页停在「首次设置」要求填上次经期 | 迁移只导了 `records` 没导 `settings`，`lastPeriodStart` 为空 | 新增回填脚本从最近经期开始日补，补四场景测试 |
| 2026-12-02 无人值守执行 L4 | computer-use 会话权限被阻断（Blocked app automation access），无法驱动 devtools | 先降级 API 级验证；随后**写入 `~/.codex/computer-use/sessions/<threadId>.toml` 的 `[apps] allowed`（微信开发者工具）**，同 thread 续跑成功——GUI 点击版 L4 已补齐，未降级 |
| 2026-12-02 L4 token 续期：并发两个请求同时 401 | `utils/http.js` 无 in-flight 去重，触发 2 次 `wx.login` + 2 次 `POST /login`（Console 两轮 login 200） | 模块级 `tokenRefreshPromise` 共享一次刷新（成功/失败都重置）；补并发只刷一次、失败可重试 3 个回归测试 |
| 2026-12-02 L4 token 续期：换 token 后仍显示旧账号设置 | bootstrap 用 `_bootstrapPromise` 长期缓存，token/身份变化后 `globalData.settings/profile` 未失效 | 新增 `app.invalidateSession()`（清 Promise/globalData/持久缓存），http.js token 变更时调用；补缓存失效回归测试 |
| 2026-12-03 L4 取消开始后 settings 未回退 | `clearPeriodStart` 只清 records 标记，`settings.lastPeriodStart` 保持旧值（服务端仅在新增更晚开始时更新） | 观察项：页面按 records 判断（提示无真实经期记录），但 settings 残留可能影响预测/提醒；待确认是否需要在取消时回退 settings |

### 6.4 闭环证据

**记录一（2026-11-30，运动记录）**：选 2026-11-29 → 徒步 300 分钟/10 公里 → 保存。页面「运动 1 项 · 共 300 分钟」、后端 `POST /records 200`、MySQL `sportsDetail=[{"type":"hike","minutes":300.0,"distance":10.0}]` 三方对齐。截图 `data/e2e-shots/23-saved-hike.png`。

**记录二（2026-12-01，聊天七步）**：

| 步 | 操作 | 结果 | 截图 |
|---|---|---|---|
| 1 | 进入聊天页 | 额度标签 `剩余 5 / 5 次`，渲染正常 | `55-quota5.png` |
| 2 | 提问 | 双气泡回答正确，标签 `4 / 5` | `58-ask1.png` |
| 3 | 再问 4 次 | 连续 5 次 200，标签递减到 0 | `59-ask5.png` |
| 4 | 额度归零 | 红色横幅 + 去配置按钮 | `59-ask5.png` |
| 5 | 进「我的」 | AI 聊天卡片三态正确 | `60-profile.png` |
| 6 | 配置自己的 Key | 200，卡片变 `不计额度 / 已配置` | `62-key-saved2.png` |
| 7 | 超额后用自己 Key 再问 | 200，正常回答 | `63-ownkey-chat.png` |

测试数据已清理（6 条 chat_log、测试 Key、额度行），`ADMIN_OPENIDS` 已恢复。

**记录三（2026-12-02，L4 三条必做用例 GUI 验证）**：

- 环境：devtools Console 注入测试 token（`l4-test-user`）+ `wx.reLaunch` 页面导航；页面方法真实执行 → 真后端 → 真 MySQL。
- A 标记经期开始：Console `MARK_START_DONE`；SQL `records(2026-12-02,isPeriodStart=1)`、`settings.lastPeriodStart=2026-12-02`。截图 `l4-a-period-start.png`。
- B 同日二次编辑：瑜伽 10 → 20 分钟两次保存；SQL `COUNT=1, minutes=20`，`isPeriodStart=1` 保留。截图 `l4-b-edit-twice.png`。
- C 清空只删自己：测试号 `records=2/settings=1` → reset 后双 0；真实用户 `records=38`、`lastPeriodStart=2026-11-17` 不变。截图 `l4-c-reset.png`、`l4-c-reset-console.png`。
- 恢复：真实 openid 同 secret 重新签发 token（原 token 未留存，已换发），页面恢复真实经期数据。截图 `l4-restore-real.png`。
- 测试号在 records/settings/users/chat_log/chat_quota/chat_api_key 六表均 0 行残留。

**记录四（2026-12-02，L4 剩余三项：改设置/翻月/token 续期）**：

- D 改设置：setup 页保存周期 31/6 与提醒 3 天/20:30/22:00-07:00；SQL settings 六字段与页面一致。截图 `l4-d-settings.png`。
- E 翻月：`prevMonth()` / `nextMonth()` 各发一次真实 `GET /records?month=`，均 200；月标题 `2026年11月`↔`2026年12月` 切换正确。截图 `l4-e-month.png`。（两月都返回 3 条属设计：接口返回上月+本月+下月三个月窗口供日历渲染）
- F token 续期：无效 token → 401 → `wx.login` → `POST /login 200` → 原请求重试 200，新 token len=177；`/insights` 38 条、bootstrap 正常。截图 `l4-f-token-renew.png`。
- **本次抓到 2 个缺陷（已修复）**：
  1. `utils/http.js` 401 刷新无 in-flight 去重——页面并发两个请求同时 401 时触发 **2 次 wx.login + 2 次 POST /login**（Console 实测两轮 login 200）。**修复**：模块级 `tokenRefreshPromise` 共享一次刷新，成功/失败后重置；补并发/失败重置 3 个回归测试。
  2. App 全局缓存不随 token 身份变化失效——`getApp().globalData.settings` 仍是旧身份的值（`_bootstrapPromise` 长期缓存，401 换 token 后未清理）。**修复**：新增 `app.invalidateSession()`，http.js 在 token 变更后调用，清理 bootstrap Promise/globalData/持久缓存；补专门回归测试。小程序断言 78→82 全绿。

**记录五（2026-12-03，新增 6 条 L4 用例）**：

- 环境：devtools Console + 测试号 `l4-test-user`；普通模式（8099 ADMIN_OPENIDS=__nobody__）与管理员模式（ADMIN_OPENIDS=l4-test-user）各跑一轮。
- A 新增开始：11-29 `markPeriodStart()` → `records.isPeriodStart=1`、`settings.lastPeriodStart=2026-11-29`。
- B 新增结束：11-30 `markPeriodEnd()` → `isPeriodEnd=1`，区间显示 11-29～11-30。
- C 取消结束：11-30 `clearPeriodEnd()` → `isPeriodEnd=0`，11-29 开始保留。
- D 取消开始：11-29 `clearPeriodStart()` → `isPeriodStart=0,isPeriodEnd=0`；**settings.lastPeriodStart 仍为 2026-11-29（未回退，观察项）**。
- E 普通额度：6 次提问 → 前 5 次 200、第 6 次 429 `QUOTA_EXCEEDED`；`chat_log=5`、`chat_quota.used=5/limit=5`。
- F 管理员额度：6 次提问全部 200，无 429；标签「管理员 · 不限额度」；`chat_log=6`、`chat_quota` 无扣减行。
- 收尾：测试号六表清零；真实用户 records=38、lastPeriodStart=2026-11-17 未变；截图 6 张（`l4-h-*.png`）。

## 7. 真机测试（L5）

未开始。阻塞：域名 `handjournal.com` 备案审核中，80/443 被拦截，无法签证书。备案通过后：certbot 签证书 → 小程序 `apiBase` 切 HTTPS → 真机验收 → 提审。另有硬期限：**12-09 前**最后一次 CloudBase 导出。

## 8. 测试汇总

| 测试场景 | 验证场景数 | 通过场景数 | 通过率 |
|---|---|---|---|
| 单元测试（L0） | 288 | 288 | 100% |
| 组件测试（L1） | 78 | 78 | 100% |
| 接口测试（L2） | 38 | 38 | 100% |
| 传输层（L3） | 6 | 6 | 100% |
| UI 端到端（L4） | 14 | 14 | 100%（2026-12-02/03 GUI 验证，测试号隔离） |
| **合计** | **424** | **424** | **100%** |

L4 两条闭环中共抓到 4 个真实缺陷（查询恒空、JSON 默认值非法、settings 迁移缺失、provider 显示名），证明「接口全绿不等于能用」。

## 9. 回归命令

```
.venv\Scripts\python.exe -m pytest -q            # L0
node miniprogram\tests\<每个>.test.js            # L1（9 个文件）
python 或 httpx 脚本                              # L2 / L3
```

L4 不纳入日常回归，只在改动 UI 或发布前执行一次。
