#!/usr/bin/env bash
# Cross-repo Console contract check: regenerate Go/TS clients and verify consistency.
# 跨仓库 Console 契约检查：重新生成 Go/TS 客户端并验证一致性。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BFF="${CONSOLE_BFF_ROOT:-$ROOT/../HonLader-console-bff}"
WEB="${CONSOLE_WEB_ROOT:-$ROOT/../HonLader-console-web}"

echo "==> BFF: bundle OpenAPI and regenerate Go server types"
(cd "$BFF" && bash scripts/gen.sh)
if ! git -C "$BFF" diff --exit-code -- internal/gen/api.gen.go; then
  echo "generated Go types are out of sync with the OpenAPI contract" >&2
  exit 1
fi

echo "==> Web: regenerate TypeScript client from the BFF bundle and verify build/tests"
(cd "$WEB" && npm run gen:api && npm run build && npm test)

echo "Console contract check OK"
