# HonLader-server

<p align="center">
  <img src="image.jpg" alt="HonLader" width="240" />
</p>

HonLader 本地/分布式运行器：一个 Python 文件管理 PostgreSQL、Redis、ZITADEL、HonLader-login、Console BFF 的初始化、启动、日志汇总与守护。不依赖 systemd、Docker 或 process-compose；可直接运行，也可由 [orckit](https://github.com/dominicbartl/orckit) 等进程管理器托管。

## 登录 UI

启用本机 login 角色时，只加载 [HonLader-login](https://github.com/HonLaderDev/HonLader-login) 的独立 Node 发布版。在 HonLader-server 目录执行以下准备工作，已有源码时跳过 clone。

```bash
git clone https://github.com/HonLaderDev/HonLader-login.git ../HonLader-login
(cd ../HonLader-login && npm ci && npm run build)
```

启动器读取 `paths.login_dist` 下的 `current`。相对路径从 HonLader-server 的父目录解析。旧配置中的归档字段可删除，旧数据目录的解压文件不再使用。升级时先确认构建成功，再重启进程。缺少发布标记、构建 ID 或服务端入口会中止启动，不能回退到旧包。

公开地址 `endpoints.login_base_uri` 应包含 `/ui/v2/login/`，该前缀是登录协议页面路径。远端部署将这一前缀的全部请求交给 HonLader-login，并设置正确的身份 API 地址。仅承担 login 的机器可以关闭其他角色，无需设置数据库端点。只提供 Login Client 凭据、独立的会话签名材料和必要的运行配置。

## 快速开始

```bash
python3 honlader_server.py <数据目录>
```

只需一个参数：数据目录。目录不存在或缺少配置时会自动初始化，然后启动本机承担的服务并守护；所有服务日志按 `[postgres]` / `[redis]` / `[zitadel]` / `[login]` / `[console-bff]` 前缀统一输出到当前终端，同时写入 `<数据目录>/data/logs/<name>.log`。任一服务退出会自动重启，Ctrl-C / SIGTERM 优雅停全栈。

也可先只初始化：

```bash
python3 honlader_server.py <数据目录> --bootstrap-only
```

## 数据目录结构

```
<数据目录>/
├── config.yaml       # 统一非敏感配置（中文注释）
├── secrets.env       # 敏感配置（chmod 600，禁止提交 Git）
└── data/
    ├── pg/           # PostgreSQL PGDATA（仅本机运行 PostgreSQL 时使用）
    ├── redis/        # Redis 数据
    ├── run/          # pid、unix socket、launcher.argv、restart.flag
    ├── logs/         # 各服务日志
    └── *.pat / system-user-1.pem / system-user-1.pub
```

## 配置

`config.yaml` 示例（首次启动自动生成，含中文注释）：

```yaml
stack:
  name: main

# 本机承担的角色；false 表示不启动，改用 endpoints 中的远端地址
roles:
  postgres: true
  redis: true
  zitadel: true
  login: true
  console_bff: true

# 角色为 false 时必须填写对应远端地址
endpoints:
  postgres_host:
  postgres_port:
  redis_host:
  redis_port:
  zitadel_api_url:
  zitadel_external_url:
  login_base_uri:
  console_bff_url:

network:
  domain: localhost           # 主域名（ZITADEL ExternalDomain / OIDC issuer）
  extra_domains: [127.0.0.1]  # 额外绑定域名，启动时自动通过 System API 注册
  external_port: 8080
  zitadel_port: 8081
  login_port: 3000
  postgres_port: 5432
  redis_port: 6379
  local_bind: 127.0.0.1       # 本机 PG/Redis 监听地址

paths:
  console_bff_root:           # 留空默认 ../HonLader-console-bff
  console_web_dist:           # 留空默认 ../HonLader-console-web/dist
  login_dist:                 # 默认 ../HonLader-login/dist，包含 current 发布版

postgres:
  database: zitadel
  admin_user: postgres
  user: zitadel
```

`secrets.env` 存放 `ZITADEL_MASTERKEY`、`ZITADEL_SESSION_COOKIE_SECRET`、数据库密码、初始管理员密码、Console BFF 机密，以及跨设备运行 HonLader-login 时所需的 `ZITADEL_LOGIN_CLIENT_PAT`。多机部署时按角色分别配置，只向各节点提供所需的机密。

## 拆分部署

同一套配置可把服务拆到不同设备，例如：

| 设备 | roles | 需要填写的 endpoints |
| --- | --- | --- |
| A | `zitadel` | `postgres_host`、`redis_host` |
| B | `postgres`、`redis` | 无 |
| C | `login` | `zitadel_api_url`，并在 secrets.env 填 `ZITADEL_LOGIN_CLIENT_PAT` |
| D | `console_bff` | `postgres_host`、`redis_host`、`zitadel_api_url` |

启动前会等待所需远端依赖就绪；`--status` 会显示本机角色与各远端端点状态。

## 运维命令

`data_dir` 可省略；省略时自动探测运行中的实例，探测不到或多个实例时直接报错并提示指定目录。

```bash
python3 honlader_server.py --status                 # 查看健康状态
python3 honlader_server.py --restart                # 原地重启（重新执行原命令行参数）
python3 honlader_server.py --stop                   # 停止运行中的服务
python3 honlader_server.py <数据目录> --reset-admin-password
```

`--restart` 通过 `SIGHUP` 通知运行中的启动器先停掉本机服务，再以**原 PID 原地 `os.execv` 重跑自身**，因此代码与配置改动会生效，且由 orckit 托管时 PID 不变、不会触发 `failed`。命令会阻塞等待新版本就绪后返回。

## 与 orckit 配合

在 orckit 工作区的 `orckit.yaml` 中把 HonLader-server 作为单个进程托管。**orckit 的 `cwd` 与 `logs.dir` 相对调用 `orc` 时的工作目录解析，因此必须使用绝对路径**（路径按实际部署位置替换）：

```yaml
logs:
  enabled: true
  dir: /srv/honlader/orc/.orckit/logs

processes:
  honlader-server:
    command: python3 /srv/honlader/HonLader-server/honlader_server.py /srv/honlader/orc/HonLader-server
    cwd: /srv/honlader/orc
    url: http://localhost:8080/ui/console/
    ports: [8080, 8081, 3000, 5432, 6379]
    ready:
      type: http
      url: http://localhost:8080/api/v1/health
      timeout_ms: 240000
```

之后无论从哪个目录执行 `orc start -c /srv/honlader/orc/orckit.yaml` 都能正常工作；用 `python3 honlader_server.py --restart` 即可原地重启，无需在 orckit 面板操作。

## SysVIPC 兼容库

Android/Termux 等内核可能不支持 SysVIPC。启动器会先探测 `shmget`：仅在不支持且本机运行 PostgreSQL 时，才用 `gcc` 把 `vendor/libshmem_memfd.c` 编译为 `vendor/libshmem_memfd.so`（已 gitignore），并只对 PostgreSQL 进程注入 `LD_PRELOAD` 与 `-c dynamic_shared_memory_type=mmap`。支持 SysVIPC 的内核不会构建或加载该库。

## 依赖

- Python 3.10+（仅标准库）
- PostgreSQL（`initdb` / `postgres` / `psql`）、Redis（`redis-server` / `redis-cli`）
- ZITADEL、Node.js（HonLader-login）
- Console BFF 二进制与前端发布目录（由 `HonLader-console-bff` / `HonLader-console-web` 提供；前端原子发布见 `HonLader-console-web/scripts/release.sh`）
- `openssl`、`curl`、`gcc`（仅在需要构建 SysVIPC 兼容库时）
