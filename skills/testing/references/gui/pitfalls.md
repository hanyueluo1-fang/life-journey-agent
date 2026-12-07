# 历史坑（GUI E2E）

| 现象 | 根因 | 解决 |
|---|---|---|
| `automator.launch` 失败、auto 端口不是 automator 协议 | 该版本 IDE 未启用自动化端口 | **automator 路线弃用**，改 computer-use + Console 页面方法 |
| 模拟器坐标点击、SendKeys 全部无效，截图像素不变 | 模拟器 webview 不接收注入事件 | 页面动作改为 Console 调页面方法，其余链路保持真实 |
| 点击没反应、后端无请求 | 目标窗口在后台 | `SetForegroundWindow` 置前台再点 |
| 截图 `CopyFromScreen: The handle is invalid` | 非交互会话没有桌面句柄 | 截图改由 DSH 侧执行 |
| 点 29 号却选中 22 号 | 未声明 DPI 感知 | `SetProcessDPIAware()` |
| `Blocked app automation access` | 会话级 computer-use 允许列表缺失 | 写 `~/.codex/computer-use/sessions/<threadId>.toml` 的 `[apps] allowed`，同 thread 续跑 |
| 截图只有 2 字节 / 打不开 | 截图时机太早或空窗口 | 校验 JPEG 头 + 大小，失败重截 |
| 确认弹窗（wx.showModal）阻塞 | 模拟器不响应注入点击 | Console 临时 stub `wx.showModal` 返回 confirm，并记录原文 |
| 本地额度守卫拦截第 6 次请求，测不到服务端 429 | 页面在本地先判额度 | 临时清除 `quotaExhausted` 再调一次，捕获 HTTP 429 |
| 用例跑完真实用户数据变了 | 没做测试号隔离/清理 | 固定测试 openid + 六表清零 + 前后计数核对 |
| 8088/8099 端口冲突 | 起服务未指定端口 | 显式 `API_PORT`，先查监听 |
| 页面 `page` 为 null | 页面未加载完就调方法 | 等 onLoad 后执行，或 reLaunch 后 sleep |

## 心法

1. 只替换"物理点击"，**不要替换接口和数据库**——否则测不出真实问题。
2. 每例都要有可复现的 Console 证据，不接受"看起来对了"。
3. 测试号隔离是底线：宁可多清一次库，也不碰真实数据。
