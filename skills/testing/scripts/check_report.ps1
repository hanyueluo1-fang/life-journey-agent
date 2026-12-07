# 生成报告并跑守卫测试
# 用法（仓库根目录）：pwsh -File .dsh\skills\agent-eval\scripts\check_report.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..')).Path
Set-Location $root

Write-Host '== 1/2 生成报告 =='
& .venv\Scripts\python.exe -X utf8 scripts\build_test_report.py
if ($LASTEXITCODE -ne 0) { throw '报告生成失败' }

Write-Host '== 2/2 守卫测试（文档与生成器一致性） =='
& .venv\Scripts\python.exe -m pytest -q tests\scripts\test_report_generation.py
if ($LASTEXITCODE -ne 0) { throw '守卫测试失败：文档与生成器不一致，按 tests/docs/report-spec.md 修' }

Write-Host '报告与守卫测试均通过。'
