#!/usr/bin/env bash
set -euo pipefail
dir="$(cd "$(dirname "$0")" && pwd)"
root="${1:-$dir/../../umami}"
if [[ ! -d "$root" ]]; then
  git clone --depth 1 --branch v3.6.0 https://github.com/umami-software/umami.git "$root"
fi
cd "$root"
test "$(git rev-parse HEAD)" = 5144ae1138a2d43e56389ce7f052315bcdac2579
if [[ ! -x node_modules/.bin/prisma ]]; then
  pnpm install --frozen-lockfile
fi
DATABASE_URL=postgresql://localhost/umami node_modules/.bin/prisma generate
node_modules/.bin/esbuild --sourcefile=honlader-node.mjs --alias:hl-control="$dir/control.mjs" --bundle --platform=node --packages=external --format=esm --tsconfig=tsconfig.json --outfile=honlader-node.next.mjs < "$dir/umami.mjs"
mv honlader-node.next.mjs honlader-node.mjs
