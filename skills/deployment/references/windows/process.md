# 进程、服务与文件系统

## 端口与实例

| 端口 | 用途 | 注意 |
|---|---|---|
| 3306 | XAMPP/系统 MySQL 默认 | 常与本项目实例冲突 |
| 3307 | 项目 MySQL | `mysqld --defaults-file=E:\life_agent\data\mysql-3306\my.ini --port=3307` |
| 8099 | 本地 API（普通模式） | `$env:API_PORT='8099'; $env:ADMIN_OPENIDS='__nobody__'` |
| 8098 | 临时管理员实例 | 验证管理员额度/注入时用，用完关闭 |

查监听：`netstat -ano | Select-String ':3307\s' | Select-String 'LISTENING'`

## 服务重启

- 不擅自 kill/重启；用户明确要求才做。
- 后台跑服务用 `run_in_background`，记录 job id；停止用 `job_kill`，不要 `Stop-Process` 乱杀。
- 重启前先 `Start-Sleep 2` 并确认旧端口已释放，避免 bind 失败。

## pytest 临时目录 ACL

`%TEMP%\pytest-of-86155` 可能属于旧账号，导致 `tmp_path` 报 WinError 5：

- 用管理员 PowerShell 删除/重命名该目录；
- 不要用 `--basetemp`、改 cache_dir、调 `TEMP` 环境变量来"绕绿"——那只是掩盖环境问题；
- 若是 DSH 沙箱账号与真实用户不同，这是预期边界，说明即可。

## junction / symlink

- Windows 建目录链接：`New-Item -ItemType Junction -Path <link> -Target <target>`（无需管理员）。
- 删除链接：`(Get-Item <link>).Delete()`，不要用 `Remove-Item -Recurse`（可能删到目标内容）。
- 判断：`(Get-Item $p).LinkType` 为 `Junction`/`SymbolicLink`。
- 链接不要提交 git（跨平台不可靠），用 `scripts/link-skills.*` 重建。

## 文件操作安全

- 删除/移动前用 `Test-Path` 解析绝对路径，确认是目标。
- 工作区外的路径（如 `~/.codex`）用 `[IO.File]::WriteAllText` 或 Python。
- 递归删除先排除 junction，避免误删链接目标。

## 截图

- PowerShell 截图前 `Add-Type` 调用 `SetProcessDPIAware()`；
- 非交互会话可能没有桌面句柄 → 改由 DSH 侧截图；
- 校验 JPEG 头 `ffd8ffe0` 与大小。
