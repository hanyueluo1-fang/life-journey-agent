#!/usr/bin/env bash
# 为各 harness 建立 skill 链接（Unix：symlink）
# 权威目录：skills/<name>/；链接到 .dsh/skills、.claude/skills、.agents/skills
# 用法（仓库根目录）：bash scripts/link-skills.sh
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
skills_root="$root/skills"
[ -d "$skills_root" ] || { echo "找不到 skills 目录: $skills_root" >&2; exit 1; }

count=0
for dir in "$skills_root"/*/; do
  name="$(basename "$dir")"
  [ -f "$dir/SKILL.md" ] || continue
  count=$((count + 1))
  for rel in ".dsh/skills/$name" ".claude/skills/$name" ".agents/skills/$name"; do
    link="$root/$rel"
    mkdir -p "$(dirname "$link")"
    if [ -L "$link" ]; then
      if [ "$(readlink "$link")" = "$dir" ]; then continue; fi
      rm "$link"
    elif [ -e "$link" ]; then
      echo "$rel 已存在且不是链接，拒绝覆盖" >&2
      exit 1
    fi
    ln -s "$dir" "$link"
    echo "LINK $rel -> skills/$name"
  done
done

echo "完成：$count 个 skill。"
