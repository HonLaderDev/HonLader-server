#!/usr/bin/env bash
# Add an extra custom domain to the current ZITADEL instance via the System API.
# 通过 System API 给当前实例追加自定义域名（例如 localhost），与 127.0.0.1 同时生效。
# Usage: bash scripts/add-domain.sh [domain]   (default: localhost)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DOMAIN="${1:-localhost}"

# shellcheck disable=SC1091
set -a; source "$ROOT/config/defaults.env"; source "$ROOT/config/secrets.env"; set +a

for cmd in psql curl openssl; do
  command -v "$cmd" >/dev/null || { echo "missing command: $cmd" >&2; exit 1; }
done

BASE="http://${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}"
INSTANCE_ID="$(su postgres -c "psql -d '$ZITADEL_DATABASE_POSTGRES_DATABASE' -tAc 'SELECT id FROM projections.instances LIMIT 1'")"
[[ -n "$INSTANCE_ID" ]] || { echo "instance not found in projections.instances" >&2; exit 1; }

JWT="$(bash "$ROOT/scripts/system-jwt.sh")"

body="$(curl -sS -w '\n%{http_code}' -X POST \
  "${BASE}/zitadel.instance.v2.InstanceService/AddCustomDomain" \
  -H "Authorization: Bearer $JWT" \
  -H 'Connect-Protocol-Version: 1' \
  -H 'Content-Type: application/json' \
  -d "{\"instanceId\":\"$INSTANCE_ID\",\"customDomain\":\"$DOMAIN\"}")"

code="$(printf '%s' "$body" | tail -n1)"
payload="$(printf '%s' "$body" | sed '$d')"

if [[ "$code" == "200" ]]; then
  echo "added domain '$DOMAIN' to instance $INSTANCE_ID"
elif printf '%s' "$payload" | grep -q '"code":"already_exists"'; then
  echo "domain '$DOMAIN' already exists on instance $INSTANCE_ID"
else
  echo "AddCustomDomain failed (HTTP $code): $payload" >&2
  exit 1
fi
