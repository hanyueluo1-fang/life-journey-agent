# 环境与配置

## 必备组件

| 组件 | 说明 |
|---|---|
| 微信开发者工具 | 打开 `miniprogram/`；模拟器 + Console + Network |
| codex computer-use | 驱动 devtools 窗口（鼠标/键盘/截图） |
| 后端 8099 | 普通模式 `ADMIN_OPENIDS=__nobody__`；管理员用例用 `ADMIN_OPENIDS=<测试 openid>` |
| MySQL 3307 | 真库；用于 SQL 取证 |

## computer-use 权限（每会话一次）

报错 `Blocked app automation access` 或 `Computer Use was not approved` 时，给任务所在 thread 写允许清单：

```toml
# ~/.codex/computer-use/sessions/<threadId>.toml
[apps]
allowed = ["微信开发者工具.exe", "chrome.exe"]
```

然后**续跑同一个 thread**（不要新开），权限生效。

## Console 注入身份

```javascript
wx.setStorageSync('yima.token', '<测试 token>')
wx.reLaunch({ url: '/pages/record/index' })
```

注意：
- token 由当前 `API_TOKEN_SECRET` 签发（`app.api.auth.sign_token`）。
- **不要打印完整 token**，只比对前缀/长度。
- 切换身份前后记录真实 token 前缀，收尾时要能恢复（无法原样恢复时用同 openid 重签）。

## 截图

- 由 DSH 侧或 codex 用 `CopyFromScreen` 截图存 `data/e2e-shots/l4-*.png`。
- 校验文件头 `ffd8ffe0`（JPEG）与大小（>50KB），避免截到空窗口（2 字节文件）。
- PowerShell 截图前声明 DPI：`SetProcessDPIAware()`；非交互会话可能没有桌面句柄，此时改用 DSH 侧截图。

## 普通/管理员模式切换

- 普通：`$env:ADMIN_OPENIDS='__nobody__'`
- 管理员：`$env:ADMIN_OPENIDS='l4-test-user'`
- 每次切换都要**重启 8099**；用例跑完恢复普通模式。

## 常见环境坑

| 现象 | 原因 | 处理 |
|---|---|---|
| 点击无反应、后端没收到请求 | 窗口在后台 | 先 `SetForegroundWindow` 置前台 |
| 坐标点 29 号选中 22 号 | DPI 缩放 | `SetProcessDPIAware()` + 按逻辑坐标换算 |
| Console 里 `page` 是 null | 页面未加载完 | `await` 页面 onLoad 后执行，或 `wx.reLaunch` 后 sleep |
| 8099 连不上 | MySQL 3307 没起 | 先起项目实例（见 real-db-acceptance skill） |
