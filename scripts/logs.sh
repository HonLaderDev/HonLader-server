#!/usr/bin/env bash
# Tail logs of this HonLader runtime instance / 跟踪本 HonLader 运行实例日志。
# Usage: bash scripts/logs.sh [lines]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HONLADER_ROOT="$ROOT"
# shellcheck disable=SC1091
source "$ROOT/scripts/common.sh"
honlader_load_env

exec tail -n "${1:-100}" -f \
  "$HONLADER_LOGS/postgres.log" \
  "$HONLADER_LOGS/redis.log" \
  "$HONLADER_LOGS/zitadel.log" \
  "$HONLADER_LOGS/login.log" \
  "$HONLADER_LOGS/console-bff.log"
