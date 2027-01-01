#!/usr/bin/env bash
# Main bash launcher for the HonLader local stack.
# Usage: bash scripts/start.sh [-D]   (-D runs process-compose detached)
# 主启动脚本；-D 表示后台常驻。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HONLADER_ROOT="$ROOT"

[[ -f "$ROOT/config/secrets.env" ]] || { echo "run bash scripts/bootstrap.sh first" >&2; exit 1; }
[[ -f "$ROOT/login/server.mjs" ]] || { echo "Login V2 missing; run bash scripts/bootstrap.sh" >&2; exit 1; }

# shellcheck disable=SC1091
set -a; source "$ROOT/config/defaults.env"; source "$ROOT/config/secrets.env"; set +a

for cmd in zitadel process-compose node psql redis-cli; do
  command -v "$cmd" >/dev/null || { echo "missing command: $cmd" >&2; exit 1; }
done
mkdir -p "$ROOT/data/logs"

# ZITADEL public endpoint and first-instance Login V2 wiring.
export ZITADEL_EXTERNALDOMAIN="$HONLADER_DOMAIN"
export ZITADEL_EXTERNALPORT="$HONLADER_EXTERNAL_PORT"
export ZITADEL_EXTERNALSECURE=false
export ZITADEL_FIRSTINSTANCE_LOGINCLIENTPATPATH="$ROOT/data/login-client.pat"
export ZITADEL_FIRSTINSTANCE_ORG_LOGINCLIENT_MACHINE_USERNAME=login-client
export ZITADEL_FIRSTINSTANCE_ORG_LOGINCLIENT_MACHINE_NAME="Automatically Initialized instance Login Client"
export ZITADEL_FIRSTINSTANCE_ORG_LOGINCLIENT_PAT_EXPIRATIONDATE="2099-12-31T23:59:59Z"
export ZITADEL_FIRSTINSTANCE_PATPATH="$ROOT/data/admin.pat"
export ZITADEL_FIRSTINSTANCE_ORG_MACHINE_MACHINE_USERNAME=admin-sa
export ZITADEL_FIRSTINSTANCE_ORG_MACHINE_MACHINE_NAME="Automatically Initialized IAM_OWNER"
export ZITADEL_FIRSTINSTANCE_ORG_MACHINE_PAT_EXPIRATIONDATE="2099-12-31T23:59:59Z"
export ZITADEL_FIRSTINSTANCE_ORG_HUMAN_PASSWORDCHANGEREQUIRED=false
export ZITADEL_FIRSTINSTANCE_ORG_HUMAN_PASSWORD="$ZITADEL_LOCAL_ADMIN_PASSWORD"
# System API user (above all instances), used for adding custom domains such as localhost.
export ZITADEL_SYSTEMAPIUSERS="{\"system-user-1\":{\"Path\":\"$ROOT/data/system-user-1.pub\"}}"
export ZITADEL_DEFAULTINSTANCE_FEATURES_LOGINV2_REQUIRED=true
export ZITADEL_DEFAULTINSTANCE_FEATURES_LOGINV2_BASEURI="$LOGIN_BASE_URI"
export ZITADEL_OIDC_DEFAULTLOGINURLV2="${LOGIN_BASE_URI}login?authRequest="
export ZITADEL_OIDC_DEFAULTLOGOUTURLV2="${LOGIN_BASE_URI}logout?post_logout_redirect="
export ZITADEL_SAML_DEFAULTLOGINURLV2="${LOGIN_BASE_URI}login?samlRequest="

# Login V2 (Next.js standalone) environment.
export PORT="$HONLADER_LOGIN_PORT"
export HOSTNAME=0.0.0.0
export ZITADEL_API_URL="$LOGIN_API_URL"
export ZITADEL_SERVICE_USER_TOKEN_FILE="$ROOT/data/login-client.pat"
export NODE_PATH="$ROOT/login/.next/node_modules:$ROOT/login/apps/login/node_modules"

# process-compose API port must not collide with the public Console BFF entrypoint.
export PC_PORT_NUM=19880

# HonLader Console BFF: public entrypoint, internal ZITADEL upstream and static release.
CONSOLE_BFF_ROOT="${CONSOLE_BFF_ROOT:-$ROOT/../HonLader-console-bff}"
CONSOLE_WEB_DIST="${CONSOLE_WEB_DIST:-$ROOT/../HonLader-console-web/dist}"
export CONSOLE_BFF_ROOT CONSOLE_BFF_BIN="${CONSOLE_BFF_BIN:-$CONSOLE_BFF_ROOT/bin/console-bff}"
[[ -x "$CONSOLE_BFF_BIN" ]] || { echo "Console BFF binary missing: $CONSOLE_BFF_BIN (run: cd '$CONSOLE_BFF_ROOT' && go build -o bin/console-bff ./cmd/server)" >&2; exit 1; }
[[ -f "$CONSOLE_WEB_DIST/current/index.html" ]] || { echo "Console frontend release missing: $CONSOLE_WEB_DIST/current/index.html (run: cd '$ROOT/../HonLader-console-web' && bash scripts/release.sh)" >&2; exit 1; }

export CONSOLE_LISTEN_ADDR=":${HONLADER_EXTERNAL_PORT}"
export CONSOLE_ZITADEL_UPSTREAM="http://${HONLADER_DOMAIN}:${ZITADEL_PORT}"
export CONSOLE_CANONICAL_HOST="${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}"
export CONSOLE_OIDC_ISSUER="http://${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}"
export CONSOLE_REDIRECT_URI="${CONSOLE_OIDC_ISSUER}/ui/console/auth/callback"
export CONSOLE_POST_LOGOUT_REDIRECT_URI="${CONSOLE_OIDC_ISSUER}/ui/console/signedout"
export CONSOLE_STATIC_ROOT="$CONSOLE_WEB_DIST"
export CONSOLE_REDIS_ADDR="${CONSOLE_REDIS_ADDR:-127.0.0.1:6379}"

exec process-compose up -f "$ROOT/config/process-compose.yaml" "$@"
