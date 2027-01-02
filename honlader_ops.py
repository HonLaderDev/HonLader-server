#!/usr/bin/env python3
"""HonLader-server 目标端受控运维组件 / Controlled local ops agent.

只接受四项固定动作，绑定本机回环地址，不执行任何外部命令或路径参数。
Only four fixed actions are accepted; bound to loopback; no arbitrary command, path or env.

Usage / 用法:
    HONLADER_OPS_TOKEN=... HONLADER_OPS_PORT=9091 python3 honlader_ops.py <数据目录>
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import signal
import socket
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ACTIONS = frozenset({"stack_status", "stack_logs", "stack_restart", "stack_stop"})
SERVICES = ("postgres", "redis", "zitadel", "login", "console-bff", "account-bff", "mcp", "ops", "proxy", "web")
MAX_BODY = 4096
MAX_LOG_BYTES = 64 * 1024
REDACT = re.compile(
    r"(?i)(password|secret|token|authorization|cookie|\bpat\b)\s*[=:]\s*([^\s,;\"']+)")


def process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def http_ok(url: str, *, headers: dict[str, str] | None = None) -> bool:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=3) as resp:
            return 200 <= resp.status < 400
    except (urllib.error.URLError, OSError, ValueError):
        return False


def redact(text: str) -> str:
    return REDACT.sub(lambda m: f"{m.group(1)}=[redacted]", text)


class OpsAgent:
    def __init__(self, data_dir: Path, token: str, roles: dict[str, bool], cfg: dict[str, str]):
        self.data = data_dir.expanduser().resolve()
        self.run_dir = self.data / "data" / "run"
        self.logs_dir = self.data / "data" / "logs"
        self.token = token
        self.roles = roles
        self.cfg = cfg

    def status(self) -> dict:
        services = {}
        for name in SERVICES:
            pid_file = self.run_dir / f"{name}.pid"
            alive = False
            if pid_file.is_file():
                try:
                    alive = process_alive(int(pid_file.read_text(encoding="utf-8").strip()))
                except (ValueError, OSError):
                    alive = False
            services[name] = {"pid": alive, "enabled": self.roles.get(name.replace("-", "_"), False)}
        bind = self.cfg.get("HONLADER_LOCAL_BIND", "127.0.0.1")
        bff_port = self.cfg.get("HONLADER_CONSOLE_BFF_PORT", "8082")
        services["console-bff"]["ready"] = http_ok(
            f"http://{bind}:{bff_port}/api/v1/health",
            headers={"Host": self.cfg.get("HONLADER_CANONICAL_HOST", "localhost:8080")})
        if services["account-bff"]["enabled"]:
            host = self.cfg.get("network.local_bind", "127.0.0.1")
            port = self.cfg.get("network.account_bff_port", "8083")
            services["account-bff"]["ready"] = http_ok(f"http://{host}:{port}/healthz")
        login_port = self.cfg.get("HONLADER_LOGIN_PORT", "3000")
        services["login"]["ready"] = http_ok(
            f"http://{bind}:{login_port}/ui/v2/login/healthy")
        if services["proxy"]["enabled"]:
            scheme = self.cfg.get("HONLADER_EXTERNAL_SCHEME", "http")
            ext_port = self.cfg.get("HONLADER_EXTERNAL_PORT", "8080")
            domain = self.cfg.get("HONLADER_DOMAIN", "localhost")
            default_port = (scheme == "http" and ext_port == "80") or (scheme == "https" and ext_port == "443")
            entry = f"{scheme}://{domain}" + ("" if default_port else f":{ext_port}")
            probe = f"{entry}/ui/console" if self.roles.get("web") else f"{entry}/api/v1/health"
            services["proxy"]["ready"] = http_ok(probe)
        return {"status": "ok", "services": services}

    def logs(self, service: str, lines: int) -> dict:
        if service not in SERVICES:
            raise ValueError("unsupported service")
        lines = max(1, min(500, lines or 100))
        path = self.logs_dir / f"{service}.log"
        if not path.is_file():
            return {"service": service, "lines": [], "truncated": False}
        raw = path.read_bytes()[-MAX_LOG_BYTES:]
        text = redact(raw.decode("utf-8", errors="replace"))
        all_lines = text.splitlines()
        truncated = len(all_lines) > lines or len(raw) >= MAX_LOG_BYTES
        return {"service": service, "lines": all_lines[-lines:], "truncated": truncated}

    def restart(self) -> tuple[int, dict]:
        pid_file = self.run_dir / "launcher.pid"
        if not pid_file.is_file():
            return 503, {"code": "OPS_UNAVAILABLE", "message": "launcher not running"}
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
        except (ValueError, OSError):
            return 503, {"code": "OPS_UNAVAILABLE", "message": "invalid launcher pid"}
        if not process_alive(pid):
            return 503, {"code": "OPS_UNAVAILABLE", "message": "launcher process missing"}
        # 先返回受理结果，再异步投递信号：启动器重启/停机会关闭本组件，
        # 同步等待会导致 HTTP 连接中断。受理不代表执行完成，用 stack_status 复核就绪。
        threading.Timer(0.5, lambda: _signal_pid(pid, signal.SIGHUP)).start()
        return 202, {"status": "accepted", "action": "stack_restart",
                     "message": "restart queued; verify readiness with stack_status"}

    def stop(self) -> tuple[int, dict]:
        pid_file = self.run_dir / "launcher.pid"
        if not pid_file.is_file():
            return 503, {"code": "OPS_UNAVAILABLE", "message": "launcher not running"}
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
        except (ValueError, OSError):
            return 503, {"code": "OPS_UNAVAILABLE", "message": "invalid launcher pid"}
        threading.Timer(0.5, lambda: _signal_pid(pid, signal.SIGTERM)).start()
        return 202, {"status": "accepted", "action": "stack_stop",
                     "message": "stack stopping; restart via orc or the host process manager"}


def _signal_pid(pid: int, sig: int) -> None:
    try:
        os.kill(pid, sig)
    except OSError:
        pass


def make_handler(agent: OpsAgent):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args) -> None:
            pass

        def send_json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer ") or not hmac.compare_digest(
                    auth[7:].strip(), agent.token):
                self.send_json(401, {"code": "UNAUTHORIZED"})
                return
            action = self.path.strip("/").split("/")[-1]
            if action not in ACTIONS or self.path != "/ops/" + action:
                self.send_json(404, {"code": "NOT_FOUND"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self.send_json(400, {"code": "VALIDATION_ERROR"})
                return
            if length < 0 or length > MAX_BODY:
                self.send_json(400, {"code": "VALIDATION_ERROR"})
                return
            try:
                params = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(params, dict):
                    raise ValueError("body must be an object")
                if params.get("action") != action:
                    raise ValueError("action mismatch")
            except (ValueError, UnicodeDecodeError):
                self.send_json(400, {"code": "VALIDATION_ERROR"})
                return
            try:
                if action == "stack_status":
                    self.send_json(200, agent.status())
                elif action == "stack_logs":
                    self.send_json(200, agent.logs(str(params.get("service", "")), int(params.get("lines", 100) or 100)))
                elif action == "stack_restart":
                    status, payload = agent.restart()
                    self.send_json(status, payload)
                else:
                    status, payload = agent.stop()
                    self.send_json(status, payload)
            except ValueError as exc:
                self.send_json(400, {"code": "VALIDATION_ERROR", "message": str(exc)})
            except OSError as exc:
                self.send_json(503, {"code": "OPS_UNAVAILABLE", "message": str(exc)})

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="HonLader-server controlled ops agent")
    parser.add_argument("data_dir", type=Path, help="实例数据目录")
    args = parser.parse_args()
    token = os.environ.get("HONLADER_OPS_TOKEN", "")
    if not token:
        print("缺少 HONLADER_OPS_TOKEN", file=sys.stderr)
        sys.exit(1)
    host = os.environ.get("HONLADER_OPS_HOST", "127.0.0.1")
    port = int(os.environ.get("HONLADER_OPS_PORT", "9091"))
    cfg = parse_simple_config(args.data_dir / "config.yaml")
    roles = {k.split(".", 1)[1]: v.strip().lower() == "true"
             for k, v in cfg.items() if k.startswith("roles.")}
    roles["ops"] = True
    agent = OpsAgent(args.data_dir, token, roles, cfg)
    server = ThreadingHTTPServer((host, port), make_handler(agent))
    print(f"[ops] listening on {host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def parse_simple_config(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    section = ""
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        line = line.strip()
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key, value = key.strip(), value.strip()
        if indent == 0:
            section = key
            continue
        out[f"{section}.{key}"] = value
    return out


if __name__ == "__main__":
    main()
