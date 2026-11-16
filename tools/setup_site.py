#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KJ云主机 初始化配置：
1) 对齐站点地址与自建易支付商户（Pay_Hub pid=1001）
2) 上架示例产品与套餐
3) 把 8006 加入 Pay_Hub 回调白名单
可重复执行（幂等）。
"""
import hashlib
import json
import os
import secrets
import sqlite3
import time
from urllib.parse import urlparse


def hash_password(password, salt=None):
    """与 app/core.py 的 hash_password 完全一致（pbkdf2-sha256 / 120000 轮）。"""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 salt.encode("utf-8"), 120000)
    return digest.hex(), salt

# 允许用环境变量覆盖，便于在容器内执行（容器里路径是 /app/...）
CLOUD_DB = os.environ.get("CLOUD_DB", "/root/Cloud_Hub/data/cloud_hub.db")
PAY_DB = os.environ.get("PAY_DB", "/root/Pay_Hub/data/pay_hub.db")

SITE = os.environ.get("CLOUD_SITE", "https://kjyzj.kj38.xyz")
EPAY_PUB = os.environ.get("EPAY_PUB", "https://kjyzf.kj38.xyz")
EPAY_API = "http://pay-hub:8003"
PID = os.environ.get("EPAY_PID", "")
KEY = os.environ.get("EPAY_KEY", "")


def read_merchant():
    """没传环境变量时，直接从本机 Pay_Hub 的商户表取第一个启用商户。"""
    try:
        c = sqlite3.connect("file:%s?mode=ro" % PAY_DB, uri=True)
        row = c.execute(
            "SELECT pid, key FROM merchants WHERE status='active' ORDER BY id LIMIT 1"
        ).fetchone()
        c.close()
        return (row[0], row[1]) if row else ("", "")
    except Exception as exc:  # noqa: BLE001
        print("  ! 读取 Pay_Hub 商户失败：%s" % exc)
        return ("", "")


if not PID or not KEY:
    _p, _k = read_merchant()
    PID = PID or _p
    KEY = KEY or _k
if not PID or not KEY:
    raise SystemExit("未拿到商户 pid/key：请在 Pay_Hub 后台建商户，或用 EPAY_PID/EPAY_KEY 环境变量传入")

now = int(time.time())

# ---------------------------------------------------------------- 设置 ---
cloud = sqlite3.connect(CLOUD_DB)
cloud.row_factory = sqlite3.Row

WANT = {
    "site_name": "KJ云主机",
    "site_url": SITE,
    "site_tagline": "香港 CN2 / 国内 BGP 云服务器，分钟级交付",
    "epay_url": EPAY_PUB,
    "epay_api_url": EPAY_API,
    "epay_pid": PID,
    "epay_key": KEY,
    "epay_alipay": "1",
    "epay_wxpay": "1",
    "epay_qqpay": "0",
    "epay_unionpay": "0",
    "auto_provision": "1",
    "order_expire_minutes": "120",
    "invite_bonus_cents": "500",
    "balance_pay_enabled": "1",
    "contact_qq": "1679760715",
    "contact_email": "1679760715@qq.com",
    "notice": "新站上线，首月 8 折；开通后 24 小时内不满意可提交工单退款。",
}

have = {r["key"] for r in cloud.execute("select key from settings")}
added, updated = [], []
for k, v in WANT.items():
    if k in have:
        cloud.execute("update settings set value=? where key=?", (v, k))
        updated.append(k)
    else:
        cloud.execute("insert into settings(key,value) values(?,?)", (k, v))
        added.append(k)
cloud.commit()
print("[设置] 新增 %d 项: %s" % (len(added), ", ".join(added) or "-"))
print("[设置] 更新 %d 项: %s" % (len(updated), ", ".join(updated) or "-"))

# ---------------------------------------------------------------- 产品 ---
PRODUCTS = [
    dict(
        code="hk-cn2",
        name="香港 CN2 云服务器",
        category="cloud",
        tagline="三网 CN2 GIA 直连，免备案，建站/中转首选",
        description=(
            "香港机房 KVM 全虚拟化，三网 CN2 GIA 回程，中国大陆平均延迟 30~50ms。\n"
            "免备案即开即用，支持 Windows / Linux 一键重装，独立 IPv4，"
            "不限流量套餐可选。适合外贸建站、跨境加速、游戏联机与开发测试。"
        ),
        icon="🌐",
        features=json.dumps(
            ["三网 CN2 GIA 直连", "免备案 · 分钟级交付", "KVM 全虚拟化 · 独立 IP",
             "Windows/Linux 一键重装", "7×24 工单支持"], ensure_ascii=False),
        sort=10,
    ),
    dict(
        code="cn-bgp",
        name="国内 BGP 高防云服务器",
        category="cloud",
        tagline="多线 BGP 智能调度，100G 防御，低延迟高可用",
        description=(
            "国内多线 BGP 机房，电信/联通/移动智能选路，全国平均延迟 < 40ms。\n"
            "标配 100Gbps DDoS 清洗，适合已备案站点、小程序后端、API 服务与内网穿透。\n"
            "支持快照备份与弹性升配，按月起售。"
        ),
        icon="🛡️",
        features=json.dumps(
            ["多线 BGP 智能选路", "100G DDoS 高防", "已备案域名可绑定",
             "快照备份 · 弹性升配", "独立 IPv4"], ensure_ascii=False),
        sort=20,
    ),
]

PLANS = [
    # (product_code, name, cpu, mem_mb, disk_gb, bw_mbps, traffic_gb, region, m, q, y, stock, sort)
    ("hk-cn2", "入门型 2核2G", 2, 2048, 40, 10, 1024, "香港 CN2", 2900, 7900, 29000, 20, 10),
    ("hk-cn2", "进阶型 4核4G", 4, 4096, 80, 20, 2048, "香港 CN2", 5900, 15900, 59000, 12, 20),
    ("hk-cn2", "性能型 8核8G", 8, 8192, 160, 30, 3072, "香港 CN2", 11900, 32900, 119000, 6, 30),
    ("cn-bgp", "标准型 2核4G", 2, 4096, 60, 20, 1024, "国内 BGP", 4900, 13500, 49000, 15, 10),
    ("cn-bgp", "商务型 4核8G", 4, 8192, 120, 30, 2048, "国内 BGP", 9900, 27500, 99000, 8, 20),
]

OS_LIST = json.dumps(
    ["CentOS 7.9", "Debian 12", "Ubuntu 22.04", "AlmaLinux 9",
     "Windows Server 2019", "Windows Server 2022"], ensure_ascii=False)

p_added = 0
for p in PRODUCTS:
    row = cloud.execute("select id from products where code=?", (p["code"],)).fetchone()
    if row:
        pid_ = row["id"]
    else:
        cur = cloud.execute(
            "insert into products(code,name,category,tagline,description,icon,features,status,sort,created_at)"
            " values(?,?,?,?,?,?,?,'active',?,?)",
            (p["code"], p["name"], p["category"], p["tagline"], p["description"],
             p["icon"], p["features"], p["sort"], now))
        pid_ = cur.lastrowid
        p_added += 1
    for (pc, name, cpu, mem, disk, bw, tf, region, m, q, y, stock, sort) in PLANS:
        if pc != p["code"]:
            continue
        ex = cloud.execute(
            "select id from plans where product_id=? and name=?", (pid_, name)).fetchone()
        if ex:
            continue
        cloud.execute(
            "insert into plans(product_id,name,cpu,memory_mb,disk_gb,bandwidth_mbps,traffic_gb,"
            "region,price_month_cents,price_quarter_cents,price_year_cents,stock,os_list,"
            "status,sort,created_at) values(?,?,?,?,?,?,?,?,?,?,?,?,?,'active',?,?)",
            (pid_, name, cpu, mem, disk, bw, tf, region, m, q, y, stock, OS_LIST, sort, now))
cloud.commit()
print("[产品] 新增 %d 个产品；产品总数 %d，套餐总数 %d" % (
    p_added,
    cloud.execute("select count(*) from products").fetchone()[0],
    cloud.execute("select count(*) from plans").fetchone()[0]))

# ---------------------------------------------------------- 管理员标识 ---
# 统一管理员登录名/姓名/手机，并预置为已实名（管理员无需走 KYC）。
# 本仓库是公开的，默认值用中性占位；你自己的账号用环境变量传：
#   ADMIN_LOGIN=xxx ADMIN_NAME=xxx ADMIN_PHONE=xxx python3 tools/setup_site.py
# 密码默认不改（避免每次跑脚本都重置口令）；要重置就设 ADMIN_PASSWORD 环境变量。
ADMIN_LOGIN = os.environ.get("ADMIN_LOGIN", "admin")
ADMIN_NAME = os.environ.get("ADMIN_NAME", "站点管理员")
ADMIN_PHONE = os.environ.get("ADMIN_PHONE", "")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
adm = cloud.execute("select id, email, name, phone from users where role='admin' order by id limit 1").fetchone()
if adm:
    cloud.execute(
        "update users set email=?, name=?, phone=?, realname=?, realname_status='approved' where id=?",
        (ADMIN_LOGIN, ADMIN_NAME, ADMIN_PHONE, ADMIN_NAME, adm["id"]))
    if ADMIN_PASSWORD:
        _h, _s = hash_password(ADMIN_PASSWORD)
        cloud.execute("update users set password_hash=?, salt=? where id=?", (_h, _s, adm["id"]))
    cloud.commit()
    print("[管理员] 账号=%s 姓名=%s 手机=%s 已实名%s"
          % (ADMIN_LOGIN, ADMIN_NAME, ADMIN_PHONE, " 密码已重置" if ADMIN_PASSWORD else ""))
else:
    print("[管理员] 未找到 role=admin 的用户，跳过（首次启动会自动创建）")

# ---------------------------------------------------------------- 公告 ---
# 只写通用的选购/开通/售后说明，不放具体机型与价格（价格以套餐页为准）。
ANNOUNCE_TITLE = os.environ.get("ANNOUNCE_TITLE", "选购、开通与售后说明")
ANNOUNCE_BODY = """1) 机型与价格
各线路的 CPU / 内存 / 硬盘 / 带宽 / 流量配置与实时价格，请以「云服务器」页面的套餐列表为准，本文不重复列价格。

2) 选购建议
· 建站、中转、对延迟敏感：优先香港 CN2，免备案、即开即用。
· 面向国内访客、需要绑定已备案域名：选国内 BGP 高防线路。

3) 开通时效
已付款订单进入开通队列，由管理员人工创建实例并下发登录信息，通常几分钟内完成，忙时不超过 2 小时；开通后会发送邮件通知。
超过 30 分钟仍未开通，请提交工单，我们优先处理。

4) 支付方式
支持支付宝、微信。若支付页面打不开或扫码异常，请直接联系客服，不要重复下单。

5) 自助操作
重启、重装系统、查看流量等操作可在「我的云主机」中自助完成，无需等待人工。

6) 售后
其他问题请到「工单支持」提交，7 x 24 小时响应。

7) 提醒
请勿用于任何违法违规用途；开通后请及时修改默认密码。"""
_ts = time.strftime("%Y-%m-%d %H:%M:%S")
_row = cloud.execute("select id from announcements where title=?", (ANNOUNCE_TITLE,)).fetchone()
if _row:
    cloud.execute("update announcements set body=?, pinned=1, status='active' where id=?",
                  (ANNOUNCE_BODY, _row["id"]))
    print("[公告] 已更新 #%d  %s" % (_row["id"], ANNOUNCE_TITLE))
else:
    cloud.execute(
        "insert into announcements(title, body, pinned, status, created_at) values(?,?,1,'active',?)",
        (ANNOUNCE_TITLE, ANNOUNCE_BODY, _ts))
    print("[公告] 已新增  %s" % ANNOUNCE_TITLE)
cloud.commit()

# ------------------------------------------------------- 管理员余额 ---
# 管理员自用主机，余额给足（不参与真实扣费）。
ADMIN_BALANCE_CENTS = int(os.environ.get("ADMIN_BALANCE_CENTS", "99999900"))
cloud.execute("update users set balance_cents=? where role='admin'", (ADMIN_BALANCE_CENTS,))
cloud.commit()
print("[余额] 管理员余额已设为 ¥%.2f" % (ADMIN_BALANCE_CENTS / 100.0))

# ------------------------------------------------------- 回调白名单 ---
pay = sqlite3.connect(PAY_DB)
row = pay.execute("select value from settings where key='notify_whitelist'").fetchone()
cur_wl = (row[0] if row else "") or ""
items = [x.strip() for x in cur_wl.split(",") if x.strip()]
for host in (urlparse(SITE).netloc,):
    if host not in items:
        items.append(host)
new_wl = ",".join(items)
if row:
    pay.execute("update settings set value=? where key='notify_whitelist'", (new_wl,))
else:
    pay.execute("insert into settings(key,value) values('notify_whitelist',?)", (new_wl,))
pay.commit()
print("[白名单] %s" % new_wl)

# ---------------------------------------------------------------- 复核 ---
print("\n=== 当前站点设置 ===")
for r in cloud.execute("select key,value from settings where key in "
                       "('site_name','site_url','epay_url','epay_api_url','epay_pid','epay_key',"
                       "'epay_alipay','epay_wxpay','auto_provision','balance_pay_enabled') "
                       "order by key"):
    v = r["value"]
    if r["key"] == "epay_key":
        v = v[:8] + "…"
    print("  %-22s = %s" % (r["key"], v))

print("\n=== 在售套餐 ===")
for r in cloud.execute(
        "select p.code, pl.name, pl.cpu, pl.memory_mb, pl.disk_gb, pl.price_month_cents, pl.stock "
        "from plans pl join products p on p.id=pl.product_id "
        "where pl.status='active' and p.status='active' order by p.sort, pl.sort"):
    print("  %-8s %-14s %dC/%dM/%dG  ¥%d/月  库存%d" % (
        r["code"], r["name"], r["cpu"], r["memory_mb"], r["disk_gb"],
        r["price_month_cents"] // 100, r["stock"]))

cloud.close()
pay.close()
print("\nOK")