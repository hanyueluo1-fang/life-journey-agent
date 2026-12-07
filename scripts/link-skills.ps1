# 为各 harness 建立 skill 链接（Windows：junction，无需管理员）
# 权威目录：skills/<name>/；链接到 .dsh/skills、.claude/skills、.agents/skills
# 用法（仓库根目录）：powershell -NoProfile -ExecutionPolicy Bypass -File scripts\link-skills.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$skillsRoot = Join-Path $root 'skills'
if (-not (Test-Path $skillsRoot)) { throw "找不到 skills 目录: $skillsRoot" }

$names = Get-ChildItem $skillsRoot -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'SKILL.md') } | Select-Object -ExpandProperty Name
if (-not $names) { throw "skills/ 下没有带 SKILL.md 的目录" }

foreach ($name in $names) {
    $canonical = Join-Path $skillsRoot $name
    foreach ($rel in @(".dsh\skills\$name", ".claude\skills\$name", ".agents\skills\$name")) {
        $link = Join-Path $root $rel
        $parent = Split-Path -Parent $link
        if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }

        if (Test-Path $link) {
            $item = Get-Item $link -Force
            if ($item.LinkType -eq 'Junction' -or $item.LinkType -eq 'SymbolicLink') {
                if ($item.Target -eq $canonical) { continue }
                $item.Delete()
            } else {
                throw "$rel 已存在且不是链接，拒绝覆盖（请手动处理）"
            }
        }
        New-Item -ItemType Junction -Path $link -Target $canonical | Out-Null
        Write-Host "LINK $rel -> skills\$name"
    }
}

Write-Host "完成：$($names.Count) 个 skill（$($names -join ', ')）。"
