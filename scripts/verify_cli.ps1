# CLI 端到端验证脚本
# 逐条运行 app.cli 的真实查询，核对退出码、状态行和回答关键词。
# 回答内容由模型生成，措辞会变：退出码和状态不符记为失败，关键词未命中只记警告。
#
# 用法（项目根目录，PowerShell）：
#   .\scripts\verify_cli.ps1                # 全部用例（含微信真实数据，会把记录发给 .env 配置的模型供应商）
#   .\scripts\verify_cli.ps1 -SkipWechat    # 只跑免授权用例（模拟数据 + CloudBase 只读检查）
#   .\scripts\verify_cli.ps1 -Only mock     # 按名称过滤，如 -Only "mock", -Only "wechat-2"
#
# 每次运行把每条命令的完整输出写到 data/verify-cli/<时间戳>/，便于人工核对。

[CmdletBinding()]
param(
    [switch]$SkipWechat,
    [string]$Only = ''
)

$ErrorActionPreference = 'Continue'
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$logDir = Join-Path $root "data\verify-cli\$(Get-Date -Format 'yyyyMMdd-HHmmss')"
New-Item -ItemType Directory -Force $logDir | Out-Null

# name: 用例名；args: app.cli 参数；expect_exit: 期望退出码；expect: 回答中应出现的关键词（软检查）
$cases = @(
    @{ name = 'check-wechat'; args = @('--check-wechat'); expect_exit = 0; expect = @('只读查询成功') }

    @{ name = 'mock-1-经期起止'; args = @('上一次实际经期什么时候开始、什么时候结束？'); expect_exit = 0; expect = @('2026-11-07', '2026-11-11') }
    @{ name = 'mock-2-经期运动连续查询'; args = @('最近一次实际经期期间有哪些运动记录？'); expect_exit = 0; expect = @('2026-11-07', '2026-11-11', '75 分钟') }
    @{ name = 'mock-3-单日有记录'; args = @('2026-11-07 有什么运动记录？'); expect_exit = 0; expect = @('散步', '30 分钟') }
    @{ name = 'mock-4-单日无记录'; args = @('2026-11-08 有运动记录吗？'); expect_exit = 0; expect = @('0 条|空|无记录|没有.{0,12}运动记录') }
    @{ name = 'mock-5-最新运动'; args = @('最近一次运动是什么时候？'); expect_exit = 0; expect = @() }
    @{ name = 'mock-6-预测经期陷阱'; args = @('2026-12-05 的预测经期是最近一次实际记录吗？'); expect_exit = 0; expect = @('2026-11-07') }
    @{ name = 'mock-7-跨年区间'; args = @('2025-12-31 到 2026-01-01 有哪些运动？'); expect_exit = 0; expect = @('散步', '骑行') }

    @{ name = 'wechat-1-经期起止'; args = @('--source', 'wechat', '上一次实际经期什么时候开始、什么时候结束？'); expect_exit = 0; expect = @(); wechat = $true }
    @{ name = 'wechat-2-经期运动连续查询'; args = @('--source', 'wechat', '最近一次实际经期期间有哪些运动记录？'); expect_exit = 0; expect = @(); wechat = $true }
    @{ name = 'wechat-3-最新运动'; args = @('--source', 'wechat', '最近一次运动是什么时候？'); expect_exit = 0; expect = @(); wechat = $true }
)

$results = @()
foreach ($c in $cases) {
    if ($Only -and $c.name -notlike "*$Only*") { continue }
    if ($SkipWechat -and $c.wechat) {
        $results += [pscustomobject]@{ 用例 = $c.name; 结果 = '跳过 (-SkipWechat)'; 退出码 = '-'; 缺失关键词 = '-' }
        continue
    }

    Write-Host "`n=== $($c.name) ===" -ForegroundColor Cyan
    $logFile = Join-Path $logDir "$($c.name).log"
    $output = & $python -X utf8 -m app.cli @($c.args) 2>&1 | Out-String
    $exit = $LASTEXITCODE
    ($output.TrimEnd()) | Out-File -Encoding utf8 $logFile

    # --check-wechat 只报告权限检查结果，没有 [completed 状态行
    $isCheck = $c.args -contains '--check-wechat'
    $missing = @($c.expect | Where-Object { $output -notmatch $_ })
    $statusOk = ($exit -eq $c.expect_exit) -and ($isCheck -or $output -match '\[completed')
    $verdict = if ($statusOk -and $missing.Count -eq 0) { '通过' }
               elseif ($statusOk) { '通过(有警告)' }
               else { '失败' }
    $results += [pscustomobject]@{
        用例       = $c.name
        结果       = $verdict
        退出码     = $exit
        缺失关键词 = if ($missing) { $missing -join ', ' } else { '-' }
    }
}

Write-Host "`n===== 汇总（日志目录: $logDir）=====" -ForegroundColor Cyan
$results | Format-Table -AutoSize
$failed = @($results | Where-Object { $_.结果 -eq '失败' })
if ($failed) { Write-Host "有 $($failed.Count) 条失败" -ForegroundColor Red; exit 1 }
Write-Host '全部通过' -ForegroundColor Green; exit 0
