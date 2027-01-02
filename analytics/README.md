# 一台服务器共用一个 Umami

同一主机选择一个 HonLader-server 数据目录管理统计。只在该目录开启一次 `roles.umami`。同机其他应用和其他 HonLader-server 实例的反向代理把采集请求转发给这个进程。新增应用只增加站点配置，端口、进程和数据库保持不变。不同服务器各自保存数据。

## 安装与启动

使用 Node.js 24、pnpm 12.3.4 和 PostgreSQL。从 HonLader-server 仓库运行

```sh
bash analytics/build.sh ../umami
```

脚本会在目录不存在时克隆上游 Umami v3.6.0，校验固定提交，使用上游锁文件和 Prisma 生成客户端。脚本把上游采集和只读统计处理器打包到该目录的 honlader-node.mjs。运行时保留整个上游目录、依赖、迁移文件和许可证。这个部署没有单独的 Umami 管理界面。更新版本时应先在独立数据库上验证上游迁移、指标和响应格式。

在已有 config.yaml 中合并以下字段。默认关闭统计。多机部署时每台主机都要使用稳定且唯一的 node_id，以字母开头，只含字母、数字、下划线、连字符。

```yaml
roles:
  umami: true
analytics:
  node_id: east
  name: 华东业务机
  port: 3100
  # root: /srv/umami
  # sites: login,account,console
```

内置站点随本机页面角色创建。可用 `sites` 明确指定，纯业务主机填 `none`。保留同一站点的 key，重启会沿用原 website ID。仅部署统计且已有反向代理的主机可关闭 postgres、redis、zitadel、login、console_bff、account_bff、account_web、web、ops、mcp 和 proxy 角色，在 secrets.env 设置 HL_UMAMI_DATABASE_URL，指向本机独立的空 PostgreSQL 数据库。启用本机 postgres 角色时会自动创建 honlader_analytics 库和同名角色。请勿复用已有业务库，初始化会执行 Umami 迁移并停用默认出厂账号。

```sh
python3 honlader_server.py /srv/honlader --restart
python3 honlader_server.py /srv/honlader --status
```

首次启动去掉 --restart。运行目录下 data/umami.json 包含稳定站点 ID 和私密凭据，请和统计库一起备份。data/analytics-local.json 和 data/run/analytics-nodes.json 含节点密钥，仅供服务端使用，文件权限为 0600。禁止提交到 Git、打包到前端或放到静态站点根目录。

## 用 Console 管理站点

登录实例管理员账号，打开「管理 → 访问统计」。概览的「节点状态」也有入口。

- 「统计节点」会检查当前连接。本机节点在启动时自动注册。点击「检查连接」可重试，「同步站点」会重新读取节点清单，不会复制事件。
- 「站点管理」选择可写节点，点击「新建站点」，选择所属组织，填写名称、固定标识、允许来源和页面别名。每行一个来源，如 `https://shop.example.org`，不带路径和末尾斜杠。页面别名用英文逗号或换行分隔。Console 创建的站点保存后立即生效，可编辑名称、来源、页面别名或暂停采集。标识和组织固定。内置站点和旧文件站点由部署配置维护，页面只读。
- 「应用绑定」选择组织、项目和 OIDC 应用，选中空闲站点后点击「绑定站点」。复制代码并设置同源采集代理，详见下文。组织管理员也可继续从「项目与应用 → 访问统计」完成授权范围内的绑定与解绑。
- 节点配对、同步、断开与站点修改需要 Console 实例管理员的浏览器会话。修改操作有 CSRF 校验和操作审计，长期管理凭据保存在服务端。业务站点需完成绑定才会显示在概览中。

### 独立 Web 入口复用同机统计

例如主栈在 8080、Console Web 在 3001。主栈开启 `roles.umami`，将 `web.url` 设为 `http://localhost:3001`，内置 Console 会同时接受两个入口的来源。独立 Web 栈保留原有角色，并在它自己的 config.yaml 里合并以下字段，重启两个入口。仅转发采集路径，不需要第二个数据库。

```yaml
roles:
  umami: false
analytics:
  collector_port: 3100
```

### 远程节点配对

1. 远端按上文构建并启动新版统计服务。为节点分配唯一的 `analytics.node_id`，同一 ID 不可重复注册。只运行统计的机器使用 `analytics.sites: none`。中心需要可访问的 HTTPS 地址并信任证书签发机构。
2. 远端使用内置 Caddy 直连时合并以下配置，示例中的地址替换为实际值。`center_ip` 是中心 BFF 的实际直连来源 IP，不能填写共享前置代理的 IP。默认不开启管理路由。自备代理时仅对中心来源开放 `POST /_hl/node/pair`、`GET/POST/PUT /_hl/node/sites`、`GET /api/websites/*`，代理至本机 3100 端口，保留 Authorization，禁用凭据日志与缓存。

```yaml
roles:
  umami: true
  proxy: true
network:
  domain: analytics-east.example.org
  external_scheme: https
  external_port: 443
analytics:
  node_id: east
  name: 华东服务器
  center_ip: 10.1.0.10
  sites: none
```

3. 重启远端后在远端运行 `python3 honlader_server.py /srv/honlader --analytics-pair`。命令只打印一次性配对码，10 分钟有效，重新生成会替换旧码。请在受信任的终端中执行。
4. 在中心「统计节点 → 添加节点」输入节点 HTTPS 源地址和配对码。确认后自动读取节点 ID、名称与站点，中心无需重启。若站点在远端文件里发生变化，点击「同步站点」刷新。配对码已消费但注册失败时，检查节点 ID 冲突与中心数据目录写权限，再生成新码。
5. 已配对节点可二次确认断开。先解除全部应用绑定。断开会移除中心的登记与凭据副本，保留远程进程、数据与采集配置。停止远端授权还需从远端的访问控制中移除中心地址。

中心 `data/analytics-managed.json` 持久化配对信息和站点清单，节点 `data/umami.json` 保存受管站点配置、稳定 ID 与凭据。备份这两个私有文件时应使用和数据库凭据相同的保护措施。仅通过配对或原有文件方式之一接入同一节点。

## 使用配置文件添加业务站点（兼容旧部署）

在运行目录的 analytics-sites.json 维护业务站点数组。每个组织、每个应用使用独立站点。站点别名和页面别名以小写字母开头，最长 64 位，仅含小写字母、数字、下划线和连字符。每站最多 200 个页面别名。来源填写精确的协议、域名和非默认端口，末尾不加斜杠。

```json
[
  {"key":"store","name":"商城","orgId":"123","origins":["https://shop.example.org"],"pages":["home","cart","checkout"]},
  {"key":"docs","name":"帮助中心","orgId":"123","origins":["https://docs.example.org"],"pages":["home","article"]}
]
```

1. 重启节点。若中心在其他机器上，同步更新下节的清单并重启中心。
2. 在 Console 的「项目与应用」选择对应组织、项目和 OIDC 应用，点击「访问统计」，选择节点与空闲站点并绑定。绑定时会校验项目、应用类型和组织。每个应用在每台主机最多绑定一个站点。
3. 复制面板中的代码，在页面首次显示和 SPA 页面切换时调用一次。React 项目也可使用 `@honlader/ui/analytics` 的 `usePageView('store', 'cart')`。不要用完整路径、订单号或查询参数生成别名。
4. 在应用自己的入口把同源采集路径代理到本机统计服务。HonLader 自带的 Caddy 在启用 umami 时已配置。独立站点的 Caddy 示例见下。若前面还有负载均衡器，按实际可信代理配置客户端 IP。不要直接信任浏览器传入的转发头。

```caddyfile
handle /_hl/analytics/view {
    reverse_proxy 127.0.0.1:3100 {
        header_up X-HL-IP {remote_host}
        header_up -Cookie
        header_up -Authorization
        header_up -Referer
    }
}
```

5. 打开应用后在 Console 概览按应用筛选，或在绑定面板检查连接。解除绑定需确认，只移除中心映射。停采还需移除业务前端上报或节点站点配置。更换业务或组织应使用全新的 key，避免继承历史数据。

## 跨服务器只读查询（兼容旧部署）

节点只监听 127.0.0.1。使用内网 HTTPS 代理向中心开放只读路径，限制来源为中心的真实内网 IP，并由中心信任证书签发机构。示例 IP 和域名需替换为实际值。

```caddyfile
analytics-east.example.org {
    @center {
        remote_ip 10.1.0.10
        method GET
        path /api/websites/*
    }
    handle @center {
        reverse_proxy 127.0.0.1:3100
    }
    handle {
        respond 404
    }
}
```

将远端 data/analytics-local.json 中的对象通过受保护的渠道复制到中心运行目录 analytics-nodes.json 的 JSON 数组内，每个节点一个对象。只将 url 字段改为内网 HTTPS 源地址，例为 `https://analytics-east.example.org`。不附加路径或末尾斜杠。保留该节点的 id、name、token 和 sites。文件设为 0600。中心本机节点自动合并，无需重复添加。这种接入方式只允许读取报表，站点由远端部署配置维护。

中心只持久化节点配置、应用映射和操作审计。浏览器请求概览时，Console BFF 根据当前权限并行查询，最多同时请求 8 个节点、每节点 3 个站点，单节点预算 3 秒，整体预算 6 秒。不可用站点不纳入合计，部分失败时隐藏环比。报表响应禁用缓存，离开概览后前端释放查询。没有后台同步访问事件的任务。

## 权限与口径

Console 管理员可以查看全部站点。其他用户在 Console BFF 的 CONSOLE_GRANTS 中按角色或用户配置。业务组织 ID 请使用真实数字 ID。

| 权限 | 范围 |
| --- | --- |
| analytics.platform.read | Login、Account、Console 的内置站点 |
| analytics.read | 全部已绑定业务站点 |
| analytics.read@123 | 组织 123 的已绑定业务站点 |
| analytics.write@123 | 组织 123 的读取和绑定管理，修改绑定还需同组织 applications.read 或 applications.write |

浏览器只上报 site 和 page。Umami 在本机根据客户端网络地址、浏览器信息等估算访客和设备，机器人可能被过滤。采集请求不带会话凭据或来源页面。各站点独立统计，跨站访客数为各站相加，不能作为唯一人数。平均访问时长为总时长除以访问次数。浏览量与审计操作次数、正常状态账号数分别展示。前端埋点可被屏蔽，不能用作计费或安全审计依据。

本机检查可运行 `python3 -B -m unittest`。在 Console BFF 目录设置 TEST_ANALYTICS_REGISTRY 指向运行目录的 data/run/analytics-nodes.json 后运行 `go test -count=1 -v -run TestConfiguredNode ./internal/analytics`，可核对四个周期的内置站点报表，不写入事件。
