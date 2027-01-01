#!/usr/bin/env bash
# Build the memfd-based SysV shm shim needed by PostgreSQL on Android kernels.
# 编译 memfd 版 SysV 共享内存兼容层（用于无 CONFIG_SYSVIPC 的 Android 内核）。
# Output stays inside the repo vendor/ directory; no writes to /usr/local/lib.
# 产物保存在仓库 vendor/ 目录，不写入系统目录。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/vendor/libshmem_memfd.so"

gcc -shared -fPIC -O2 -D_GNU_SOURCE \
  "$ROOT/vendor/libshmem_memfd.c" -o "$OUT" -lpthread

echo "built $OUT"
