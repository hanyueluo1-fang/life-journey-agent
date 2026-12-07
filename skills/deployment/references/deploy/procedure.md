# 部署流程细节

## 服务器布局（本项目）

| 项 | 值 |
|---|---|
| 代码目录 | `/home/ubuntu/life-agent`（tar 副本，无 git） |
| 服务 | `life-agent.service`（uvicorn，127.0.0.1:8000） |
| 反向代理 | Nginx 443 → 127.0.0.1:8000（HTTPS 需证书） |
| 数据库 | 本机 MySQL（`mysql:true` 由 /health 反映） |
| 定时任务 | `life-agent-sync.timer`（文章同步，周一 03:00） |
| 域名 | `api.handjournal.com`（解析到服务器 IP） |

## 完整命令

本地（PowerShell）：

```powershell
tar -czf app.tgz app
scp -i ~\.ssh\id_ed25519_life_agent app.tgz ubuntu@<host>:/home/ubuntu/life-agent/
```

服务器（推荐写成 .sh 上传执行，避免引号问题）：

```bash
#!/bin/bash
set -euo pipefail
cd /home/ubuntu/life-agent
cp -r app ~/backup-$(date +%F-%H%M)-app
tar -xzf app.tgz
rm app.tgz
# 如本轮轮换了签名密钥：
# NEW=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')
# sed -i "s|^API_TOKEN_SECRET=.*|API_TOKEN_SECRET=$NEW|" .env
sudo systemctl restart life-agent
sleep 3
curl -fsS http://127.0.0.1:8000/health
echo
grep -c tokens app/agent/runner.py   # 版本标记示例
```

## 上传脚本执行

```bash
scp -i key sync.sh ubuntu@<host>:/home/ubuntu/sync.sh
ssh -i key ubuntu@<host> 'bash /home/ubuntu/sync.sh'
```

> PowerShell 里 `ssh "..."` 双引号会让 `$()` 在本地展开；用单引号或上传脚本。

## 回滚

```bash
cd /home/ubuntu/life-agent
rm -rf app
cp -r ~/backup-<时间>-app app
sudo systemctl restart life-agent
sleep 3 && curl -fsS http://127.0.0.1:8000/health
```

## 密钥轮换

- 轮换 `API_TOKEN_SECRET` 会让服务器已签发 token 全失效（小程序 401 自动重登）。
- 本地与服务端 secret 不一致时，本地签发的 token 服务器不认——联调前先统一。
- `.env` 永远不进 tar、不进 git。

## .env 变更项

`MYSQL_*`、`LLM_*`、`API_TOKEN_SECRET`、`CHAT_KEY_SECRET`、`WX_APPID/WX_APPSECRET`、`ADMIN_*` 等；改完必须重启。
