#!/usr/bin/env bash
# Stop all HonLader stack processes / 停止全部服务进程。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HONLADER_ROOT="$ROOT"

# shellcheck disable=SC1091
set -a; source "$ROOT/config/defaults.env"
[[ -f "$ROOT/config/secrets.env" ]] && source "$ROOT/config/secrets.env"
set +a

exec process-compose down -f "$ROOT/config/process-compose.yaml"
