# 引号与参数

## 内联 python 不要用

PowerShell 会处理 `"`、`$`、反引号，内联 python 常被拆坏：

```powershell
# 坏：引号被吞、$ 被展开
python -c "print('$HOME'); print(len('中文'))"

# 好：写临时 .py 再执行
# write 工具写 temp.py，然后
.venv\Scripts\python.exe -X utf8 temp.py
```

## ssh / scp

PowerShell 会在本地展开 `$()`、`$var`、反引号，远程命令会变形：

```powershell
# 坏：本地执行了 date
ssh host "cd app && cp -r app backup-$(date +%F)"

# 好：整体单引号
ssh host 'cd app && cp -r app backup-$(date +%F)'

# 更好：写 .sh 上传执行
scp sync.sh host:/tmp/ && ssh host 'bash /tmp/sync.sh'
```

## Start-Process 参数

`-ArgumentList` 用数组时不会自动加引号，含空格路径会被拆开：

```powershell
Start-Process -FilePath $exe -ArgumentList @($js, "`"$path`"")
```

## Here-string

长脚本用 here-string，避免转义：

```powershell
$script = @'
console.log("hello");
'@
```

## 变量名冲突

`$args`、`$input`、`$error` 是自动变量，不要赋值。脚本里用 `$evalArgs`、`$params` 等。

## 判断命令是否执行成功

PowerShell 里 `&` 调外部程序不抛异常，要查 `$LASTEXITCODE`；GUI 子系统程序（如 Electron）用 `Start-Process -Wait`。
