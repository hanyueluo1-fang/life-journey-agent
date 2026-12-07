# 编码

## 为什么会双重编码

Windows PowerShell 5.1 的 `Get-Content` 在无 BOM 时按系统 ANSI（中文为 GBK）解码；再用 `Set-Content -Encoding UTF8` 写回，就把"错误解码的字符"按 UTF-8 编码，得到 `锛?`/`璇勬祴` 这类乱码。**文件内容被破坏**。

## 判定方法

```powershell
# 不要用 Get-Content 判断文件好坏
.venv\Scripts\python.exe -X utf8 -c "from pathlib import Path; b=Path('file.md').read_bytes(); print(len(b), b[:8]); print(b.decode('utf-8')[:80])"
```

- 能按 UTF-8 解码且中文正常 → 文件没问题，是显示问题。
- 解码报错或出现 `锛`、`璇`、`鎵` → 文件已被破坏。

## 安全改文件

```python
from pathlib import Path
p = Path('file.md')
t = p.read_text(encoding='utf-8')
t = t.replace('old', 'new')
p.write_text(t, encoding='utf-8')
```

批量替换后：再用 Python 读回验证关键词；必要时 `git checkout` 恢复再重做。

## .ps1 的 BOM

Windows PowerShell 5.1 对无 BOM 的 .ps1 按 ANSI 解析，中文注释/字符串会乱码甚至语法错误。写 .ps1 后加 BOM：

```powershell
$bytes = [IO.File]::ReadAllBytes($path)
if (-not ($bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)) {
    [IO.File]::WriteAllBytes($path, ([byte[]](0xEF,0xBB,0xBF)) + $bytes)
}
```

## 已踩坑记录

- `Get-Content` 显示 `璇勬祴` → 误判文件损坏；Python 验证正常。
- `(Get-Content -Raw) -replace ... | Set-Content -Encoding UTF8` 把中文文档写坏 → 从 git 恢复。
- 新写 .ps1 无 BOM → 中文报错 → 加 BOM 解决。
