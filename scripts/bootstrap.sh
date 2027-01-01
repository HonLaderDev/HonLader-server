#!/usr/bin/env bash
# One-time bootstrap for a self-contained HonLader runtime instance.
# 一次性初始化自包含的 HonLader 运行实例。
# All config, data, logs and Login V2 assets live under HONLADER_RUNTIME_ROOT
# (default /root/workspace/orc/HonLader-server). No system service or /etc writes.
# 全部配置、数据、日志与 Login V2 资源都位于运行时目录，不依赖系统服务或 /etc。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HONLADER_ROOT="$ROOT"
# shellcheck disable=SC1091
source "$ROOT/scripts/common.sh"

for cmd in zitadel node psql redis-cli openssl tar runuser gcc; do
  command -v "$cmd" >/dev/null || { echo "missing command: $cmd" >&2; exit 1; }
done
[[ -x "$PGBIN/initdb" ]] || { echo "missing $PGBIN/initdb" >&2; exit 1; }

# Only build the memfd SysV shm shim when the kernel actually lacks SysVIPC.
# 仅当内核不支持 SysVIPC 时才编译 memfd 兼容层（产物仅在本仓库 vendor/）。
SHIM=""
if honlader_sysvipc_supported; then
  echo "SysVIPC supported; skipping memfd shim build"
else
  bash "$ROOT/scripts/build-shmem.sh"
  SHIM="$ROOT/vendor/libshmem_memfd.so"
fi

# /root is 0700 by default; the postgres OS user needs execute-only traversal.
# /root 默认 0700，postgres 系统用户需要穿越权限（仅 x，不开放列目录）。
chmod 711 /root
mkdir -p "$HONLADER_RUNTIME_ROOT"

# Unified config (non-secret) + separate secrets file / 统一配置与独立敏感文件
if [[ ! -f "$HONLADER_RUNTIME_ROOT/config.yaml" ]]; then
  cp "$ROOT/config/config.yaml.example" "$HONLADER_RUNTIME_ROOT/config.yaml"
  echo "created $HONLADER_RUNTIME_ROOT/config.yaml"
fi
if [[ ! -f "$HONLADER_RUNTIME_ROOT/secrets.env" ]]; then
  sed \
    -e "s/^ZITADEL_MASTERKEY=.*/ZITADEL_MASTERKEY=$(openssl rand -hex 16)/" \
    -e "s/^ZITADEL_SESSION_COOKIE_SECRET=.*/ZITADEL_SESSION_COOKIE_SECRET=$(openssl rand -hex 32)/" \
    "$ROOT/config/secrets.env.example" > "$HONLADER_RUNTIME_ROOT/secrets.env"
  chmod 600 "$HONLADER_RUNTIME_ROOT/secrets.env"
  echo "generated $HONLADER_RUNTIME_ROOT/secrets.env"
fi

honlader_load_env
mkdir -p "$HONLADER_DATA" "$HONLADER_RUN" "$HONLADER_LOGS" \
  "$HONLADER_REDIS_DATA" "$HONLADER_LOGIN_DIR"
chown postgres:postgres "$HONLADER_RUN"

# PostgreSQL cluster inside runtime data/ / 在运行时 data/ 内初始化 PostgreSQL 集群
if [[ ! -f "$HONLADER_PGDATA/PG_VERSION" ]]; then
  mkdir -p "$HONLADER_PGDATA"
  chown postgres:postgres "$HONLADER_PGDATA"
  if [[ -n "$SHIM" ]]; then
    runuser -u postgres -- env LD_PRELOAD="$SHIM" "$PGBIN/initdb" \
      -D "$HONLADER_PGDATA" -U postgres \
      --auth-local=trust --auth-host=trust --encoding=UTF8
  else
    runuser -u postgres -- "$PGBIN/initdb" \
      -D "$HONLADER_PGDATA" -U postgres \
      --auth-local=trust --auth-host=trust --encoding=UTF8
  fi
  echo "initialized PGDATA at $HONLADER_PGDATA"
fi

# System API user keypair for ZITADEL custom domains / System API RSA 密钥对
if [[ ! -f "$HONLADER_DATA/system-user-1.pem" ]]; then
  openssl genrsa -traditional -out "$HONLADER_DATA/system-user-1.pem" 2048
  chmod 600 "$HONLADER_DATA/system-user-1.pem"
  echo "generated $HONLADER_DATA/system-user-1.pem"
fi
if [[ ! -f "$HONLADER_DATA/system-user-1.pub" ]]; then
  openssl rsa -in "$HONLADER_DATA/system-user-1.pem" -pubout -out "$HONLADER_DATA/system-user-1.pub"
  echo "generated $HONLADER_DATA/system-user-1.pub"
fi

# Extract official Login V2 into runtime dir / 解压官方 Login V2 到运行时目录
if [[ ! -f "$HONLADER_LOGIN_DIR/server.mjs" ]]; then
  [[ -f "$ZITADEL_LOGIN_ARCHIVE" ]] || { echo "missing login archive: $ZITADEL_LOGIN_ARCHIVE" >&2; exit 1; }
  tar -xzf "$ZITADEL_LOGIN_ARCHIVE" -C "$HONLADER_LOGIN_DIR"
  # server.mjs resolves ./next-server.js and .next/ relative to its own directory.
  # Symlink .next (do not copy) so pnpm's relative symlinks inside .next/node_modules resolve.
  cp "$HONLADER_LOGIN_DIR/apps/login/next-server.js" "$HONLADER_LOGIN_DIR/next-server.js"
  ln -s apps/login/.next "$HONLADER_LOGIN_DIR/.next"
  echo "extracted Login V2 into $HONLADER_LOGIN_DIR"
fi

echo "bootstrap OK; start with: cd /root/workspace/orc && orc start"
