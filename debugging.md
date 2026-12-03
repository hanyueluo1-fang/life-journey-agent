# 调试与测试指南

> 最后更新 2026-11-27。适用于「CloudBase 云函数 → 自有 FastAPI」的迁移期。
> 规划与进度见 [plan.md](plan.md)，接口契约见 [readme.md](readme.md)。

## 1. 三层调试，从快到慢

| 层 | 工具 | 反馈速度 | 适合查什么 |
| --- | --- | --- | --- |
| 第一层 | 纯 Node 测试 | 亚秒 | 纯业务逻辑：月历、周期推算、运动换算、提醒规则 |
| 第二层 | 微信开发者工具（模拟器） | 秒（热重载） | 界面渲染、交互流程、请求/响应、接口接线 |
| 第三层 | 真机 | 分钟（要扫码） | 真机表现、性能、键盘/滚动、真实网络 |

**原则：越靠前的层覆盖越多场景。** 不要一上来就开真机——扫一次码的时间够跑上百次 Node 测试。

## 2. 第一层：纯 Node 测试

小程序自带 6 个测试文件，2026-11-27 实测 **57 个断言全部通过**：

| 文件 | 断言数 | 覆盖 |
| --- | --- | --- |
| `tests/cycle.test.js` | 8 | 经期月历模型、数据洞察汇总 |
| `tests/record-month-nav.test.js` | 6 | 月份切换 |
| `tests/reminder-e2e.test.js` | 9 | 提醒端到端 |
| `tests/reminder.test.js` | 14 | 提醒规则 |
| `tests/setup-edit.test.js` | 14 | 设置编辑 |
| `tests/sports.test.js` | 6 | 运动记录 |

单个文件跑：

```bash
node miniprogram/tests/cycle.test.js
```

全部跑（PowerShell）：

```powershell
Get-ChildItem miniprogram\tests -Filter *.test.js | ForEach-Object { node $_.FullName; "exit=$LASTEXITCODE  $($_.Name)" }
```

**注意**：`node --test tests/` 会失败。这些文件用的是项目自带的极简 runner，不是 `node:test` 格式，只能逐个以脚本方式执行。

## 3. 第二层：微信开发者工具（模拟器）

四个面板各管一件事：

| 面板 | 看什么 |
| --- | --- |
| 模拟器 | 界面渲染、点击流程 |
| Console | `console.log`、JS 报错 |
| Network | 每个 `wx.request` 的 URL、headers、请求体、响应、耗时 |
| 云开发 → 日志 | 云函数执行日志（迁移期仍可用） |

**关键条件已具备**：`miniprogram/project.private.config.json` 中 `"urlCheck": false`，域名校验已关闭。因此模拟器可以直接请求 `http://127.0.0.1:8000`，无需 HTTPS、备案域名或后台白名单。

打开方式：微信开发者工具 → 导入项目 → 选择 `miniprogram/` 目录。`project.config.json` 的 `miniprogramRoot` 为 `"./"`，无需改动。

## 4. 第三层：真机

真机上 `127.0.0.1` 指向手机自身，打不到开发机。

| 方式 | 配置 | 适用 |
| --- | --- | --- |
| 局域网 | 电脑与手机同一 WiFi；接口地址用电脑的 `192.168.x.x:8000`；Windows 防火墙放行该端口 | 日常调试，最快 |
| 真机调试 | 开发者工具点「真机调试」，手机扫码 | 需要断点、看手机端 Console |
| 体验版 | 后端先部署到服务器，HTTPS + 后台白名单 | 上线前验收 |

**当前设置注意**：`project.private.config.json` 中 `"useLanDebug": false`，真机调试默认走云端转发。改成 `true` 可走局域网，速度更快。

**真机的 Console 与模拟器的 Console 不是同一个**，真机报错只能在真机调试面板里看到。

## 5. 迁移期的数据源开关

`miniprogram/utils/api.js` 目前只有两条路：`wx.cloud` 可用时调云函数，否则走 `utils/demo.js`（供 Node 测试）。

迁移期需要第三种「HTTP」。建议在 `miniprogram/utils/config.js` 增加：

```js
dataSource: 'cloud'   // 'cloud' | 'http' | 'dual' | 'demo'
```

| 取值 | 行为 |
| --- | --- |
| `cloud` | 调云函数（现状，线上仍可用） |
| `http` | 调自有 API |
| `dual` | 两边都调并比对，返回云函数结果（仅开发期） |
| `demo` | 内存实现，Node 测试用 |

### 切换数据源

`dataSource` 和 `apiBase` 支持本地存储运行时覆盖，配置读取时存储优先、缺失时回落默认值。在微信开发者工具的 Console 里执行：

```js
wx.setStorageSync('yima.dataSource', 'http')
wx.setStorageSync('yima.apiBase', 'http://192.168.1.20:8099')  // 真机用局域网 IP
```

恢复默认：

```js
wx.removeStorageSync('yima.dataSource')
wx.removeStorageSync('yima.apiBase')
```

8 个端点不必一次搬完：支持逐端点指定数据源，例如 `login` 已迁到 HTTP、`getInsights` 仍走云函数，随时可回退。

## 6. 双跑对比（迁移期最有效的校验手段）

搬端点时最怕「新 API 字段和老云函数差一点」。在 `dual` 模式下同时请求两边并比对：

```js
const [cloud, http] = await Promise.all([callCloud(name, data), callHttp(name, data)]);
if (JSON.stringify(cloud) !== JSON.stringify(http)) {
  console.warn('[契约漂移]', name, { cloud, http });
}
return cloud; // 行为不变，仍返回旧结果
```

任何字段对不上，控制台立刻报警，可在上线前发现契约漂移。**仅在本地开发开启，不要进生产包。**

## 7. 后端侧配合

```bash
uvicorn app.api.main:app --reload --host 0.0.0.0 --port 8000
```

- `--reload`：改代码自动重启
- `--host 0.0.0.0`：**必须**，否则真机连不上；只绑 `127.0.0.1` 时仅模拟器可访问
- `--port 8000`：与前端 `apiBase` 对应

浏览器打开 `http://127.0.0.1:8000/docs` 是 FastAPI 自动生成的 OpenAPI 文档，可直接在页面上试每个端点，不写代码即可确认请求/响应结构。

调试接口时对照两边的日志：前端 Network 面板看请求，后端看 uvicorn 访问日志，确认是否真实到达。

## 8. 已知坑

| 坑 | 现象 | 处理 |
| --- | --- | --- |
| 改了 `lib/` 忘记同步 | 云函数跑的是旧代码，逻辑改了却不生效 | 跑 `miniprogram/scripts/sync-cloudfunctions-lib.sh`，把 `lib/date.js`、`cycle.js`、`sports.js` 硬拷贝进 `cloudfunctions/getInsights/lib/`，再上传云函数 |
| `node --test tests/` | 报 `test failed` | 测试是自带 runner 的独立脚本，只能 `node tests/xxx.test.js` |
| `project.private.config.json` 覆盖配置 | 换机器后 `urlCheck` 行为不同 | 它优先于 `project.config.json`；是否提交进版本库需团队定规矩 |
| 真机与模拟器 Console 分离 | 真机报错在模拟器看不到 | 用「真机调试」面板 |

## 9. 上线前检查清单

- [ ] `project.private.config.json` 的 `urlCheck` 恢复或确认符合发布要求
- [ ] 后端 HTTPS 可用（certbot 证书），且 TLS 版本满足微信要求
- [ ] 小程序后台配置 request 合法域名
- [ ] 删除 `miniprogram/utils/config.js` 中的 `cloudEnvId`
- [ ] 删除 `miniprogram/cloudfunctions/`（迁移完成后）
- [ ] `dataSource` 切回 `http`，且 `dual` 分支不进入生产包
