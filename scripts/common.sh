#!/usr/bin/env bash
# Shared runtime paths and env loading for the HonLader local stack.
# HonLader 本地全栈的共享运行时路径与环境变量加载。
# The git repo holds code/templates; all runtime config/data/logs live in
# HONLADER_RUNTIME_ROOT (default: /root/workspace/orc/HonLader-server).
# 代码仓库仅包含脚本与模板；运行期配置、数据、日志统一位于运行时目录。
set -euo pipefail

HONLADER_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HONLADER_RUNTIME_ROOT="${HONLADER_RUNTIME_ROOT:-/root/workspace/orc/HonLader-server}"
export HONLADER_ROOT HONLADER_RUNTIME_ROOT

PGBIN="${PGBIN:-/usr/lib/postgresql/17/bin}"
export PGBIN

# Load runtime config (non-secret defaults first, then secrets), then derive paths.
# 加载运行时配置（先默认后机密），再派生目录路径。
honlader_load_env() {
  local file
  for file in "$HONLADER_RUNTIME_ROOT/config/defaults.env" "$HONLADER_RUNTIME_ROOT/config/secrets.env"; do
    if [[ -f "$file" ]]; then
      set -a
      # shellcheck disable=SC1090
      source "$file"
      set +a
    fi
  done

  HONLADER_DATA="$HONLADER_RUNTIME_ROOT/data"
  HONLADER_RUN="$HONLADER_DATA/run"
  HONLADER_LOGS="$HONLADER_DATA/logs"
  HONLADER_PGDATA="$HONLADER_DATA/pg"
  HONLADER_REDIS_DATA="$HONLADER_DATA/redis"
  HONLADER_LOGIN_DIR="$HONLADER_RUNTIME_ROOT/login"
  export HONLADER_DATA HONLADER_RUN HONLADER_LOGS HONLADER_PGDATA HONLADER_REDIS_DATA HONLADER_LOGIN_DIR
}

# psql against this instance's own PostgreSQL cluster over loopback TCP.
# 通过本机 TCP 连接本实例自己的 PostgreSQL 集群。
honlader_psql() {
  psql -h 127.0.0.1 -p "$HONLADER_PG_PORT" -U postgres "$@"
}
