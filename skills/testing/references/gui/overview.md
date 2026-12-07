---
name: gui-e2e
description: 微信小程序 GUI 端到端测试（L4）：用电脑操作/Console 驱动微信开发者工具，验证真实页面 → 真接口 → 真落库，覆盖经期标记、额度、token 续期、设置/翻月、聊天输入与注入等用例。当需要跑 L4、复现 UI 层缺陷或发布前走查时使用。
whenToUse: 用户要求"跑 L4 / 测小程序 UI / 页面点击验证 / 真机前走查"，或改动 miniprogram 页面/接口接线后需要端到端验证。
---

# 小程序 GUI 端到端测试（L4）

目标：验证「真实页面操作 → 真实接口 → 真实数据库」全链路，抓「接口全绿但 UI 一露就错」的缺陷。

## 与其它层的区别

| 层 | 手段 | 抓什么 |
|---|---|---|
| L0/L1 | pytest / Node | 逻辑、组件 |
| L2 | HTTP 断言 | 接口契约 |
| **L4（本 skill）** | 微信开发者工具 + 真实后端 + 真库 | UI 接线、额度展示、跨表同步、token 续期 |
| L5 | 真机 | 备案/HTTPS 后才能做 |

## 核心方法

1. **模拟器不吃注入点击**（webview 不接收坐标/键盘事件）→ 页面动作由 **Console 调页面方法**（`page.markPeriodStart()` 等），渲染、请求、落库全真实。
2. codex 通过 computer-use 操作 devtools；DSH 写任务书、验收证据。
3. **测试号隔离**：`l4-test-user`，真实用户数据零改动（前后计数核对）。
4. **三方取证**：截图 + Console/日志 + SQL 查询，缺一不算通过。
5. 收尾清理：测试号六表清零，恢复真实 token。

## 标准流程

1. 环境：devtools 打开；8099 运行（普通模式 `ADMIN_OPENIDS=__nobody__`）；MySQL 3307。
2. 生成测试 token（当前 `API_TOKEN_SECRET` 签发），写入 storage，`wx.reLaunch` 到目标页。
3. 跑用例（见 cases.md），每例记录 Console 输出 + SQL 结果 + 截图。
4. 断言：页面状态、接口 200/429、DB 字段、真实用户不变。
5. 清理并复核：测试号六表 0 行；真实用户 records/lastPeriodStart 不变。
6. 更新文档：`tests/docs/functional-test-strategy.md` §6.2 表格 + §6.4 证据记录。

## References

| 文件 | 内容 |
|---|---|
| `environment.md` | devtools/computer-use 配置、Console 注入、截图、普通/管理员模式切换 |
| `cases.md` | 14 条 L4 用例清单与期望结果（经期/额度/续期/设置/翻月/聊天输入/注入） |
| `evidence.md` | 三方取证模板、测试号隔离与清理、真实数据不变量 |
| `pitfalls.md` | 历史坑：automator、注入失效、前台窗口、DPI、权限文件、截图损坏 |

## 何时不要用

- 纯后端逻辑：用 pytest。
- 真机验收：等 HTTPS/备案（L5）。
- 每次提交都跑 L4 太慢：只在改 UI/接口接线、发布前跑。
