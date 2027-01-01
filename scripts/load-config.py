#!/usr/bin/env python3
"""Emit shell exports from the HonLader-server unified config.yaml.

将 HonLader-server 统一配置 config.yaml 转换为 shell 环境变量导出。
Only non-secret values belong in config.yaml; secrets live in secrets.env.
仅非敏感配置放在 config.yaml；敏感信息放在 secrets.env。
"""

import shlex
import sys

# config.yaml 字段 -> 环境变量 / config.yaml key -> environment variable
FIELDS = {
    "stack.name": "HONLADER_STACK",
    "network.domain": "HONLADER_DOMAIN",
    "network.external_port": "HONLADER_EXTERNAL_PORT",
    "network.zitadel_port": "ZITADEL_PORT",
    "network.login_port": "HONLADER_LOGIN_PORT",
    "network.postgres_port": "HONLADER_PG_PORT",
    "network.redis_port": "HONLADER_REDIS_PORT",
    "network.extra_domains": "HONLADER_EXTRA_DOMAINS",
    "paths.console_bff_root": "CONSOLE_BFF_ROOT",
    "paths.console_web_dist": "CONSOLE_WEB_DIST",
    "paths.login_archive": "ZITADEL_LOGIN_ARCHIVE",
    "postgres.database": "ZITADEL_DATABASE_POSTGRES_DATABASE",
    "postgres.admin_user": "ZITADEL_DATABASE_POSTGRES_ADMIN_USERNAME",
    "postgres.user": "ZITADEL_DATABASE_POSTGRES_USER_USERNAME",
}


def parse(path):
    """Parse the small curated YAML subset used by config.yaml."""
    values = {}
    section = ""
    with open(path, encoding="utf-8") as fp:
        for lineno, raw in enumerate(fp, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            # 去掉行尾注释（仅匹配空白后的 #）/ strip trailing comment after whitespace
            parts = line.split(" #", 1)
            line = parts[0].strip()
            if ":" not in line:
                raise ValueError(f"{path}:{lineno}: expected 'key: value'")
            key, value = line.split(":", 1)
            key, value = key.strip(), value.strip()
            if not value:
                section = key
                continue
            if value.startswith("[") and value.endswith("]"):
                items = [i.strip().strip("\"'") for i in value[1:-1].split(",") if i.strip()]
                value = " ".join(items)
            else:
                value = value.strip("\"'")
            values[f"{section}.{key}" if section else key] = value
    return values


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "config.yaml"
    try:
        values = parse(path)
    except OSError as exc:
        raise SystemExit(f"cannot read {path}: {exc}")
    except ValueError as exc:
        raise SystemExit(str(exc))

    for key, env_name in FIELDS.items():
        if key in values:
            print(f"export {env_name}={shlex.quote(values[key])}")


if __name__ == "__main__":
    main()
