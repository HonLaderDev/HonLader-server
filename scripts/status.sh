#!/usr/bin/env bash
# Show process-compose state and HTTP health endpoints / 查看进程与 HTTP 健康状态。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HONLADER_ROOT="$ROOT"

# shellcheck disable=SC1091
set -a; source "$ROOT/config/defaults.env"
[[ -f "$ROOT/config/secrets.env" ]] && source "$ROOT/config/secrets.env"
set +a

PC_PORT_NUM=19880 process-compose list || true

echo "--- health ---"
for domain in "$HONLADER_DOMAIN" $HONLADER_EXTRA_DOMAINS; do
  if curl -fsSL "http://${domain}:${HONLADER_EXTERNAL_PORT}/.well-known/openid-configuration" \
    | python3 -c 'import sys,json; print("ZITADEL issuer:", json.load(sys.stdin)["issuer"])' 2>/dev/null; then
    :
  else
    echo "ZITADEL discovery via BFF ($domain): DOWN (run: bash scripts/add-domain.sh $domain)"
  fi
done

if curl -fsS "http://${HONLADER_DOMAIN}:${ZITADEL_PORT}/debug/ready" >/dev/null 2>&1; then
  echo "ZITADEL internal :${ZITADEL_PORT}: OK"
else
  echo "ZITADEL internal :${ZITADEL_PORT}: DOWN"
fi

if curl -fsS "http://${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}/api/v1/health" >/dev/null 2>&1; then
  echo "Console BFF :${HONLADER_EXTERNAL_PORT}: OK"
else
  echo "Console BFF :${HONLADER_EXTERNAL_PORT}: DOWN"
fi

if curl -fsS "http://${HONLADER_DOMAIN}:${HONLADER_LOGIN_PORT}/ui/v2/login/healthy" >/dev/null 2>&1; then
  echo "Login V2: OK"
else
  echo "Login V2: DOWN"
fi
