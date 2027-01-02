#!/usr/bin/env python3
"""HonLader-server 统一启动器 / Unified launcher for HonLader-server.

一个 Python 文件管理全部服务：PostgreSQL、Redis、ZITADEL、HonLader-login、Console BFF。
自动初始化数据目录、按需构建 SysVIPC 兼容库、统一输出带服务名前缀的日志、守护进程。

Usage / 用法:
    python3 honlader_server.py <数据目录>                 # 初始化（如需要）并启动全栈
    python3 honlader_server.py <数据目录> --bootstrap-only # 仅初始化
    python3 honlader_server.py [数据目录] --status         # 查看健康状态（可自动探测）
    python3 honlader_server.py <数据目录> --reset-admin-password
    python3 honlader_server.py [数据目录] --restart         # 原地重启运行中的服务（等同重新执行原参数）
    python3 honlader_server.py [数据目录] --stop            # 停止运行中的服务

数据目录内容 / Data directory layout:
    config.yaml      非敏感统一配置（中文注释）
    secrets.env      敏感配置（chmod 600）
    data/pg/         PostgreSQL 数据
    data/redis/      Redis 数据
    data/run/        pid 与 unix socket
    data/logs/       各服务日志
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import glob
import http.client
import ipaddress
import json
import os
import platform
import re
import secrets as pysecrets
import shlex
import shutil
import signal
import socket
import ssl
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

REPO = Path(__file__).resolve().parent

# config.yaml 字段 -> 内部键名 / config.yaml key -> internal key
CONFIG_KEYS = {
    "stack.name": "HONLADER_STACK",
    "roles.umami": "HONLADER_ROLE_UMAMI",
    "analytics.center_ip": "HL_ANALYTICS_CENTER_IP",
    "analytics.collector_port": "HL_COLLECTOR_PORT",
    "analytics.port": "HL_UMAMI_PORT",
    "analytics.root": "HL_UMAMI_ROOT",
    "analytics.node_id": "HL_NODE_ID",
    "analytics.name": "HL_NODE_NAME",
    "analytics.sites": "HL_SITES",
    "roles.postgres": "HONLADER_ROLE_POSTGRES",
    "roles.redis": "HONLADER_ROLE_REDIS",
    "roles.zitadel": "HONLADER_ROLE_ZITADEL",
    "roles.login": "HONLADER_ROLE_LOGIN",
    "roles.console_bff": "HONLADER_ROLE_CONSOLE_BFF",
    "roles.account_bff": "HONLADER_ROLE_ACCOUNT_BFF",
    "roles.account_web": "HONLADER_ROLE_ACCOUNT_WEB",
    "roles.ops": "HONLADER_ROLE_OPS",
    "roles.mcp": "HONLADER_ROLE_MCP",
    "roles.proxy": "HONLADER_ROLE_PROXY",
    "roles.web": "HONLADER_ROLE_WEB",
    "endpoints.postgres_host": "HONLADER_PG_HOST",
    "endpoints.postgres_port": "HONLADER_PG_PORT_REMOTE",
    "endpoints.redis_host": "HONLADER_REDIS_HOST",
    "endpoints.redis_port": "HONLADER_REDIS_PORT_REMOTE",
    "endpoints.zitadel_api_url": "HONLADER_ZITADEL_API_URL",
    "endpoints.zitadel_external_url": "HONLADER_ZITADEL_EXTERNAL_URL",
    "endpoints.login_base_uri": "HONLADER_LOGIN_BASE_URI",
    "endpoints.console_bff_url": "HONLADER_CONSOLE_BFF_URL",
    "endpoints.account_mcp_origin": "ACCOUNT_MCP_ORIGIN",
    "endpoints.account_bff_url": "HONLADER_ACCOUNT_BFF_URL",
    "endpoints.mcp_url": "HONLADER_MCP_URL",
    "network.domain": "HONLADER_DOMAIN",
    "network.external_scheme": "HONLADER_EXTERNAL_SCHEME",
    "network.external_port": "HONLADER_EXTERNAL_PORT",
    "network.console_bff_port": "HONLADER_CONSOLE_BFF_PORT",
    "network.account_bff_port": "HONLADER_ACCOUNT_BFF_PORT",
    "network.zitadel_port": "ZITADEL_PORT",
    "network.login_port": "HONLADER_LOGIN_PORT",
    "network.postgres_port": "HONLADER_PG_PORT",
    "network.redis_port": "HONLADER_REDIS_PORT",
    "network.extra_domains": "HONLADER_EXTRA_DOMAINS",
    "network.local_bind": "HONLADER_LOCAL_BIND",
    "network.ops_port": "HONLADER_OPS_PORT",
    "network.mcp_host": "HONLADER_MCP_HOST",
    "network.mcp_port": "HONLADER_MCP_PORT",
    "paths.console_bff_root": "CONSOLE_BFF_ROOT",
    "paths.console_web_dist": "CONSOLE_WEB_DIST",
    "paths.account_bff_root": "ACCOUNT_BFF_ROOT",
    "paths.account_web_dist": "ACCOUNT_WEB_DIST",
    "paths.account_config": "ACCOUNT_CONFIG_FILE",
    "paths.login_dist": "HONLADER_LOGIN_DIST",
    "paths.mcp_root": "HONLADER_MCP_ROOT",
    "paths.caddy_binary": "HONLADER_CADDY_BINARY",
    "mcp.public_url": "CONSOLE_MCP_PUBLIC_URL",
    "mcp.allowed_origins": "CONSOLE_MCP_ALLOWED_ORIGINS",
    "mcp.authorization_issuer": "HONLADER_MCP_AUTHORIZATION_ISSUER",
    "mcp.service_identity_ref": "HONLADER_MCP_SERVICE_IDENTITY_REF",
    "web.url": "HONLADER_WEB_URL",
    "web.api_base_url": "HONLADER_WEB_API_BASE_URL",
    "web.origins": "HONLADER_WEB_ORIGINS",
    "web.cookie_samesite": "HONLADER_WEB_COOKIE_SAMESITE",
    "brand.name": "HONLADER_BRAND_NAME",
    "brand.admin_username": "HONLADER_BRAND_ADMIN_USERNAME",
    "brand.admin_firstname": "HONLADER_BRAND_ADMIN_FIRSTNAME",
    "brand.admin_lastname": "HONLADER_BRAND_ADMIN_LASTNAME",
    "brand.primary_color": "HONLADER_BRAND_PRIMARY_COLOR",
    "brand.primary_color_dark": "HONLADER_BRAND_PRIMARY_COLOR_DARK",
    "brand.disable_watermark": "HONLADER_BRAND_DISABLE_WATERMARK",
    "brand.hide_login_name_suffix": "HONLADER_BRAND_HIDE_LOGIN_NAME_SUFFIX",
    "brand.logo": "HONLADER_BRAND_LOGO",
    "brand.icon": "HONLADER_BRAND_ICON",
    "postgres.database": "ZITADEL_DATABASE_POSTGRES_DATABASE",
    "postgres.admin_user": "ZITADEL_DATABASE_POSTGRES_ADMIN_USERNAME",
    "postgres.user": "ZITADEL_DATABASE_POSTGRES_USER_USERNAME",
}

CONFIG_TEMPLATE = """# ============================================================
# HonLader-server 统一配置入口（非敏感内容）
# 敏感信息（密钥、密码、PAT、client_secret）放在同目录 secrets.env（chmod 600）。
# 修改后重启生效：python3 honlader_server.py <数据目录>
# ============================================================

# 实例标识：多实例并存时用于区分 Redis 键前缀等
stack:
  name: main

# 本机承担的角色：true=本机运行该服务，false=不启动、连接 endpoints 中的远端地址
# 拆分部署示例：A 机只开 zitadel；B 机开 postgres+redis；C 机开 login；D 机开 console_bff
roles:
  umami: false             # 每台主机一个实例，详见 analytics/README.md
  postgres: true            # 本机 PostgreSQL
  redis: true               # 本机 Redis
  zitadel: true             # 本机 ZITADEL
  login: true               # 本机 HonLader-login
  console_bff: true         # 本机 Console BFF
  account_bff: true        # 账号中心 API 和 OIDC 回调
  account_web: true        # 由统一入口直接托管账号中心前端
  ops: false                # 本机受控运维组件（仅回环地址，供 MCP 运维工具调度）
  mcp: false                # 本机托管远程 MCP 进程（仅 MCP 节点可单独开启）
  proxy: true               # 本机 Caddy 统一入口（所有 HTTP 服务通过一个端口对外）
  web: false                # 本机独立托管 Console Web 静态站点（需同时开启 proxy）

# 统计节点可选配置，详见 analytics/README.md
analytics:
  node_id: local           # 跨主机配对前改成唯一 ID
  name:                    # 控制台显示名称
  port: 3100               # Umami 仅监听回环地址
  sites:                   # 留空自动推导内置站点，纯业务节点填 none
  collector_port:          # 同机第二套入口填主节点端口，保持该入口 umami 关闭
  center_ip:               # 只在 HTTPS 统计节点上填直连中心 IP，默认不开放管理接口

# 远端地址：对应角色设为 false 时必须填写（各设备使用同一份 config.yaml 与 secrets.env）
endpoints:
  postgres_host:            # 远端 PostgreSQL 主机，例 10.0.0.2
  postgres_port:            # 远端 PostgreSQL 端口，留空同 network.postgres_port
  redis_host:               # 远端 Redis 主机，例 10.0.0.2
  redis_port:               # 远端 Redis 端口，留空同 network.redis_port
  zitadel_api_url:          # ZITADEL 内网 API，例 http://10.0.0.1:8081
  zitadel_external_url:     # ZITADEL 对外 issuer，例 http://10.0.0.1:8080
  login_base_uri:           # HonLader-login 基地址，例 http://10.0.0.3:3000/ui/v2/login/
  console_bff_url:          # Console BFF 对外地址，例 http://10.0.0.4:8080
  account_mcp_origin:       # 异机部署时指向 Console BFF 的内部 HTTPS 源站，同机自动配置
  account_bff_url:          # 异机部署时的账号中心内网地址
  mcp_url:                  # 远程 MCP 上游地址，例 http://10.0.0.5:9092（仅 proxy 分机转发 /mcp 时需要）

# 网络与端口：同机启动多个实例时，每个实例必须使用不同端口
# roles.proxy: true 时只有 external_port 对外，其余 HTTP 服务全部绑定 local_bind
network:
  domain: localhost              # 主域名（ZITADEL ExternalDomain / OIDC issuer）
  external_scheme: http          # 对外协议：本地 http；公网 https（自动申请证书，本机用 tls internal）
  external_port: 8080           # 统一对外入口端口（OIDC issuer 端口；公网 https 可用 443）
  console_bff_port: 8082        # Console BFF 内部端口（留空且 proxy: false 时同 external_port）
  account_bff_port: 8083        # 账号中心独立端口
  zitadel_port: 8081            # ZITADEL 内部端口，仅本机访问
  login_port: 3000              # HonLader-login 内部端口，仅本机访问
  postgres_port: 5432           # 本实例 PostgreSQL 端口
  redis_port: 6379              # 本实例 Redis 端口
  extra_domains: [127.0.0.1]    # 额外绑定域名，启动时通过 System API 自动注册，可写多个
  local_bind: 127.0.0.1         # 本机所有内部服务监听地址（仅内部通信）
  ops_port: 9091               # 受控运维组件内部端口（仅回环地址，不对外代理）
  mcp_host: 127.0.0.1          # 远程 MCP 内部监听地址（仅内部通信）
  mcp_port: 9092               # 远程 MCP 内部端口，由反代转发 /mcp

# 路径：留空则自动按启动器所在仓库的兄弟目录推导
paths:
  console_bff_root:             # Console BFF 源码目录，默认 ../HonLader-console-bff
  console_web_dist:             # 前端原子发布目录，默认 ../HonLader-console-web/dist
  account_bff_root:            # 默认 ../HonLader-account-bff
  account_web_dist:            # 默认 ../HonLader-account-web/dist
  account_config:              # 默认运行目录 data/account-keys/account.json
  login_dist:                   # 默认 ../HonLader-login/dist，使用 current 发布版
  mcp_root:                     # 远程 MCP 源码目录，默认 ../HonLader-mcp
  caddy_binary:                 # Caddy 可执行文件路径，默认使用系统 PATH 中的 caddy（缺失时自动安装到 /usr/local/bin）

# 远程 MCP：仅 roles.mcp: true 时生效；留空按 <issuer>/mcp 推导并统一走 Caddy 代理
mcp:
  public_url:                   # 例 https://mcp.example.com/mcp，同时用于远程 MCP 与使用指南展示地址
  allowed_origins:              # 逗号分隔的浏览器 Origin 白名单
  authorization_issuer:         # 授权服务 issuer，默认使用 network.domain + external_port
  service_identity_ref:         # 服务身份凭据引用说明；真实密钥只放 secrets.env

# 独立 Web：web.url 留空表示 Web 由 BFF 同源托管；填写后 Web 与 BFF 分离，浏览器跨域调用 BFF
# 跨设备部署示例：A 机 proxy+console_bff+mcp（8080），B 机 web+login（3001）
web:
  url:                          # 独立 Web 对外地址，例 http://localhost:3001
  api_base_url:                 # 浏览器调用 BFF 的地址，例 http://localhost:8080；留空同 BFF 对外地址
  origins:                      # 允许跨域访问 BFF 的 Origin 白名单，逗号分隔；留空由 web.url 推导
  cookie_samesite: lax          # lax / none；跨站 HTTPS 需 none（自动开启 Secure Cookie）

# 品牌化：实例名/默认组织名、初始管理员、登录页配色与 Logo（首次初始化生效）
brand:
  name: HonLader                # 实例名与默认组织名，决定组织域名 <slug>.<domain> 与管理员邮箱后缀
  admin_username: admin         # 初始管理员用户名，完整账号 <admin_username>@<slug>.<domain>
  admin_firstname: HonLader     # 管理员名
  admin_lastname: Admin         # 管理员姓
  primary_color: "#5469d4"      # 登录页主色（浅色）
  primary_color_dark: "#2073c4" # 登录页主色（深色）
  disable_watermark: true       # 关闭登录页 ZITADEL 水印（控制台水印默认开启，由 Console /instance/ui 控制）
  hide_login_name_suffix: true  # 隐藏登录名中的组织域名后缀
  logo:                         # 登录页 Logo 图片路径，留空则使用仓库 image.jpg
  icon:                         # 登录页图标/favicon 路径，留空则不上传

# PostgreSQL：数据固定存放在 <数据目录>/data/pg，账号密码见 secrets.env
postgres:
  database: zitadel             # ZITADEL 主数据库名
  admin_user: postgres          # 管理员用户名（密码见 secrets.env）
  user: zitadel                 # ZITADEL 运行时用户名（密码见 secrets.env）
"""

SECRETS_TEMPLATE = """# ============================================================
# HonLader-server 敏感配置（仅服务端，chmod 600，禁止提交 Git）
# 非敏感配置在同级目录 config.yaml
# ============================================================

# ZITADEL 主密钥：加密实例密钥，至少 32 字符
ZITADEL_MASTERKEY={masterkey}

# HonLader-login 会话 Cookie 签名密钥：至少 32 字符
ZITADEL_SESSION_COOKIE_SECRET={cookie_secret}

# 本实例 PostgreSQL 密码（仅本机）
ZITADEL_DATABASE_POSTGRES_ADMIN_PASSWORD=postgres
ZITADEL_DATABASE_POSTGRES_USER_PASSWORD=zitadel

# 初始 Console 管理员密码（用户名与域名由 config.yaml brand 与 network.domain 决定）
ZITADEL_LOCAL_ADMIN_PASSWORD=Admin123!Local

# HonLader-login 跨设备运行时可填入 ZITADEL 生成的 login-client.pat（留空则读取本机 data/login-client.pat）
ZITADEL_LOGIN_CLIENT_PAT=

# Console BFF 服务端机密（由 setup-zitadel.sh 写入，禁止下发浏览器）
CONSOLE_CLIENT_ID=
CONSOLE_CLIENT_SECRET=
CONSOLE_SESSION_ENCRYPTION_KEY=
CONSOLE_POSTGRES_DSN=

# 目标端受控运维组件共享凭据（由启动器自动生成，禁止下发客户端）
CONSOLE_MCP_OPS_TOKEN={ops_token}

# 仅 MCP 节点需要的独立服务身份凭据（不属于普通实例）
HONLADER_MCP_SERVICE_CLIENT_ID=
HONLADER_MCP_SERVICE_CLIENT_SECRET=
"""


def log(msg: str) -> None:
    print(f"[supervisor] {msg}", flush=True)


def run(cmd: list[str], *, cwd: Path | None = None, env: dict | None = None,
        check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, cwd=str(cwd) if cwd else None, env=env,
        text=True, capture_output=capture, check=check,
    )


def parse_config(path: Path) -> dict[str, str]:
    """解析带中文注释的轻量 YAML 子集，返回环境变量字典。"""
    values: dict[str, str] = {}
    section = ""
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = line.split(" #", 1)[0].strip()
        if ":" not in line:
            raise ValueError(f"{path}:{lineno}: 需要 'key: value' 格式")
        key, value = line.split(":", 1)
        key, value = key.strip(), value.strip()
        if not value:
            # 仅顶层键作为 section；带行尾注释的空值配置项不改变 section
            if not raw.startswith((" ", "\t")):
                section = key
            continue
        if value.startswith("[") and value.endswith("]"):
            items = [i.strip().strip("\"'") for i in value[1:-1].split(",") if i.strip()]
            value = " ".join(items)
        else:
            value = value.strip("\"'")
        values[f"{section}.{key}" if section else key] = value
    return {env_name: values[key] for key, env_name in CONFIG_KEYS.items() if key in values}


def parse_secrets(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        result[k.strip()] = v.strip().strip("\"'")
    return result


def write_secrets(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    os.chmod(path, 0o600)


def find_pgbin() -> tuple[Path, Path, Path]:
    """定位 initdb / postgres / pg_ctl，支持 apt、Homebrew 与自定义安装。"""
    candidates: list[Path] = []
    for name in ("initdb", "postgres", "pg_ctl"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found).parent)
    # Debian/Ubuntu 版本化目录 / versioned PostgreSQL directories
    for pattern in ("/usr/lib/postgresql/*/bin", "/usr/local/pgsql/bin",
                    "/opt/homebrew/opt/postgresql@*/bin", "/usr/local/opt/postgresql@*/bin",
                    "/usr/local/opt/postgresql/bin"):
        candidates.extend(Path(p) for p in glob.glob(pattern))
    for directory in candidates:
        if all((directory / name).is_file() for name in ("initdb", "postgres")):
            return directory / "initdb", directory / "postgres", directory / "pg_ctl"
    raise RuntimeError("找不到 PostgreSQL 的 initdb / postgres，请先安装 PostgreSQL")


def sysvipc_supported() -> bool:
    """探测内核 SysV shmget；非 POSIX 平台不需要该兼容层。"""
    if os.name != "posix" or sys.platform.startswith("darwin"):
        return True
    try:
        libc = ctypes.CDLL(None, use_errno=True)
    except OSError:
        return True
    shmget = libc.shmget
    shmget.argtypes = [ctypes.c_int, ctypes.c_size_t, ctypes.c_int]
    shmget.restype = ctypes.c_int
    shmctl = libc.shmctl
    shmctl.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    shmctl.restype = ctypes.c_int
    shmid = shmget(0, 4096, 0o1000 | 0o600)  # IPC_PRIVATE | IPC_CREAT
    if shmid == -1:
        return False
    shmctl(shmid, 0, None)  # IPC_RMID
    return True


def build_shim() -> Path:
    out = REPO / "vendor" / "libshmem_memfd.so"
    if out.is_file():
        return out
    gcc = shutil.which("gcc") or shutil.which("cc")
    if not gcc:
        raise RuntimeError("SysVIPC 不可用且找不到 gcc，无法构建 memfd 兼容库")
    run([gcc, "-shared", "-fPIC", "-O2", "-D_GNU_SOURCE",
         str(REPO / "vendor" / "libshmem_memfd.c"), "-o", str(out), "-lpthread"])
    log(f"已构建 memfd 兼容库 {out}")
    return out


def ensure_caddy(rt: "Runtime") -> Path:
    """定位系统 Caddy：显式配置优先，其次系统 PATH，缺失时下载安装到系统目录。"""
    explicit = rt.cfg.get("HONLADER_CADDY_BINARY") or os.environ.get("HONLADER_CADDY_BINARY")
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise RuntimeError(f"找不到 Caddy 可执行文件 {path}")
        return path
    found = shutil.which("caddy")
    if found:
        return Path(found)
    system_dir = Path("/usr/local/bin")
    target = system_dir / "caddy"
    if not os.access(system_dir, os.W_OK):
        raise RuntimeError(
            "系统 PATH 中找不到 Caddy，且无法写入 /usr/local/bin；"
            "请先安装系统 Caddy（apt install caddy 或官方安装脚本），"
            "或设置 paths.caddy_binary 指向可执行文件"
        )
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(
        platform.machine().lower(), "")
    os_name = {"linux": "linux", "darwin": "darwin", "windows": "windows"}.get(
        platform.system().lower(), "")
    if not arch or not os_name:
        raise RuntimeError(f"不支持自动安装 Caddy 的平台: {platform.system()} {platform.machine()}")
    url = f"https://caddyserver.com/api/download?os={os_name}&arch={arch}"
    tmp = target.with_name(target.name + ".download")
    log(f"安装系统 Caddy 到 {target}: {url}")
    try:
        with urllib.request.urlopen(url, timeout=30) as resp, tmp.open("wb") as fh:
            shutil.copyfileobj(resp, fh)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Caddy 安装失败，请手动安装系统 Caddy 或设置 paths.caddy_binary")
    os.chmod(tmp, 0o755)
    tmp.replace(target)
    return target


def account_routes(rt: "Runtime") -> list[str]:
    """Keep the callback and personal API out of both SPA and Console fallbacks."""
    e = rt.env
    if not rt.roles.get("account_web") and not rt.roles.get("account_bff") and not e.get("HONLADER_ACCOUNT_BFF_URL"):
        return []
    if rt.roles.get("account_bff"):
        upstream = f"{e['HONLADER_LOCAL_BIND']}:{e['HONLADER_ACCOUNT_BFF_PORT']}"
    else:
        upstream = e.get("HONLADER_ACCOUNT_BFF_URL", "").rstrip("/")
        parsed = urllib.request.urlparse(upstream)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username
                or parsed.path or parsed.query or parsed.fragment):
            raise RuntimeError("Account Web 需要本机 account_bff 或 endpoints.account_bff_url")
    issuer = e["HONLADER_ZITADEL_EXTERNAL_URL"].rstrip("/")
    origin = urllib.request.urlparse(issuer)
    paths = "/api/account/* /ui/account/auth/callback"
    if rt.roles.get("account_web"):
        paths += " / /ui/account /ui/account/*"
    lines = [
        f"    @account path {paths}",
        "    handle @account {",
        "        route {",
        "            @alternate {",
        f"                not host {origin.hostname}",
        "            }",
        f"            redir @alternate {issuer}{{uri}} 308",
        "            @personal path /api/account/* /ui/account/auth/callback",
        f"            reverse_proxy @personal {upstream}",
    ]
    if rt.roles.get("account_web"):
        dist = Path(e["ACCOUNT_WEB_DIST"]) / "current"
        if not (dist / "index.html").is_file():
            raise RuntimeError(f"缺少 Account Web 发布目录 {dist}，请执行 scripts/release.sh")
        lines += [
            "            @entry path / /ui/account",
            "            redir @entry /ui/account/ 302",
            "            header {",
            '                Cache-Control "private, no-store"',
            '                X-Content-Type-Options "nosniff"',
            '                X-Frame-Options "DENY"',
            '                Referrer-Policy "no-referrer"',
            '                Content-Security-Policy "default-src \'self\'; img-src \'self\' blob: https://www.loliapi.com/acg/ https://eo-img.loliapi.com/i/ https://eo-img.mint.ac.cn/i/ https://eo-img.iloli.love/i/ https://eo-img.20240828.xyz/i/ https://eo-img.544521.xyz/i/; object-src \'none\'; base-uri \'none\'; frame-ancestors \'none\'; form-action \'self\'"',
            "            }",
            f'            root * "{dist}"',
            "            uri strip_prefix /ui/account",
            "            try_files {path} /index.html",
            "            file_server",
        ]
    lines += ["        }", "    }"]
    # The browser must be able to complete SSO while Console is being deployed.
    identity = e.get("HONLADER_ZITADEL_API_URL", "").rstrip("/")
    if identity:
        lines += [
            "    @identity path /.well-known/openid-configuration /oauth/v2/* /oidc/v1/* /assets/v1/*",
            "    handle @identity {",
            f"        reverse_proxy {identity} {{",
            f"            header_up Host {origin.netloc}",
            "        }",
            "    }",
        ]
    return lines


def analytics_proxy_only(rt: "Runtime") -> bool:
    return (rt.roles.get("umami", False) and not rt.cfg.get("HONLADER_CONSOLE_BFF_URL")
            and not any(rt.roles.get(k) for k in ("account_web", "console_bff", "web", "login", "account_bff", "zitadel", "mcp")))


def write_caddyfile(rt: "Runtime") -> Path:
    """按当前配置生成单端口 Caddyfile；Host 头原样透传，/mcp 支持流式响应，独立 Web 由 Caddy 静态托管。"""
    e = rt.env
    scheme = e["HONLADER_EXTERNAL_SCHEME"]
    domain = e["HONLADER_DOMAIN"]
    ext_port = e["HONLADER_EXTERNAL_PORT"]
    bind = e["HONLADER_LOCAL_BIND"]
    bff_port = e["HONLADER_CONSOLE_BFF_PORT"]
    default_port = (scheme == "http" and ext_port == "80") or (scheme == "https" and ext_port == "443")
    if scheme == "https":
        site = domain if default_port else f"{domain}:{ext_port}"
        tls_directive = "tls internal" if domain in ("localhost", "127.0.0.1") else ""
    else:
        site = f":{ext_port}"
        tls_directive = ""
    def upstream(role: str, local: str, endpoint: str) -> str:
        if rt.roles[role]:
            return local
        if not endpoint:
            return ""
        parsed = urllib.request.urlparse(endpoint)
        return parsed.netloc or endpoint

    login_up = upstream("login", f"{bind}:{e['HONLADER_LOGIN_PORT']}",
                        e.get("HONLADER_LOGIN_BASE_URI", ""))
    bff_up = upstream("console_bff", f"{bind}:{bff_port}", e.get("HONLADER_CONSOLE_BFF_URL", ""))
    mcp_up = upstream("mcp", f"{e['HONLADER_MCP_HOST']}:{e['HONLADER_MCP_PORT']}",
                      e.get("HONLADER_MCP_URL", "")) if e.get("CONSOLE_MCP_PUBLIC_URL", "") else ""
    web_static = rt.roles.get("web", False)
    if web_static:
        web_dist = Path(e["CONSOLE_WEB_DIST"]) / "current"
        if not (web_dist / "index.html").is_file():
            raise RuntimeError(f"roles.web 开启时缺少前端发布目录 {web_dist}/index.html")
        if not rt.roles["proxy"]:
            raise RuntimeError("roles.web 需要同时开启 roles.proxy（由 Caddy 静态托管 Web）")
    elif not bff_up and not rt.roles.get("account_web") and not rt.roles.get("umami"):
        raise RuntimeError("roles.proxy 开启时必须在本机运行 console_bff 或配置 endpoints.console_bff_url")

    lines = ["{", "    admin off", "}", "", site + " {"]
    if tls_directive:
        lines.append("    " + tls_directive)
    lines += [
        "    handle /internal/account/* {",
        '        respond "Not found" 404',
        "    }",
    ]
    # 默认头像直接使用品牌图片（HonLader-server/image.jpg 或配置的 brand.logo），
    # 供登录页与用户中心共用，避免按用户名生成首字母头像。
    default_avatar = Path(e.get("HONLADER_BRAND_LOGO") or (REPO / "image.jpg"))
    if default_avatar.is_file():
        lines += [
            "    handle /default-avatar.jpg {",
            f"        root * {default_avatar.parent}",
            f"        rewrite * /{default_avatar.name}",
            '        header {',
            '            Cache-Control "public, max-age=3600"',
            "        }",
            "        file_server",
            "    }",
        ]
    analytics_only = analytics_proxy_only(rt)
    if analytics_only:
        bff_up = login_up = ""
        lines += ['    handle /_hl/analytics/ready {', '        respond 204', '    }']
    # A separate web stack may share a collector on this host without starting another node.
    collector = (e.get("HL_UMAMI_PORT") or "3100") if rt.roles.get("umami") else rt.cfg.get("HL_COLLECTOR_PORT")
    if collector:
        if not 1 <= int(collector) <= 65535:
            raise ValueError("Invalid analytics collector port")
        lines += [
            "    handle /_hl/analytics/view {",
            f"        reverse_proxy 127.0.0.1:{int(collector)} {{",
            "            header_up X-HL-IP {remote_host}",
            "            header_up -Cookie",
            "            header_up -Authorization",
            "            header_up -Referer",
            "        }",
            "    }",
        ]
    else:
        lines += ['    handle /_hl/analytics/view {', '        respond 204', '    }']
    # Expose only the node protocol to the direct HTTPS peer. Never trust
    # forwarded headers for the source allowlist.
    center = rt.cfg.get("HL_ANALYTICS_CENTER_IP")
    if center:
        if scheme != "https" or not rt.roles.get("umami"):
            raise ValueError("analytics.center_ip requires HTTPS and roles.umami")
        peer = ipaddress.ip_address(center)
        if "%" in center or peer.is_unspecified or peer.is_multicast:
            raise ValueError("Expected one direct analytics center IP")
        lines += [
            "    @analyticsCenter {",
            f"        remote_ip {peer}",
            "        path /_hl/node/pair /_hl/node/sites /api/websites/*",
            "        method GET POST PUT",
            "    }",
            "    handle @analyticsCenter {",
            f"        reverse_proxy 127.0.0.1:{int(collector)} {{",
            "            header_up -Cookie",
            "            header_up -Referer",
            "        }",
            "    }",
        ]
    lines += account_routes(rt)
    if login_up:
        lines += [
            "    @login path /ui/v2/login*",
            "    handle @login {",
            f"        reverse_proxy {login_up} {{",
            "            flush_interval -1",
            "        }",
            "    }",
        ]
    if mcp_up:
        lines += [
            "    @mcp path /mcp",
            "    handle @mcp {",
            f"        reverse_proxy {mcp_up} {{",
            "            flush_interval -1",
            "        }",
            "    }",
        ]
    if web_static:
        if rt.roles["console_bff"]:
            # The OIDC callback belongs to the BFF even when Caddy serves the SPA.
            lines += [
                "    handle /ui/console/auth/callback {",
                f"        reverse_proxy {bff_up}",
                "    }",
            ]
        lines += [
            "    @consent path /ui/console/oauth/consent /ui/console/auth/result",
            "    header @consent {",
            "        X-Frame-Options DENY",
            '        Content-Security-Policy "frame-ancestors \'none\'; base-uri \'none\'"',
            "        Referrer-Policy no-referrer",
            "        Cache-Control no-store",
            "    }",
            "    @webconfig path /ui/console/runtime-config.js",
            "    handle @webconfig {",
            f"        root * {rt.run_dir}",
            "        rewrite * /runtime-config.js",
            "        file_server",
            "    }",
            "    handle_path /ui/console/* {",
            f"        root * {web_dist}",
            "        try_files {path} {path}/index.html /index.html",
            "        file_server",
            "    }",
            "    handle /ui/console {",
            f"        root * {web_dist}",
            "        rewrite * /index.html",
            "        file_server",
            "    }",
        ]
    if rt.roles.get("account_web") and not rt.roles.get("console_bff") and not rt.cfg.get("HONLADER_CONSOLE_BFF_URL"):
        bff_up = ""
    if bff_up and (not web_static or rt.roles["console_bff"]):
        lines += [
            "    handle {",
            f"        reverse_proxy {bff_up} {{",
            "            flush_interval -1",
            "        }",
            "    }",
        ]
    elif web_static or rt.roles.get("account_web") or analytics_only:
        lines += ["    handle {", '        respond "Not found" 404', "    }"]
    lines.append("}")
    rt.run_dir.mkdir(parents=True, exist_ok=True)
    if web_static:
        api_base = e.get("HONLADER_WEB_API_BASE", "") if e.get("HONLADER_WEB_URL") else ""
        config_js = (
            f"window.__CONSOLE_API_BASE__ = {json.dumps(api_base)};\n"
            if api_base else "// same-origin API\n"
        )
        (rt.run_dir / "runtime-config.js").write_text(config_js, encoding="utf-8")
    out = rt.run_dir / "Caddyfile"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def ensure_traversable(path: Path) -> None:
    """若数据目录位于 0700 的家目录（如 /root），给 postgres 用户补执行权限。"""
    if os.name != "posix" or os.geteuid() != 0:
        return
    cur = path.resolve()
    for parent in [cur, *cur.parents]:
        if not parent.exists():
            continue
        mode = parent.stat().st_mode
        if not mode & stat.S_IXOTH:
            os.chmod(parent, mode | stat.S_IXOTH)
        if parent == parent.parent:
            break


def chown_postgres(path: Path) -> None:
    """以 root 运行时把 PostgreSQL 需要写入的目录交给 postgres 用户。"""
    if os.name != "posix" or os.geteuid() != 0:
        return
    import pwd
    pw = pwd.getpwnam("postgres")
    os.chown(path, pw.pw_uid, pw.pw_gid)


def as_postgres(cmd: list[str]) -> list[str]:
    """以 postgres 系统用户执行命令（仅 root 时需要降权）。"""
    if os.name != "posix" or os.geteuid() != 0:
        return cmd
    if shutil.which("setpriv"):
        return ["setpriv", "--reuid=postgres", "--regid=postgres", "--clear-groups"] + cmd
    if shutil.which("runuser"):
        return ["runuser", "-u", "postgres", "--"] + cmd
    if shutil.which("su"):
        return ["su", "postgres", "-c", shlex.join(cmd)]
    raise RuntimeError("以 root 运行需要 setpriv / runuser / su 之一来降权启动 PostgreSQL")


def http_ok(url: str, *, insecure: bool = False, headers: dict[str, str] | None = None) -> bool:
    ctx = ssl._create_unverified_context() if insecure else None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}),
                                    timeout=2, context=ctx) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, OSError):
        return False


def tcp_ok(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


class Runtime:
    def __init__(self, data_dir: Path):
        self.root = data_dir.expanduser().resolve()
        self.config_file = self.root / "config.yaml"
        self.secrets_file = self.root / "secrets.env"
        self.data = self.root / "data"
        self.run_dir = self.data / "run"
        self.logs = self.data / "logs"
        self.pgdata = self.data / "pg"
        self.redis_data = self.data / "redis"
        self.login_dist = REPO.parent / "HonLader-login" / "dist"
        self.cfg: dict[str, str] = {}
        self.roles: dict[str, bool] = {}
        self.secrets: dict[str, str] = {}
        self.env: dict[str, str] = {}
        self.pgbin: tuple[Path, Path, Path] | None = None
        self.shim: Path | None = None

    def load(self) -> None:
        if not self.config_file.is_file():
            raise RuntimeError(f"缺少 {self.config_file}，先运行 --bootstrap-only")
        self.cfg = parse_config(self.config_file)
        self.secrets = parse_secrets(self.secrets_file) if self.secrets_file.is_file() else {}
        cfg = self.cfg
        self.login_dist = self._resolve_path(cfg.get("HONLADER_LOGIN_DIST"), REPO.parent / "HonLader-login" / "dist")
        self.roles = {name: cfg.get(f"HONLADER_ROLE_{name.upper()}", "true").lower() == "true"
                      for name in ("postgres", "redis", "zitadel", "login", "console_bff")}
        for role in ("account_bff", "account_web", "umami"):
            self.roles[role] = cfg.get("HONLADER_ROLE_" + role.upper(), "false").lower() == "true"
        self.roles["ops"] = cfg.get("HONLADER_ROLE_OPS", "false").lower() == "true"
        self.roles["mcp"] = cfg.get("HONLADER_ROLE_MCP", "false").lower() == "true"
        self.roles["proxy"] = cfg.get("HONLADER_ROLE_PROXY", "true").lower() == "true"
        self.roles["web"] = cfg.get("HONLADER_ROLE_WEB", "false").lower() == "true"
        if self.roles["account_web"] and not self.roles["proxy"]:
            raise RuntimeError("roles.account_web 需要开启 roles.proxy")

        domain = cfg.get("HONLADER_DOMAIN", "localhost")
        bind = cfg.get("HONLADER_LOCAL_BIND", "127.0.0.1")
        scheme = cfg.get("HONLADER_EXTERNAL_SCHEME", "http").lower()
        ext_port = cfg.get("HONLADER_EXTERNAL_PORT", "8080")
        bff_port = cfg.get("HONLADER_CONSOLE_BFF_PORT") or ("8082" if self.roles["proxy"] else ext_port)
        zitadel_port = cfg.get("ZITADEL_PORT", "8081")
        login_port = cfg.get("HONLADER_LOGIN_PORT", "3000")
        pg_port = cfg.get("HONLADER_PG_PORT", "5432")
        redis_port = cfg.get("HONLADER_REDIS_PORT", "6379")
        stack = cfg.get("HONLADER_STACK", "main")
        default_port = (scheme == "http" and ext_port == "80") or (scheme == "https" and ext_port == "443")
        issuer = f"{scheme}://{domain}" + ("" if default_port else f":{ext_port}")
        canonical = domain if default_port else f"{domain}:{ext_port}"
        # 独立 Web：web.url 留空表示与 BFF 同源；本机 roles.web 时自动推导为本机对外地址
        web_url = (cfg.get("HONLADER_WEB_URL") or (
            issuer if self.roles["web"] else "")).rstrip("/")

        # 远端地址解析：本机角色未开启时必须有对应远端配置
        pg_host = cfg.get("HONLADER_PG_HOST") or (bind if self.roles["postgres"] else "")
        pg_port = cfg.get("HONLADER_PG_PORT_REMOTE") or pg_port
        redis_host = cfg.get("HONLADER_REDIS_HOST") or (bind if self.roles["redis"] else "")
        redis_port = cfg.get("HONLADER_REDIS_PORT_REMOTE") or redis_port
        zitadel_api = cfg.get("HONLADER_ZITADEL_API_URL") or (
            f"http://{bind}:{zitadel_port}" if self.roles["zitadel"] else "")
        zitadel_ext = cfg.get("HONLADER_ZITADEL_EXTERNAL_URL") or issuer
        login_base = cfg.get("HONLADER_LOGIN_BASE_URI") or (
            f"{web_url}/ui/v2/login/" if self.roles["web"] and self.roles["login"]
            else ("" if self.roles["web"] else f"{issuer}/ui/v2/login/"))
        login_base = (login_base.rstrip("/") + "/") if login_base else ""
        bff_url = cfg.get("HONLADER_CONSOLE_BFF_URL") or zitadel_ext

        web_api_base = (cfg.get("HONLADER_WEB_API_BASE_URL") or bff_url).rstrip("/")
        web_origins = cfg.get("HONLADER_WEB_ORIGINS", "")
        if not web_origins and web_url:
            parsed = urllib.request.urlparse(web_url)
            web_origins = f"{parsed.scheme}://{parsed.netloc}"
        cookie_samesite = cfg.get("HONLADER_WEB_COOKIE_SAMESITE", "lax").lower()
        if cookie_samesite not in ("lax", "none"):
            raise RuntimeError("web.cookie_samesite 只能是 lax 或 none")

        mcp_only = self.roles["mcp"] and not any(
            self.roles[k] for k in ("postgres", "redis", "zitadel", "login", "console_bff", "web"))
        login_only = self.roles["login"] and not any(
            self.roles[k] for k in ("postgres", "redis", "zitadel", "console_bff", "mcp", "ops", "web"))
        proxy_only = self.roles["proxy"] and not any(
            self.roles[k] for k in ("postgres", "redis", "zitadel", "login", "console_bff", "mcp", "ops", "web"))
        web_only = self.roles["web"] and not any(
            self.roles[k] for k in ("postgres", "redis", "zitadel", "login", "console_bff", "mcp", "ops"))
        account_only = self.roles["account_bff"] and not any(
            self.roles[k] for k in ("console_bff", "zitadel", "login", "mcp"))
        if self.roles["umami"] and not any(self.roles[k] for k in ("console_bff","account_bff","zitadel","login","web","mcp")):
            required = {}
        elif account_only:
            required = {"endpoints.redis_host": redis_host, "endpoints.zitadel_api_url": zitadel_api}
        elif login_only:
            required = {"endpoints.zitadel_api_url": zitadel_api}
        elif proxy_only:
            required = {
                "endpoints.console_bff_url": cfg.get("HONLADER_CONSOLE_BFF_URL", ""),
                "endpoints.zitadel_external_url": cfg.get("HONLADER_ZITADEL_EXTERNAL_URL", ""),
            }
        elif web_only:
            required = {"endpoints.console_bff_url": cfg.get("HONLADER_CONSOLE_BFF_URL", "")}
        elif mcp_only:
            required = {
                "endpoints.zitadel_external_url": zitadel_ext,
                "endpoints.console_bff_url": cfg.get("HONLADER_CONSOLE_BFF_URL", ""),
            }
        else:
            required = {
                "endpoints.postgres_host": pg_host,
                "endpoints.redis_host": redis_host,
                "endpoints.zitadel_api_url": zitadel_api,
            }
        missing = [k for k, v in required.items() if not v]
        if missing:
            raise RuntimeError(f"以下角色未在本机运行，需在 config.yaml endpoints 中填写: {', '.join(missing)}")
        issuer = zitadel_ext
        mcp_public = cfg.get("CONSOLE_MCP_PUBLIC_URL") or (
            f"{issuer}/mcp" if self.roles["mcp"] else "")
        env = os.environ.copy()
        env.update(cfg)
        env.update(self.secrets)
        env.pop("HL_UMAMI_DATABASE_URL", None)
        env.pop("HONLADER_ACCOUNT_MCP_KEY", None)
        # Do not pass legacy Console machine credentials to child processes.
        # 兼容旧的配置文件，子进程不再接收旧版 Console 机器凭据。
        for key in list(env):
            if key == "CONSOLE_MACHINE_PAT" or (key.startswith("CONSOLE_") and key.endswith("_WRITE_PAT")):
                env.pop(key)
        env.update({
            "HONLADER_DOMAIN": domain,
            "HONLADER_LOCAL_BIND": bind,
            "HONLADER_EXTERNAL_SCHEME": scheme,
            "HONLADER_EXTERNAL_PORT": ext_port,
            "HONLADER_CONSOLE_BFF_PORT": bff_port,
            "HONLADER_ACCOUNT_BFF_PORT": cfg.get("HONLADER_ACCOUNT_BFF_PORT", "8083"),
            "HONLADER_ACCOUNT_BFF_URL": cfg.get("HONLADER_ACCOUNT_BFF_URL", ""),
            "ACCOUNT_BFF_ROOT": str(self._resolve_path(
                cfg.get("ACCOUNT_BFF_ROOT"), REPO.parent / "HonLader-account-bff")),
            "ACCOUNT_WEB_DIST": str(self._resolve_path(
                cfg.get("ACCOUNT_WEB_DIST"), REPO.parent / "HonLader-account-web" / "dist")),
            "ACCOUNT_CONFIG_FILE": str(self._resolve_path(
                cfg.get("ACCOUNT_CONFIG_FILE"), self.data / "account-keys" / "account.json")),
            "HONLADER_CANONICAL_HOST": canonical,
            "ZITADEL_PORT": zitadel_port,
            "HONLADER_LOGIN_PORT": login_port,
            "HONLADER_PG_PORT": pg_port,
            "HONLADER_REDIS_PORT": redis_port,
            "HONLADER_STACK": stack,
            "HONLADER_PG_HOST": pg_host,
            "HONLADER_REDIS_HOST": redis_host,
            "HONLADER_ZITADEL_API_URL": zitadel_api,
            "HONLADER_ZITADEL_EXTERNAL_URL": zitadel_ext,
            "HONLADER_LOGIN_BASE_URI": login_base,
            "HONLADER_CONSOLE_BFF_URL": bff_url,
            "ZITADEL_DATABASE_POSTGRES_HOST": pg_host,
            "ZITADEL_DATABASE_POSTGRES_PORT": pg_port,
            "ZITADEL_DATABASE_POSTGRES_ADMIN_SSL_MODE": "disable",
            "ZITADEL_DATABASE_POSTGRES_USER_SSL_MODE": "disable",
            "LOGIN_BASE_URI": login_base,
            "LOGIN_API_URL": zitadel_api,
            "ZITADEL_EXTERNALDOMAIN": domain,
            "ZITADEL_EXTERNALPORT": ext_port,
            "ZITADEL_EXTERNALSECURE": "true" if scheme == "https" else "false",
            "ZITADEL_FIRSTINSTANCE_LOGINCLIENTPATPATH": str(self.data / "login-client.pat"),
            "ZITADEL_FIRSTINSTANCE_ORG_LOGINCLIENT_MACHINE_USERNAME": "login-client",
            "ZITADEL_FIRSTINSTANCE_ORG_LOGINCLIENT_MACHINE_NAME": "Automatically Initialized instance Login Client",
            "ZITADEL_FIRSTINSTANCE_ORG_LOGINCLIENT_PAT_EXPIRATIONDATE": "2099-12-31T23:59:59Z",
            "ZITADEL_FIRSTINSTANCE_PATPATH": str(self.data / "admin.pat"),
            "ZITADEL_FIRSTINSTANCE_ORG_MACHINE_MACHINE_USERNAME": "admin-sa",
            "ZITADEL_FIRSTINSTANCE_ORG_MACHINE_MACHINE_NAME": "Automatically Initialized IAM_OWNER",
            "ZITADEL_FIRSTINSTANCE_ORG_MACHINE_PAT_EXPIRATIONDATE": "2099-12-31T23:59:59Z",
            "ZITADEL_FIRSTINSTANCE_ORG_HUMAN_PASSWORD": env.get("ZITADEL_LOCAL_ADMIN_PASSWORD", "Admin123!Local"),
            "ZITADEL_FIRSTINSTANCE_ORG_HUMAN_PASSWORDCHANGEREQUIRED": "false",
            "ZITADEL_DEFAULTINSTANCE_FEATURES_LOGINV2_REQUIRED": "true",
            "ZITADEL_DEFAULTINSTANCE_FEATURES_LOGINV2_BASEURI": login_base,
            "ZITADEL_OIDC_DEFAULTLOGINURLV2": f"{login_base}login?authRequest=",
            "ZITADEL_OIDC_DEFAULTLOGOUTURLV2": f"{login_base}logout?post_logout_redirect=",
            "ZITADEL_SAML_DEFAULTLOGINURLV2": f"{login_base}login?samlRequest=",
            "ZITADEL_SYSTEMAPIUSERS": json.dumps(
                {"system-user-1": {"Path": str(self.data / "system-user-1.pub")}}),
            "CONSOLE_LISTEN_ADDR": f"{bind}:{bff_port}",
            "CONSOLE_ZITADEL_UPSTREAM": zitadel_api,
            "CONSOLE_CANONICAL_HOST": canonical,
            "CONSOLE_OIDC_ISSUER": issuer,
            "CONSOLE_REDIRECT_URI": f"{issuer}/ui/console/auth/callback",
            "CONSOLE_POST_LOGOUT_REDIRECT_URI": f"{web_url or issuer}/ui/console",
            "CONSOLE_REDIS_ADDR": f"{redis_host}:{redis_port}",
            "CONSOLE_REDIS_KEY_PREFIX": f"{stack}-console:",
            "HONLADER_OPS_HOST": bind,
            "HONLADER_OPS_PORT": cfg.get("HONLADER_OPS_PORT", "9091"),
            "HONLADER_MCP_HOST": cfg.get("HONLADER_MCP_HOST", "127.0.0.1"),
            "HONLADER_MCP_PORT": cfg.get("HONLADER_MCP_PORT", "9092"),
            "CONSOLE_MCP_BASE_URL": issuer,
            "CONSOLE_MCP_PUBLIC_URL": mcp_public,
            "CONSOLE_MCP_ALLOWED_ORIGINS": cfg.get("CONSOLE_MCP_ALLOWED_ORIGINS") or (
                issuer if mcp_public else ""),
            "CONSOLE_MCP_REMOTE_ENABLED": "true" if mcp_public else "false",
            "CONSOLE_WEB_URL": web_url,
            "CONSOLE_WEB_ORIGINS": web_origins,
            "CONSOLE_COOKIE_SAMESITE": cookie_samesite,
            "CONSOLE_SECURE_COOKIE": "true" if (scheme == "https" or cookie_samesite == "none")
            else env.get("CONSOLE_SECURE_COOKIE", "false"),
            "HONLADER_WEB_URL": web_url,
            "HONLADER_WEB_API_BASE": web_api_base,
        })
        if self.roles["ops"]:
            env["CONSOLE_MCP_OPS_URL"] = f"http://{bind}:{cfg.get('HONLADER_OPS_PORT', '9091')}"
            env["CONSOLE_MCP_OPS_TOKEN"] = self.secrets.get("CONSOLE_MCP_OPS_TOKEN", "")
        elif cfg.get("CONSOLE_MCP_OPS_URL"):
            env["CONSOLE_MCP_OPS_URL"] = cfg["CONSOLE_MCP_OPS_URL"]
        brand_name = cfg.get("HONLADER_BRAND_NAME", "HonLader")
        admin_first = cfg.get("HONLADER_BRAND_ADMIN_FIRSTNAME", "HonLader")
        admin_last = cfg.get("HONLADER_BRAND_ADMIN_LASTNAME", "Admin")
        env.update({
            "ZITADEL_FIRSTINSTANCE_INSTANCENAME": brand_name,
            "ZITADEL_FIRSTINSTANCE_ORG_NAME": brand_name,
            "ZITADEL_FIRSTINSTANCE_ORG_HUMAN_USERNAME": cfg.get("HONLADER_BRAND_ADMIN_USERNAME", "admin"),
            "ZITADEL_FIRSTINSTANCE_ORG_HUMAN_FIRSTNAME": admin_first,
            "ZITADEL_FIRSTINSTANCE_ORG_HUMAN_LASTNAME": admin_last,
            "ZITADEL_FIRSTINSTANCE_ORG_HUMAN_DISPLAYNAME": f"{admin_first} {admin_last}".strip(),
            "ZITADEL_DEFAULTINSTANCE_INSTANCENAME": brand_name,
            "ZITADEL_DEFAULTINSTANCE_ORG_NAME": brand_name,
            "ZITADEL_DEFAULTINSTANCE_LABELPOLICY_DISABLEWATERMARK": cfg.get("HONLADER_BRAND_DISABLE_WATERMARK", "true"),
            "ZITADEL_DEFAULTINSTANCE_LABELPOLICY_HIDELOGINNAMESUFFIX": cfg.get("HONLADER_BRAND_HIDE_LOGIN_NAME_SUFFIX", "true"),
            "ZITADEL_DEFAULTINSTANCE_LABELPOLICY_PRIMARYCOLOR": cfg.get("HONLADER_BRAND_PRIMARY_COLOR", "#5469d4"),
            "ZITADEL_DEFAULTINSTANCE_LABELPOLICY_PRIMARYCOLORDARK": cfg.get("HONLADER_BRAND_PRIMARY_COLOR_DARK", "#2073c4"),
            "ZITADEL_DEFAULTINSTANCE_PRIVACYPOLICY_SUPPORTEMAIL": f"support@{domain}",
        })
        env.setdefault("ZITADEL_LOCAL_ADMIN_PASSWORD", "Admin123!Local")
        env["HONLADER_BRAND_LOGO"] = str(self._resolve_path(
            cfg.get("HONLADER_BRAND_LOGO"), REPO / "image.jpg"))
        icon = cfg.get("HONLADER_BRAND_ICON")
        env["HONLADER_BRAND_ICON"] = str(self._resolve_path(icon, REPO / "image.jpg")) if icon else ""
        env["CONSOLE_BFF_ROOT"] = str(self._resolve_path(
            cfg.get("CONSOLE_BFF_ROOT"), REPO.parent / "HonLader-console-bff"))
        env["CONSOLE_WEB_DIST"] = str(self._resolve_path(
            cfg.get("CONSOLE_WEB_DIST"), REPO.parent / "HonLader-console-web" / "dist"))
        dsn = self.secrets.get("CONSOLE_POSTGRES_DSN", "")
        if dsn:
            import re
            dsn = re.sub(r"@[^/]+:\d+/", f"@{pg_host}:{pg_port}/", dsn)
        else:
            pw = self.secrets.get("ZITADEL_DATABASE_POSTGRES_ADMIN_PASSWORD", "postgres")
            dsn = f"postgres://postgres:{pw}@{pg_host}:{pg_port}/honlader_console?sslmode=disable"
        env["CONSOLE_POSTGRES_DSN"] = dsn
        env["CONSOLE_STATIC_ROOT"] = env["CONSOLE_WEB_DIST"]
        env.setdefault("CONSOLE_KEY_DIR", str(self.data / "console-keys"))
        env["HONLADER_MCP_ROOT"] = str(self._resolve_path(
            cfg.get("HONLADER_MCP_ROOT"), REPO.parent / "HonLader-mcp"))
        self.env = env

    @staticmethod
    def _resolve_path(value: str | None, default: Path) -> Path:
        if not value:
            return default
        p = Path(value).expanduser()
        return p if p.is_absolute() else (REPO.parent / p).resolve()

    def _psql(self, database: str, sql: str, *, check: bool) -> str:
        cmd = ["psql", "-h", self.env["HONLADER_PG_HOST"], "-p", self.env["HONLADER_PG_PORT"],
               "-U", self.env.get("ZITADEL_DATABASE_POSTGRES_ADMIN_USERNAME", "postgres"),
               "-d", database, "-v", "ON_ERROR_STOP=1", "-tAc", sql]
        res = run(cmd, env=self.env, check=check, capture=True)
        return res.stdout.strip()

    def psql_query(self, database: str, sql: str) -> str:
        """就绪探测用：失败返回空串，便于轮询重试。"""
        try:
            return self._psql(database, sql, check=False)
        except subprocess.CalledProcessError:
            return ""

    def psql_exec(self, database: str, sql: str) -> None:
        """初始化语句用：失败立即报错。"""
        self._psql(database, sql, check=True)

    def bootstrap(self) -> None:
        for d in (self.data, self.run_dir, self.logs, self.redis_data):
            d.mkdir(parents=True, exist_ok=True)
        if not self.config_file.is_file():
            self.config_file.write_text(CONFIG_TEMPLATE, encoding="utf-8")
            log(f"已生成配置 {self.config_file}")
        if not self.secrets_file.is_file():
            write_secrets(self.secrets_file, SECRETS_TEMPLATE.format(
                masterkey=pysecrets.token_hex(16),
                cookie_secret=pysecrets.token_hex(32),
                ops_token=pysecrets.token_hex(32)))
            log(f"已生成敏感配置 {self.secrets_file}")
        self.load()
        if self.roles["ops"] and not self.secrets.get("CONSOLE_MCP_OPS_TOKEN"):
            with self.secrets_file.open("a", encoding="utf-8") as fh:
                fh.write(f"CONSOLE_MCP_OPS_TOKEN={pysecrets.token_hex(32)}\n")
            os.chmod(self.secrets_file, 0o600)
            self.load()
            log("已补充受控运维组件共享凭据")
        ensure_traversable(self.root)
        log("本机角色: " + (", ".join(k for k, v in self.roles.items() if v) or "无"))

        # 仅本机运行 PostgreSQL 时才初始化 PGDATA 与 SysVIPC 兼容库
        if self.roles["postgres"]:
            self.pgbin = find_pgbin()
            if sysvipc_supported():
                log("SysVIPC 支持，无需 memfd 兼容库")
                self.shim = None
            else:
                self.shim = build_shim()
                log(f"SysVIPC 不支持，使用 memfd 兼容库 {self.shim}")
            if not (self.pgdata / "PG_VERSION").is_file():
                self.pgdata.mkdir(parents=True, exist_ok=True)
                ensure_traversable(self.pgdata)
                chown_postgres(self.pgdata)
                cmd = [str(self.pgbin[0]), "-D", str(self.pgdata), "-U",
                       self.env.get("ZITADEL_DATABASE_POSTGRES_ADMIN_USERNAME", "postgres"),
                       "--auth-local=trust", "--auth-host=trust", "--encoding=UTF8"]
                if self.shim:
                    cmd = ["env", f"LD_PRELOAD={self.shim}"] + cmd
                run(as_postgres(cmd), env=self.env)
                log(f"已初始化 PGDATA {self.pgdata}")

        # System API 密钥对：用于域名自动绑定，需在 ZITADEL 实例注册公钥
        if self.roles["zitadel"]:
            pem = self.data / "system-user-1.pem"
            pub = self.data / "system-user-1.pub"
            if not pem.is_file():
                run(["openssl", "genrsa", "-traditional", "-out", str(pem), "2048"])
                os.chmod(pem, 0o600)
            if not pub.is_file():
                run(["openssl", "rsa", "-in", str(pem), "-pubout", "-out", str(pub)])

    def login_release(self) -> Path:
        """Resolve a single, complete HonLader-login release before starting the stack."""
        release = (self.login_dist / "current").resolve()
        marker = release / "honlader-login.json"
        try:
            meta = json.loads(marker.read_text(encoding="utf-8"))
            valid = (isinstance(meta, dict) and meta.get("name") == "honlader-login"
                     and meta.get("basePath") == "/ui/v2/login"
                     and (release / "server.js").is_file()
                     and (release / ".next/static").is_dir()
                     and (release / ".next/server").is_dir()
                     and (release / "node_modules/next/package.json").is_file()
                     and bool(meta.get("buildId"))
                     and (release / ".next/BUILD_ID").read_text().strip() == meta.get("buildId"))
        except (OSError, ValueError):
            valid = False
        if not valid:
            raise RuntimeError(
                f"缺少完整的 HonLader-login 发布版 {self.login_dist}/current，"
                "请在 HonLader-login 执行 pnpm install --frozen-lockfile && pnpm run build，或检查 paths.login_dist")
        return release

    def login_env(self) -> dict[str, str]:
        """Only pass the Login Client identity and the login service configuration."""
        e = self.env
        result = {
            "PATH": os.environ.get("PATH", ""),
            "NODE_ENV": "production",
            "PORT": e["HONLADER_LOGIN_PORT"],
            "HOSTNAME": e["HONLADER_LOCAL_BIND"],
            "ZITADEL_API_URL": e["HONLADER_ZITADEL_API_URL"].rstrip("/"),
            "ZITADEL_SESSION_COOKIE_SECRET": e.get("ZITADEL_SESSION_COOKIE_SECRET", ""),
        }
        if not all(len(v.strip()) >= 32 for v in result["ZITADEL_SESSION_COOKIE_SECRET"].split(",")):
            raise RuntimeError("ZITADEL_SESSION_COOKIE_SECRET 每项至少 32 字符，请检查 secrets.env")
        token = self.secrets.get("ZITADEL_LOGIN_CLIENT_PAT")
        if token:
            result["ZITADEL_SERVICE_USER_TOKEN"] = token
        else:
            result["ZITADEL_SERVICE_USER_TOKEN_FILE"] = str(self.data / "login-client.pat")
        return result

    def system_jwt(self, domain: str = "", ttl: int = 300) -> str:
        key = self.data / "system-user-1.pem"
        b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
        header = b64(b'{"alg":"RS256","typ":"JWT"}')
        now = int(time.time())
        payload = b64(json.dumps({
            "iss": "system-user-1", "sub": "system-user-1",
            "aud": self.env.get("HONLADER_ZITADEL_EXTERNAL_URL")
            or f"http://{domain or self.env['HONLADER_DOMAIN']}:{self.env['HONLADER_EXTERNAL_PORT']}",
            "iat": now, "exp": now + ttl,
        }, separators=(",", ":")).encode())
        proc = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)],
                              input=f"{header}.{payload}".encode(), capture_output=True, check=True)
        sig = b64(proc.stdout)
        return f"{header}.{payload}.{sig}"

    def add_domain(self, domain: str) -> None:
        base = self.env.get('HONLADER_CONSOLE_BFF_URL') or f"http://{self.env['HONLADER_DOMAIN']}:{self.env['HONLADER_EXTERNAL_PORT']}"
        instance_id = self.psql_query(self.env.get("ZITADEL_DATABASE_POSTGRES_DATABASE", "zitadel"),
                                "SELECT id FROM projections.instances LIMIT 1")
        if not instance_id:
            raise RuntimeError("projections.instances 中找不到实例")
        body = json.dumps({"instanceId": instance_id, "customDomain": domain})
        proc = subprocess.run(
            ["curl", "-sS", "-w", "\n%{http_code}", "-X", "POST",
             f"{base}/zitadel.instance.v2.InstanceService/AddCustomDomain",
             "-H", f"Authorization: Bearer {self.system_jwt()}",
             "-H", "Connect-Protocol-Version: 1", "-H", "Content-Type: application/json",
             "-d", body], text=True, capture_output=True, check=True)
        *payload_lines, code = proc.stdout.strip().splitlines()
        payload = "\n".join(payload_lines)
        if code == "200" or "already_exists" in payload:
            log(f"域名 {domain} 已生效（实例 {instance_id}）")
        else:
            raise RuntimeError(f"AddCustomDomain 失败 (HTTP {code}): {payload}")

    def bind_domains(self) -> None:
        """启动时按 config.yaml 绑定主域名与额外域名（幂等）。"""
        if not (self.data / "system-user-1.pem").is_file():
            log("未找到 System API 私钥，跳过域名自动绑定")
            return
        domains = [self.env["HONLADER_DOMAIN"], *self.env.get("HONLADER_EXTRA_DOMAINS", "").split()]
        for domain in dict.fromkeys(domains):
            self.add_domain(domain)

    MESSAGE_TYPES = ("init", "invite_user", "password_change", "passwordless_registration",
                     "passwordreset", "verifyemail", "verifyemailotp", "verifyphone",
                     "verifysmsotp", "domainclaimed")
    # 默认邮件文案字段 -> Admin API 写入字段名（扁平请求体）
    # Built-in message text fields -> Admin API flat request body fields
    MESSAGE_FIELDS = (("title", "title"), ("preHeader", "pre_header"), ("subject", "subject"),
                      ("greeting", "greeting"), ("text", "text"),
                      ("buttonText", "button_text"), ("footerText", "footer_text"))

    def _admin_request(self, method: str, path: str, body: dict | None = None) -> dict:
        """使用初始管理员 PAT 调用 ZITADEL Admin API。"""
        pat_file = self.data / "admin.pat"
        if not pat_file.is_file():
            raise RuntimeError(f"缺少 {pat_file}")
        base = self.env.get("HONLADER_CONSOLE_BFF_URL") or self.env["HONLADER_ZITADEL_EXTERNAL_URL"]
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            base.rstrip("/") + path, data=data, method=method,
            headers={"Authorization": "Bearer " + pat_file.read_text(encoding="utf-8").strip(),
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else {}

    def apply_branding(self) -> None:
        """按 config.yaml brand 配置下发登录页品牌、Logo 与邮件文案（幂等）。"""
        e = self.env
        brand = e.get("ZITADEL_FIRSTINSTANCE_INSTANCENAME", "HonLader")
        state = {
            "brand": brand,
            "primary": e.get("ZITADEL_DEFAULTINSTANCE_LABELPOLICY_PRIMARYCOLOR", "#5469d4"),
            "primary_dark": e.get("ZITADEL_DEFAULTINSTANCE_LABELPOLICY_PRIMARYCOLORDARK", "#2073c4"),
            "watermark": e.get("ZITADEL_DEFAULTINSTANCE_LABELPOLICY_DISABLEWATERMARK", "true"),
            "hide_suffix": e.get("ZITADEL_DEFAULTINSTANCE_LABELPOLICY_HIDELOGINNAMESUFFIX", "true"),
            "logo": e.get("HONLADER_BRAND_LOGO", ""),
            "icon": e.get("HONLADER_BRAND_ICON", ""),
        }
        marker = self.data / "brand.applied"
        if marker.is_file() and marker.read_text(encoding="utf-8") == json.dumps(state, sort_keys=True):
            return
        # 顺序：先改策略 -> 再上传素材（会生成待激活策略） -> 最后激活，确保 Logo/Icon 生效。
        # Order: update policy -> upload assets (creates pending policy) -> activate.
        try:
            self._admin_request("PUT", "/admin/v1/policies/label", {
                "primaryColor": state["primary"],
                "primaryColorDark": state["primary_dark"],
                "disableWatermark": state["watermark"].lower() == "true",
                "hideLoginNameSuffix": state["hide_suffix"].lower() == "true",
            })
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            if "has not been changed" not in body:
                raise
        base = (e.get("HONLADER_CONSOLE_BFF_URL") or e["HONLADER_ZITADEL_EXTERNAL_URL"]).rstrip("/")
        pat = (self.data / "admin.pat").read_text(encoding="utf-8").strip()
        for kind, paths in (("logo", ("/assets/v1/instance/policy/label/logo",
                                      "/assets/v1/instance/policy/label/logo/dark")),
                            ("icon", ("/assets/v1/instance/policy/label/icon",
                                      "/assets/v1/instance/policy/label/icon/dark"))):
            asset = state[kind]
            if asset and Path(asset).is_file():
                for path in paths:
                    run(["curl", "-fsS", "-X", "POST", base + path,
                         "-H", f"Authorization: Bearer {pat}", "-F", f"file=@{asset}"])
        self._admin_request("POST", "/admin/v1/policies/label/_activate")
        # 清除 ZITADEL 默认隐私策略中的 zitadel.com/docs 链接，避免 Console 展示上游品牌。
        # Clear upstream docs link from the default privacy policy so Console shows no ZITADEL branding.
        try:
            privacy = self._admin_request("GET", "/admin/v1/policies/privacy").get("policy", {})
            docs = privacy.get("docsLink", "")
            if docs and "zitadel.com" in docs.lower():
                self._admin_request("PUT", "/admin/v1/policies/privacy", {
                    "supportEmail": privacy.get("supportEmail", ""),
                    "docsLink": "",
                    "touLink": privacy.get("touLink", ""),
                    "privacyLink": privacy.get("privacyLink", ""),
                })
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log(f"隐私策略品牌化更新失败: {exc}")
        # 默认文案只读；写入自定义文案接口为 /admin/v1/text/message/{kind}/{language}（扁平字段）。
        # Built-in texts are read-only; custom overrides use /admin/v1/text/message/... with flat fields.
        for lang in ("en", "zh"):
            for kind in self.MESSAGE_TYPES:
                try:
                    resp = self._admin_request("GET", f"/admin/v1/text/default/message/{kind}/{lang}")
                    text = resp.get("customText")
                    if not isinstance(text, dict):
                        continue
                    body = {}
                    for src, dst in self.MESSAGE_FIELDS:
                        value = text.get(src)
                        if not isinstance(value, str):
                            continue
                        value = re.sub(r"(?i)zitadel", brand, value)
                        if src == "title" and not value.lower().startswith(brand.lower()):
                            value = f"{brand} - {value}"
                        body[dst] = value
                    if body:
                        self._admin_request("PUT", f"/admin/v1/text/message/{kind}/{lang}", body)
                except (urllib.error.URLError, OSError, ValueError) as exc:
                    log(f"邮件文案 {kind}/{lang} 更新失败: {exc}")
        marker.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
        log(f"已应用品牌设置: {brand}")

    def _instance_features(self, body: dict | None = None) -> dict:
        """仅直连本机身份服务，不将初始化凭据发送给公网入口或重定向目标。"""
        token = (self.data / "admin.pat").read_text(encoding="utf-8").strip()
        if not token or not token.isascii() or any(c.isspace() for c in token):
            raise RuntimeError("data/admin.pat 为空或格式无效")
        e = self.env
        conn = http.client.HTTPConnection("127.0.0.1", int(e["ZITADEL_PORT"]), timeout=5)
        try:
            method = "GET" if body is None else "PUT"
            conn.request(method, "/v2/features/instance",
                         body=None if body is None else json.dumps(body),
                         headers={"Host": e["HONLADER_CANONICAL_HOST"],
                                  "Authorization": "Bearer " + token,
                                  "Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"{method} /v2/features/instance 返回 HTTP {response.status}")
            result = json.load(response)
            if not isinstance(result, dict):
                raise RuntimeError("实例配置接口返回格式异常")
            return result
        finally:
            conn.close()

    def sync_login_v2(self) -> bool:
        """将现有实例的登录策略与新实例默认值保持一致，只更新 loginV2。"""
        base = self.env["HONLADER_LOGIN_BASE_URI"]
        if not self.roles["zitadel"] or not base:
            return False
        url = urllib.request.urlparse(base)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                or url.path != "/ui/v2/login/" or url.params or url.query or url.fragment):
            raise RuntimeError("请将 endpoints.login_base_uri 设为完整的 /ui/v2/login/ 公开地址")

        def matches() -> bool:
            current = self._instance_features().get("loginV2") or {}
            if not isinstance(current, dict):
                raise RuntimeError("实例 loginV2 配置格式异常")
            return current.get("required") is True and current.get("baseUri") == base

        if matches():
            log(f"Login V2 配置已一致 {base}")
            return False
        self._instance_features({"loginV2": {"required": True, "baseUri": base}})
        wait_until("确认实例 Login V2 配置", matches, 10)
        log(f"已同步实例 Login V2 配置 {base}")
        return True

    def reset_admin_password(self) -> None:
        pat_file = self.data / "admin.pat"
        if not pat_file.is_file():
            raise RuntimeError(f"缺少 {pat_file}")
        domain = self.env["HONLADER_DOMAIN"]
        username = self.admin_login_name()
        safe = username.replace("'", "''")
        user = self.psql_query(self.env.get("ZITADEL_DATABASE_POSTGRES_DATABASE", "zitadel"),
                         f"SELECT id FROM projections.users14 WHERE username = '{safe}' LIMIT 1")
        if not user:
            raise RuntimeError(f"找不到管理员用户 {username}")
        base = f"http://{domain}:{self.env['HONLADER_EXTERNAL_PORT']}"
        run(["curl", "-fsS", "-X", "POST", f"{base}/management/v1/users/{user}/password",
             "-H", f"Authorization: Bearer {pat_file.read_text().strip()}",
             "-H", "Content-Type: application/json",
             "-d", json.dumps({"password": self.env["ZITADEL_LOCAL_ADMIN_PASSWORD"],
                               "noChangeRequired": True})])
        log(f"已重置 {username} 密码")

    def admin_login_name(self) -> str:
        """按品牌配置推导初始管理员登录名：<username>@<org-slug>.<domain>。"""
        slug = re.sub(r"[^a-z0-9-]", "", self.env.get("ZITADEL_FIRSTINSTANCE_ORG_NAME", "HonLader")
                      .lower().replace(" ", "-"))
        return f"{self.env.get('ZITADEL_FIRSTINSTANCE_ORG_HUMAN_USERNAME', 'admin')}@{slug}.{self.env['HONLADER_DOMAIN']}"

    def status(self) -> None:
        e = self.env
        print(f"数据目录: {self.root}")
        print("本机角色: " + (", ".join(k for k, v in self.roles.items() if v) or "无"))
        def probe(name: str, target: str, ok: bool) -> None:
            print(f"{name} {target}: {'OK' if ok else 'DOWN'}" if target else f"{name}: 未配置")
        if self.roles.get("umami"):
            target = "http://127.0.0.1:" + (e.get("HL_UMAMI_PORT") or "3100")
            probe("Umami", target, http_ok(target+"/healthz"))
        probe("PostgreSQL", f"{e['HONLADER_PG_HOST']}:{e['HONLADER_PG_PORT']}" if e['HONLADER_PG_HOST'] else "",
              tcp_ok(e['HONLADER_PG_HOST'], int(e['HONLADER_PG_PORT'])) if e['HONLADER_PG_HOST'] else False)
        probe("Redis", f"{e['HONLADER_REDIS_HOST']}:{e['HONLADER_REDIS_PORT']}" if e['HONLADER_REDIS_HOST'] else "",
              tcp_ok(e['HONLADER_REDIS_HOST'], int(e['HONLADER_REDIS_PORT'])) if e['HONLADER_REDIS_HOST'] else False)
        probe("ZITADEL API", e['HONLADER_ZITADEL_API_URL'],
              http_ok(e['HONLADER_ZITADEL_API_URL'] + '/debug/ready') if e['HONLADER_ZITADEL_API_URL'] else False)
        scheme = e.get("HONLADER_EXTERNAL_SCHEME", "http")
        ext = e['HONLADER_EXTERNAL_PORT']
        default_port = (scheme == "http" and ext == "80") or (scheme == "https" and ext == "443")
        entry = f"{scheme}://{e['HONLADER_DOMAIN']}" + ("" if default_port else f":{ext}")
        bff_internal = f"http://{e['HONLADER_LOCAL_BIND']}:{e['HONLADER_CONSOLE_BFF_PORT']}"
        print(f"Console BFF 内部 {bff_internal}: "
              f"{'OK' if http_ok(bff_internal + '/api/v1/health', headers={'Host': e['HONLADER_CANONICAL_HOST']}) else 'DOWN'}")
        if self.roles["account_bff"]:
            account_url = f"http://{e['HONLADER_LOCAL_BIND']}:{e['HONLADER_ACCOUNT_BFF_PORT']}"
            probe("Account BFF", account_url, http_ok(account_url + "/healthz"))
        if self.roles["account_web"]:
            print(f"Account Web: {entry}/ui/account/")
        login_check = f"http://{e['HONLADER_LOCAL_BIND']}:{e['HONLADER_LOGIN_PORT']}/ui/v2/login/ready"
        print(f"HonLader-login 内部 {e['HONLADER_LOGIN_PORT']}: "
              f"{'OK' if http_ok(login_check) else 'DOWN'}")
        if self.roles.get("ops"):
            print(f"受控运维组件 {e['HONLADER_OPS_HOST']}:{e['HONLADER_OPS_PORT']}: "
                  f"{'OK' if tcp_ok(e['HONLADER_OPS_HOST'], int(e['HONLADER_OPS_PORT'])) else 'DOWN'}")
        if self.roles.get("mcp"):
            print(f"远程 MCP 内部 {e['HONLADER_MCP_HOST']}:{e['HONLADER_MCP_PORT']}: "
                  f"{'OK' if tcp_ok(e['HONLADER_MCP_HOST'], int(e['HONLADER_MCP_PORT'])) else 'DOWN'}")
            print(f"MCP 公开地址: {e.get('CONSOLE_MCP_PUBLIC_URL', '')}")
        if self.roles.get("proxy"):
            probe = f"{entry}/ui/account/" if self.roles.get("account_web") else (f"{entry}/ui/console" if self.roles.get("web") else f"{entry}/api/v1/health")
            healthy = http_ok(probe, insecure=(scheme == "https"))
            print(f"统一入口 (Caddy) {entry}: {'OK' if healthy else 'DOWN'}")
            if self.roles.get("web"):
                print(f"独立 Web API 基地址: {e.get('HONLADER_WEB_API_BASE', '')}")
        else:
            print(f"统一入口 (Caddy): 未启用（roles.proxy: false）")
        if not self.roles["zitadel"] and not self.roles["console_bff"]:
            return
        for d in (e['HONLADER_DOMAIN'], *e.get('HONLADER_EXTRA_DOMAINS', '').split()):
            ok = http_ok(f"{scheme}://{d}" + ("" if default_port else f":{ext}") +
                         "/.well-known/openid-configuration", insecure=(scheme == "https"))
            print(f"Discovery ({d}): {'OK' if ok else 'DOWN'}")


class Service:
    def __init__(self, name: str, cmd: list[str], cwd: Path, env: dict[str, str],
                 log_file: Path, pid_file: Path, log_lock: threading.Lock):
        self.name = name
        self.cmd = cmd
        self.cwd = cwd
        self.env = env
        self.log_file = log_file
        self.pid_file = pid_file
        self.log_lock = log_lock
        self.proc: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        self.proc = subprocess.Popen(
            self.cmd, cwd=str(self.cwd), env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, start_new_session=True)
        self.pid_file.write_text(str(self.proc.pid), encoding="utf-8")
        self.thread = threading.Thread(target=self._pump, daemon=True)
        self.thread.start()

    def _pump(self) -> None:
        assert self.proc and self.proc.stdout
        with self.log_file.open("a", encoding="utf-8") as fp:
            for line in self.proc.stdout:
                text = f"[{self.name}] {line.rstrip()}"
                with self.log_lock:
                    print(text, flush=True)
                    fp.write(text + "\n")
                    fp.flush()

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self, sig: int = signal.SIGTERM) -> None:
        if not self.proc or self.proc.poll() is not None:
            return
        try:
            os.killpg(self.proc.pid, sig)
        except ProcessLookupError:
            pass


class RestartRequested(Exception):
    """收到 SIGHUP，请求原 PID 重新 exec 自身。"""


def process_alive(pid: int) -> bool:
    if os.name != "posix":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    stat = Path(f"/proc/{pid}/stat")
    if stat.is_file():
        try:
            state = stat.read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0]
            return state != "Z"  # 排除僵尸进程
        except (OSError, IndexError):
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def discover_launchers() -> list[tuple[int, Path]]:
    """扫描系统进程，找出正在运行的 honlader_server.py 启动器及其数据目录。"""
    found: dict[int, Path] = {}
    if os.name != "posix":
        return []
    out = subprocess.run(["ps", "-eo", "pid=,args="], text=True,
                         capture_output=True, check=False).stdout
    for line in out.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        try:
            pid = int(parts[0])
        except ValueError:
            continue
        if pid == os.getpid():
            continue
        try:
            argv = shlex.split(parts[1])
        except ValueError:
            continue
        if any(a in ("--restart", "--stop", "--status", "--bootstrap-only") for a in argv):
            continue
        idx = next((i for i, a in enumerate(argv) if a.endswith("honlader_server.py")), -1)
        if idx <= 0 or "python" not in os.path.basename(argv[idx - 1]):
            continue
        dirs = [Path(a).expanduser().resolve() for a in argv[idx + 1:] if not a.startswith("-")]
        if len(dirs) != 1 or not (dirs[0] / "config.yaml").is_file():
            continue
        found[pid] = dirs[0]
    return list(found.items())


def resolve_running(data_dir: Path | None) -> tuple[int, Path]:
    """确定目标运行实例：显式数据目录优先，否则自动探测（多个则报错）。"""
    if data_dir is not None:
        root = data_dir.expanduser().resolve()
        pid_file = root / "data" / "run" / "launcher.pid"
        if pid_file.is_file():
            try:
                pid = int(pid_file.read_text(encoding="utf-8").strip())
            except ValueError:
                pid = -1
            if pid > 0 and process_alive(pid):
                return pid, root
        for pid, discovered in discover_launchers():
            if discovered == root:
                return pid, root
        raise RuntimeError(f"未发现运行中的 HonLader 服务（数据目录 {root}）；请先启动服务或检查数据目录")

    candidates = discover_launchers()
    if not candidates:
        raise RuntimeError("未发现运行中的 HonLader 服务；请先启动服务或指定数据目录")
    if len(candidates) > 1:
        detail = ", ".join(f"PID {pid} ({d})" for pid, d in candidates)
        raise RuntimeError(f"检测到多个运行中的 HonLader 实例，请指定数据目录：{detail}")
    return candidates[0]


def cli_restart(data_dir: Path | None) -> None:
    pid, root = resolve_running(data_dir)
    flag = root / "data" / "run" / "restart.flag"
    log(f"向 PID {pid} 发送重启信号（数据目录 {root}）")
    os.kill(pid, signal.SIGHUP)
    wait_until("重启开始", flag.is_file, 15)
    try:
        wait_until("重启完成", lambda: not flag.is_file(), 180)
    except RuntimeError:
        if not process_alive(pid):
            raise RuntimeError("重启过程中服务进程已退出，请查看日志")
        raise
    if not process_alive(pid):
        raise RuntimeError("重启后启动器进程不存在")
    log(f"重启完成（PID {pid}）")


def cli_stop(data_dir: Path | None) -> None:
    pid, root = resolve_running(data_dir)
    log(f"向 PID {pid} 发送停止信号（数据目录 {root}）")
    os.kill(pid, signal.SIGTERM)
    try:
        wait_until("服务停止", lambda: not process_alive(pid), 30)
    except RuntimeError:
        raise RuntimeError(f"PID {pid} 未在 30 秒内退出")
    log("服务已停止")


def wait_until(label: str, check: Callable[[], bool], timeout: float,
               abort: threading.Event | None = None) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if abort is not None and abort.is_set():
            raise RestartRequested()
        if check():
            return
        time.sleep(0.5)
    raise RuntimeError(f"等待 {label} 超时")


def account_mcp_env(rt: Runtime) -> tuple[dict[str, str], dict[str, str]]:
    """Return private child overrides, never shared with unrelated services."""
    origin = rt.cfg.get("ACCOUNT_MCP_ORIGIN", "").rstrip("/")
    key = rt.secrets.get("HONLADER_ACCOUNT_MCP_KEY", "")
    if rt.roles["console_bff"] and rt.roles["account_bff"]:
        bind = rt.env["HONLADER_LOCAL_BIND"]
        if bind in ("localhost", "0.0.0.0", "::"):
            bind = "127.0.0.1"
        origin = f"http://{bind}:{rt.env['HONLADER_CONSOLE_BFF_PORT']}"
        key = pysecrets.token_hex(32)
    elif rt.roles["account_bff"] and origin:
        if not origin.startswith("https://") or len(key) < 32:
            raise RuntimeError("跨机授权查询需要内部 HTTPS 源站和 HONLADER_ACCOUNT_MCP_KEY")
    elif not (rt.roles["console_bff"] and key):
        return {}, {}
    if len(key) < 32:
        raise RuntimeError("HONLADER_ACCOUNT_MCP_KEY 长度不足")
    private = {"HONLADER_ACCOUNT_MCP_KEY": key}
    account = {**private, "ACCOUNT_MCP_ORIGIN": origin} if rt.roles["account_bff"] else {}
    return account, private if rt.roles["console_bff"] else {}


def supervisor(rt: Runtime) -> None:
    rt.load()
    roles = rt.roles
    e = rt.env
    account_grants, console_grants = account_mcp_env(rt)
    login_release = rt.login_release() if roles["login"] else None
    if login_release is not None:
        rt.login_env()  # Fail before launching any dependencies.
    active = [name for name in ("umami", "postgres", "redis", "zitadel", "login", "console-bff", "account-bff", "account-web", "ops", "mcp", "proxy", "web")
              if roles.get(name.replace("-", "_"), False)]
    if roles["web"] and not roles["proxy"]:
        raise RuntimeError("roles.web 需要同时开启 roles.proxy（由 Caddy 静态托管 Web）")
    log("本机启动: " + ", ".join(active))

    # 仅本机运行 PostgreSQL 时需要 SysVIPC 兼容层
    pg_compat_env: list[str] = []
    pg_compat_opts: list[str] = []
    if roles["postgres"]:
        rt.pgbin = find_pgbin()
        if sysvipc_supported():
            log("SysVIPC 支持，无需 memfd 兼容库")
        else:
            rt.shim = build_shim()
            log(f"SysVIPC 不支持，使用 memfd 兼容库 {rt.shim}")
            pg_compat_env = ["env", f"LD_PRELOAD={rt.shim}"]
            pg_compat_opts = ["-c", "dynamic_shared_memory_type=mmap"]

    lock = threading.Lock()
    services: dict[str, Service] = {}
    stop_event = threading.Event()
    restart_event = threading.Event()
    rt.run_dir.mkdir(parents=True, exist_ok=True)
    rt.logs.mkdir(parents=True, exist_ok=True)
    launcher_argv = [str(Path(__file__).resolve()), *sys.argv[1:]]
    (rt.run_dir / "launcher.argv").write_text(
        json.dumps(launcher_argv, ensure_ascii=False), encoding="utf-8")

    def create(name: str, cmd: list[str], cwd: Path) -> Service:
        svc = Service(name, cmd, cwd, e,
                      rt.logs / f"{name}.log", rt.run_dir / f"{name}.pid", lock)
        services[name] = svc
        return svc

    def pg_cmd() -> list[str]:
        return as_postgres(
            pg_compat_env + [str(rt.pgbin[1]), "-D", str(rt.pgdata),
                             "-p", e["HONLADER_PG_PORT"], "-k", str(rt.run_dir),
                             "-c", f"listen_addresses={e['HONLADER_LOCAL_BIND']}"] + pg_compat_opts +
            ["-c", f"unix_socket_directories={rt.run_dir}"])

    def redis_cmd() -> list[str]:
        return ["redis-server", "--bind", e["HONLADER_LOCAL_BIND"], "--port", e["HONLADER_REDIS_PORT"],
                "--dir", str(rt.redis_data), "--dbfilename", "dump.rdb",
                "--pidfile", str(rt.run_dir / "redis-server.pid"),
                "--logfile", str(rt.logs / "redis.log"),
                "--daemonize", "no", "--save", "900", "1", "--appendonly", "no"]

    def zitadel_cmd() -> list[str]:
        return ["zitadel", "start-from-init", "--masterkeyFromEnv",
                "--tlsMode", "disabled", "--init-projections"]

    def login_service() -> Service:
        assert login_release is not None
        env = rt.login_env()
        token_file = env.pop("ZITADEL_SERVICE_USER_TOKEN_FILE", None)
        if token_file:
            env["ZITADEL_SERVICE_USER_TOKEN"] = Path(token_file).read_text(encoding="utf-8").strip()
        if not env.get("ZITADEL_SERVICE_USER_TOKEN"):
            raise RuntimeError("Login Client 凭据为空")
        return create_with_env("login", ["node", "server.js"], login_release, env)

    def bff_cmd() -> list[str]:
        root = Path(e["CONSOLE_BFF_ROOT"])
        binary = root / "bin" / "console-bff"
        if not binary.is_file():
            run(["go", "build", "-v", "-o", "bin/console-bff", "./cmd/server"], cwd=root)
        return [str(binary)]

    def account_service() -> Service:
        root = Path(e["ACCOUNT_BFF_ROOT"])
        binary = root / "bin" / "account-bff"
        if not binary.is_file():
            run(["go", "build", "-o", "bin/account-bff", "./cmd/account-bff"], cwd=root)
        # Pass only the personal application's configuration to this child.
        env = {
            "PATH": os.environ.get("PATH", ""),
            "ACCOUNT_OIDC_ISSUER": e["HONLADER_ZITADEL_EXTERNAL_URL"],
            "ACCOUNT_ZITADEL_UPSTREAM": e["HONLADER_ZITADEL_API_URL"],
            "ACCOUNT_LISTEN_ADDR": f"{e['HONLADER_LOCAL_BIND']}:{e['HONLADER_ACCOUNT_BFF_PORT']}",
            "ACCOUNT_CONFIG_FILE": e["ACCOUNT_CONFIG_FILE"],
            "ACCOUNT_REDIS_ADDR": f"{e['HONLADER_REDIS_HOST']}:{e['HONLADER_REDIS_PORT']}",
            "ACCOUNT_REDIS_KEY_PREFIX": f"{e['HONLADER_STACK']}-account:",
        }
        env.update(account_grants)
        return create_with_env("account-bff", [str(binary)], root, env)

    def ops_cmd() -> list[str]:
        return [sys.executable, str(REPO / "honlader_ops.py"), str(rt.root)]

    def ops_env() -> dict[str, str]:
        return {
            "HONLADER_OPS_TOKEN": e.get("CONSOLE_MCP_OPS_TOKEN", ""),
            "HONLADER_OPS_HOST": e["HONLADER_OPS_HOST"],
            "HONLADER_OPS_PORT": e["HONLADER_OPS_PORT"],
            "PATH": os.environ.get("PATH", ""),
        }

    def mcp_cmd() -> list[str]:
        root = Path(e["HONLADER_MCP_ROOT"])
        binary = root / "bin" / "honlader-mcp"
        if not binary.is_file():
            run(["go", "build", "-v", "-o", "bin/honlader-mcp", "./cmd/server"], cwd=root)
        return [str(binary)]

    def mcp_env() -> dict[str, str]:
        # 独立白名单：绝不继承数据库密码、ZITADEL 主密钥、PAT 或运维组件凭据
        whitelist = {
            "HONLADER_MCP_MODE": "http",
            "HONLADER_BFF_URL": e["HONLADER_CONSOLE_BFF_URL"],
            "HONLADER_MCP_LISTEN": f"{e['HONLADER_MCP_HOST']}:{e['HONLADER_MCP_PORT']}",
            "HONLADER_MCP_PUBLIC_URL": e.get("CONSOLE_MCP_PUBLIC_URL", ""),
            "HONLADER_MCP_ALLOWED_ORIGINS": e.get("CONSOLE_MCP_ALLOWED_ORIGINS", ""),
            "HONLADER_ISSUER": e.get("HONLADER_MCP_AUTHORIZATION_ISSUER") or e["HONLADER_ZITADEL_EXTERNAL_URL"],
            "PATH": os.environ.get("PATH", ""),
        }
        for key in ("HONLADER_MCP_SERVICE_CLIENT_ID", "HONLADER_MCP_SERVICE_CLIENT_SECRET"):
            if rt.secrets.get(key):
                whitelist[key] = rt.secrets[key]
        return whitelist

    def proxy_cmd() -> list[str]:
        caddy = ensure_caddy(rt)
        caddyfile = write_caddyfile(rt)
        return [str(caddy), "run", "--config", str(caddyfile), "--adapter", "caddyfile"]

    def proxy_env() -> dict[str, str]:
        return {
            "PATH": os.environ.get("PATH", ""),
            "XDG_DATA_HOME": str(rt.data / "caddy-home"),
            "HOME": str(rt.data / "caddy-home"),
        }

    def create_with_env(name: str, cmd: list[str], cwd: Path, env: dict[str, str]) -> Service:
        svc = Service(name, cmd, cwd, env,
                      rt.logs / f"{name}.log", rt.run_dir / f"{name}.pid", lock)
        services[name] = svc
        return svc

    builders = {
        "postgres": lambda: create("postgres", pg_cmd(), rt.root),
        "redis": lambda: create("redis", redis_cmd(), rt.root),
        "zitadel": lambda: create("zitadel", zitadel_cmd(), rt.root),
        "login": login_service,
        "account-bff": account_service,
        "console-bff": lambda: create_with_env("console-bff", bff_cmd(), Path(e["CONSOLE_BFF_ROOT"]), {**e, **console_grants}),
        "ops": lambda: create_with_env("ops", ops_cmd(), rt.root, ops_env()),
        "mcp": lambda: create_with_env("mcp", mcp_cmd(), Path(e["HONLADER_MCP_ROOT"]), mcp_env()),
        "proxy": lambda: create_with_env("proxy", proxy_cmd(), rt.root, proxy_env()),
    }

    def shutdown() -> None:
        for name, svc in reversed(list(services.items())):
            svc.stop()
        for svc in services.values():
            deadline = time.monotonic() + 5
            while svc.alive() and time.monotonic() < deadline:
                time.sleep(0.1)
            if svc.alive():
                svc.stop(signal.SIGKILL)
        for pid_file in rt.run_dir.glob("*.pid"):
            pid_file.unlink(missing_ok=True)
        (rt.run_dir / "launcher.pid").unlink(missing_ok=True)
        log("HonLader 服务已停止")

    def on_signal(signum, _frame):
        stop_event.set()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGHUP, lambda *_: restart_event.set())
    if roles["postgres"]:
        ensure_traversable(rt.root)
        chown_postgres(rt.run_dir)
    for pid_file in rt.run_dir.glob("*.pid"):
        pid_file.unlink(missing_ok=True)
    (rt.run_dir / "launcher.pid").write_text(str(os.getpid()), encoding="utf-8")

    if roles["ops"]:
        if not e.get("CONSOLE_MCP_OPS_TOKEN"):
            raise RuntimeError("roles.ops 开启时 secrets.env 必须包含 CONSOLE_MCP_OPS_TOKEN")
        log(f"启动受控运维组件 {e['HONLADER_OPS_HOST']}:{e['HONLADER_OPS_PORT']}")
        builders["ops"]().start()
        wait_until("受控运维组件", lambda: tcp_ok(
            e["HONLADER_OPS_HOST"], int(e["HONLADER_OPS_PORT"])), 15, abort=restart_event)

    def wait_remote_pg() -> None:
        if not roles["postgres"] and e["HONLADER_PG_HOST"]:
            wait_until(f"远端 PostgreSQL {e['HONLADER_PG_HOST']}:{e['HONLADER_PG_PORT']}",
                       lambda: tcp_ok(e["HONLADER_PG_HOST"], int(e["HONLADER_PG_PORT"])), 60, abort=restart_event)

    def wait_remote_redis() -> None:
        if not roles["redis"] and e["HONLADER_REDIS_HOST"]:
            wait_until(f"远端 Redis {e['HONLADER_REDIS_HOST']}:{e['HONLADER_REDIS_PORT']}",
                       lambda: tcp_ok(e["HONLADER_REDIS_HOST"], int(e["HONLADER_REDIS_PORT"])), 60, abort=restart_event)

    def wait_remote_zitadel() -> None:
        if not roles["zitadel"] and e["HONLADER_ZITADEL_API_URL"]:
            wait_until(f"远端 ZITADEL {e['HONLADER_ZITADEL_API_URL']}",
                       lambda: http_ok(e["HONLADER_ZITADEL_API_URL"] + "/debug/ready"), 120, abort=restart_event)

    try:
        if roles["postgres"]:
            log(f"启动 PostgreSQL {e['HONLADER_LOCAL_BIND']}:{e['HONLADER_PG_PORT']} ({rt.pgdata})")
            builders["postgres"]().start()
            wait_until("PostgreSQL", lambda: rt.psql_query("postgres", "SELECT 1") == "1", 30, abort=restart_event)
            admin = e.get("ZITADEL_DATABASE_POSTGRES_ADMIN_USERNAME", "postgres")
            admin_pw = rt.secrets.get("ZITADEL_DATABASE_POSTGRES_ADMIN_PASSWORD", "postgres")
            rt.psql_exec("postgres", f"ALTER USER {admin} WITH PASSWORD '{admin_pw}';")
            user = e.get("ZITADEL_DATABASE_POSTGRES_USER_USERNAME", "zitadel")
            user_pw = rt.secrets.get("ZITADEL_DATABASE_POSTGRES_USER_PASSWORD", "zitadel")
            if rt.psql_query("postgres", f"SELECT 1 FROM pg_roles WHERE rolname='{user}'") != "1":
                rt.psql_exec("postgres", f"CREATE ROLE {user} LOGIN PASSWORD '{user_pw}';")
            main_db = e.get("ZITADEL_DATABASE_POSTGRES_DATABASE", "zitadel")
            for db in (main_db, "honlader_console", "honlader_app"):
                if rt.psql_query("postgres", f"SELECT 1 FROM pg_database WHERE datname='{db}'") != "1":
                    rt.psql_exec("postgres", f'CREATE DATABASE "{db}";')
                    log(f"已创建数据库 {db}")
            rt.psql_exec("postgres", f'GRANT ALL ON DATABASE "{main_db}" TO {user};')
        else:
            wait_remote_pg()

        if roles["redis"]:
            log(f"启动 Redis {e['HONLADER_LOCAL_BIND']}:{e['HONLADER_REDIS_PORT']}")
            builders["redis"]().start()
            wait_until("Redis", lambda: subprocess.run(
                ["redis-cli", "-h", e["HONLADER_LOCAL_BIND"], "-p", e["HONLADER_REDIS_PORT"], "ping"],
                capture_output=True, text=True).stdout.strip() == "PONG", 10, abort=restart_event)
        else:
            wait_remote_redis()

        if roles["zitadel"]:
            wait_remote_pg()
            log(f"启动 ZITADEL {e['HONLADER_DOMAIN']}:{e['ZITADEL_PORT']}")
            builders["zitadel"]().start()
            wait_until("ZITADEL", lambda: http_ok(
                f"http://{e['HONLADER_LOCAL_BIND']}:{e['ZITADEL_PORT']}/debug/ready"), 240, abort=restart_event)
        else:
            wait_remote_zitadel()

        import hl_analytics
        local_analytics = False
        if roles["umami"]:
            try:
                analytics_root, analytics_env = hl_analytics.prepare(rt)
                builders["umami"] = lambda: create_with_env("umami", ["node", "honlader-node.mjs"], analytics_root, analytics_env)
                builders["umami"]().start()
                wait_until("Umami", lambda: http_ok("http://127.0.0.1:" + analytics_env["PORT"] + "/healthz"), 20, abort=restart_event)
                local_analytics = True
            except (OSError, RuntimeError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
                log("Umami 未就绪，主服务继续启动 " + type(exc).__name__)
        if roles["console_bff"]:
            try:
                console_grants["HL_ANALYTICS_NODES"] = hl_analytics.registry(rt, local_analytics)
                console_grants["HL_ANALYTICS_MANAGED"] = str(rt.data / "analytics-managed.json")
            except (OSError, ValueError, TypeError):
                log("统计节点配置无效，继续启动 Console")
                console_grants["HL_ANALYTICS_NODES"] = ""

        if roles["login"]:
            if not rt.secrets.get("ZITADEL_LOGIN_CLIENT_PAT"):
                wait_until("Login Client", (rt.data / "login-client.pat").is_file, 120, abort=restart_event)
            log(f"启动 HonLader-login {e['HONLADER_LOCAL_BIND']}:{e['HONLADER_LOGIN_PORT']} ({login_release})")
            builders["login"]().start()
            wait_until("HonLader-login", lambda: http_ok(
                f"http://{e['HONLADER_LOCAL_BIND']}:{e['HONLADER_LOGIN_PORT']}/ui/v2/login/ready"), 60, abort=restart_event)

        if roles["account_bff"]:
            wait_remote_redis()
            wait_remote_zitadel()
            key_file = Path(e["ACCOUNT_CONFIG_FILE"])
            if not key_file.is_file():
                if not roles["zitadel"]:
                    raise RuntimeError(f"请先部署 Account 客户端配置 {key_file}")
                root = Path(e["ACCOUNT_BFF_ROOT"])
                run([sys.executable, "-B", "scripts/setup-account.py"], cwd=root, env={
                    "PATH": os.environ.get("PATH", ""),
                    "HONLADER_RUNTIME_ROOT": str(rt.root),
                    "ACCOUNT_CONFIG_FILE": str(key_file),
                    "ACCOUNT_OIDC_ISSUER": e["HONLADER_ZITADEL_EXTERNAL_URL"],
                    "ACCOUNT_ZITADEL_SETUP_URL": e["HONLADER_ZITADEL_API_URL"],
                    "ACCOUNT_PROJECT_ID": rt.psql_query("zitadel", "SELECT iam_project_id FROM projections.instances LIMIT 1"),
                })
            addr = f"{e['HONLADER_LOCAL_BIND']}:{e['HONLADER_ACCOUNT_BFF_PORT']}"
            log(f"启动 Account BFF {addr}")
            builders["account-bff"]().start()
            wait_until("Account BFF", lambda: http_ok(f"http://{addr}/healthz"), 60, abort=restart_event)

        if roles["console_bff"]:
            wait_remote_pg()
            wait_remote_redis()
            wait_remote_zitadel()
            dist = Path(e["CONSOLE_WEB_DIST"])
            if not (dist / "current" / "index.html").is_file():
                raise RuntimeError(f"缺少前端发布目录 {dist}/current/index.html")
            log(f"启动 Console BFF {e['HONLADER_LOCAL_BIND']}:{e['HONLADER_CONSOLE_BFF_PORT']}")
            builders["console-bff"]().start()
            wait_until("Console BFF", lambda: http_ok(
                f"http://{e['HONLADER_LOCAL_BIND']}:{e['HONLADER_CONSOLE_BFF_PORT']}/api/v1/health",
                headers={"Host": e["HONLADER_CANONICAL_HOST"]}), 60, abort=restart_event)

        if roles["mcp"]:
            log(f"启动远程 MCP {e['HONLADER_MCP_HOST']}:{e['HONLADER_MCP_PORT']}")
            builders["mcp"]().start()
            wait_until("远程 MCP", lambda: tcp_ok(
                e["HONLADER_MCP_HOST"], int(e["HONLADER_MCP_PORT"])), 30, abort=restart_event)

        if roles["proxy"]:
            scheme = e["HONLADER_EXTERNAL_SCHEME"]
            ext = e["HONLADER_EXTERNAL_PORT"]
            default_port = (scheme == "http" and ext == "80") or (scheme == "https" and ext == "443")
            entry = f"{scheme}://{e['HONLADER_DOMAIN']}" + ("" if default_port else f":{ext}")
            log(f"启动统一入口 Caddy {entry}")
            builders["proxy"]().start()
            probe = f"{entry}/ui/account/" if roles["account_web"] else (f"{entry}/ui/console" if roles["web"] else f"{entry}/api/v1/health")
            if analytics_proxy_only(rt):
                probe = entry + "/_hl/analytics/ready"
            wait_until("统一入口 Caddy", lambda: http_ok(
                probe, insecure=(scheme == "https")), 60, abort=restart_event)

        if roles["zitadel"]:
            try:
                rt.bind_domains()
            except Exception as exc:
                log(f"域名自动绑定失败（不影响主域名）: {exc}")
            try:
                rt.apply_branding()
            except Exception as exc:
                log(f"品牌设置下发失败（不影响启动）: {exc}")
            try:
                rt.sync_login_v2()
            except (OSError, ValueError, RuntimeError, http.client.HTTPException) as exc:
                log(f"警告：实例 Login V2 同步失败，登录可能仍使用旧配置。{exc}")

        log(f"HonLader 本机服务就绪: {', '.join(active)}")
        log(f"数据目录: {rt.root}")

        restarts: dict[str, int] = {}
        (rt.run_dir / "restart.flag").unlink(missing_ok=True)
        while not stop_event.is_set():
            if restart_event.is_set():
                raise RestartRequested()
            time.sleep(2)
            for name, svc in services.items():
                if not svc.alive():
                    count = restarts.get(name, 0) + 1
                    restarts[name] = count
                    log(f"{name} 退出，正在重启（第 {count} 次）")
                    builders[name]().start()
    except RestartRequested:
        (rt.run_dir / "restart.flag").write_text(str(os.getpid()), encoding="utf-8")
        shutdown()
        os.execv(sys.executable, [sys.executable, *launcher_argv])
    finally:
        shutdown()
        (rt.run_dir / "restart.flag").unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="HonLader-server 统一启动器 / Unified launcher")
    parser.add_argument("data_dir", type=Path, nargs="?",
                        help="数据目录（包含 config.yaml、secrets.env、data/；--restart/--stop/--status 可省略）")
    parser.add_argument("--analytics-pair", action="store_true", help="生成一次性统计节点配对码（10 分钟内有效）")
    parser.add_argument("--bootstrap-only", action="store_true", help="仅初始化数据目录，不启动服务")
    parser.add_argument("--status", action="store_true", help="查看各服务健康状态")
    parser.add_argument("--reset-admin-password", action="store_true", help="重置 Console 管理员密码")
    parser.add_argument("--restart", action="store_true", help="原地重启运行中的服务（重新执行原参数）")
    parser.add_argument("--stop", action="store_true", help="停止运行中的服务")
    args = parser.parse_args()

    if args.restart and args.stop:
        parser.error("--restart 与 --stop 不能同时使用")
    if args.restart:
        cli_restart(args.data_dir)
        return
    if args.stop:
        cli_stop(args.data_dir)
        return
    if args.data_dir is None:
        _, args.data_dir = resolve_running(None)

    rt = Runtime(args.data_dir)
    if args.analytics_pair:
        import hl_analytics
        print(hl_analytics.pair_code(rt.data))
        return
    if args.bootstrap_only:
        rt.bootstrap()
        log("初始化完成")
        return
    if not rt.config_file.is_file():
        rt.bootstrap()
    rt.load()
    if args.status:
        rt.status()
    elif args.reset_admin_password:
        rt.reset_admin_password()
    else:
        supervisor(rt)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[supervisor] 错误: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
