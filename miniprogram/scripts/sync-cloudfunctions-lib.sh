#!/usr/bin/env bash
# 把 lib/ 里被云函数用到的纯逻辑文件同步进 cloudfunctions/getInsights/lib/
# 原则：云函数目录必须自包含（TCB 上传不会带着项目根的 node_modules / 相对上层文件）
# 所以只能"硬拷贝一份"。改完 lib/*.js 后请务必跑一遍这个脚本，再上传 getInsights。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/lib"
DEST="$ROOT/cloudfunctions/getInsights/lib"

mkdir -p "$DEST"

# 目前 getInsights 唯一依赖 lib/cycle.js（它内部 require date / sports）
FILES=(date.js cycle.js sports.js)
for f in "${FILES[@]}"; do
  cp "$SRC/$f" "$DEST/$f"
  echo "synced: $f"
done

echo "done. remember to re-upload cloudfunctions/getInsights on WeChat Developer Tools."
