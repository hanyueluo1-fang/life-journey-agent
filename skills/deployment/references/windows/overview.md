---
name: windows-env-pitfalls
description: Windows/PowerShell 环境下的编码与引号陷阱：UTF-8 无 BOM 被按 GBK 读写导致中文乱码、内联 python 引号被吞、ssh/scp 参数被本地展开、.ps1 需要 BOM、pytest 临时目录 ACL。写脚本、批量改文档或远程执行命令前先看。
whenToUse: 在 Windows 上用 PowerShell 写含中文的文件/脚本、内联 python、ssh 远程命令，或遇到"文件乱码""命令参数丢失""引号错误"时。
---

# Windows / PowerShell 陷阱

## 三条铁律

1. **不要用 PowerShell 批量读写含中文的 UTF-8 文件**——用 Python（显式 `encoding='utf-8'`）或 `write`/`edit` 工具。
2. **不要内联复杂 python**——写成临时 `.py` 文件再执行，避免多层引号被 PowerShell 吃掉。
3. **远程命令用单引号包整体**，或写成 `.sh` 上传执行，避免 `$`/反引号被本地展开。

## 典型症状对照

| 症状 | 根因 | 处理 |
|---|---|---|
| 文件变成 `锛?`/`璇勬祴` 乱码 | UTF-8 被当 GBK 读入再按 UTF-8 写回（双重编码） | 从 git 恢复；改用 Python 读写 |
| `Get-Content` 显示乱码，但文件其实正常 | 显示层按 ANSI 解码 | 用 Python 读字节/解码验证，别据此改文件 |
| `.ps1` 运行中文报错/乱码 | PS 5.1 无 BOM 按 ANSI 解析 | 给 .ps1 加 UTF-8 BOM |
| `python -c "...print('中文')"` 语法错误 | 引号/中文被 shell 处理 | 写临时 .py |
| `ssh host "...$(date)..."` 本地执行了 `date` | PowerShell 先展开 `$()` | 用单引号 `'...'` 或脚本文件 |
| 参数带空格被拆开 | `Start-Process -ArgumentList` 不自动加引号 | 手动给路径加双引号 |
| 删除/移动被拒 | 路径 ACL 是别的账号 | 用管理员 PowerShell；先 `Test-Path` 校验绝对路径 |

## References

| 文件 | 内容 |
|---|---|
| `encoding.md` | 编码问题全解：BOM、乱码判定、安全改文件流程 |
| `quoting.md` | 内联 python、ssh/scp、参数传递、here-string |
| `process.md` | 服务/端口、pytest tmp ACL、junction/symlink、截图 DPI |

## 安全写文件流程

1. 用 `read` 工具确认当前内容（别信 PowerShell 显示）。
2. 用 Python 脚本读 `encoding='utf-8'` → 修改 → 写回 `encoding='utf-8'`。
3. 写完用 Python 再读一遍验证，或用 grep 工具检查关键词。
4. 涉及文档/报告：重生成 + 跑守卫测试。
