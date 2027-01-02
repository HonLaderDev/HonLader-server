# HonLader-server

<p align="center">
  <img src="image.jpg" alt="HonLader" width="240" />
</p>

HonLader 本地/分布式运行器：一个 Python 文件管理 PostgreSQL、Redis、ZITADEL、HonLader-login、Console BFF、Caddy 统一入口与可选远程 MCP 的初始化、启动、日志汇总与守护。不依赖 systemd、Docker 或 process-compose；可直接运行，也可由 [orckit](https://github.com/dominicbartl/orckit) 等进程管理器托管。

**访问统计**　启用 `roles.umami` 后，同机应用共用一个统计进程和独立的统计库，每个应用分配独立站点。详见[单机多站点与跨服务器部署](analytics/README.md)。

**单端口入口**：`roles.proxy: true` 时由 Caddy 把 Console、登录页、ZITADEL 协议与远程 MCP 统一到一个端口，其余 HTTP 服务只绑定 `network.local_bind`。本地用 HTTP，公网只需把 `external_scheme` 改为 `https` 即可启用自动证书。

**独立 Web**：`roles.web: true` 让 Caddy 在该节点静态托管 `HonLader-console-web/dist/current`，浏览器通过 `web.api_base_url` 跨域调用另一台机器上的 Console BFF；Web 与 BFF 可完全分离部署。

## 登录 UI

启用本机 login 角色时，只加载 [HonLader-login](https://github.com/HonLaderDev/HonLader-login) 的独立 Node 发布版。构建机使用 Node.js 24 和 pnpm 11.25.0。在 HonLader-server 目录执行以下准备工作，已有源码时跳过 clone。

```bash
git clone https://github.com/HonLaderDev/HonLader-login.git ../HonLader-login
(cd ../HonLader-login && pnpm install --frozen-lockfile && pnpm run build)
```

启动器读取 `paths.login_dist` 下的 `current`。相对路径从 HonLader-server 的父目录解析。旧配置中的归档字段可删除，旧数据目录的解压文件不再使用。升级时先确认构建成功，再重启进程。缺少发布标记、构建 ID 或服务端入口会中止启动，不能回退到旧包。

公开地址 `endpoints.login_base_uri` 应包含 `/ui/v2/login/`，该前缀是登录协议页面路径。远端部署将这一前缀的全部请求交给 HonLader-login，并设置正确的身份 API 地址。仅承担 login 的机器可以关闭其他角色，无需设置数据库端点。只提供 Login Client 凭据、独立的会话签名材料和必要的运行配置。

### 已有实例的登录版本

启用 `roles.zitadel` 的节点在服务就绪并尝试绑定域名后，通过本机 ZITADEL 的 `/v2/features/instance` 读取登录配置。启动器会为整个实例启用 `loginV2.required`，将 `baseUri` 同步到公开登录地址。默认单机地址为 `http://localhost:8080/ui/v2/login/`。跨机器部署时，请在身份节点的 `endpoints.login_base_uri` 填写浏览器能访问的完整地址，并确保网关已转发登录路径。

同步复用本机初始化时生成的 `data/admin.pat`，只通过回环地址访问身份服务。无需给登录节点或浏览器提供管理凭据。配置一致时跳过写入，有差异时仅提交 `loginV2` 并回读确认。同步失败时启动器会发出警告并继续运行，请检查身份节点上的凭据、域名和登录入口。

验证时从 Console 重新发起登录，确认授权端点跳到 `/ui/v2/login/` 下的页面。已打开的旧登录流程不会自动迁移。

## 快速开始

```bash
python3 honlader_server.py <数据目录>
```

只需一个参数：数据目录。目录不存在或缺少配置时会自动初始化，然后启动本机承担的服务并守护；所有服务日志按 `[postgres]` / `[redis]` / `[zitadel]` / `[login]` / `[console-bff]` / `[mcp]` / `[ops]` / `[proxy]` 前缀统一输出到当前终端，同时写入 `<数据目录>/data/logs/<name>.log`。任一服务退出会自动重启，Ctrl-C / SIGTERM 优雅停全栈。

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
    ├── run/          # pid、unix socket、launcher.argv、restart.flag、Caddyfile
    ├── logs/         # 各服务日志
    ├── caddy-home/   # Caddy 本地证书与配置存储（保证数据自包含）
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
  ops: false
  mcp: false
  proxy: true
  web: false             # 本机独立托管 Console Web（需同时开启 proxy）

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
  mcp_url:

network:
  domain: localhost           # 主域名（ZITADEL ExternalDomain / OIDC issuer）
  extra_domains: [127.0.0.1]  # 额外绑定域名，启动时自动通过 System API 注册
  external_scheme: http       # 本地 http；公网 https（自动申请证书）
  external_port: 8080         # 唯一对外入口端口（Caddy）
  console_bff_port: 8082      # Console BFF 内部端口（仅回环）
  zitadel_port: 8081
  login_port: 3000
  postgres_port: 5432
  redis_port: 6379
  ops_port: 9091
  mcp_host: 127.0.0.1
  mcp_port: 9092
  local_bind: 127.0.0.1       # 本机内部服务监听地址

paths:
  console_bff_root:           # 留空默认 ../HonLader-console-bff
  console_web_dist:           # 留空默认 ../HonLader-console-web/dist
  login_dist:                 # 默认 ../HonLader-login/dist，包含 current 发布版
  mcp_root:                   # 默认 ../HonLader-mcp
  caddy_binary:               # 默认使用系统 PATH 中的 caddy，缺失时自动安装到 /usr/local/bin

mcp:
  public_url:                 # 留空自动推导为 <issuer>/mcp（本地 HTTP 与公网 HTTPS 均走 Caddy）

# 独立 Web：web.url 留空表示 Web 由 BFF 同源托管；填写后 Web 与 BFF 分离，浏览器跨域调用 BFF
web:
  url:                        # 独立 Web 对外地址，例 http://localhost:3001
  api_base_url:               # 浏览器调用 BFF 的地址，例 http://localhost:8080；留空同 BFF 对外地址
  origins:                    # 允许跨域访问 BFF 的 Origin 白名单，逗号分隔；留空由 web.url 推导
  cookie_samesite: lax        # lax / none；跨站 HTTPS 需 none（自动开启 Secure Cookie）

brand:
  name: HonLader             # 实例名与默认组织名（决定组织域名 honlader.<domain> 与管理员邮箱后缀）
  admin_username: admin      # 初始管理员账号为 <admin_username>@<org-slug>.<domain>
  primary_color: "#5469d4"   # 登录页主色；disable_watermark / hide_login_name_suffix 默认 true
  logo:                      # 登录页 Logo 路径，留空使用仓库 image.jpg
  icon:                      # 登录页图标/favicon 路径，留空不上传

postgres:
  database: zitadel
  admin_user: postgres
  user: zitadel
```

`secrets.env` 存放 `ZITADEL_MASTERKEY`、`ZITADEL_SESSION_COOKIE_SECRET`、数据库密码、初始管理员密码（`ZITADEL_LOCAL_ADMIN_PASSWORD`，默认 `Admin123!Local`）、Console BFF 机密，以及跨设备运行 HonLader-login 时所需的 `ZITADEL_LOGIN_CLIENT_PAT`。多机部署时按角色分别配置，只向各节点提供所需的机密。

品牌化在首次初始化时写入实例名、组织名、管理员账号与登录页配色；运行时下发 Logo/图标并把实例默认邮件文案中的 ZITADEL 字样替换为 `brand.name`。已初始化的实例如需改名，可删除数据目录重新初始化。

## 统一入口（Caddy）

`roles.proxy: true` 时启动器按 `config.yaml` 生成 `<数据目录>/data/run/Caddyfile` 并拉起 Caddy，Host 头原样透传（ZITADEL 按 Host 解析实例，Console BFF 校验规范 Host），`/mcp` 禁用缓冲以支持流式响应：

| 路径 | 上游 | 说明 |
| --- | --- | --- |
| `/ui/v2/login*` | HonLader-login | 保留 `/ui/v2/login` 前缀 |
| `/mcp` | 远程 MCP | 仅在启用 `roles.mcp` 时注册 |
| `/ui/console/runtime-config.js` | 启动器生成 | 注入 `window.__CONSOLE_API_BASE__`，仅 `roles.web` 节点 |
| `/ui/console*` | 静态 Web | 仅 `roles.web` 节点，托管 `dist/current` |
| 其余路径 | Console BFF | 由 BFF 继续反代 ZITADEL 协议与管理 API；独立 Web 节点返回 404 |

受控运维组件 `127.0.0.1:9091` 不挂到公网入口，只由 BFF 调度。Caddy 使用系统安装的二进制：优先 `paths.caddy_binary`，其次系统 `PATH`（`caddy`），缺失时自动下载安装到 `/usr/local/bin/caddy`，不再在数据目录保存副本；本地证书与配置仍写入 `data/caddy-home`。

- **本地 HTTP**：`external_scheme: http`、`external_port: 8080`，issuer 保持 `http://localhost:8080`，MCP 走 `http://localhost:8080/mcp`。
- **公网 HTTPS**：`external_scheme: https`、`domain: auth.example.com`、`external_port: 443`，Caddy 自动申请证书；issuer、`CONSOLE_MCP_BASE_URL`、`CONSOLE_MCP_PUBLIC_URL` 与 Origin 白名单统一推导。本地 HTTPS 测试（如 `localhost:8443`）使用 `tls internal` 自签证书。

切换 HTTP/HTTPS 会改变 OIDC issuer，已建立的 MCP 授权连接需要重新授权。

## 拆分部署

同一套配置可把服务拆到不同设备，例如：

| 设备 | roles | 需要填写的 endpoints |
| --- | --- | --- |
| A | `zitadel` | `postgres_host`、`redis_host` |
| B | `postgres`、`redis` | 无 |
| C | `login` | `zitadel_api_url`，并在 secrets.env 填 `ZITADEL_LOGIN_CLIENT_PAT` |
| D | `console_bff` | `postgres_host`、`redis_host`、`zitadel_api_url` |
| E | `proxy` | `console_bff_url`、`login_base_uri`、`mcp_url`（按需要转发的目标填写） |
| F | `web`、`proxy` | `console_bff_url`；设置 `web.url` 与 `web.api_base_url` |

启动前会等待所需远端依赖就绪；`--status` 会显示本机角色与各远端端点状态。

### Web 与 BFF 分离（两个对外端口）

典型部署：A 机跑 `proxy + console_bff + mcp`（对外 `8080`），B 机跑 `web + login`（对外 `3001`）。两份配置共用 `web` 段：

```yaml
# A 机（Console BFF 节点）
roles: { console_bff: true, proxy: true, mcp: true, /* 其余按实际 */ }
network: { domain: localhost, external_scheme: http, external_port: 8080 }
web:
  url: http://localhost:3001       # 指向 B 机 Web 地址
  api_base_url: http://localhost:8080
  cookie_samesite: lax             # 跨站 HTTPS 域名时改为 none（自动启用 Secure Cookie）
```

```yaml
# B 机（Web + Login 节点）
roles: { web: true, login: true, proxy: true, /* 其余 false */ }
network: { domain: localhost, external_scheme: http, external_port: 3001 }
endpoints:
  console_bff_url: http://localhost:8080
  zitadel_api_url: http://<A机>:8081
web:
  url: http://localhost:3001
  api_base_url: http://localhost:8080
```

B 机的 Caddy 在 `<数据目录>/data/run/runtime-config.js` 写入 `window.__CONSOLE_API_BASE__`，前端 `index.html` 在加载脚本前引入 `/ui/console/runtime-config.js`，因此同一份 `dist/current` 发布包可按节点配置指向不同 BFF，无需重新构建。A 机 BFF 收到 `CONSOLE_WEB_URL` / `CONSOLE_WEB_ORIGINS` 后，登录回跳、登出页面与 MCP 审批链接都指向 Web 节点，并对白名单 Origin 开放带凭据的 CORS。

跨站 HTTPS（Web 与 BFF 不同注册域名）必须设置 `web.cookie_samesite: none`，启动器会同时打开 `CONSOLE_SECURE_COOKIE=true`。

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

## 独立账号中心

账号中心由同级仓库 HonLader-account-web 和 HonLader-account-bff 提供。前端使用 `./scripts/release.sh` 发布到 `dist/current`，Caddy 直接读取。后端是独立进程 `account-bff`，默认监听 `127.0.0.1:8083`，由启动器守护并写入独立日志。前端发布和后端更新均无需重新构建 Console。

新版配置模板启用以下角色，升级旧配置时显式添加对应字段。

```yaml
roles:
  account_bff: true
  account_web: true
  proxy: true
network:
  account_bff_port: 8083
paths:
  account_bff_root: HonLader-account-bff
  account_web_dist: HonLader-account-web/dist
```

在本机开启 ZITADEL 时，启动器会在缺少 Account 配置时单独执行 Account 注册脚本。已存在的 `data/console-keys/account.json` 会迁移到 `data/account-keys/account.json`。Redis 键前缀为实例名加 `-account:`。升级后原门户会话需要重新建立，统一登录会话和 Console 会话互相独立。

分机部署时，在入口机启用 `account_web` 和 `proxy`，关闭 `account_bff` 并设置 `endpoints.account_bff_url` 指向可信内网 API 根地址。后端机可单独启用 `account_bff`，关闭代理与其他角色，配置 Redis、身份服务内网地址、对外 issuer 以及独立的 `paths.account_config`。对外保持同源，跨机连接使用受保护网络。`/ui/account/auth/callback` 和 `/api/account/*` 由 Caddy 转给 Account BFF，`/ui/account/*` 其余请求交给静态站点。`/` 进入账号中心。独立 Console Web 节点无需启用 Account 角色。
