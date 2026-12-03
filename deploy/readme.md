# Life Agent API 部署手册（Ubuntu 22.04 / 2 核 2G）

目标：把 FastAPI 部署到 `127.0.0.1:8000`，由 systemd 常驻，Nginx 在 443 做 TLS 反代，MySQL 留在本机。

## 0. 前提

- DNS 的 `<域名>` A/AAAA 记录已指向服务器，公网 80/443 已放行。
- 以可执行 `sudo` 的账号登录。
- 本项目要求 Python 3.11+；Ubuntu 22.04 默认是 Python 3.10，下面会安装 `python3.11`。
- 新库初始化不要执行 `sql/migrations/`；它只用于已有旧库升级。

## 1. 安装系统依赖

```bash
sudo apt-get update
sudo apt-get install -y git mysql-server nginx certbot python3-certbot-nginx \
  software-properties-common
sudo add-apt-repository -y ppa:deadsnakes/ppa
sudo apt-get update
sudo apt-get install -y python3.11 python3.11-venv
```

可选但建议：为 2G 机器添加 1G swap，降低 MySQL 或 API 峰值导致 OOM 的概率。

## 2. 建用户、目录和代码

```bash
read -r -p 'Git repository URL: ' REPO_URL
sudo useradd --system --user-group --create-home \
  --home-dir /opt/life_agent --shell /usr/sbin/nologin lifeagent
sudo -u lifeagent git clone "$REPO_URL" /opt/life_agent
sudo chown -R lifeagent:lifeagent /opt/life_agent
sudo chmod 0750 /opt/life_agent
```

进入代码目录，创建虚拟环境并安装项目：

```bash
cd /opt/life_agent
sudo -u lifeagent /usr/bin/python3.11 -m venv .venv
sudo -u lifeagent .venv/bin/pip install --upgrade pip
sudo -u lifeagent .venv/bin/pip install -e .
```

如果服务器的 `python3` 已是 3.11+，第二条等价于 `sudo -u lifeagent python3 -m venv .venv`。

## 3. 配置 MySQL

复制 2G 调优片段并重启：

```bash
sudo cp deploy/mysql-2g.cnf /etc/mysql/mysql.conf.d/life-agent-2g.cnf
sudo systemctl restart mysql
sudo systemctl enable --now mysql
```

准备库名、账号和密码，后续命令会使用：

```bash
read -r -p 'MySQL database name (letters/numbers/underscore only): ' DB_NAME
read -r -p 'MySQL user name (letters/numbers/underscore only): ' DB_USER
read -rsp 'MySQL password: ' DB_PASSWORD; echo
```

建库、建账号并授权（本机 TCP 连接来自 `127.0.0.1`）：

```bash
sudo mysql <<SQL
CREATE DATABASE IF NOT EXISTS ${DB_NAME} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER IF NOT EXISTS ${DB_USER}@'127.0.0.1' IDENTIFIED BY '${DB_PASSWORD}';
GRANT ALL PRIVILEGES ON ${DB_NAME}.* TO ${DB_USER}@'127.0.0.1';
FLUSH PRIVILEGES;
SQL
```

初始化新库表结构，只执行这三个文件：

```bash
sudo mysql ${DB_NAME} < sql/records.sql
sudo mysql ${DB_NAME} < sql/users.sql
sudo mysql ${DB_NAME} < sql/settings.sql
```

不要执行 `sql/migrations/2026-11-27_add_record_fields.sql`；它只用于把旧库升级到当前结构。

## 4. 配置 `.env`

在项目根目录创建 `.env`，保持 `lifeagent` 属主和 `0600` 权限：

```bash
cd /opt/life_agent
sudo cp .env.example .env
sudo nano .env
sudo chown lifeagent:lifeagent .env
sudo chmod 0600 .env
```

对照 `.env.example` 逐项填写：

| 键 | API 生产部署是否必需 | 来源 / 说明 |
| --- | --- | --- |
| `LLM_BASE_URL` | 否 | OpenAI 兼容服务的 API 根地址；仅 CLI、agent 相关任务使用。 |
| `LLM_MODEL` | 否 | 模型供应商提供的模型 ID；仅 CLI、agent 相关任务使用。 |
| `LLM_API_KEY` | 否 | 模型供应商控制台发放；仅 CLI、agent 相关任务使用。 |
| `LLM_TIMEOUT_SECONDS` | 否 | 模型调用超时；只运行 API 时可留默认。 |
| `TOOL_TIMEOUT_SECONDS` | 否 | 工具调用超时；只运行 API 时可留默认。 |
| `AGENT_MAX_STEPS` | 否 | agent 最大步数；只运行 API 时可留默认。 |
| `AGENT_MAX_CONTEXT_CHARS` | 否 | agent 上下文长度；只运行 API 时可留默认。 |
| `CLOUDBASE_ENV_ID` | 否 | 微信云开发环境 ID；仅 `--source wechat` 相关 CLI 使用。 |
| `CLOUDBASE_ACCESS_TOKEN` | 否 | 微信云开发访问令牌；仅 `--source wechat` 相关 CLI 使用。 |
| `WECHAT_HISTORY_OPENID` | 否 | 本地联调账号 OpenID；线上 API 从登录令牌解析，不需要。 |
| `DATAXAPI_API_KEY` | 否 | DataXAPI 控制台发放；仅文章采集脚本使用。 |
| `WECHAT_ARTICLE_ACCOUNT` | 否 | 要采集的公众号名称；仅文章采集脚本使用。 |
| `WECHAT_ARTICLE_ACCOUNT_ID` | 否 | DataXAPI 返回的公众号 ID；仅文章采集脚本使用。 |
| `MYSQL_HOST` | 是 | MySQL 与 API 同机时填 `127.0.0.1`。 |
| `MYSQL_PORT` | 是 | MySQL 端口，本机默认 `3306`。 |
| `MYSQL_DATABASE` | 是 | 第 3 步输入的 `${DB_NAME}`。 |
| `MYSQL_USER` | 是 | 第 3 步输入的 `${DB_USER}`。 |
| `MYSQL_PASSWORD` | 是 | 第 3 步输入的 `${DB_PASSWORD}`。 |
| `MYSQL_SSL_CA` | 否 | 本机 MySQL 不用 TLS 时留空；远程 MySQL 按运维提供的 CA 证书路径填写。 |
| `API_TOKEN_SECRET` | 是 | 随机生成 HMAC-SHA256 签名密钥，用于小程序访问令牌。 |
| `WX_APPID` | 登录必需 | 微信公众平台/小程序后台的 AppID。 |
| `WX_APPSECRET` | 登录必需 | 微信公众平台/小程序后台的 AppSecret。 |
| `API_ENABLE_DOCS` | 否 | 默认留空关闭；临时排障时设为 `1`，完成后改回空。 |
| `API_HOST` | 否 | 只影响本地脚本入口；systemd 已固定 `127.0.0.1`。 |
| `API_PORT` | 否 | 只影响本地脚本入口；systemd 已固定 `8000`。 |

生成 `API_TOKEN_SECRET`：

```bash
/opt/life_agent/.venv/bin/python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## 5. 安装 systemd 服务

```bash
sudo cp deploy/dsh-api.service /etc/systemd/system/dsh-api.service
sudo systemctl daemon-reload
sudo systemctl enable --now dsh-api
```

检查进程和日志：

```bash
systemctl status dsh-api --no-pager
journalctl -u dsh-api -n 100 --no-pager
curl -fsS http://127.0.0.1:8000/health
```

返回中的 `mysql` 应为 `true`。

## 6. 申请证书并配置 Nginx

读取域名和证书通知邮箱：

```bash
read -r -p 'Public domain: ' DOMAIN
read -r -p 'Certificate email: ' EMAIL
```

先用一个临时 80 端口配置申请证书：

```bash
sudo tee /etc/nginx/sites-available/life_agent >/dev/null <<EOF
server {
    listen 80;
    server_name ${DOMAIN};
    location / {
        return 301 https://\$host\$request_uri;
    }
}
EOF
sudo ln -sfn /etc/nginx/sites-available/life_agent /etc/nginx/sites-enabled/life_agent
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx

sudo certbot certonly --nginx \
  --domain "$DOMAIN" \
  --email "$EMAIL" \
  --agree-tos --no-eff-email
```

证书会按 certbot 默认放在 `/etc/letsencrypt/live/${DOMAIN}/`。启用正式配置：

```bash
cd /opt/life_agent
sudo cp deploy/nginx.conf /etc/nginx/sites-available/life_agent
sudo sed -i "s|<域名>|${DOMAIN}|g" /etc/nginx/sites-available/life_agent
sudo nginx -t
sudo systemctl reload nginx
sudo systemctl enable --now nginx
sudo certbot renew --dry-run
```

Nginx 访问日志格式不含 `$http_authorization`，不会记录 `Authorization` 头。

## 7. 部署验证

最小验证：

```bash
curl -fsS "https://${DOMAIN}/health"
```

预期返回 `{"service":"life-agent-api","mysql":true}`。

临时打开 `/docs`：

```bash
sudo sed -i 's/^API_ENABLE_DOCS=.*/API_ENABLE_DOCS=1/' /opt/life_agent/.env
sudo systemctl restart dsh-api
curl -fsS "https://${DOMAIN}/docs" >/dev/null
sudo sed -i 's/^API_ENABLE_DOCS=.*/API_ENABLE_DOCS=/' /opt/life_agent/.env
sudo systemctl restart dsh-api
```

## 8. 常见故障

- **HTTPS 返回 502**：先查 `systemctl status dsh-api --no-pager` 和 `journalctl -u dsh-api -n 100 --no-pager`，再执行 `curl -fsS http://127.0.0.1:8000/health`。若本机 200 而公网 502，查 `sudo nginx -t`、`/var/log/nginx/life_agent.error.log` 和 443 放行。
- **`/health` 里 `mysql:false` 或接口报 MySQL 连接失败**：执行 `sudo systemctl status mysql --no-pager`；核对 `.env` 的 `MYSQL_*` 与建库账号；用同账号连一次 MySQL；确认 `${DB_USER}@'127.0.0.1'` 有 `${DB_NAME}` 权限。
- **certbot 失败**：确认 DNS 已解析到本机且 80 端口可从公网访问；查看 `/var/log/letsencrypt/letsencrypt.log`；必要时等 DNS 生效后重跑 `sudo certbot certonly --nginx --domain "$DOMAIN"`。

## 9. 更新版本

实际服务器（`<服务器IP>`）代码在 `/home/ubuntu/life-agent`，是 tar 上传的副本，**没有 git 仓库**，不能用 `git pull`。推荐整目录同步，避免手工挑文件漏掉依赖：

```powershell
# 本地（PowerShell）：确认全量测试绿后打包上传
tar -czf app.tgz app
scp app.tgz ubuntu@<服务器IP>:/home/ubuntu/life-agent/
```

```bash
# 服务器：解开前备份，然后重启并验证
cd /home/ubuntu/life-agent
cp -r app ~/backup-$(date +%F)-app
tar -xzf app.tgz && rm app.tgz
sudo systemctl restart life-agent
sleep 2 && curl -fsS http://127.0.0.1:8000/health
```

要点：

- `.env` 不在 tar 包里，不会被覆盖；`data/`、`sql/` 有改动时同样打包对应目录。
- 验证健康后建议跑一次 CLI 真跑冒烟（例如 `.venv/bin/python -X utf8 -m app.cli --source local "上周我拍了什么照片？"`），确认 LLM 与 MySQL 链路正常。
- 若是按本手册第 2 节用 git clone 建的 `/opt/life_agent` 环境，则用：`sudo -u lifeagent git pull --ff-only && sudo -u lifeagent .venv/bin/pip install -e . && sudo systemctl restart dsh-api`。


## 10. 定时同步

确认 `.env` 已配置 `ARTICLE_SYNC_ACCOUNT` 和 `DATAXAPI_API_KEY` 后，安装并启用定时任务：

```bash
sudo chmod +x /home/ubuntu/life-agent/deploy/sync-articles.sh
sudo cp /home/ubuntu/life-agent/deploy/life-agent-sync.service /etc/systemd/system/life-agent-sync.service
sudo cp /home/ubuntu/life-agent/deploy/life-agent-sync.timer /etc/systemd/system/life-agent-sync.timer
sudo systemctl daemon-reload
sudo systemctl enable --now life-agent-sync.timer
```

> 已按此完成（2026-12-02）：服务器 timer 每周一 03:00 触发，手工验证 matched=8 / skipped=8 / failed=0。
> 注意 service 文件的 `User=` 必须是实际存在的系统账号（当前服务器为 `ubuntu`；按第 2 节建 `/opt` 环境时才是 `lifeagent`）。

首次部署建议先手工跑一次全量范围（例如从公众号历史第一篇的日期到当天），确认历史数据完整后再交给 timer 每周增量同步：

```bash
cd /home/ubuntu/life-agent
source .env
./.venv/bin/python -m app.article_sync "$ARTICLE_SYNC_ACCOUNT" --start <历史起始日> --end <今天>
```

手工触发一次验证：

```bash
sudo systemctl start life-agent-sync.service
```

查看日志和下次执行时间：

```bash
journalctl -u life-agent-sync.service -n 50
systemctl list-timers life-agent-sync.timer
```

## 实际部署记录（2026-11-30）

服务器：`<服务器IP>`（腾讯云，Ubuntu 24.04.5，3.6 GiB 内存，59 GB 盘）
系统账号：`ubuntu`（sudo 免密），代码在 `/home/ubuntu/life-agent/`

### 已完成

| 项 | 状态 |
| --- | --- |
| SSH 密钥登录 | ✅ 本机 `~/.ssh/id_rsa` |
| MySQL 8.0.46 | ✅ 库 `life_agent`，用户 `life_agent@localhost` |
| 建表 | ✅ `records` / `users` / `settings` |
| 数据迁移 | ✅ 36 条（2026-07-01 ~ 11-29）+ `settings` 锚点 2026-10-23 |
| `.env` | ✅ 已改为服务器数据库配置（3306 / life_agent） |
| systemd | ✅ `life-agent.service`，uvicorn `--factory`，127.0.0.1:8000 |
| Nginx | ✅ `api.handjournal.com` → 127.0.0.1:8000，`nginx -t` 通过 |
| ufw | ✅ 22 / 80 / 443 已放行 |
| 接口自测 | ✅ `/health`、`/bootstrap`（锚点正确）、`/records?month=2026-11`（31 条）、`/insights` |

实测输出：

```
GET /health                       {"service":"life-agent-api","mysql":true}
GET /bootstrap                    settings.lastPeriodStart = 2026-10-23
GET /records?month=2026-11        31 条，含 2026-11-26、2026-11-29
GET /insights                     200
无 token GET /bootstrap           401 {"error":"缺少访问令牌，请先登录。"}
```

### 待完成（需要人工/控制台操作）

1. **腾讯云安全组放行 443**：外网 80 已通、443 不通（`Test-NetConnection` 为 False），ufw 已放行，是安全组没开。
2. **DNS 切换**：`api.handjournal.com` 当前指向旧服务器，需改为新服务器。
3. **HTTPS**：DNS 生效后 `sudo certbot --nginx -d api.handjournal.com`。
4. **小程序配置**：`apiBase` 改 `https://api.handjournal.com`、删除 `cloudEnvId`、后台配 request 合法域名。
5. **真机验收**：HTTPS 可用后，用真机走一遍登录与记录。

### 注意

- 服务器上 `.env` 是从本机拷来的，`MYSQL_*` 已重写；`.env.bak.*` 保留了原样仅供参考，含本地库口令，部署完成后建议删除。
- 本地 Node 侧访问 `http://<服务器IP>` 并带 `Host: api.handjournal.com` 时会被重置（服务器侧同参数正常），疑似本地网络中间设备，DNS 切换后复测。

### 数据表（5 张，已与本地一致）

| 表 | 行数 | 用途 |
| --- | --- | --- |
| `records` | 38 | 经期与运动记录 |
| `settings` | 1 | 用户设置（含 `lastPeriodStart` 锚点） |
| `users` | 1 | 用户档案 |
| `collect` | 10 | 公众号文章正文与元数据 |
| `collect_event` | 35 | 从文章中抽取的经期事件 |

### 更正：443 不通的原因

不是安全组。安全组已放行 443；`Test-NetConnection 443` 为 False 是因为 **nginx 目前只监听 80**，没有 TLS 监听端口。
DNS 切过来、`certbot` 签发证书后 nginx 才会监听 443。

### 备案（2026-11-30 提交）

域名 `handjournal.com` 未备案，导致 DNSPod 对大陆服务器做 HTTP 拦截（302 → webblock），certbot 的 HTTP-01 验证必然失败。

已提交腾讯云备案，当前状态「腾讯云审核中」。关键时间点：

1. 1~2 个工作日内腾讯云来电核验（010-5610-3419 / 8024 / 8028 / 3415 / 8023），两次未接即退回
2. 之后 24 小时内完成工信部短信核验，超时退回
3. 管局审核 1~20 个工作日

备案通过后的上线步骤（服务器侧已就绪，只差证书）：

```bash
sudo certbot --nginx -d api.handjournal.com --non-interactive --agree-tos -m <邮箱> --redirect
```

然后改小程序 `apiBase` 为 `https://api.handjournal.com`、删 `cloudEnvId`、后台配 request 合法域名、真机验收。

### 服务器收尾（2026-11-30）

- 删除 `.env.bak.*`（含本机数据库口令），`.env` 权限 600
- `certbot.timer` 已 enabled，证书签发后自动续期
- `life-agent.service` / `nginx` / `mysql` 均 active

### 决策（2026-11-30）：不续费 CloudBase，等备案

- 12-10 02:52 CloudBase 到期后，**小程序将不可用**，直到备案通过并完成切换。
- 实测确认无绕过路径：
  - `http://api.handjournal.com` → 302 到 DNSPod webblock（80 端口 HTTP 拦截）
  - `https://api.handjournal.com`（自签证书）→ TLS 握手被重置（仅裸 IP 可通）
  因此 DNS-01 签证书也没用，443 同样被拦。

### 备案通过后的切换清单（一次做完）

1. `sudo certbot --nginx -d api.handjournal.com --non-interactive --agree-tos -m <邮箱> --redirect`
2. 验证：`curl https://api.handjournal.com/health` → `{"mysql":true}`
3. 小程序 `miniprogram/utils/config.js`：`apiBase` 改 `https://api.handjournal.com`，删除 `cloudEnvId`
4. 小程序后台 → 开发设置 → 服务器域名 → request 合法域名加 `https://api.handjournal.com`
5. 开发者工具编译，确认登录与记录页正常
6. 真机预览 → 记录一条 → 查远端 MySQL 确认落库
7. 上传体验版 → 提审 → 发布

服务器侧无需再改动，代码、数据库（5 表 38 条）、systemd、nginx 均已就绪。
