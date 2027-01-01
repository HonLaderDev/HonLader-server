#!/usr/bin/env bash
# Unified launcher for the HonLader local stack.
# 统一启动 HonLader 本地全栈。
# Starts PostgreSQL, Redis, ZITADEL, Login V2 and Console BFF as one process tree,
# managed by orckit as a single process (/root/workspace/orc/orckit.yaml).
# 把 PostgreSQL、Redis、ZITADEL、Login V2、Console BFF 作为同一进程树启动，
# 由 orckit 作为单个进程统一管理。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HONLADER_ROOT="$ROOT"
# shellcheck disable=SC1091
source "$ROOT/scripts/common.sh"

[[ -f "$HONLADER_RUNTIME_ROOT/config/secrets.env" ]] \
  || { echo "run bash scripts/bootstrap.sh first" >&2; exit 1; }
honlader_load_env

for cmd in zitadel node psql redis-cli redis-server openssl setpriv curl; do
  command -v "$cmd" >/dev/null || { echo "missing command: $cmd" >&2; exit 1; }
done
[[ -f "$HONLADER_PGDATA/PG_VERSION" ]] \
  || { echo "PGDATA missing: $HONLADER_PGDATA (run bash scripts/bootstrap.sh)" >&2; exit 1; }
[[ -f "$HONLADER_LOGIN_DIR/server.mjs" ]] \
  || { echo "Login V2 missing: $HONLADER_LOGIN_DIR (run bash scripts/bootstrap.sh)" >&2; exit 1; }

mkdir -p "$HONLADER_RUN" "$HONLADER_LOGS" "$HONLADER_REDIS_DATA"
chown postgres:postgres "$HONLADER_RUN"
echo "$$" > "$HONLADER_RUN/launcher.pid"

SHIM="$ROOT/vendor/libshmem_memfd.so"
[[ -f "$SHIM" ]] || bash "$ROOT/scripts/build-shmem.sh"

PIDS=()
cleanup() {
  local code=$?
  trap - EXIT TERM INT HUP
  local i pid
  for ((i = ${#PIDS[@]} - 1; i >= 0; i--)); do
    kill -TERM "${PIDS[$i]}" 2>/dev/null || true
  done
  for pid in "${PIDS[@]}"; do
    for _ in {1..30}; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.2
    done
    kill -KILL "$pid" 2>/dev/null || true
  done
  rm -f "$HONLADER_RUN/launcher.pid"
  exit "$code"
}
trap cleanup EXIT TERM INT HUP

wait_for() {
  local label="$1" cmd="$2" attempts="$3" delay="$4"
  local i
  for ((i = 0; i < attempts; i++)); do
    if eval "$cmd" >/dev/null 2>&1; then
      return 0
    fi
    sleep "$delay"
  done
  echo "timed out waiting for $label" >&2
  return 1
}

echo "==> starting PostgreSQL on 127.0.0.1:${HONLADER_PG_PORT} (${HONLADER_PGDATA})"
# setpriv execs in place so the tracked PID is postgres itself.
setpriv --reuid=postgres --regid=postgres --clear-groups \
  env LD_PRELOAD="$SHIM" "$PGBIN/postgres" \
  -D "$HONLADER_PGDATA" \
  -p "$HONLADER_PG_PORT" \
  -k "$HONLADER_RUN" \
  -c listen_addresses=127.0.0.1 \
  -c dynamic_shared_memory_type=mmap \
  -c unix_socket_directories="$HONLADER_RUN" \
  >> "$HONLADER_LOGS/postgres.log" 2>&1 &
PIDS+=($!)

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
    echo "created database: $db"
  fi
done
honlader_psql -d postgres -v ON_ERROR_STOP=1 \
  -c "GRANT ALL ON DATABASE \"${ZITADEL_DATABASE_POSTGRES_DATABASE}\" TO zitadel;"

echo "==> starting Redis on 127.0.0.1:${HONLADER_REDIS_PORT} (${HONLADER_REDIS_DATA})"
redis-server \
  --bind 127.0.0.1 \
  --port "$HONLADER_REDIS_PORT" \
  --dir "$HONLADER_REDIS_DATA" \
  --dbfilename dump.rdb \
  --pidfile "$HONLADER_RUN/redis.pid" \
  --logfile "$HONLADER_LOGS/redis.log" \
  --daemonize no --save 900 1 --appendonly no &
PIDS+=($!)
wait_for "Redis" "redis-cli -p '$HONLADER_REDIS_PORT' ping | grep -q PONG" 40 0.25

echo "==> starting ZITADEL on ${HONLADER_DOMAIN}:${ZITADEL_PORT}"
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

( cd "$HONLADER_RUNTIME_ROOT" && exec zitadel start-from-init --masterkeyFromEnv --tlsMode disabled --init-projections ) \
  >> "$HONLADER_LOGS/zitadel.log" 2>&1 &
PIDS+=($!)
wait_for "ZITADEL" "curl -fsS 'http://${HONLADER_DOMAIN}:${ZITADEL_PORT}/debug/ready'" 240 1

echo "==> starting Login V2 on 0.0.0.0:${HONLADER_LOGIN_PORT}"
export PORT="$HONLADER_LOGIN_PORT"
export HOSTNAME=0.0.0.0
export ZITADEL_API_URL="$LOGIN_API_URL"
export ZITADEL_SERVICE_USER_TOKEN_FILE="$HONLADER_DATA/login-client.pat"
export NODE_PATH="$HONLADER_LOGIN_DIR/.next/node_modules:$HONLADER_LOGIN_DIR/apps/login/node_modules"

( cd "$HONLADER_LOGIN_DIR" && sh ./entrypoint.sh node server.mjs ) \
  >> "$HONLADER_LOGS/login.log" 2>&1 &
PIDS+=($!)
wait_for "Login V2" "curl -fsS 'http://127.0.0.1:${HONLADER_LOGIN_PORT}/ui/v2/login/healthy'" 60 0.5

echo "==> starting Console BFF on :${HONLADER_EXTERNAL_PORT}"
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

( cd "$CONSOLE_BFF_ROOT" && exec "$CONSOLE_BFF_BIN" ) \
  >> "$HONLADER_LOGS/console-bff.log" 2>&1 &
PIDS+=($!)
wait_for "Console BFF" "curl -fsS 'http://${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}/api/v1/health'" 60 0.5

echo "HonLader stack ready: http://${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}/ui/console/"
echo "Runtime root: $HONLADER_RUNTIME_ROOT"

# Stay alive until orckit terminates the process group or a child exits.
# 保持前台运行，直到 orckit 终止进程组或任一子进程退出。
set +e
wait -n "${PIDS[@]}"
status=$?
set -e
echo "a HonLader process exited (status $status); shutting down the stack" >&2
exit 1
