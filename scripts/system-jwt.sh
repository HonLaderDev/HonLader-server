#!/usr/bin/env bash
# Mint a short-lived self-signed RS256 JWT for the ZITADEL System API user.
# 为 ZITADEL System API 用户签发短期自签名 RS256 JWT。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HONLADER_ROOT="$ROOT"
# shellcheck disable=SC1091
source "$ROOT/scripts/common.sh"
honlader_load_env

KEY="${SYSTEM_USER_KEY:-$HONLADER_DATA/system-user-1.pem}"
USER_ID="${SYSTEM_USER_ID:-system-user-1}"
AUDIENCE="${SYSTEM_JWT_AUDIENCE:-http://${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}}"
TTL="${SYSTEM_JWT_TTL:-300}"

[[ -f "$KEY" ]] || { echo "missing $KEY; run bash scripts/bootstrap.sh" >&2; exit 1; }

b64url() { openssl base64 -A | tr '+/' '-_' | tr -d '='; }

now="$(date -u +%s)"
header="$(printf '{"alg":"RS256","typ":"JWT"}' | b64url)"
payload="$(printf '{"iss":"%s","sub":"%s","aud":"%s","iat":%s,"exp":%s}' \
  "$USER_ID" "$USER_ID" "$AUDIENCE" "$now" "$((now + TTL))" | b64url)"
sig="$(printf '%s.%s' "$header" "$payload" | openssl dgst -sha256 -sign "$KEY" | b64url)"

printf '%s.%s.%s\n' "$header" "$payload" "$sig"
