---
name: server-deploy-sync
description: 把本地代码同步到自有服务器并验收：tar 打包上传、备份、.env 同步（含密钥轮换）、systemd 重启、health 与 CLI 真跑冒烟、版本标记核对、回滚。当需要部署新版本或排查"服务器跑的是旧代码"时使用。
whenToUse: 用户要求同步服务器/部署/上线前检查，或发现服务器行为与本地不一致（缺新功能、旧 bug 仍在）时。
---

# 服务器同步与验收

服务器是本项目的 tar 上传副本，**没有 git 仓库**，不能 `git pull`；按目录整体同步，避免漏文件。

## 标准流程

1. **本地验收**：全量 pytest 绿；需要时先跑 CLI 冒烟。
2. **打包**：`tar -czf app.tgz app`（只打包代码目录；`.env` 不在包里）。
3. **上传**：`scp app.tgz ubuntu@<host>:/home/ubuntu/life-agent/`。
4. **服务器备份**：`cp -r app ~/backup-$(date +%F-%H%M)-app`。
5. **解包**：`tar -xzf app.tgz && rm app.tgz`。
6. **`.env` 同步**：密钥/配置有变更时手动改服务器 `.env`（轮换 secret 必须做，否则本地签发的 token 服务器不认）。
7. **重启**：`sudo systemctl restart life-agent`。
8. **验收**：
   - `curl -fsS http://127.0.0.1:8000/health` → `mysql:true`
   - 版本标记：`grep -c <新字段> app/...` 确认新代码已生效
   - CLI 真跑一条查询（真 LLM + 真库）
9. **回滚**：备份目录换回 `app`；重启；再验收。

## References

| 文件 | 内容 |
|---|---|
| `procedure.md` | 完整命令、服务器布局、systemd、定时任务、回滚 |
| `verification.md` | health/版本标记/CLI 冒烟/密钥轮换/常见失败排查 |

## 硬约束

- 不在服务器上 `git pull`（没有仓库）；不要手工挑文件，整目录同步。
- 密钥只改服务器 `.env`，不写进 tar 包、不提交 git。
- 重启前确认旧进程会停止、端口占用释放；重启后必须验收，不能只看 systemctl active。
- 同步后服务器 `/health` 与 CLI 都要过，才算完成。
