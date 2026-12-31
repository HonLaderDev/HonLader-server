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
export ZITADEL_FIRSTINSTANCE_ORG_HUMAN_PASSWORDCHANGEREQUIRED=false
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

exec process-compose up -f "$ROOT/config/process-compose.yaml" "$@"
