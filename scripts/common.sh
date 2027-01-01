#!/usr/bin/env bash
# Shared runtime paths and config loading for the HonLader local stack.
# HonLader 本地全栈的共享运行时路径与配置加载。
# config.yaml: unified non-secret config (with Chinese comments)
# secrets.env: sensitive values only (chmod 600)
# config.yaml：统一非敏感配置（含中文注释）
# secrets.env：仅敏感信息（chmod 600）
# The git repo holds code/templates; all runtime config/data/logs live in
# HONLADER_RUNTIME_ROOT (default: /root/workspace/orc/HonLader-server).
set -euo pipefail

HONLADER_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HONLADER_RUNTIME_ROOT="${HONLADER_RUNTIME_ROOT:-/root/workspace/orc/HonLader-server}"
export HONLADER_ROOT HONLADER_RUNTIME_ROOT

PGBIN="${PGBIN:-/usr/lib/postgresql/17/bin}"
export PGBIN

# Load config.yaml (non-secret) then secrets.env (secret), and derive paths.
# 先加载 config.yaml（非敏感），再加载 secrets.env（敏感），最后派生路径。
honlader_load_env() {
  local config_file="$HONLADER_RUNTIME_ROOT/config.yaml"
  local secrets_file="$HONLADER_RUNTIME_ROOT/secrets.env"

  [[ -f "$config_file" ]] || { echo "missing $config_file; run bash scripts/bootstrap.sh" >&2; return 1; }
  eval "$(python3 "$HONLADER_ROOT/scripts/load-config.py" "$config_file")"

  if [[ -f "$secrets_file" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "$secrets_file"
    set +a
  fi

  # Derived values / 派生值
  HONLADER_DATA="$HONLADER_RUNTIME_ROOT/data"
  HONLADER_RUN="$HONLADER_DATA/run"
  HONLADER_LOGS="$HONLADER_DATA/logs"
  HONLADER_PGDATA="$HONLADER_DATA/pg"
  HONLADER_REDIS_DATA="$HONLADER_DATA/redis"
  HONLADER_LOGIN_DIR="$HONLADER_RUNTIME_ROOT/login"
  LOGIN_BASE_URI="http://${HONLADER_DOMAIN}:${HONLADER_LOGIN_PORT}/ui/v2/login/"
  LOGIN_API_URL="http://${HONLADER_DOMAIN}:${ZITADEL_PORT}"
  export HONLADER_DATA HONLADER_RUN HONLADER_LOGS HONLADER_PGDATA HONLADER_REDIS_DATA HONLADER_LOGIN_DIR
  export LOGIN_BASE_URI LOGIN_API_URL
  export ZITADEL_DATABASE_POSTGRES_HOST=127.0.0.1
  export ZITADEL_DATABASE_POSTGRES_PORT="$HONLADER_PG_PORT"
  export ZITADEL_DATABASE_POSTGRES_ADMIN_SSL_MODE=disable
  export ZITADEL_DATABASE_POSTGRES_USER_SSL_MODE=disable
}

# Return 0 when the kernel supports SysV shared memory, 1 otherwise.
# 内核支持 SysV 共享内存时返回 0，否则返回 1。
honlader_sysvipc_supported() {
  bash "$HONLADER_ROOT/scripts/check-sysvipc.sh"
}

# psql against this instance's own PostgreSQL cluster over loopback TCP.
# 通过本机 TCP 连接本实例自己的 PostgreSQL 集群。
honlader_psql() {
  psql -h 127.0.0.1 -p "$HONLADER_PG_PORT" -U "$ZITADEL_DATABASE_POSTGRES_ADMIN_USERNAME" "$@"
}
