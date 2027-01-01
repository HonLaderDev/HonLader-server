#!/usr/bin/env bash
# Stop this HonLader runtime instance by signalling its unified launcher.
# 通过向统一启动脚本发信号停止本 HonLader 运行实例。
# When started via orckit, prefer Ctrl-C / the orckit web dashboard instead.
# 若由 orckit 启动，优先使用 Ctrl-C 或 orckit Web 面板停止。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HONLADER_ROOT="$ROOT"
# shellcheck disable=SC1091
source "$ROOT/scripts/common.sh"
honlader_load_env

PID_FILE="$HONLADER_RUN/launcher.pid"
if [[ -f "$PID_FILE" ]]; then
  pid="$(cat "$PID_FILE")"
  if kill -0 "$pid" 2>/dev/null; then
    kill -TERM "$pid"
    for _ in {1..50}; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.2
    done
    kill -KILL "$pid" 2>/dev/null || true
    echo "stopped HonLader launcher (pid $pid)"
  else
    rm -f "$PID_FILE"
    echo "HonLader launcher is not running (stale pid file removed)"
  fi
else
  echo "no launcher.pid at $PID_FILE; nothing to stop"
fi
