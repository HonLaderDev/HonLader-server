#!/usr/bin/env bash
# Probe whether the kernel supports SysV shared memory (shmget).
# 检测内核是否支持 SysV 共享内存（shmget）。
# Exit 0 = supported (no shim needed); exit 1 = unsupported (build memfd shim).
# 退出码 0 = 支持（无需兼容库）；退出码 1 = 不支持（需要构建 memfd 兼容库）。
set -euo pipefail

python3 - <<'PY'
import ctypes
import sys

libc = ctypes.CDLL(None, use_errno=True)
shmget = libc.shmget
shmget.argtypes = [ctypes.c_int, ctypes.c_size_t, ctypes.c_int]
shmget.restype = ctypes.c_int
shmctl = libc.shmctl
shmctl.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
shmctl.restype = ctypes.c_int

IPC_PRIVATE = 0
IPC_CREAT = 0o1000
IPC_RMID = 0

shmid = shmget(IPC_PRIVATE, 4096, IPC_CREAT | 0o600)
if shmid == -1:
    sys.exit(1)
shmctl(shmid, IPC_RMID, None)
PY
