#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ ! -f .env ]]; then
    echo "错误：未找到 .env，请先配置环境变量。" >&2
    exit 1
fi

set -a
# shellcheck disable=SC1091
. ./.env
set +a

if [[ -z "${ARTICLE_SYNC_ACCOUNT//[[:space:]]/}" ]]; then
    echo "错误：.env 缺少 ARTICLE_SYNC_ACCOUNT，请配置公众号名称、微信号或原始 ID。" >&2
    exit 1
fi

exec ./.venv/bin/python -m app.article_sync "$ARTICLE_SYNC_ACCOUNT" --weekly --with-events
