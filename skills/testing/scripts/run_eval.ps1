# 跑评测：前置校验 + repeat 3 + 日志落盘
# 用法（仓库根目录）：powershell -File .claude\skills\agent-eval\scripts\run_eval.ps1 [-Question Q3] [-Repeat 3]
param(
    [string]$Question = '',
    [int]$Repeat = 3
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..')).Path
Set-Location $root

Write-Host '== 1/3 题库事实校验 =='
& .venv\Scripts\python.exe -X utf8 tests\agent_eval\verify_bank.py
if ($LASTEXITCODE -ne 0) { throw 'verify_bank 失败，先修题库事实再评测' }

Write-Host '== 2/3 相对日期参数提醒 =='
Write-Host '请人工核对 Q8/Q10 等题的相对日期期望（verify_bank 只核事实不核参数）'

Write-Host "== 3/3 跑评测 repeat=$Repeat =="
$evalArgs = @('-X', 'utf8', 'scripts\agent_eval.py', '--repeat', $Repeat)
if ($Question) { $evalArgs += @('--question', $Question) }
$log = Join-Path $root ('tests\docs\eval-runs\sweep-' + (Get-Date -Format 'yyyyMMdd-HHmm') + '.log')
& .venv\Scripts\python.exe @evalArgs 2>&1 | Tee-Object -FilePath $log
Write-Host "日志已保存: $log"
