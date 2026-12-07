# 验收与排查

## 验收三件套

1. **health**

```bash
curl -fsS http://127.0.0.1:8000/health
# 期望 {"service":"life-agent-api","mysql":true}
```

2. **版本标记**：确认新代码真的上去了（不能只看 `systemctl active`）

```bash
grep -c tokens app/agent/runner.py        # 新字段存在
grep -n 'def invalidateSession' miniprogram/... 2>/dev/null || true
```

3. **CLI 真跑**：真 LLM + 真 MySQL 的端到端

```bash
cd /home/ubuntu/life-agent
.venv/bin/python -X utf8 -m app.cli --source local "上个月运动了多少？"
```

期望：真实答案 + `结束 · 查询完成`。

## 常见失败

| 现象 | 原因 | 处理 |
|---|---|---|
| health 连不上 | 服务没起/端口被占 | `systemctl status life-agent --no-pager`；查 journalctl |
| health `mysql:false` | 服务器 MySQL 没起/账号错 | `systemctl status mysql`；核对 `.env` MYSQL_* |
| CLI 报 401/模型错误 | `.env` 的 LLM/secret 没同步 | 改服务器 `.env` 后重启 |
| 行为像旧版本 | 同步了但没重启，或包解到错误目录 | 查 `app/` 修改时间；grep 新字段 |
| 小程序登录 401 | 本地/服务器 secret 不一致 | 统一 secret 或重新登录 |

## 定时任务

```bash
systemctl status life-agent-sync.timer
journalctl -u life-agent-sync.service -n 50 --no-pager
```

## 部署后清点

- [ ] `/health` mysql:true
- [ ] 版本标记命中
- [ ] CLI 真跑成功
- [ ] 小程序能打开（apiBase 指向服务器时）
- [ ] 备份目录存在，可回滚
