# KJ云主机 · Cloud_Hub

一套**自带商城 + 用户中心 + 后台管理 + 上游对接 + 易支付收款**的云服务器（VPS）销售系统。

纯 Python 3 标准库 + SQLite + 原生前端，**零第三方依赖**，镜像约 60 MB，内存占用 40 MB 级，
单核 1.8 G 的小机器也能跑得很轻松。

- 端口：`8006`（容器内），对外由 nginx 反代到 `https://<IP>:8006`
- 品牌名、价格、套餐、文案全部在后台可改，不用动代码
- 收款直接对接同机的 **Pay_Hub（KJ云支付）** 易支付网关，不用申请任何第三方支付账号

---

## 一、它有什么

### 前台（客户看到的部分）

| 页面 | 路径 | 说明 |
|---|---|---|
| 首页 | `/` | Hero 区、热门套餐卡片、公告、四大卖点 |
| 产品列表 | `/products` | 按产品分组展示全部套餐（配置/价格/库存） |
| 产品详情 | `/p/<code>` | 套餐对照表 + FAQ |
| 下单确认 | `/order/new?plan=<id>` | 选周期（1/3/6/12 月）、选系统、填主机名、用优惠码 |
| 收银台 | `/pay/<订单号>` | 余额支付 + 支付宝/微信/QQ/云闪付（易支付） |
| 订单详情 | `/order/<订单号>` | 金额、状态、开通进度四步条 |
| 公告 / 帮助 | `/announcements`、`/help` | 帮助含服务条款 |
| 注册 / 登录 | `/register`、`/login` | 支持邀请码，邀请人得余额返利 |
| 找回密码 | `/forgot`、`/reset?token=` | 输账号生成重置链接（配了 SMTP 就发邮件），链接一次有效、默认 30 分钟过期 |
| 用户中心 | `/user` | 概览、我的云主机、订单、余额流水、工单、邀请 |
| 实名认证 | `/user/verify` | 提交姓名 / 证件类型 / 证件号 / 手机号，查看审核状态（未认证 / 审核中 / 已认证 / 已驳回） |
| 余额充值 | `/user/recharge` | 6 档预设金额 + 自定义，走支付宝扫码，付款成功自动到账（防重复回调重复加钱） |
| 自助续费 | `/user/services/<id>/renew` | 四档时长（1/3/6/12 月）选完直接去支付，**在原到期时间上顺延，不会新建机器** |

用户中心可**自助**：开关机、重启、重装系统（选系统镜像）、续费、充值余额、查看 IP/初始密码/流量、提交工单。

**续费与到期**：实例详情页与实例列表都有「续费」入口，选 1/3/6/12 个月 → 生成续费单（`type='renew'`）→
支付成功后由 `provisioner.renew()` 在原 `expire_at` 上顺延；已过期的实例续费后状态自动从 `suspended` 回 `active`。
后台把续费单退款时，会调 `provisioner.rollback_renew()` 把加的时间扣回去（最多扣到当前时间，不会扣成负数），
避免「退了钱还留着时长」。
到期策略由后台设置控制：`expire_remind_days`（默认 3 天，到期前发一封提醒邮件，同一到期周期只发一次）、
到期即 `suspended`、超期 7 天 `terminated`。流量按 `traffic_reset_days`（默认 30 天）自动清零，
实例详情页会显示「每 N 天（下次 某日）」。

**实名认证（KYC）**：默认开启（`require_realname=1`），未通过实名的账号在 `/order/new` 下单会被拦回 `/user/verify`；
用户提交后进入后台「实名审核」，管理员通过后即可正常下单。已认证用户在前台只看到脱敏后的姓名与证件号，
后台详情页才显示完整证件号。身份证走 GB 11643-1999 加权校验位，护照 / 港澳台通行证只做格式校验。
证件类型下拉由 `realname_required_types` 控制；把 `realname_auto_approve` 设为 1 可跳过人工审核（演示用）。

### 后台（你作为老板用的）

`/admin` 登录后：

- **仪表盘**：今日/本月营收、订单数、云主机数、用户数、待开通、待处理工单、7 日营收柱状图
- **订单**：筛选/搜索/分页、手动标记已付、重新触发开通、关闭订单
- **云主机**：开机/关机/重启/重装/续费/同步/销毁，查看所属上游与上游实例 ID
- **用户**：搜索、编辑、改余额（正负）、重置密码、拉黑，列表带实名状态列，详情页可跳转实名资料
- **实名审核**：按状态 / 关键词筛选、分页，查看完整证件号，一键通过或填写原因驳回（全部写操作进操作日志）
- **密码重置**：查看所有找回请求，状态筛选（待使用 / 已使用 / 已作废），一键复制重置链接发给客户
- **产品 & 套餐**：增删改，套餐含 CPU/内存/硬盘/带宽/流量/月季年三档价/库存/系统列表/绑定节点
- **节点（上游）**：7 种驱动，一键测试连通性
- **优惠券**：满减 / 折扣，限次数、限单人、限时段；结算页会自动列出当前可用的券（最多 3 个）
- **工单**：对话式回复
- **公告 / 系统设置 / 操作日志 / 数据备份**

### 支付对接细节（重要）

### 签名风格 `epay_sign_style`

彩虹易支付标准是 `待签串 + "&key=" + 密钥` 再取 MD5。但本机 **Pay_Hub 的实际实现是 `待签串 + 密钥`（没有 `&key=`）**，
见 `Pay_Hub/app/core.py:207 sign_string()`。所以：

| 值 | 待签串拼法 | 适用 |
|---|---|---|
| `standard` | `a=1&b=2&key=你的密钥` | 标准彩虹易支付网关 |
| `legacy` | `a=1&b=2你的密钥` | **本机 Pay_Hub（默认部署已设为 legacy）** |

`epay_verify` 对回调同时试两种风格 × 大小写，任意一种匹配即通过，所以换网关不会把回调验签弄坏。
改法：后台「系统设置 → 支付」把 `epay_sign_style` 改成对应值，或用 SQL 改 `settings` 表。

### 主动查单 `/pay/<订单号>/check`

收银台有「我已完成支付，刷新状态」按钮，走 `POST /pay/<no>/check` → `EpayClient.query()` 打网关
`/api.php?act=query`。用途：

- 支付宝当面付有异步回调，正常情况下网关自己会回调 `/epay/notify` 自动入账；
- **微信/QQ/银联静态收款码没有异步回调**，只能靠买家点这个按钮触发查单，或管理员在 Pay_Hub 后台人工确认。

查单只有在网关明确返回 `status=1` 或 `trade_status=TRADE_SUCCESS/TRADE_FINISHED` 时才入账，**不会误判未付款订单**。

### 回调地址

订单创建时传给网关的地址由 `site_url` 拼出来：

```
notify_url = <site_url>/epay/notify     服务端异步通知（已加入 CSRF 豁免）
return_url = <site_url>/epay/return     买家付完跳回
```

Pay_Hub 后台「系统设置 → 回调白名单」必须包含本站 host:port（部署脚本已自动追加 `5.180.98.145:8006`）。

## 上游对接（7 种驱动）

| 驱动 id | 适用 | 说明 |
|---|---|---|
| `manual` | 默认 | 不调任何 API，订单转「已支付待开通」，你在后台人工开机器后填 IP/密码。**没有上游也能开张做生意** |
| `generic_http` | 任意 REST API | 用 JSON 模板配置 create/power/reinstall/query/destroy 五个动作，支持 header/bearer/basic/query 四种鉴权 |
| `proxmox` | 自建 PVE | LXC / QEMU 建机、开关机、重装、查 IP 与流量（API Token 或用户名密码） |
| `pterodactyl` | 游戏面板 | `/api/application/servers` 建服与电源控制 |
| `virtualizor` | 常规 VPS 面板 | `act=addvs/start/stop/reboot/rebuild/delete` |
| `aliyun` | 阿里云 ECS | RPC 签名，`RunInstances` 等全套 |
| `tencent` | 腾讯云 CVM | TC3-HMAC-SHA256 签名，全套 |
| `baishouqijia` | 0168 类分销 | 预设模板，填上游接口地址与密钥即可 |

**驱动是可插拔的**：`app/drivers/` 下新建一个 `.py`，继承 `BaseDriver` 实现 7 个方法，重启即生效，
后台节点页的下拉框会自动出现它。详见第七节。

---

## 二、5 分钟部署

### 2.1 前置条件

- 一台 Linux（CentOS / Debian / Ubuntu 都行），已装 Docker
- 同机已在跑 **Pay_Hub**（易支付），容器名 `pay-hub`，在 Docker 网络 `pay_hub_default` 内
- 已有一个 nginx 反向代理容器（本机是 `token-hub-proxy`），负责证书与对外端口

### 2.2 上传代码

```bash
# 本地
scp -O -r Cloud_Hub root@5.180.98.145:/root/

# 或服务器上直接 git clone 你的仓库
```

### 2.3 启动

```bash
cd /root/Cloud_Hub
mkdir -p data
docker compose up -d --build
docker compose logs -f --tail=50
```

首次启动会打印：

```
==================================================================
KJ云主机 v1.0.0 启动中…
数据目录 : /app/data
监听     : http://0.0.0.0:8006
站点名称 : KJ云主机
易支付   : https://5.180.98.145:8004 (id=-, 密钥未配置)
==================================================================
```

管理员账号与初始密码：首次启动时自动生成，写在 `data/INITIAL_ADMIN_PASSWORD.txt`（权限 600）：

```bash
cat data/INITIAL_ADMIN_PASSWORD.txt
```

**本仓库是公开的，密码不要写进 README / 代码 / issue。**
想指定账号口令就用环境变量（仅首次建库生效，之后改库）：

```bash
CLOUD_HUB_ADMIN_LOGIN=你的账号 \
CLOUD_HUB_ADMIN_PASSWORD='你的口令' \
CLOUD_HUB_ADMIN_NAME=你的名字 \
CLOUD_HUB_ADMIN_PHONE=你的手机号 \
docker compose up -d --build
```

> 登录后**第一件事**：改密码、改站点名称、配支付。

### 2.4 接入 nginx 反代（对外 https）

本机沿用 `token-hub-proxy` 的 `*.inc` 范式：

1）把 `cloud-hub` 容器接进代理所在网络（如果代理不在 `cloud_hub_default` 里）：

```bash
docker network connect cloud_hub_default token-hub-proxy
```

2）新建 `/root/Token_Hub/proxy/cloud.inc`：

```nginx
location / {
    set $cloud http://cloud-hub:8006;
    proxy_pass $cloud;
    proxy_http_version 1.1;
    proxy_set_header Host              $http_host;
    proxy_set_header X-Real-IP         $remote_addr;
    proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto https;
    proxy_connect_timeout 15s;
    proxy_send_timeout    120s;
    proxy_read_timeout    120s;
}
```

3）在 `default.conf` 里加一个 server 块（端口 `8448`，与 8006 对应）：

```nginx
server {
    listen 8448 ssl;
    http2 on;
    client_max_body_size 32m;

    ssl_certificate     /tls/ip.crt;
    ssl_certificate_key /tls/ip.key;
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_session_cache   shared:ssl:10m;

    add_header Strict-Transport-Security "max-age=31536000" always;
    add_header X-Content-Type-Options    "nosniff" always;
    add_header X-Frame-Options           "SAMEORIGIN" always;
    add_header Referrer-Policy           "strict-origin-when-cross-origin" always;

    resolver 127.0.0.11 valid=10s ipv6=off;
    include /etc/nginx/conf.d/cloud.inc;
}
```

4）给 `token-hub-proxy` 加 `8006 → 8448` 端口映射并重载：

```bash
cd /root/Token_Hub
# 在 docker-compose.yml 的 proxy 服务 ports 里加一行：  - "8006:8448"
docker compose up -d proxy      # 或 docker compose up -d
docker exec token-hub-proxy nginx -t && docker exec token-hub-proxy nginx -s reload
```

现在访问 `https://5.180.98.145:8006/` 就是商城了。

> 一键脚本：`bash deploy_cloud_hub.sh`（会做 2.3 + 2.4 的检查与配置，见脚本内注释）

### 2.5 配支付（关键，否则只能余额付款）

1. 打开 `https://5.180.98.145:8004/` 进 Pay_Hub 后台，**商户管理**里新建/查看商户，记下：
   - 商户 ID（`pid`，一串数字）
   - 商户密钥（`key`，32 位）
   - 把 **异步通知白名单 / 站点地址** 加上 `https://5.180.98.145:8006`
2. 打开 `https://5.180.98.145:8006/admin/settings`，填「支付」分组：

| 配置项 | 值 |
|---|---|
| 易支付站点地址（浏览器跳转用） | `https://5.180.98.145:8004` |
| 易支付接口地址（服务端查单用） | `http://pay-hub:8003` |
| 商户 ID（pid） | 上一步的 pid |
| 商户密钥（key） | 上一步的 key |
| 启用支付宝 / 微信 / QQ / 云闪付 | 勾上你要的 |

3. 保存后到商城下一单测试：收银台点「前往支付」→ 跳 Pay_Hub 收银页 → 付 0.01 元 →
   回调 `/epay/notify` → 订单自动变「已支付」→ 触发开通。

> 服务端查单走内网 `http://pay-hub:8003` 不经公网、不绕 TLS，所以即使 cert 是自签也没问题。
> 若 Pay_Hub 与 Cloud_Hub 不在同一 Docker 网络，把接口地址改成公网 `https://5.180.98.145:8004` 即可。

### 2.6 建商品、上架

`/admin/products` 新建产品（如「香港 CN2 云服务器」）→ `/admin/plans` 给产品加套餐
（1核1G20G/10Mbps/月付 19.90 …）→ `/admin/nodes` 配节点并绑定到套餐。

**没有上游时**：节点驱动选 `manual`。客户下单付款后订单停在「已支付」，你在后台
「云主机 → 新建/编辑」把 IP、账号、密码填进去，客户立刻在用户中心看到。这就是
「人工开通」流程，全程有短信/工单提示，订单不会卡死，钱照样收。

---

## 三、目录结构

```
Cloud_Hub/
├── run.py                    启动入口（信号处理、维护线程）
├── app/
│   ├── core.py               时间/金额/编号/密码/MD5 签名/校验工具
│   ├── store.py              SQLite 数据层（15 张表，WAL + 写锁）
│   ├── payments.py           易支付客户端（下单/验签/查单）
│   ├── provision.py          开通队列（后台线程）+ 到期处理
│   ├── webapp.py             路由表 + HTTP Handler（CSRF/静态/取用户）
│   ├── views_common.py       HTML 组件（布局/表格/表单/徽章/提示）
│   ├── views_shop.py         前台全部页面
│   ├── views_admin.py        后台全部页面 + API
│   └── drivers/
│       ├── base.py           BaseDriver 抽象 + 注册表
│       ├── builtin.py        manual / generic_http
│       ├── integrations.py   proxmox / pterodactyl / virtualizor
│       └── clouds.py         aliyun / tencent / baishouqijia
├── web/static/{shop.css,admin.css,app.js}
├── data/                     ← 运行时生成：cloud_hub.db / 日志 / 备份
├── Dockerfile
├── docker-compose.yml
├── deploy_cloud_hub.sh      首次部署（建目录/构建/起容器/查健康/打印初始密码）
├── tools/
│   ├── setup_site.py        初始化站点（站点地址、支付商户、示例产品套餐、回调白名单），幂等
│   └── update.sh            更新上线（编译→构建→重启→等健康→确认签名风格）
└── README.md
```

数据库只有 `data/cloud_hub.db` 一个文件，备份就是 `docker compose exec cloud-hub cp`
或者直接拷走（WAL 模式下建议用后台「立即备份」，会生成一致性快照到 `data/backups/`）。

---

## 四、配置项全表

后台 `/admin/settings` 分组：

| 键 | 默认 | 说明 |
|---|---|---|
| `site_name` | KJ云主机 | 站点名称，标题栏/页脚 |
| `site_url` | `https://5.180.98.145:8006` | 站点公网地址，**拼回调地址用，必须准确** |
| `site_notice` | 注册即享新人优惠… | 首页副标题 |
| `register_enabled` | 1 | 是否开放注册 |
| `order_expire_minutes` | 120 | 未支付订单自动关闭时间 |
| `invite_bonus_cents` | 500 | 邀请一人返利（分） |
| `auto_provision` | 1 | 支付后是否自动调上游开通 |
| `default_node_id` | 空 | 套餐未绑节点时的兜底节点 |
| `epay_url` | `https://5.180.98.145:8004` | 易支付站点地址（浏览器跳转） |
| `epay_api_url` | `http://pay-hub:8003` | 易支付接口地址（服务端） |
| `epay_pid` / `epay_key` | 空 | 商户号 / 商户密钥 |
| `epay_sign_style` | `standard` | 签名风格。**本机 Pay_Hub 必须设 `legacy`**（见下节） |
| `epay_alipay/wxpay/qqpay/unionpay` | 1 | 各通道开关 |
| `manual_pay_text` | 空 | 收银台「人工付款」提示（有微信收款码时可写提示语） |
| `require_realname` | 1 | 下单前是否必须通过实名认证（0 关闭拦截） |
| `realname_auto_approve` | 0 | 提交实名后自动通过，演示 / 免审核时设 1 |
| `realname_notice` | 根据《网络安全法》与主机实名制要求… | 实名页顶部的说明文案 |
| `realname_required_types` | `idcard,passport,hkmo,taiwan` | 允许的证件类型（逗号分隔，决定下拉选项） |
| `reset_expire_minutes` | 30 | 重置密码链接的有效期（分钟） |
| `smtp_enabled` | 0 | 是否启用 SMTP 发信（1 开）。不开也能用：链接会进后台「密码重置」由你转发 |
| `smtp_host` / `smtp_port` | 空 / 465 | SMTP 服务器与端口（QQ 邮箱 `smtp.qq.com:465`） |
| `smtp_ssl` | 1 | 1 用 SSL（465 端口），0 用 STARTTLS（587 端口） |
| `smtp_user` / `smtp_pass` | 空 | 发信账号与授权码（QQ 邮箱要在设置里生成「授权码」，不是登录密码） |
| `smtp_from` | 空 | 发件人显示地址，留空则用 `smtp_user` |
| `tos` | 内置文本 | 服务条款 |

直接改数据库也行：

```bash
docker compose exec cloud-hub python3 -c "
import sqlite3; c=sqlite3.connect('/app/data/cloud_hub.db')
c.execute(\"UPDATE settings SET value=? WHERE key='site_name'\", ('我的云',''))
c.commit()"
```

---

## 五、日常运维

```bash
docker compose ps
docker compose logs -f --tail=100
docker compose restart cloud-hub

# 升级代码后
docker compose up -d --build

# 手动备份
docker compose exec cloud-hub python3 -c "from app.store import Store; print(Store().backup_if_needed(force=True))"
# 或者直接拷文件
cp data/cloud_hub.db data/backups/manual-$(date +%F).db
```

**资源**：`mem_limit 320m` / `cpus 0.6` / `cap_drop ALL` / `no-new-privileges`，
在 2 核 1.8 G 的机器上与另外 6 个容器共存无压力（实测常驻 ~45 MB）。

**健康检查**：`GET /api/health` → `{"ok": true, "version": "1.0.0", ...}`

**维护线程**每 5 分钟做五件事：关超时订单、到期提醒（`expire_remind_days` 天内发一封邮件）、
处理到期实例（到期→暂停，超 7 天→销毁）、流量按月清零（`traffic_reset_days`）、每日备份（保留 7 份）。

### 5.1 自测（改完代码先跑一遍）

两套测试都是纯标准库、不装任何依赖，跑完会打印「通过 N 项 / 失败 M 项」。
离线冒烟现在覆盖 **168 项**（含 18 个阶段：登录三口径、实名、下单、支付回调、充值、续费、退款扣时长、优惠码、资料校验…）。

```bash
# ① 离线冒烟：自己起一个临时实例（18076 端口）+ 临时数据目录，不动线上库
python3 tests/smoke_test.py

# ② 线上端到端：打真实域名，走完 注册→下单→易支付→回调→入账→后台核验
#    需要能读到本站 data/ 里的 settings 与初始密码
python3 tests/e2e_live.py

#    在服务器上用容器跑（宿主没有 python3.12 时）：
docker run --rm --network host \
  -v /root/Cloud_Hub:/w -w /w -e CLOUD_HUB_DATA=/w/data \
  python:3.12-slim python tests/e2e_live.py
```

`e2e_live.py` 启动第一行会打印配置自检：

```
配置：DATA_DIR=/w/data pid=1001 key=72b155…(32位) 签名风格=legacy 管理员密码=已取到
```

如果看到 `key=(空)` 或 `管理员密码=(空)`，说明 `data/` 没找到，用 `-e CLOUD_HUB_DATA=<路径>` 指过去，
或直接 `-e EPAY_KEY=… -e ADMIN_PASSWORD=…`。**取空会让后面一片用例假失败**，不是程序坏了。

> 测试会在库里留测试用户和订单。清库前先停容器，避免 WAL 写入冲突：
> `docker stop cloud-hub` → 删 `e2e%@kj.test` 用户与其订单 → `docker start cloud-hub`。

### 5.2 换主题（深色 ↔ 浅色）

`tools/light_theme.py` 是一键深→浅转换脚本，幂等（检测到已经是浅色就直接跳过）：

```bash
python3 tools/light_theme.py      # 改 shop.css / admin.css / 错误页内联样式
docker compose up -d --build      # 重建生效
```

配色集中在 `web/static/shop.css` 顶部的 `:root`，改那里就能整体换色；
`--grad-text` 专门给渐变文字用（浅色底上要用深一点的渐变，否则 `-webkit-text-fill-color: transparent` 会看不见）。

### 5.3 邮件：独立配置（可选从 8004 导入）

本站的 SMTP 配置存在自己的 `settings` 表里，**和 8004 各管各的**，改这里不会动到 8004，反之亦然。
直接在后台「系统设置 → 邮件与找回密码」填就行。

如果两个站想用同一个发信邮箱（比如都用 `1679760715@qq.com`），不用两边各填一遍，
跑一次导入脚本把 8004 的值抄过来，之后两边仍是独立配置：

```bash
# 服务器上，项目根目录执行（会把 8004 的 smtp_* 写进本站 settings）
docker cp /root/Pay_Hub/data/pay_hub.db cloud-hub:/tmp/pay_copy.db
docker cp tools/sync_smtp.py cloud-hub:/tmp/sync_smtp.py
docker exec -e CLOUD_ROOT=/app \
  -e CLOUD_DB=/app/data/cloud_hub.db -e PAY_DB=/tmp/pay_copy.db \
  cloud-hub python /tmp/sync_smtp.py --dry-run     # 先看会写什么
docker exec -e CLOUD_ROOT=/app \
  -e CLOUD_DB=/app/data/cloud_hub.db -e PAY_DB=/tmp/pay_copy.db \
  cloud-hub python /tmp/sync_smtp.py --test        # 写入并发一封测试信
docker exec -u 0 cloud-hub rm -f /tmp/pay_copy.db /tmp/sync_smtp.py
```

脚本干的事：**只读**打开 Pay_Hub 库取 `smtp_host / smtp_port / smtp_ssl / smtp_user / smtp_pass`，
写进本站同名设置（`smtp_ssl` 的 `ssl` / `starttls` 会归一化成 `1` / `0`）。
它不写 Pay_Hub 库，也不建立任何常驻依赖——跑完两边就各管各的。
`--test` 会真的发一封信到发信账号自己，收到就说明通了。

`SMTP 密码/授权码` 保存后页面不回显，留空保存表示不修改。
所以从 8004 导入过一次之后，即使 8004 以后改了邮箱，本站也不会自己跟着变，需要再跑一次脚本。

### 5.4 改完界面想看一眼（本地截图，服务器不装浏览器）

服务器是 2 核 1.8G，**不要在上面装 Playwright / Puppeteer / Chromium**：
光浏览器内核就要 400MB 磁盘，每开一个实例再吃几百 MB 内存，比整个站还重。
截图这件事在你自己电脑上做就行，脚本已经写好：

```bash
# 本机一次性准备
pip install playwright          # 用系统 Chrome，不需要 playwright install chromium

# 截图（默认截首页 / 产品页 / 登录页）
python tools/shot.py
python tools/shot.py /products /help          # 指定路径
python tools/shot.py --mobile /               # 手机视口 390x844
python tools/shot.py --full /                 # 整页

# 截后台页要先给账号（别写进代码，仓库是公开的）
export CLOUD_ADMIN_LOGIN=你的账号
export CLOUD_ADMIN_PASS=你的密码
python tools/shot.py --admin /admin/settings
```

图片落在仓库内的 `shots/` 目录（已 gitignore，不会入库）。站点地址可用 `CLOUD_BASE` 覆盖。

---

## 六、改动指引（你大概率要动的几处）

| 想改什么 | 改哪里 |
|---|---|
| 首页大标题 / 卖点 | `app/views_shop.py` 的 `home()` |
| 颜色主题 | `web/static/shop.css` 顶部 `:root` 变量（深↔浅用 `tools/light_theme.py`） |
| 加一个前台页面 | `views_shop.py` 写 handler → `webapp.py` 的 `_register_routes()` 加一行 |
| 加一种支付方式 | `app/payments.py` 加分支，或直接把 `manual_pay_text` 写成微信收款码流程 |
| 加一个上游 | 见下节 |
| 改开通逻辑（比如要等审核） | `app/provision.py` 的 `provision()` |
| 改状态文案 | `app/views_common.py` 的 `STATUS_MAP` |

### 加一个上游驱动（三步）

**1)** `app/drivers/myprovider.py`

```python
from .base import BaseDriver

class MyProviderDriver(BaseDriver):
    driver_id = "myprovider"
    label = "我的上游"
    fields = [("api_base", "接口地址", ""), ("api_key", "API 密钥", "")]

    def test(self):
        r = self.json_request("GET", self.node["api_base"] + "/ping",
                              headers={"X-Key": self.node["api_key"]})
        return bool(r.get("ok")), str(r)[:200]

    def create(self, plan, order, service):
        r = self.json_request("POST", self.node["api_base"] + "/vps", {
            "cpu": plan["cpu"], "ram": plan["memory_mb"],
            "disk": plan["disk_gb"], "os": self.os_image(plan.get("os_name")),
            "label": service["name"],
        }, headers={"X-Key": self.node["api_key"]})
        if not r.get("id"):
            return {"ok": False, "msg": "上游返回异常: %s" % r}
        return {"ok": True, "upstream_id": str(r["id"]),
                "ip": r.get("ip", ""), "login_user": "root",
                "login_pass": r.get("password", ""), "msg": "已创建"}

    def power(self, service, action):       # start / stop / reboot
        return self.json_request("POST", "%s/vps/%s/%s" % (
            self.node["api_base"], service["upstream_id"], action),
            headers={"X-Key": self.node["api_key"]}) is not None, action

    def reinstall(self, service, os_name):
        ok = self.json_request("POST", "%s/vps/%s/rebuild" % (
            self.node["api_base"], service["upstream_id"]),
            {"os": self.os_image(os_name)},
            headers={"X-Key": self.node["api_key"]}) is not None
        return ok, "已提交重装"

    def query(self, service):
        r = self.json_request("GET", "%s/vps/%s" % (self.node["api_base"], service["upstream_id"]),
                              headers={"X-Key": self.node["api_key"]})
        return {"ok": True, "ip": r.get("ip"), "status": r.get("state"),
                "used_traffic_gb": r.get("traffic_gb", 0)}

    def renew(self, service, months):
        return True, "上游续费已提交"

    def destroy(self, service):
        ok = self.json_request("DELETE", "%s/vps/%s" % (
            self.node["api_base"], service["upstream_id"]),
            headers={"X-Key": self.node["api_key"]}) is not None
        return ok, "已销毁"
```

**2)** `app/drivers/__init__.py` 里导入模块（或让 `_registry()` 扫到即可）。

**3)** 重启容器，后台「节点」页驱动下拉就会出现「我的上游」，填接口地址与密钥，点「测试连接」。

### 不想写代码？用 `generic_http` 驱动

节点里选 `generic_http`，把五个动作写成 JSON 模板即可，例如创建：

```json
{
  "url": "{api_base}/api/vps/create",
  "method": "POST",
  "headers": {"Authorization": "Bearer {api_key}"},
  "body": {"cpu": "{cpu}", "memory": "{memory_mb}", "disk": "{disk_gb}",
           "os": "{os_image}", "name": "{service_name}", "region": "{region}"},
  "pick_id": "data.id",
  "pick_ip": "data.ip",
  "pick_pass": "data.root_password"
}
```

模板变量：`{api_base}` `{api_key}` `{cpu}` `{memory_mb}` `{disk_gb}` `{bandwidth_mbps}`
`{traffic_gb}` `{region}` `{os_image}` `{service_name}` `{service_no}` `{upstream_id}`
`{months}` `{order_no}`。

---

## 七、安全说明

- 密码 `PBKDF2-HMAC-SHA256 / 12 万轮 / 随机盐`，不存明文
- 会话 Cookie `HttpOnly + SameSite=Lax`，`admin` 用独立 Cookie `asid`，与前台会话隔离
- 所有 POST 强制 CSRF Token（表单 `_csrf` 或头 `X-CSRF-Token`）
- 所有 SQL 走参数化，无拼接
- 容器内以 uid `10001` 运行、`cap_drop ALL`、`no-new-privileges`、不映射公网端口
- 易支付回调验签用 `hmac.compare_digest`，并且**二次校验金额**（低于订单金额直接拒）

建议额外做：给 `/admin` 加 IP 白名单或 basic auth（nginx 层），后台密码用 16 位以上。

---

## 八、常见问题

**Q：客户续费之后为什么机器没变？**
续费只加到期时间，不换机器。`/user/services/<id>/renew` 生成的是 `type='renew'` 的订单，
付款回调里 `_after_paid()` 走 `provisioner.renew()` 在原 `expire_at` 上顺延。
如果客户想换配置，那是「新购 + 退旧」，不要走续费入口。

**Q：到期提醒的邮件发不出去？**
提醒走和找回密码同一套 SMTP（后台「系统设置 → 邮件」）。没配 SMTP 时 `remind_expiring()` 会记一条
`WARN 到期提醒发信失败 …：站点未配置邮件服务` 并**仍然写入 `remind_at`**，避免每 10 分钟重试轰炸。
想看看到底发没发，翻 `/admin/logs` 或 `data/cloud_hub.log`。


**Q：支付回来了但订单还是「待支付」？**
A：①`site_url` 配错（回调地址拼错）②Pay_Hub 商户后台的「异步通知白名单」没加 `https://<IP>:8006`
③容器访问不到 `pay-hub:8003`（`docker network inspect pay_hub_default` 看两个容器是否都在）。
看 `docker compose logs cloud-hub | grep 易支付` 有回调记录就说明通了。

**Q：支付成功了但机器没开？**
A：套餐没绑节点、节点驱动是 `manual`、或上游 API 报错。订单详情页会显示 `error_msg`，
后台订单页有「重新触发开通」按钮。

**Q：能不能不装 Pay_Hub，直接接官方支付宝/微信？**
A：能，`app/payments.py` 是独立模块，照着 `EpayClient` 的接口写一个 `AlipayClient`
（同样的 `configured/methods/build_submit/verify`）替换 `ctx["epay"]` 即可，别处不用动。

**Q：实名认证能改规则吗？**
A：能。开关与文案在后台「设置」里（`require_realname` / `realname_auto_approve` / `realname_notice` /
`realname_required_types`）；校验逻辑在 `app/core.py` 的 `check_realname` / `check_idcard` /
`check_id_document`，证件类型清单在 `ID_TYPE_LABELS`，改完重启即可。

**Q：客户忘记密码怎么办？**

三种路子，任选：

1. **自助**：客户在 `/login` 点「忘记密码？」→ 输账号 → 后台「密码重置」页出现一条待用记录，
   你把「重置链接」复制发给他（微信 / QQ / 工单都行）。链接一次有效，默认 30 分钟过期。
2. **发邮件**：后台「设置 → 邮件与找回密码」填好 SMTP（QQ 邮箱用 `smtp.qq.com` / 465 / SSL /
   授权码），客户提交后系统直接发信，你不用管。发不出去时仍会留一条记录在后台，不会丢。
3. **手工**：后台「用户」→ 详情 → 直接改密码。

安全细节：账号不存在时页面提示与存在时完全一致（防枚举）；重置成功会清掉该用户所有登录会话
（旧设备被踢下线）；提交与使用都写操作日志。SMTP 密码保存后页面不回显，留空保存表示不改。

**Q：想加发票、工单分类、分销等级？**
A：照实名认证的写法加即可：`store.py` 建表 + 一组 Store 方法、`views_shop.py` 前台页、
`views_admin.py` 后台页、`webapp.py` 注册路由，四处各改一点，重启生效。

---

版本 1.0.0 · 纯标准库 · 可商用可自改