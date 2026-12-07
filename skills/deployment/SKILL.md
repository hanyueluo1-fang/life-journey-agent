---
name: deployment
description: 部署：Windows/PowerShell 命令与编码陷阱、服务器 tar 同步、.env/密钥轮换、重启、health 与 CLI 验收、回滚。写脚本或上线前使用。
whenToUse: 在 Windows 写含中文的脚本/批量改文件、远程 ssh/scp，或需要把代码同步到服务器并验收时。
---

# 工程流程（Windows + 服务器）

两块内容，按任务选：

| 任务 | 去哪 |
|---|---|
| 写 PowerShell 脚本、批量改中文文档、ssh/scp、pytest 临时目录报错 | `references/windows/` |
| 部署/同步服务器、改 `.env`、重启、验收、回滚 | `references/deploy/` |

## Windows 三条铁律

1. **不要用 PowerShell 批量读写含中文的 UTF-8 文件**——用 Python（显式 `encoding='utf-8'`）或文件工具。
2. **不要内联复杂 python**——写临时 `.py` 文件执行。
3. **远程命令整体用单引号**，或写 `.sh` 上传执行（避免 `$()` 本地展开）。

## 服务器六步

```
本地验收 → tar 打包 → scp 上传 → 服务器备份 → 解包 + 改 .env → 重启 → health/版本标记/CLI 冒烟
```

## 硬约束

- 服务器没有 git 仓库，整目录同步；`.env` 不在包里，密钥变更要手动同步。
- 重启后必须验收（`/health` + 版本标记 + CLI 真跑），不能只看 systemctl active。
- 不擅自重启服务；用户明确要求才做。

## References

| 文件 | 内容 |
|---|---|
| `references/windows/overview.md` | Windows 陷阱总览与安全写文件流程 |
| `references/windows/encoding.md` | BOM、双重编码、乱码判定 |
| `references/windows/quoting.md` | 内联 python、ssh/scp、参数、here-string |
| `references/windows/process.md` | 端口/服务、pytest tmp ACL、junction、截图 |
| `references/deploy/overview.md` | 服务器同步流程与约束 |
| `references/deploy/procedure.md` | 完整命令、布局、密钥轮换、回滚 |
| `references/deploy/verification.md` | health/版本标记/CLI 冒烟/排查 |
