#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cp "$root/.claude/HANDOFF.md" "/c/Users/16564/Desktop/期货反向跟单-交接文档.md"
echo "已同步到桌面: 期货反向跟单-交接文档.md"
