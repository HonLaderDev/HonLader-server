#!/usr/bin/env bash
# Reset the Console admin human password to ZITADEL_LOCAL_ADMIN_PASSWORD.
# 将 Console 管理员密码重置为 config/secrets.env 中的 ZITADEL_LOCAL_ADMIN_PASSWORD。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
set -a; source "$ROOT/config/defaults.env"; source "$ROOT/config/secrets.env"; set +a

PAT_FILE="$ROOT/data/admin.pat"
[[ -f "$PAT_FILE" ]] || { echo "missing $PAT_FILE; run bash scripts/bootstrap.sh and start.sh first" >&2; exit 1; }

BASE="http://${HONLADER_DOMAIN}:${HONLADER_EXTERNAL_PORT}"
USER_ID="$(su postgres -c "psql -d '$ZITADEL_DATABASE_POSTGRES_DATABASE' -tAc \
  \"SELECT id FROM projections.users14 WHERE username = 'zitadel-admin@zitadel.${HONLADER_DOMAIN}' LIMIT 1\"")"
[[ -n "$USER_ID" ]] || { echo "admin human user not found" >&2; exit 1; }

curl -fsS -X POST "${BASE}/management/v1/users/${USER_ID}/password" \
  -H "Authorization: Bearer $(cat "$PAT_FILE")" \
  -H 'Content-Type: application/json' \
  -d "{\"password\":\"${ZITADEL_LOCAL_ADMIN_PASSWORD}\",\"noChangeRequired\":true}" >/dev/null

echo "reset admin password for zitadel-admin@zitadel.${HONLADER_DOMAIN}"
