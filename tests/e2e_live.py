#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KJ云主机 端到端真实链路测试（走 https://127.0.0.1:8006 反向代理 + 自建易支付）。
流程：注册 → 登录 → 下单 → 收银台 → 跳转易支付 → 取支付页 → 模拟异步回调 → 校验开通入队。
"""
import hashlib
import http.cookiejar
import io
import json
import os
import re
import sqlite3
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://127.0.0.1:8006"
PAY_LOCAL = "https://127.0.0.1:8004"


def _db_value(key, default=""):
    """从本站 settings 表读配置（避免把密钥写进仓库）。"""
    try:
        conn = sqlite3.connect("file:/root/Cloud_Hub/data/cloud_hub.db?mode=ro", uri=True)
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        conn.close()
        return row[0] if row else default
    except Exception:
        return default


def _admin_password():
    pwd = os.environ.get("ADMIN_PASSWORD", "")
    if pwd:
        return pwd
    try:
        with io.open("/root/Cloud_Hub/data/INITIAL_ADMIN_PASSWORD.txt", encoding="utf-8") as fh:
            return fh.read().strip()
    except Exception:
        return ""


EPAY_PID = os.environ.get("EPAY_PID") or _db_value("epay_pid", "1001")
EPAY_KEY = os.environ.get("EPAY_KEY") or _db_value("epay_key")
ADMIN_PASSWORD = _admin_password()

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=CTX), urllib.request.HTTPCookieProcessor(jar), NoRedirect())

UA = "Mozilla/5.0 (e2e-test)"
PASS, FAIL = [], []
step = [0]


def call(method, url, data=None, base=None):
    b = base or BASE
    if not url.startswith("http"):
        url = b + url
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("User-Agent", UA)
    if body:
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with opener.open(req, timeout=25) as r:
            return r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")


def check(name, cond, extra=""):
    step[0] += 1
    if cond:
        PASS.append(name)
        print("  \u2713 %-38s %s" % (name, extra))
    else:
        FAIL.append(name)
        print("  \u2717 %-38s %s" % (name, extra))


def csrf_of(html):
    m = re.search(r'name="_csrf" value="([^"]+)"', html)
    return m.group(1) if m else ""


def epay_sign(params, key, style="standard"):
    """易支付 MD5 签名。style=standard 末尾 &key=…；legacy 直接拼密钥（本机 Pay_Hub 口径）。"""
    items = [(k, v) for k, v in params.items()
             if k not in ("sign", "sign_type") and v not in (None, "")]
    items.sort(key=lambda kv: kv[0])
    joined = "&".join("%s=%s" % (k, v) for k, v in items)
    raw = joined + key if style == "legacy" else joined + "&key=" + key
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


print("\u2500\u2500 1. 注册新用户")
email = "e2e%d@kj.test" % (int(time.time()) % 100000)
s, h, b = call("GET", "/register")
check("注册页可访问", s == 200 and 'name="login"' in b, "status=%s" % s)
token = csrf_of(b)
check("拿到 CSRF token", bool(token), token[:12] + "…" if token else "")
s, h, b = call("POST", "/register", {
    "login": email, "name": "E2E测试", "password": "Test1234!",
    "password2": "Test1234!", "invite": "", "agree": "on", "_csrf": token})
loc = h.get("Location", "")
check("注册成功跳 /user", s == 302 and loc.endswith("/user"), "status=%s loc=%s" % (s, loc))
check("拿到登录会话 cookie", any(c.name == "sid" for c in jar), ",".join(c.name for c in jar))

print("\u2500\u2500 2. 用户中心与商品")
s, h, b = call("GET", "/user")
check("用户中心 200", s == 200, "status=%s" % s)
check("显示账号", email in b, "")
s, h, b = call("GET", "/api/plans")
payload = json.loads(b) if s == 200 else {}
plans = payload.get("plans") or []
check("套餐 API 返回数据", s == 200 and len(plans) >= 1, "plans=%d total=%s" % (len(plans), payload.get("total")))
if not plans:
    print("!! 没有套餐，终止")
    sys.exit(1)
plan = plans[0]
plan_id = plan.get("id")
check("套餐含价格与库存", bool(plan.get("price_month")), "price=%s" % plan.get("price_month"))

print("\u2500\u2500 3. 下单（1 个月）")
s, h, b = call("GET", "/order/new?plan=%s&months=1" % plan_id)
check("确认订单页 200", s == 200, "status=%s" % s)
token = csrf_of(b)
s, h, b = call("POST", "/order/new", {
    "plan_id": plan_id, "months": "1", "os_name": "Debian 12",
    "hostname": "e2e-vps", "coupon": "", "_csrf": token})
loc = h.get("Location", "")
check("下单跳收银台", s == 302 and "/pay/" in loc, "status=%s loc=%s" % (s, loc))
order_no = loc.rsplit("/", 1)[-1] if "/pay/" in loc else ""
check("订单号已生成", bool(order_no), order_no)

print("\u2500\u2500 4. 收银台与易支付跳转")
s, h, b = call("GET", "/pay/" + order_no)
check("收银台 200", s == 200, "status=%s" % s)
check("列出在线支付方式", "支付宝" in b, "含支付宝" if "支付宝" in b else b[:80])
token = csrf_of(b)
s, h, b = call("POST", "/pay/" + order_no, {"method": "alipay", "_csrf": token})
loc = h.get("Location", "")
check("跳转易支付网关", s == 302 and "submit.php" in loc, "status=%s" % s)
check("跳转带签名参数", "sign=" in loc, "")
qs = urllib.parse.parse_qs(urllib.parse.urlparse(loc).query) if loc else {}
check("商户号正确", qs.get("pid", [""])[0] == EPAY_PID, "pid=%s" % qs.get("pid", [""])[0])
check("回调地址指向 8006", "8006/epay/notify" in qs.get("notify_url", [""])[0], qs.get("notify_url", [""])[0])
check("回跳地址指向 8006", "8006/epay/return" in qs.get("return_url", [""])[0], qs.get("return_url", [""])[0])
signed = dict((k, v[0]) for k, v in qs.items())
got = signed.get("sign", "").lower()
ok_sign = got in (epay_sign(signed, EPAY_KEY, style="standard"),
                  epay_sign(signed, EPAY_KEY, style="legacy"))
check("易支付签名自校验", ok_sign, "sign=%s…" % got[:10])

print("\u2500\u2500 5. 打开易支付真实支付页")
if "submit.php" in loc:
    local = loc.replace("https://5.180.98.145:8004", PAY_LOCAL).replace("http://5.180.98.145:8004", PAY_LOCAL)
    s2, h2, b2 = call("GET", local, base=PAY_LOCAL)
    check("易支付支付页 200", s2 == 200, "status=%s len=%d" % (s2, len(b2)))
    check("支付页显示金额", ("%.2f" % float(plan.get("price_month") or 0)) in b2 or "¥" in b2 or "￥" in b2, "")
    check("支付页含二维码或支付元素", ("qrcode" in b2.lower() or "qr" in b2.lower() or "img" in b2.lower()), "")

print("\u2500\u2500 5.5 主动查单（未付款应提示未到账）")
s5, h5, b5 = call("POST", "/pay/" + order_no + "/check", {"_csrf": token})
loc5 = h5.get("Location", "")
check("未付款查单不误判入账", s5 == 302 and "/pay/" in loc5, "status=%s loc=%s" % (s5, loc5))

print("\u2500\u2500 6. 模拟易支付异步回调")
payload = {
    "pid": EPAY_PID,
    "trade_no": "EPAY" + str(int(time.time())),
    "out_trade_no": order_no,
    "type": "alipay",
    "name": "KJ云主机-订单",
    "money": "%.2f" % float(plan.get("price_month") or 0),
    "trade_status": "TRADE_SUCCESS",
}
payload["sign"] = epay_sign(payload, EPAY_KEY)
payload["sign_type"] = "MD5"
s, h, b = call("POST", "/epay/notify", payload)
check("回调返回 success", s == 200 and b.strip() == "success", "status=%s body=%r" % (s, b.strip()[:40]))

print("\u2500\u2500 7. 订单状态与开通")
s, h, b = call("GET", "/order/" + order_no)
check("订单详情 200", s == 200, "status=%s" % s)
check("订单已标记支付", ("已支付" in b) or ("开通中" in b) or ("运行中" in b), "")
s, h, b = call("GET", "/user/services")
check("我的云主机页 200", s == 200, "status=%s" % s)
s, h, b = call("GET", "/user/orders")
check("我的订单页 200", s == 200, "status=%s" % s)
check("订单列表含该单", order_no in b, order_no)

print("\u2500\u2500 8. 后台核验")
s, h, b = call("GET", "/admin")
check("未登录访问后台被拦截", s in (302, 401, 403), "status=%s" % s)
s, h, b = call("GET", "/admin/login")
token = csrf_of(b)
s, h, b = call("POST", "/admin/login", {"login": "admin@kj.local", "password": ADMIN_PASSWORD, "_csrf": token})
check("管理员登录成功", s == 302, "status=%s loc=%s" % (s, h.get("Location", "")))
s, h, b = call("GET", "/admin/orders")
check("后台订单列表 200", s == 200, "status=%s" % s)
check("后台能看到该订单", order_no in b, order_no)
s, h, b = call("GET", "/admin")
check("后台首页 200", s == 200, "status=%s" % s)

print("\u2500\u2500 9. 出厂状态检查")
s, h, b = call("GET", "/api/health")
health = json.loads(b) if s == 200 else {}
check("健康检查通过", health.get("ok") is True, json.dumps(health.get("counts", {}), ensure_ascii=False))
check("已有订单数据", (health.get("counts") or {}).get("orders", 0) >= 1, "")

print("\n" + "=" * 56)
print("通过 %d 项 / 失败 %d 项" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败项：" + ", ".join(FAIL))
print("=" * 56)
sys.exit(1 if FAIL else 0)