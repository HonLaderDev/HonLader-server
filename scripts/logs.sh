#!/usr/bin/env bash
# Tail ZITADEL and Login V2 logs / 跟踪服务日志。
# Usage: bash scripts/logs.sh [lines]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec tail -n "${1:-100}" -f "$ROOT/data/logs/zitadel.log" "$ROOT/data/logs/login.log"
