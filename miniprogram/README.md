# 姨妈记录小程序

原生微信小程序 + 微信云开发（TCB）版本。

## 整体架构

三层：**页面层（小程序端）→ API 薄封装层 → 云开发端（云函数 + 云数据库）**，纯逻辑单独抽到 `lib/` 以便脱离运行时测试。

```
小程序端                                云开发端
┌─────────────────────────┐            ┌──────────────────────┐
│ pages/  页面层           │            │ cloudfunctions/       │
│  setup    首次设置       │            │  login       登录/建档 │
│  record   记录（月历）   │            │  bootstrap   拉档案+设置│
│  insights 洞察（统计）   │  wx.cloud  │  getMonthData 月历数据 │
│  profile  我的           │ callFunction│  getInsights  统计数据 │
│  editor   编辑设置       │ ─────────► │  saveRecord   存记录    │
├─────────────────────────┤            │  saveSettings 存设置    │
│ components/ bottom-nav   │            │  resetRecords 清空数据  │
├─────────────────────────┤            └──────────┬───────────┘
│ utils/  基础设施         │                       │
│  api    云函数薄封装     │                  云数据库
│  config 配置(env/storage)│         yima_users/settings/records
│  demo   Node 测试内存实现│
├─────────────────────────┤
│ lib/  纯逻辑（可测）     │
│  cycle/sports/reminder/date
└─────────────────────────┘
```

三个关键设计：

1. **纯逻辑下沉到 `lib/`**：`cycle`（月历状态、经期区间、洞察汇总）、`sports`、`reminder`、`date` 均不依赖 `wx`，因此能在纯 Node 里直接单测（见「本地测试」）。
2. **`utils/api.js` 是前后端边界**：真机/开发者工具下调云函数、失败直接抛错（不静默回落假数据，避免"线上出错却显示成功"）；Node 测试环境下 `wx.cloud === undefined`，自动走 `utils/demo.js` 内存实现。同一套页面代码适配两种环境。
3. **`app.js` 全局引导**：`onLaunch` 先 init 云环境并预热 `login`（确保建档、拿到 openid），再由 `bootstrap()` 拉用户档案 + 设置，本地 storage 缓存做首屏兜底。

## 结构

- `pages/setup` 首次设置 / 分区编辑
- `pages/record` 记录主屏（含姨妈提醒弹窗）
- `pages/insights` 洞察
- `pages/profile` 我的
- `pages/editor` 记录编辑页

## 云函数

8 个云函数，全部在 `cloudfunctions/`：

| 名称 | 作用 |
| --- | --- |
| `login` | 拉出 openid，upsert `yima_users` |
| `bootstrap` | 首屏拿 user + settings |
| `saveSettings` | upsert `yima_settings` |
| `saveRecord` | 按 `(_openid, date)` upsert `yima_records`；`isPeriodStart` 联动更新 `settings.lastPeriodStart` |
| `getMonthData` | 拉某月 ±1 的 records + settings |
| `getInsights` | 拉全部 records + settings，服务端算 summary（依赖 `getInsights/lib/`） |
| `resetRecords` | 硬删当前用户的 records + settings（保留 `yima_users` 档案） |
| `adminApi` | 运营后台专用（见「运营管理后台」一节）：stats / listUsers / userDetail / wipeUser，口令鉴权 |

## 云数据库

3 个集合：`yima_users` / `yima_settings` / `yima_records`。

**索引**（云开发控制台里建）：

- `yima_users`：`_openid` 唯一
- `yima_settings`：`_openid` 唯一
- `yima_records`：`_openid + date` 复合唯一；`_openid` 单字段

**权限**：三张表全部改成"仅创建者可读写"。

## 清空自己账号的数据（开发者转真实用户）

页面没有清空入口（上线前已移除），但 `resetRecords` 云函数保留着，
删的是**当前登录者 openid** 的 `yima_records` + `yima_settings`（用户档案保留）。

方式一（推荐，一行搞定）——开发者工具 Console：

```js
getApp().resetRecords({}).then(r => console.log('已清空', r))
```

走 `app.resetRecords()` 而不是直接 `wx.cloud.callFunction`，因为它会顺带清掉
本地缓存（bootstrap / 月历 / 洞察），避免记录页先闪一遍旧日历。然后开发者工具
顶栏「清缓存 → 全部清除」→ 重新编译即可。清空后再进小程序会走首次设置流程。

方式二（想先看看数据再删）——云开发控制台 → 数据库 → `yima_records`
按 `_openid` 筛出自己 → 全选删除；`yima_settings` 同样删自己那条。

若 Console 报 `function not found`，说明 `resetRecords` 还没部署过：
`cloudfunctions/resetRecords` 右键「上传并部署」后再执行。

## 运营管理后台（网页版）

给运营/客服用的浏览器后台：数据大盘、用户列表、用户详情、按用户清空数据。

- 页面：`admin/index.html`（托管在云开发「静态网站托管」，纯静态无框架）
- 后端：`cloudfunctions/adminApi`（一个云函数承载全部管理动作，**口令鉴权**；云函数天然有管理员权限，可跨用户读全库）

部署步骤（一次性）：

1. 改 `cloudfunctions/adminApi/index.js` 顶部的 `ADMIN_KEY` 为自己的口令
2. 右键 `cloudfunctions/adminApi` → 上传并部署：云端安装依赖
3. 云开发控制台 → 静态网站托管 → **开通**（有免费额度）
4. 云开发控制台 → 环境 → 登录授权 → 开启**匿名登录**（网页端调云函数必需）
5. 静态托管里上传 `admin/index.html`（页面里的 ENV_ID 已预填当前环境，换环境用 `?env=环境ID` 访问或改文件顶部）
6. 用静态托管的**默认域名**访问（控制台静态托管页能看到，形如 `https://<环境ID>.tcloudbaseapp.com`），输入口令登录

安全说明：网页端是匿名身份、没有 openid 可校验，全靠口令把关——不要外传；怀疑泄露就把 `ADMIN_KEY` 改掉重新部署，旧口令立即作废。

## 上线步骤（Checklist）

1. 微信开发者工具 → 云开发控制台 → **开通环境** → 记录环境 ID
2. 云开发控制台里新建三张集合（见上），并按上表建索引 + 设置权限
3. 确认 `utils/config.js` 的 `dataSource` 符合发布模式
4. `project.config.json` 的 `setting.urlCheck` 改回 `true`（本地开发时可以设 `false`，上线前打开）
5. 逐个上传云函数：`cloudfunctions/` 下每个函数目录 → **右键 → 上传并部署：云端安装依赖**
   - 一共 8 个：`login` / `bootstrap` / `saveSettings` / `saveRecord` / `getMonthData` / `getInsights` / `resetRecords` / `adminApi`（运营后台用，见上文部署步骤）
6. 开发者工具顶栏"清缓存 → 全部清除" → 重新编译
7. 验收（顺序）：
   - 打开小程序 → 记录页日历为空、无弹窗（bootstrap 拿到 null settings）
   - "我的" → 编辑周期 → 保存 → 云开发数据库里 `yima_settings` 出现一条记录，`_openid` 是自己的
   - 记录页点"标记开始" → `yima_records` 出现 start 记录，`yima_settings.lastPeriodStart` 联动更新
   - 换测试号 → 数据完全隔离，看不到上一账号的记录
   - 洞察页显示统计

## 修改共享逻辑（`lib/`）后的同步

`cloudfunctions/getInsights` 依赖 `lib/{date,cycle,sports}.js`。云函数上传时不会
带项目根目录，所以这些文件有一份**硬拷贝**在 `cloudfunctions/getInsights/lib/`。

改完项目根 `lib/*.js` 后必做：

```bash
bash scripts/sync-cloudfunctions-lib.sh
```

然后**重新上传** `getInsights` 云函数。

## 本地测试

六份测试跑在纯 Node 里（`utils/api.js` 检测到 `wx.cloud === undefined`
时会走 `utils/demo.js` 的内存实现，不真的调云函数；`sports`/`cycle`
两份是纯函数测试，直接 require `lib/` 不需要运行时桩）：

```bash
node tests/reminder.test.js           # 姨妈提醒规则 14 用例
node tests/reminder-e2e.test.js       # 跨页面场景 9 用例
node tests/setup-edit.test.js         # 分区编辑 14 用例
node tests/sports.test.js             # 运动记录（含旅行按天）6 用例
node tests/cycle.test.js              # 经期月历 + 数据洞察 8 用例
node tests/record-month-nav.test.js   # 记录页翻月选中圈 6 用例
```

按小程序功能维度，测试覆盖情况：

| 功能模块 | 测试文件 |
| --- | --- |
| 经期记录与月历 + 数据洞察 | `cycle.test.js` |
| 记录页翻月（选中圈行为） | `record-month-nav.test.js` |
| 运动记录（含旅行按天计） | `sports.test.js` |
| 姨妈提醒 | `reminder.test.js` + `reminder-e2e.test.js` |
| 设置 / 分区编辑 | `setup-edit.test.js` |

一句跑全部：

```bash
node tests/reminder.test.js && node tests/reminder-e2e.test.js && node tests/setup-edit.test.js && node tests/sports.test.js && node tests/cycle.test.js && node tests/record-month-nav.test.js
```

## 需要你自己配置的东西

- `project.config.json` 里的 `appid`
- 云开发环境（开通 + 建集合 + 建索引 + 设权限）
