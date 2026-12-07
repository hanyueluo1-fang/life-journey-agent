# 证据与隔离

## 三方取证（缺一不算通过）

| 证据 | 形式 | 落点 |
|---|---|---|
| 页面 | 截图（JPEG，>50KB，文件头 ffd8ffe0） | `data/e2e-shots/l4-*.png` |
| 行为 | Console 输出（页面 data、接口状态、关键返回值） | 任务报告 + 必要时贴关键行 |
| 数据 | SQL 查询结果 | 任务报告 |

## 测试号隔离

- 固定使用 `l4-test-user`（或新测试 openid），**绝不用真实 openid 造数**。
- 开始前清理测试号：`records`/`settings`/`users`/`chat_log`/`chat_quota`/`chat_api_key`。
- 收尾再次清理六表，并核对真实用户不变量：

```sql
SELECT COUNT(*) FROM records WHERE _openid = '<真实 openid>';         -- 期望 38
SELECT lastPeriodStart FROM settings WHERE _openid = '<真实 openid>'; -- 期望 2026-11-17
```

## 真实 token 处理

- 切换测试号前记录真实 token 前缀/长度（不要完整打印）。
- 收尾恢复：同 openid 用当前 secret 重签 30 天 token（原 token 无法原样恢复时），验证 `/bootstrap` 200。
- 备份 token 只在临时文件保存，用完立即删除。

## 证据模板

```markdown
### 用例 N：<名称>
- 操作：<页面方法 + 参数>
- Console：<关键输出，例如 {"isStart":true,"status":"本次经期…"} >
- SQL：<records 行 / settings 值>
- 页面：<截图路径>
- 结果：通过 / 失败（原因）
```

## 失败处理

1. 先确认不是环境问题（8099/MySQL/窗口前台）。
2. 抓页面 data + 网络请求 + DB 三方对照，定位是 UI 逻辑、接口还是数据。
3. UI 缺陷必须补回归（小程序 Node 测试）或至少记录进问题表。
