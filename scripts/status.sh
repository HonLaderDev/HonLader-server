#!/usr/bin/env bash
# Show health endpoints for this HonLader runtime instance.
# 查看本 HonLader 运行实例的健康状态。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HONLADER_ROOT="$ROOT"
# shellcheck disable=SC1091
source "$ROOT/scripts/common.sh"
honlader_load_env

echo "runtime root: $HONLADER_RUNTIME_ROOT"
echo "postgres 127.0.0.1:${HONLADER_PG_PORT}: $(honlader_psql -d postgres -tAc 'SELECT 1' 2>/dev/null || echo DOWN)"
echo "redis 127.0.0.1:${HONLADER_REDIS_PORT}: $(redis-cli -p "$HONLADER_REDIS_PORT" ping 2>/dev/null || echo DOWN)"

for domain in "$HONLADER_DOMAIN" $HONLADER_EXTRA_DOMAINS; do
  if curl -fsSL "http://${domain}:${HONLADER_EXTERNAL_PORT}/.well-known/openid-configuration" \
    | python3 -c 'import sys,json; print("ZITADEL discovery via BFF (" + sys.argv[1] + "):", json.load(sys.stdin)["issuer"])' "$domain" 2>/dev/null; then
    :
  else
    echo "ZITADEL discovery via BFF ($domain): DOWN (run: bash scripts/add-domain.sh $domain)"
  fi
done

echo "ZITADEL internal :${ZITADEL_PORT}: $(curl -fsS "http://${HONLADER_DOMAIN}:${ZITADEL_PORT}/debug/ready" >/dev/null 2>&1 && echo OK || echo DOWN)"
echo "Console BFF :${HONLADER_EXTERNAL_PORT}: $(curl -fsS "http://${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}/api/v1/health" >/dev/null 2>&1 && echo OK || echo DOWN)"
echo "Login V2 :${HONLADER_LOGIN_PORT}: $(curl -fsS "http://${HONLADER_DOMAIN}:${HONLADER_LOGIN_PORT}/ui/v2/login/healthy" >/dev/null 2>&1 && echo OK || echo DOWN)"
