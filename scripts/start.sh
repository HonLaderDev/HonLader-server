#!/usr/bin/env bash
# Unified launcher and supervisor for the HonLader local stack.
# 统一启动并守护 HonLader 本地全栈。
# Starts PostgreSQL, Redis, ZITADEL, Login V2 and Console BFF in one process tree,
# streams every service's log to this terminal (prefixed by service name) while
# also keeping per-service log files, and never exits until stopped by orckit.
# 把全部服务作为同一进程树启动，日志按服务名前缀统一输出到当前终端，同时保留单服务日志文件；
# 除非被 orckit 停止，否则启动脚本永不退出。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HONLADER_ROOT="$ROOT"
# shellcheck disable=SC1091
source "$ROOT/scripts/common.sh"

[[ -f "$HONLADER_RUNTIME_ROOT/config.yaml" && -f "$HONLADER_RUNTIME_ROOT/secrets.env" ]] \
  || { echo "run bash scripts/bootstrap.sh first" >&2; exit 1; }
honlader_load_env

for cmd in zitadel node psql redis-cli redis-server openssl setpriv curl sed tee; do
  command -v "$cmd" >/dev/null || { echo "missing command: $cmd" >&2; exit 1; }
done
[[ -f "$HONLADER_PGDATA/PG_VERSION" ]] \
  || { echo "PGDATA missing: $HONLADER_PGDATA (run bash scripts/bootstrap.sh)" >&2; exit 1; }
[[ -f "$HONLADER_LOGIN_DIR/server.mjs" ]] \
  || { echo "Login V2 missing: $HONLADER_LOGIN_DIR (run bash scripts/bootstrap.sh)" >&2; exit 1; }

mkdir -p "$HONLADER_RUN" "$HONLADER_LOGS" "$HONLADER_REDIS_DATA"
chown postgres:postgres "$HONLADER_RUN"
echo "$$" > "$HONLADER_RUN/launcher.pid"
rm -f "$HONLADER_RUN"/*.pid

# Probe SysVIPC once at boot; build/load the memfd shim only when unsupported.
# 启动时检测一次 SysVIPC；仅内核不支持时才构建并注入 memfd 兼容库。
SHIM=""
PG_COMPAT_ENV=()
PG_COMPAT_OPTS=()
if honlader_sysvipc_supported; then
  echo "[supervisor] SysVIPC supported; no memfd shim needed"
else
  SHIM="$ROOT/vendor/libshmem_memfd.so"
  [[ -f "$SHIM" ]] || bash "$ROOT/scripts/build-shmem.sh"
  PG_COMPAT_ENV=(env "LD_PRELOAD=$SHIM")
  PG_COMPAT_OPTS=(-c dynamic_shared_memory_type=mmap)
  echo "[supervisor] SysVIPC unsupported; using memfd shim $SHIM"
fi

WORKERS=()
cleanup() {
  trap - EXIT TERM INT HUP
  local pid
  for pid in "$HONLADER_RUN"/*.pid; do
    [[ -f "$pid" ]] || continue
    kill -TERM "$(cat "$pid")" 2>/dev/null || true
  done
  for _ in {1..25}; do
    local alive=0
    for pid in "$HONLADER_RUN"/*.pid; do
      [[ -f "$pid" ]] || continue
      kill -0 "$(cat "$pid")" 2>/dev/null && alive=1
    done
    ((alive == 0)) && break
    sleep 0.2
  done
  for pid in "$HONLADER_RUN"/*.pid; do
    [[ -f "$pid" ]] || continue
    kill -KILL "$(cat "$pid")" 2>/dev/null || true
  done
  for pid in "${WORKERS[@]}"; do
    kill -TERM "$pid" 2>/dev/null || true
  done
  rm -f "$HONLADER_RUN"/*.pid "$HONLADER_RUN/launcher.pid"
  echo "[supervisor] HonLader stack stopped"
  exit 0
}
trap cleanup EXIT TERM INT HUP

# Run one service: prefix every output line with [name], stream to this terminal
# and append to data/logs/<name>.log. Record the exec'd service PID for supervision.
# 启动单个服务：输出按服务名前缀统一打到终端，并追加到单服务日志；记录真实 PID 供守护。
launch() {
  local name="$1"; shift
  (
    echo "$BASHPID" > "$HONLADER_RUN/$name.pid"
    exec "$@"
  ) 2>&1 | sed -u "s/^/[$name] /" | tee -a "$HONLADER_LOGS/$name.log" &
  WORKERS+=($!)
}

start_postgres() {
  # setpriv execs in place so the recorded PID is postgres itself.
  launch postgres setpriv --reuid=postgres --regid=postgres --clear-groups \
    "${PG_COMPAT_ENV[@]}" "$PGBIN/postgres" \
    -D "$HONLADER_PGDATA" \
    -p "$HONLADER_PG_PORT" \
    -k "$HONLADER_RUN" \
    -c listen_addresses=127.0.0.1 \
    "${PG_COMPAT_OPTS[@]}" \
    -c unix_socket_directories="$HONLADER_RUN"
}

start_redis() {
  launch redis redis-server \
    --bind 127.0.0.1 \
    --port "$HONLADER_REDIS_PORT" \
    --dir "$HONLADER_REDIS_DATA" \
    --dbfilename dump.rdb \
    --pidfile "$HONLADER_RUN/redis-server.pid" \
    --logfile "$HONLADER_LOGS/redis.log" \
    --daemonize no --save 900 1 --appendonly no
}

start_zitadel() {
  launch zitadel bash -c 'cd "$1" && exec zitadel start-from-init --masterkeyFromEnv --tlsMode disabled --init-projections' _ "$HONLADER_RUNTIME_ROOT"
}

start_login() {
  launch login bash -c 'cd "$1" && exec sh ./entrypoint.sh node server.mjs' _ "$HONLADER_LOGIN_DIR"
}

start_console_bff() {
  launch console-bff bash -c 'cd "$1" && exec "$2"' _ "$CONSOLE_BFF_ROOT" "$CONSOLE_BFF_BIN"
}

wait_for() {
  local label="$1" cmd="$2" attempts="$3" delay="$4"
  local i
  for ((i = 0; i < attempts; i++)); do
    if eval "$cmd" >/dev/null 2>&1; then
      return 0
    fi
    sleep "$delay"
  done
  echo "[supervisor] timed out waiting for $label" >&2
  return 1
}

service_alive() {
  local pid_file="$HONLADER_RUN/$1.pid"
  [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null
}

echo "[supervisor] starting PostgreSQL on 127.0.0.1:${HONLADER_PG_PORT} (${HONLADER_PGDATA})"
start_postgres
wait_for "PostgreSQL" "honlader_psql -d postgres -tAc 'SELECT 1'" 60 0.5

# Ensure this instance's roles and databases exist / 确保本实例角色与数据库存在
honlader_psql -d postgres -v ON_ERROR_STOP=1 \
  -c "ALTER USER postgres WITH PASSWORD '${ZITADEL_DATABASE_POSTGRES_ADMIN_PASSWORD}';"
if [[ "$(honlader_psql -d postgres -tAc "SELECT 1 FROM pg_roles WHERE rolname='zitadel'")" != "1" ]]; then
  honlader_psql -d postgres -v ON_ERROR_STOP=1 \
    -c "CREATE ROLE zitadel LOGIN PASSWORD '${ZITADEL_DATABASE_POSTGRES_USER_PASSWORD}';"
fi
for db in "$ZITADEL_DATABASE_POSTGRES_DATABASE" honlader_console honlader_app; do
  if [[ "$(honlader_psql -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='${db}'")" != "1" ]]; then
    honlader_psql -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE \"${db}\";"
    echo "[supervisor] created database: $db"
  fi
done
honlader_psql -d postgres -v ON_ERROR_STOP=1 \
  -c "GRANT ALL ON DATABASE \"${ZITADEL_DATABASE_POSTGRES_DATABASE}\" TO zitadel;"

echo "[supervisor] starting Redis on 127.0.0.1:${HONLADER_REDIS_PORT} (${HONLADER_REDIS_DATA})"
start_redis
wait_for "Redis" "redis-cli -p '$HONLADER_REDIS_PORT' ping | grep -q PONG" 40 0.25

echo "[supervisor] starting ZITADEL on ${HONLADER_DOMAIN}:${ZITADEL_PORT}"
export ZITADEL_EXTERNALDOMAIN="$HONLADER_DOMAIN"
export ZITADEL_EXTERNALPORT="$HONLADER_EXTERNAL_PORT"
export ZITADEL_EXTERNALSECURE=false
export ZITADEL_FIRSTINSTANCE_LOGINCLIENTPATPATH="$HONLADER_DATA/login-client.pat"
export ZITADEL_FIRSTINSTANCE_ORG_LOGINCLIENT_MACHINE_USERNAME=login-client
export ZITADEL_FIRSTINSTANCE_ORG_LOGINCLIENT_MACHINE_NAME="Automatically Initialized instance Login Client"
export ZITADEL_FIRSTINSTANCE_ORG_LOGINCLIENT_PAT_EXPIRATIONDATE="2099-12-31T23:59:59Z"
export ZITADEL_FIRSTINSTANCE_PATPATH="$HONLADER_DATA/admin.pat"
export ZITADEL_FIRSTINSTANCE_ORG_MACHINE_MACHINE_USERNAME=admin-sa
export ZITADEL_FIRSTINSTANCE_ORG_MACHINE_MACHINE_NAME="Automatically Initialized IAM_OWNER"
export ZITADEL_FIRSTINSTANCE_ORG_MACHINE_PAT_EXPIRATIONDATE="2099-12-31T23:59:59Z"
export ZITADEL_FIRSTINSTANCE_ORG_HUMAN_PASSWORDCHANGEREQUIRED=false
export ZITADEL_FIRSTINSTANCE_ORG_HUMAN_PASSWORD="$ZITADEL_LOCAL_ADMIN_PASSWORD"
export ZITADEL_SYSTEMAPIUSERS="{\"system-user-1\":{\"Path\":\"$HONLADER_DATA/system-user-1.pub\"}}"
export ZITADEL_DEFAULTINSTANCE_FEATURES_LOGINV2_REQUIRED=true
export ZITADEL_DEFAULTINSTANCE_FEATURES_LOGINV2_BASEURI="$LOGIN_BASE_URI"
export ZITADEL_OIDC_DEFAULTLOGINURLV2="${LOGIN_BASE_URI}login?authRequest="
export ZITADEL_OIDC_DEFAULTLOGOUTURLV2="${LOGIN_BASE_URI}logout?post_logout_redirect="
export ZITADEL_SAML_DEFAULTLOGINURLV2="${LOGIN_BASE_URI}login?samlRequest="

start_zitadel
wait_for "ZITADEL" "curl -fsS 'http://${HONLADER_DOMAIN}:${ZITADEL_PORT}/debug/ready'" 240 1

echo "[supervisor] starting Login V2 on 0.0.0.0:${HONLADER_LOGIN_PORT}"
export PORT="$HONLADER_LOGIN_PORT"
export HOSTNAME=0.0.0.0
export ZITADEL_API_URL="$LOGIN_API_URL"
export ZITADEL_SERVICE_USER_TOKEN_FILE="$HONLADER_DATA/login-client.pat"
export NODE_PATH="$HONLADER_LOGIN_DIR/.next/node_modules:$HONLADER_LOGIN_DIR/apps/login/node_modules"

start_login
wait_for "Login V2" "curl -fsS 'http://127.0.0.1:${HONLADER_LOGIN_PORT}/ui/v2/login/healthy'" 60 0.5

echo "[supervisor] starting Console BFF on :${HONLADER_EXTERNAL_PORT}"
CONSOLE_BFF_ROOT="${CONSOLE_BFF_ROOT:-$ROOT/../HonLader-console-bff}"
CONSOLE_WEB_DIST="${CONSOLE_WEB_DIST:-$ROOT/../HonLader-console-web/dist}"
CONSOLE_BFF_BIN="${CONSOLE_BFF_BIN:-$CONSOLE_BFF_ROOT/bin/console-bff}"
if [[ ! -x "$CONSOLE_BFF_BIN" ]]; then
  ( cd "$CONSOLE_BFF_ROOT" && go build -o bin/console-bff ./cmd/server )
fi
[[ -f "$CONSOLE_WEB_DIST/current/index.html" ]] \
  || { echo "Console frontend release missing: $CONSOLE_WEB_DIST/current/index.html" >&2; exit 1; }

export CONSOLE_LISTEN_ADDR=":${HONLADER_EXTERNAL_PORT}"
export CONSOLE_ZITADEL_UPSTREAM="http://${HONLADER_DOMAIN}:${ZITADEL_PORT}"
export CONSOLE_CANONICAL_HOST="${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}"
export CONSOLE_OIDC_ISSUER="http://${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}"
export CONSOLE_REDIRECT_URI="${CONSOLE_OIDC_ISSUER}/ui/console/auth/callback"
export CONSOLE_POST_LOGOUT_REDIRECT_URI="${CONSOLE_OIDC_ISSUER}/ui/console/signedout"
export CONSOLE_STATIC_ROOT="$CONSOLE_WEB_DIST"
export CONSOLE_REDIS_ADDR="127.0.0.1:${HONLADER_REDIS_PORT}"
export CONSOLE_REDIS_KEY_PREFIX="${HONLADER_STACK:-honlader}-console:"
# Keep the least-privilege DSN role/password from secrets.env, adapt only the port.
# 保留 secrets.env 中的最小权限 DSN 账号密码，仅按其实际端口调整。
if [[ -n "${CONSOLE_POSTGRES_DSN:-}" ]]; then
  export CONSOLE_POSTGRES_DSN="$(printf '%s' "$CONSOLE_POSTGRES_DSN" \
    | sed -E "s#@127\.0\.0\.1:[0-9]+/#@127.0.0.1:${HONLADER_PG_PORT}/#")"
else
  export CONSOLE_POSTGRES_DSN="postgres://postgres:${ZITADEL_DATABASE_POSTGRES_ADMIN_PASSWORD}@127.0.0.1:${HONLADER_PG_PORT}/honlader_console?sslmode=disable"
fi

start_console_bff
wait_for "Console BFF" "curl -fsS 'http://${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}/api/v1/health'" 60 0.5

echo "[supervisor] HonLader stack ready: http://${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}/ui/console/"
echo "[supervisor] runtime root: $HONLADER_RUNTIME_ROOT"

# Supervise services forever; a crashed service is restarted, never kills the stack.
# 永久守护各服务；单个服务异常退出会自动重启，不会导致整栈退出。
declare -A RESTARTS
while true; do
  sleep 2
  for name in postgres redis zitadel login console-bff; do
    if ! service_alive "$name"; then
      count=$(( ${RESTARTS[$name]:-0} + 1 ))
      RESTARTS[$name]=$count
      echo "[supervisor] $name exited; restarting ($count)"
      case "$name" in
        postgres)    start_postgres ;;
        redis)       start_redis ;;
        zitadel)     start_zitadel ;;
        login)       start_login ;;
        console-bff) start_console_bff ;;
      esac
    fi
  done
done
