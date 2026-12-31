#!/usr/bin/env bash
# One-time local bootstrap: system services, databases, secrets, Login V2 archive.
# 一次性本地初始化：系统服务、数据库、密钥、Login V2 解压。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HONLADER_ROOT="$ROOT"

# shellcheck disable=SC1091
source "$ROOT/config/defaults.env"

for cmd in zitadel process-compose node psql redis-cli openssl tar; do
  command -v "$cmd" >/dev/null || { echo "missing command: $cmd" >&2; exit 1; }
done

mkdir -p "$ROOT/data/logs" "$ROOT/login"

# Android kernels disable CONFIG_SYSVIPC and /dev/ashmem ioctls; PostgreSQL needs
# shmget() for its data-directory interlock. Build and preload a memfd-based shim.
bash "$ROOT/scripts/build-shmem.sh"
mkdir -p /dev/shm

# Start PostgreSQL / Redis via SysV init (no systemd required).
# Fresh apt installs may have no cluster yet; create the default 17/main cluster.
if ! pg_lsclusters 2>/dev/null | grep -q '^17 '; then
  LD_PRELOAD=/usr/local/lib/libshmem_memfd.so pg_createcluster 17 main
fi
mkdir -p /etc/postgresql/17/main/conf.d
printf "LD_PRELOAD='/usr/local/lib/libshmem_memfd.so'\n" > /etc/postgresql/17/main/environment
printf 'dynamic_shared_memory_type = mmap\n' > /etc/postgresql/17/main/conf.d/99-honlader.conf
pg_isready -h "$ZITADEL_DATABASE_POSTGRES_HOST" -p "$ZITADEL_DATABASE_POSTGRES_PORT" >/dev/null 2>&1 \
  || service postgresql start
redis-cli ping >/dev/null 2>&1 || service redis-server start

# Generate local secrets from the tracked template.
if [[ ! -f "$ROOT/config/secrets.env" ]]; then
  sed \
    -e "s/^ZITADEL_MASTERKEY=.*/ZITADEL_MASTERKEY=$(openssl rand -hex 16)/" \
    -e "s/^ZITADEL_SESSION_COOKIE_SECRET=.*/ZITADEL_SESSION_COOKIE_SECRET=$(openssl rand -hex 32)/" \
    "$ROOT/config/secrets.env.example" > "$ROOT/config/secrets.env"
  chmod 600 "$ROOT/config/secrets.env"
  echo "generated config/secrets.env"
fi

# System API user keypair: ZITADEL v4 System API is authenticated with a
# self-signed RS256 JWT, not a PAT. Only the public key is given to ZITADEL.
if [[ ! -f "$ROOT/data/system-user-1.pem" ]]; then
  openssl genrsa -traditional -out "$ROOT/data/system-user-1.pem" 2048
  chmod 600 "$ROOT/data/system-user-1.pem"
  echo "generated data/system-user-1.pem"
fi
if [[ ! -f "$ROOT/data/system-user-1.pub" ]]; then
  openssl rsa -in "$ROOT/data/system-user-1.pem" -pubout -out "$ROOT/data/system-user-1.pub"
  echo "generated data/system-user-1.pub"
fi

# shellcheck disable=SC1091
set -a; source "$ROOT/config/secrets.env"; set +a

su postgres -c "psql -v ON_ERROR_STOP=1 -c \"ALTER USER postgres WITH PASSWORD '${ZITADEL_DATABASE_POSTGRES_ADMIN_PASSWORD}';\""

for db in "$ZITADEL_DATABASE_POSTGRES_DATABASE" honlader_app; do
  if ! su postgres -c "psql -tAc \"SELECT 1 FROM pg_database WHERE datname='${db}'\"" | grep -q 1; then
    su postgres -c "createdb '${db}'"
    echo "created database: $db"
  fi
done

if [[ ! -f "$ROOT/login/server.mjs" ]]; then
  [[ -f "$ZITADEL_LOGIN_ARCHIVE" ]] || { echo "missing login archive: $ZITADEL_LOGIN_ARCHIVE" >&2; exit 1; }
  tar -xzf "$ZITADEL_LOGIN_ARCHIVE" -C "$ROOT/login"
  # server.mjs resolves ./next-server.js and .next/ relative to its own directory.
  # Symlink .next (do not copy) so pnpm's relative symlinks inside .next/node_modules resolve.
  cp "$ROOT/login/apps/login/next-server.js" "$ROOT/login/next-server.js"
  ln -s apps/login/.next "$ROOT/login/.next"
  echo "extracted Login V2 into $ROOT/login"
fi

echo "bootstrap OK; start with: bash scripts/start.sh"
