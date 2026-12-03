# 服务器部署说明

- 更新：2026-11-30
- 服务器：`<服务器IP>`（腾讯云轻量应用服务器，Ubuntu 24.04.5，3.6 GiB 内存，59 GB 盘）
- 关联：[deploy/readme.md](deploy/readme.md)（部署记录）、[plan.md](plan.md)（进度）

## 1. 这套服务在做什么

小程序原来把数据存在腾讯云 CloudBase（云开发）。CloudBase 到期后要自建后端，于是有了这台服务器：

```
小程序  →  你的服务器（FastAPI + MySQL）  →  自己的数据库
```

服务器上跑 5 个组件，各管一段，缺一段链路就断。下面按「请求从哪进来到哪去」的顺序讲。

## 2. 服务清单

| 服务 | 版本 | 监听 | 作用 | 不部署的后果 |
|---|---|---|---|---|
| **sshd** | 系统自带 | `0.0.0.0:22` | 远程登录与部署入口 | 无法运维 |
| **Nginx** | 1.24.0 | `0.0.0.0:80`（备案后加 443） | 反向代理：对外唯一入口，把请求转给后端 | 只能暴露 uvicorn 端口，无法做 HTTPS / 限流 / 统一日志 |
| **uvicorn + FastAPI** | 0.55.0 / Python 3.12.3 | `127.0.0.1:8000` | 业务后端：登录、记录、设置、查询、管理 | 小程序没有后端可用 |
| **MySQL** | 8.0.46 | `127.0.0.1:3306` | 存数据：5 张表 | 数据无处落地，重启即丢 |
| **systemd** | 系统自带 | — | 守护 uvicorn：开机自启、崩溃自动重启 | 进程挂了要人工登录拉起 |
| **ufw** | 系统自带 | — | 主机防火墙：只放行 22/80/443 | 3306/8000 会暴露在公网 |
| **certbot** | 2.9.0 | — | 申请与自动续期 HTTPS 证书 | 小程序无法配置域名（微信强制 HTTPS） |

> 为什么 MySQL 和 uvicorn 只监听 `127.0.0.1`：它们不需要直接对外，所有外部流量都必须先过 Nginx。这样数据库端口在公网上根本不存在，扫描器扫不到。

## 3. 一次请求怎么走

以小程序的「保存运动记录」为例：

```
① 小程序（用户点击保存）
     wx.request POST /records
     带 Authorization: Bearer <token>
        ↓
② DNS：api.handjournal.com → <服务器IP>
        ↓
③ 腾讯云安全组：放行 80/443（云厂商层面的防火墙）
        ↓
④ ufw（主机防火墙）：放行 80/443
        ↓
⑤ Nginx（:80）
     - 按 server_name 匹配站点
     - proxy_pass 转发到 127.0.0.1:8000
     - 补 X-Real-IP / X-Forwarded-For
        ↓
⑥ uvicorn（:8000）跑 FastAPI
     - 校验 Bearer token（HMAC-SHA256 签名，30 天有效）
     - 从 token 里取 openid，不信任请求体里的任何身份字段
     - 参数校验 → 调数据层
        ↓
⑦ MySQL（:3306，仅本机）
     INSERT ... ON DUPLICATE KEY UPDATE  AS new ...
        ↓
⑧ 原路返回 JSON
```

**关键设计**：身份只从 token 取。小程序端传来的 `openid` 一律忽略，防止改包冒充别人。

## 4. 部署流程（实际执行顺序）

| # | 步骤 | 为什么这一步必须先做 |
|---|---|---|
| 1 | 密钥登录 + 禁密码 | 后面所有操作都靠它 |
| 2 | 装 MySQL / Nginx / Python / certbot | 基础依赖 |
| 3 | 建库 `life_agent` + 用户 `life_agent@localhost` | 应用连库需要账号 |
| 4 | 上传代码到 `/home/ubuntu/life-agent` | 运行位置 |
| 5 | 建 venv、装依赖 | 隔离 Python 环境，避免污染系统包 |
| 6 | 写 `.env`（数据库、微信、LLM、密钥） | 应用启动必需，缺任一项启动失败 |
| 7 | 执行 `sql/*.sql` 建 5 张表 | 没有表，接口全部 500 |
| 8 | 导入数据（CloudBase → MySQL） | 用户看到自己的历史数据 |
| 9 | 建 systemd 单元并启动 | 让进程受系统托管、开机自启 |
| 10 | 配 Nginx 站点 + reload | 对外提供 80 入口 |
| 11 | `ufw` 放行 22/80/443 | 不放开，外面连不进来 |
| 12 | 本地 + 公网自测 `/health` | 确认链路每一跳都通 |
| 13 | certbot 签证书（**待备案**） | 小程序要求 HTTPS |
| 14 | 小程序改 `apiBase` 指向域名 | 切换到自有后端 |
| 15 | 真机验收 → 提审 → 发布 | 上线 |

## 5. 目录与端口清单

```
/home/ubuntu/life-agent/      # 应用（97 MB）
├── app/                      # 业务代码
│   ├── api/                  # main.py（10 个路由）、auth.py、query_service.py
│   ├── adapters/             # mysql_pool、records_repo、admin_repo、local_history、mysql_collect
│   ├── agent/                # Agent 循环、LLM 客户端、工具执行
│   ├── tools/                # 工具定义
│   └── scripts/              # 导入、导出、回填
├── sql/                      # records / users / settings / collect / collect_event
├── deploy/                   # systemd、nginx、定时任务脚本
├── data/                     # SQLite 备份（CloudBase 快照）
└── .env                      # 密钥（权限 600）

/etc/systemd/system/life-agent.service     # 后端守护
/etc/nginx/sites-available/api.handjournal.com
/var/log/nginx/api.handjournal.com.access.log
/var/lib/mysql/                            # 数据库文件（193 MB）
```

端口：

| 端口 | 对公网 | 用途 |
|---|---|---|
| 22 | 是 | SSH |
| 80 | 是 | HTTP（Nginx） |
| 443 | 是（备案后启用） | HTTPS（Nginx） |
| 8000 | 否（仅本机） | uvicorn |
| 3306 | 否（仅本机） | MySQL |

## 6. 日常运维命令

```bash
# 看服务状态
systemctl status life-agent --no-pager
systemctl status nginx mysql

# 重启后端（改代码后必做）
sudo systemctl restart life-agent

# 看后端日志（含错误堆栈）
sudo journalctl -u life-agent -n 100 --no-pager
sudo journalctl -u life-agent -f          # 实时

# 看访问日志（谁调了什么、状态码、字节数）
sudo tail -f /var/log/nginx/api.handjournal.com.access.log

# 健康检查
curl -s http://127.0.0.1:8000/health
curl -s -H 'Host: api.handjournal.com' http://127.0.0.1/health

# 改完 Nginx 配置
sudo nginx -t && sudo systemctl reload nginx

# 数据库备份（每天跑一次）
mysqldump -u life_agent -p life_agent > ~/backup_$(date +%F).sql
```

## 7. 安全措施

| 措施 | 做法 |
|---|---|
| 数据库不暴露 | `bind-address = 127.0.0.1`，且只建 `life_agent@localhost` |
| 后端不暴露 | uvicorn 绑 `127.0.0.1:8000` |
| 密钥文件权限 | `.env` 600，仅属主可读；含本机口令的 `.env.bak` 已删除 |
| 身份来源 | 只认 token 里的 openid，忽略请求体身份字段 |
| 管理接口 | `POST /admin` 需 `x-admin-key`，用 `hmac.compare_digest` 常量时间比较 |
| 防火墙两层 | 云厂商安全组 + ufw，只放行 22/80/443 |
| 请求体上限 | Nginx `client_max_body_size 1m` |

## 8. 当前状态

已就绪：代码、5 张表（38 条记录）、systemd、Nginx:80、ufw、数据迁移。

已实测：

```
本机  curl 127.0.0.1:8000/health   {"service":"life-agent-api","mysql":true}
Nginx curl -H 'Host: ...' /health  同上
小程序 模拟器指向 http://<服务器IP>  →  远端日志出现 /bootstrap /records /insights 200
写入    POST /records 200 → 远端 MySQL 查到该行
```

未完成：

| 项 | 原因 |
|---|---|
| HTTPS | 域名未备案，80/443 被 DNSPod 拦截（实测 TLS 也重置） |
| 正式对外 | 需备案通过后 `certbot` 签证书 |
| 文章同步定时器 | ✅ 已安装（2026-12-02），每周一 03:00，手工验证 matched=8 / skipped=8 / failed=0 |

## 9. 为什么不继续用 CloudBase

| | CloudBase | 自建服务器 |
|---|---|---|
| 费用 | 到期需续费（套餐制） | 一台轻量服务器 |
| 数据 | 托管在云开发，导出要走 API | 自己的 MySQL，随时 `mysqldump` |
| 控制力 | 云函数黑盒、冷启动、配额限制 | 代码、日志、索引都能自己调 |
| 绑定 | 强绑微信生态 | HTTP 接口，换端成本低 |

代价是要自己管备案、证书、备份、监控 —— 这些就是本文档在记的东西。
