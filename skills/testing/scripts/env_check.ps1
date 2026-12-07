# Eval environment check: MySQL 3307 / 8099 / .env keys / bank size
# Usage (repo root): powershell -File .claude\skills\agent-eval\scripts\env_check.ps1
$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..\..')).Path
Set-Location $root

Write-Host '== MySQL 3307 =='
$mysql = netstat -ano | Select-String ':3307\s' | Select-String 'LISTENING'
if ($mysql) { Write-Host 'OK 3307 listening' } else { Write-Host 'WARN 3307 not listening (XAMPP often uses 3306; project instance must be started separately)' }

Write-Host '== 8099 =='
try {
    $health = (Invoke-WebRequest -Uri http://127.0.0.1:8099/health -TimeoutSec 3).Content
    Write-Host "OK $health"
} catch {
    Write-Host 'WARN 8099 not running (only needed for HTTP/frontend checks)'
}

Write-Host '== .env keys =='
$envText = Get-Content .env -ErrorAction SilentlyContinue
foreach ($key in @('LLM_BASE_URL', 'LLM_MODEL', 'MYSQL_HOST', 'MYSQL_PORT', 'API_TOKEN_SECRET')) {
    $line = $envText | Where-Object { $_ -match "^$key=" } | Select-Object -First 1
    if ($line) { Write-Host "OK $key present" } else { Write-Host "WARN $key missing" }
}

Write-Host '== question bank size =='
$count = & .venv\Scripts\python.exe -X utf8 -c "import json;print(len(json.load(open('tests/agent_eval/question_bank.json', encoding='utf-8'))))"
Write-Host "questions: $count"
