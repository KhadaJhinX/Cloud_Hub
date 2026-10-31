#!/usr/bin/env python3
"""端到端冒烟测试：真起一个服务，走完整业务链路。

    python3 tests/smoke_test.py

覆盖：健康检查 → 静态资源 → 注册 → 登录 → 下单 → 余额支付 → 人工开通 →
      后台登录 → 后台各页 → 保存设置 → 工单 → 404/CSRF 防护。

测试数据写在临时目录，不污染 data/。任何断言失败会打印失败项并以 1 退出。
"""

from __future__ import annotations

import http.client
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.parse

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get("SMOKE_PORT", "18076"))
ADMIN_MAIL = "KhadaJhin"   # 由 CLOUD_HUB_ADMIN_LOGIN 指定（代码里不再写死任何账号）
ADMIN_PASS = "SmokeTest!2024"

try:  # Windows 控制台默认 GBK，避免 emoji 崩掉
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> bool:
    if cond:
        PASS.append(name)
        print("  \033[32m✔\033[0m %s" % name)
    else:
        FAIL.append(name + ((" | " + detail) if detail else ""))
        print("  \033[31m✘\033[0m %s %s" % (name, detail))
    return cond


class Client:
    """极简 HTTP 客户端：手动管 cookie，不自动跟随 302。"""

    def __init__(self, port: int):
        self.port = port
        self.cookies: dict[str, str] = {}

    def req(self, method: str, path: str, form: dict | None = None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = {"User-Agent": "smoke/1.0", "Accept": "*/*"}
        if self.cookies:
            h["Cookie"] = "; ".join("%s=%s" % kv for kv in self.cookies.items())
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form)
            h["Content-Type"] = "application/x-www-form-urlencoded"
        if headers:
            h.update(headers)
        conn.request(method, path, body=body, headers=h)
        r = conn.getresponse()
        raw = r.read()
        status = r.status
        hdrs = {}
        for k, v in r.getheaders():
            hdrs.setdefault(k.lower(), []).append(v)
        for v in hdrs.get("set-cookie", []):
            kv = v.split(";")[0]
            if "=" in kv:
                name, val = kv.split("=", 1)
                name, val = name.strip(), val.strip()
                if val in ("", '""'):
                    self.cookies.pop(name, None)
                else:
                    self.cookies[name] = val
        conn.close()
        return status, hdrs, raw.decode("utf-8", "replace")

    def get(self, path: str):
        return self.req("GET", path)

    def post(self, path: str, form: dict | None = None):
        form = dict(form or {})
        form.setdefault("_csrf", self.cookies.get("csrf", ""))
        return self.req("POST", path, form)


def wait_health(port: int, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            c = Client(port)
            s, _h, b = c.get("/api/health")
            if s == 200 and '"ok"' in b:
                return True
        except (ConnectionRefusedError, OSError):
            pass
        time.sleep(0.4)
    return False


def seed_catalog(db_path: str) -> int:
    """直接写库塞一个产品和套餐，返回 plan_id。"""
    con = sqlite3.connect(db_path, timeout=10)
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    try:
        con.execute("""INSERT INTO products
            (code,name,category,tagline,description,icon,features,status,sort,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    ("smoke-hk", "香港 CN2 云服务器", "vps", "三网优化，延迟 30ms",
                     "测试用产品", "HK", '["CN2 GIA 线路","即时开通","24h 退款"]', "active", 1, now))
        pid = con.execute("SELECT id FROM products WHERE code='smoke-hk'").fetchone()[0]
        con.execute("""INSERT INTO plans
            (product_id,name,cpu,memory_mb,disk_gb,bandwidth_mbps,traffic_gb,region,
             price_month_cents,price_quarter_cents,price_year_cents,stock,os_list,
             node_id,status,sort,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (pid, "1核1G 入门型", 1, 1024, 20, 10, 500, "香港",
                     1990, 5700, 19900, 99, "Ubuntu 22.04,Debian 12",
                     None, "active", 1, now))
        plan_id = con.execute("SELECT id FROM plans WHERE name='1核1G 入门型'").fetchone()[0]
        con.commit()
        return plan_id
    finally:
        con.close()


def top_up(db_path: str, login: str, cents: int) -> None:
    con = sqlite3.connect(db_path, timeout=10)
    try:
        row = con.execute("SELECT id, balance_cents FROM users WHERE email=? OR phone=?",
                          (login, login)).fetchone()
        assert row, "用户不存在: %s" % login
        uid, bal = row
        con.execute("UPDATE users SET balance_cents=? WHERE id=?", (bal + cents, uid))
        con.execute("""INSERT INTO balance_logs (user_id,amount_cents,balance_after,reason,ref,created_at)
                       VALUES (?,?,?,?,?,?)""",
                    (uid, cents, bal + cents, "测试充值", "SMOKE", time.strftime("%Y-%m-%dT%H:%M:%S")))
        con.commit()
    finally:
        con.close()


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="cloudhub-smoke-")
    data_dir = os.path.join(tmp, "data")
    os.makedirs(os.path.join(data_dir, "backups"), exist_ok=True)
    env = dict(os.environ)
    env.update({"PORT": str(PORT), "HOST": "127.0.0.1", "DATA_DIR": data_dir,
                "WEB_ROOT": os.path.join(BASE, "web"),
                "CLOUD_HUB_ADMIN_LOGIN": ADMIN_MAIL,
                "CLOUD_HUB_ADMIN_PASSWORD": ADMIN_PASS,
                "MAINTENANCE_INTERVAL": "3600", "PYTHONUNBUFFERED": "1"})
    log_path = os.path.join(tmp, "server.log")
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, os.path.join(BASE, "run.py")],
                            cwd=BASE, env=env, stdout=log, stderr=subprocess.STDOUT)
    db_path = os.path.join(data_dir, "cloud_hub.db")

    try:
        print("\n\033[36m▶ 0. 启动服务（端口 %d）\033[0m" % PORT)
        if not check("服务启动并通过 /api/health", wait_health(PORT)):
            log.flush()
            print(open(log_path, encoding="utf-8", errors="replace").read()[-4000:])
            return 1

        c = Client(PORT)

        print("\n\033[36m▶ 1. 公共页面与静态资源\033[0m")
        s, _h, b = c.get("/api/health")
        check("/api/health 返回 JSON", s == 200 and '"version"' in b, b[:200])
        for path, needle in [("/", "KJ云主机"), ("/products", "云服务器"),
                             ("/help", "帮助中心"), ("/announcements", "公告"),
                             ("/login", "登录"), ("/register", "注册")]:
            s, _h, b = c.get(path)
            check("GET %s → 200 且含「%s」" % (path, needle), s == 200 and needle in b, "status=%s" % s)
        for asset in ("/static/shop.css", "/static/admin.css", "/static/app.js"):
            s, h, b = c.get(asset)
            check("静态 %s → 200 (%d bytes)" % (asset, len(b)), s == 200 and len(b) > 500,
                  "status=%s" % s)
        s, _h, b = c.get("/no-such-page-xyz")
        check("未知路径 → 404", s == 404, "status=%s" % s)

        print("\n\033[36m▶ 2. 注册 / 登录\033[0m")
        c.get("/register")
        check("GET /register 下发了 csrf cookie", bool(c.cookies.get("csrf")))
        login = "smoke%d@example.com" % int(time.time())
        s, h, b = c.post("/register", {"login": login, "password": "Passw0rd!23",
                                       "password2": "Passw0rd!23", "name": "冒烟测试",
                                       "agree": "on"})
        check("POST /register → 302", s == 302, "status=%s body=%s" % (s, b[:200]))
        check("注册后拿到 sid 会话", bool(c.cookies.get("sid")))
        s, _h, b = c.get("/user")
        check("GET /user → 200 已登录", s == 200 and "冒烟测试" in b, "status=%s" % s)
        s, _h, b = c.post("/register", {"login": login, "password": "Passw0rd!23",
                                        "password2": "Passw0rd!23", "agree": "on"})
        check("重复注册被拒（重定向回注册页）", s == 302, "status=%s" % s)

        s, _h, b = c.get("/logout")
        s2, _h, b2 = c.get("/user")
        check("登出后 /user 跳登录", s2 == 302, "status=%s" % s2)

        c.get("/login")
        s, h, b = c.post("/login", {"login": login, "password": "Passw0rd!23", "next": "/user"})
        check("POST /login → 302", s == 302, "status=%s" % s)
        s, _h, b = c.get("/user")
        check("重新登录成功", s == 200, "status=%s" % s)

        print("\n\033[36m▶ 3. 实名认证（KYC）\033[0m")
        plan_id = seed_catalog(db_path)
        check("写入测试产品与套餐（plan_id=%d）" % plan_id, plan_id > 0)
        s, _h, b = c.get("/user/verify")
        check("GET /user/verify → 200", s == 200 and "实名认证" in b, "status=%s" % s)
        s, h, b = c.post("/order/new", {"plan_id": str(plan_id), "months": "1",
                                        "os_name": "Ubuntu 22.04", "hostname": "smoke-block"})
        loc = h.get("location", [""])[0]
        check("未实名下单被拦截 → 302 跳 /user/verify",
              s == 302 and "/user/verify" in loc, "status=%s loc=%s" % (s, loc))
        s, _h, b = c.post("/user/verify", {"real_name": "张三", "id_type": "idcard",
                                          "id_no": "1101011990030785", "phone": ""})
        check("非法身份证号被拒（重定向回认证页）", s == 302, "status=%s" % s)
        s, _h, b = c.post("/user/verify", {"real_name": "张三", "id_type": "idcard",
                                          "id_no": "110101199003078515", "phone": "13800138000"})
        check("提交实名资料 → 302", s == 302, "status=%s body=%s" % (s, b[:200]))
        con = sqlite3.connect(db_path, timeout=10)
        vrow = con.execute("SELECT id,status,real_name,id_no FROM verifications"
                           " WHERE real_name='张三' ORDER BY id DESC").fetchone()
        urow = con.execute("SELECT realname,realname_status FROM users WHERE email=?",
                           (login,)).fetchone()
        con.close()
        check("实名申请已入库且为 pending", vrow is not None and vrow[1] == "pending", "row=%s" % (vrow,))
        check("用户实名状态置为 pending", urow is not None and urow[1] == "pending", "row=%s" % (urow,))
        s, _h, b = c.get("/user/verify")
        check("认证页显示审核中", s == 200 and "审核中" in b, "status=%s" % s)
        admin = Client(PORT)
        admin.get("/admin/login")
        s, _h, b = admin.post("/admin/login", {"login": ADMIN_MAIL, "password": ADMIN_PASS})
        check("管理员登录（审核用） → 302", s == 302 and bool(admin.cookies.get("asid")),
              "status=%s" % s)
        s, _h, b = admin.get("/admin/verifications")
        check("后台实名审核列表 → 200", s == 200 and "张三" in b, "status=%s" % s)
        if vrow:
            s, _h, b = admin.get("/admin/verifications/%d" % vrow[0])
            check("后台实名详情 → 200 且证件号完整显示",
                  s == 200 and "110101199003078515" in b, "status=%s" % s)
            s, _h, b = admin.post("/admin/verifications/%d/approve" % vrow[0], {})
            check("后台通过实名审核 → 302", s == 302, "status=%s body=%s" % (s, b[:200]))
        con = sqlite3.connect(db_path, timeout=10)
        urow = con.execute("SELECT realname,realname_status FROM users WHERE email=?",
                           (login,)).fetchone()
        con.close()
        check("审核通过后用户 realname_status=approved",
              urow is not None and urow[1] == "approved", "row=%s" % (urow,))
        s, _h, b = c.get("/user/verify")
        check("认证页显示已认证与脱敏证件号",
              s == 200 and "已认证" in b and "110101199003078515" not in b, "status=%s" % s)

        print("\n\033[36m▶ 4. 商品与下单\033[0m")
        s, _h, b = c.get("/products")
        check("前台列表出现新套餐", s == 200 and "1核1G 入门型" in b, "status=%s" % s)
        s, _h, b = c.get("/p/smoke-hk")
        check("产品详情页 → 200", s == 200 and "香港 CN2" in b, "status=%s" % s)
        s, _h, b = c.post("/order/new", {"plan_id": str(plan_id), "months": "1",
                                         "os_name": "Ubuntu 22.04",
                                         "hostname": "smoke-01"})
        loc = _h.get("location", [""])[0]
        check("POST /order/new → 302 跳收银台", s == 302 and "/pay/" in loc,
              "status=%s loc=%s" % (s, _h.get("location")))
        order_no = loc.rsplit("/", 1)[-1]
        s, _h, b = c.get("/pay/" + order_no)
        check("收银台 → 200（订单 %s）" % order_no, s == 200 and "收银台" in b, "status=%s" % s)

        print("\n\033[36m▶ 5. 余额支付 → 开通\033[0m")
        top_up(db_path, login, 5000)
        s, _h, b = c.post("/pay/" + order_no, {"method": "balance"})
        check("POST 余额支付 → 302", s == 302, "status=%s body=%s" % (s, b[:300]))
        con = sqlite3.connect(db_path, timeout=10)
        row = con.execute("SELECT status,total_cents,pay_method FROM orders WHERE order_no=?",
                          (order_no,)).fetchone()
        con.close()
        check("订单已标记为已支付/已开通（status=%s）" % (row[0] if row else "?"),
              row is not None and row[0] in ("paid", "active", "provisioning"),
              "row=%s" % (row,))
        check("支付方式记录为 balance", bool(row) and row[2] == "balance", "row=%s" % (row,))
        s, _h, b = c.get("/order/" + order_no)
        check("订单详情页 → 200", s == 200, "status=%s" % s)
        s, _h, b = c.get("/user/orders")
        check("我的订单页含该订单", s == 200 and order_no in b, "status=%s" % s)

        print("\n\033[36m▶ 6. 工单\033[0m")
        s, _h, b = c.post("/user/tickets", {"subject": "冒烟测试工单",
                                            "category": "技术", "body": "这是一条测试工单内容"})
        check("提交工单 → 302", s == 302, "status=%s" % s)
        con = sqlite3.connect(db_path, timeout=10)
        trow = con.execute("SELECT id FROM tickets WHERE subject='冒烟测试工单'").fetchone()
        con.close()
        check("工单已入库", trow is not None)
        if trow:
            s, _h, b = c.get("/user/tickets/%d" % trow[0])
            check("工单详情页 → 200", s == 200 and "冒烟测试工单" in b, "status=%s" % s)

        print("\n\033[36m▶ 7. CSRF 防护\033[0m")
        s, _h, b = c.req("POST", "/user/tickets",
                         {"subject": "x", "body": "y", "_csrf": "wrong-token"})
        check("错误 CSRF token → 400", s == 400, "status=%s" % s)

        print("\n\033[36m▶ 8. 后台\033[0m")
        c2 = Client(PORT)
        s, _h, b = c2.get("/admin")
        check("未登录访问 /admin → 302 到登录页", s == 302 and "/admin/login" in
              "".join(_h.get("location", [])), "status=%s" % s)
        s, _h, b = c2.get("/admin/login")
        check("GET /admin/login → 200", s == 200 and "管理员" in b or "登录" in b, "status=%s" % s)
        s, _h, b = c2.post("/admin/login", {"login": ADMIN_MAIL, "password": ADMIN_PASS})
        check("管理员登录 → 302 且拿到 asid", s == 302 and bool(c2.cookies.get("asid")),
              "status=%s" % s)
        pages = [("/admin", "仪表盘"), ("/admin/orders", "订单"), ("/admin/services", "云主机"),
                 ("/admin/users", "用户"), ("/admin/products", "产品"),
                 ("/admin/plans", "套餐"), ("/admin/nodes", "节点"),
                 ("/admin/coupons", "优惠"), ("/admin/tickets", "工单"),
                 ("/admin/verifications", "实名"),
                 ("/admin/announcements", "公告"), ("/admin/settings", "设置"),
                 ("/admin/logs", "日志"), ("/admin/backup", "备份")]
        for path, _needle in pages:
            s, _h, b = c2.get(path)
            check("后台 %s → 200 (%d bytes)" % (path, len(b)), s == 200, "status=%s" % s)
            if s == 200 and ("Traceback" in b or "服务器开小差了" in b):
                check("后台 %s 无异常堆栈" % path, False, "页面含错误")
        s, _h, b = c2.get("/admin/orders/" + order_no)
        check("后台订单详情 → 200", s == 200, "status=%s" % s)
        con = sqlite3.connect(db_path, timeout=10)
        uid = con.execute("SELECT id FROM users WHERE email=?", (login,)).fetchone()[0]
        con.close()
        s, _h, b = c2.get("/admin/users/%d" % uid)
        check("后台用户详情含实名面板", s == 200 and "已认证" in b and "查看实名资料" in b,
              "status=%s" % s)
        s, _h, b = c2.post("/admin/settings", {
            "site_name": "冒烟云", "site_url": "https://127.0.0.1:%d" % PORT,
            "register_enabled": "1", "auto_provision": "1",
            "order_expire_minutes": "120", "invite_bonus_cents": "500",
        })
        check("保存系统设置 → 302", s == 302, "status=%s body=%s" % (s, b[:300]))
        s, _h, b = c2.get("/admin/settings")
        check("设置已生效（页面含「冒烟云」）", "冒烟云" in b, "status=%s" % s)
        s, _h, b = c2.get("/api/plans")
        check("/api/plans 返回 JSON", s == 200 and b.strip().startswith(("{", "[")), b[:120])

        print("\n\033[36m▶ 9. 日志与数据\033[0m")
        log.flush()
        logtext = open(log_path, encoding="utf-8", errors="replace").read()
        check("服务日志无 Traceback", "Traceback" not in logtext,
              logtext[logtext.find("Traceback"):][:500] if "Traceback" in logtext else "")
        con = sqlite3.connect(db_path, timeout=10)
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        user_cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
        con.close()
        need = {"settings", "users", "orders", "services", "plans", "products", "tickets",
                "ticket_messages", "coupons", "nodes", "announcements", "audit_logs", "balance_logs",
                "verifications"}
        check("数据表齐全（缺 %s）" % (need - tables), need <= tables, str(need - tables))
        check("users 表已迁移实名列（缺 %s）" % ({"realname", "realname_status"} - user_cols),
              {"realname", "realname_status"} <= user_cols, str(user_cols))
        check("无 500 响应", " -> 500 " not in logtext)

        print("\n\033[36m▶ 10. 退出登录（前后台会话一起失效）\033[0m")
        c3 = Client(PORT)
        c3.get("/login")          # 先拿 csrf cookie
        s, _h, _b = c3.post("/login", {"login": ADMIN_MAIL, "password": ADMIN_PASS})
        check("管理员从前台登录 → 302 且拿到 sid", s == 302 and bool(c3.cookies.get("sid")),
              "status=%s" % s)
        c3.get("/admin/login")    # 再拿一次 csrf（登录后 cookie 会换）
        s, _h, _b = c3.post("/admin/login", {"login": ADMIN_MAIL, "password": ADMIN_PASS})
        check("管理员再登后台 → 302 且拿到 asid", s == 302 and bool(c3.cookies.get("asid")),
              "status=%s" % s)
        s, _h, b = c3.get("/admin")
        check("双会话下 /admin → 200", s == 200, "status=%s" % s)
        asid_before = c3.cookies.get("asid")
        sid_before = c3.cookies.get("sid")
        s, _h, b = c3.get("/admin/logout")
        loc = "".join(_h.get("location", []))
        check("侧栏退出登录 → 302 到 /admin/login", s == 302 and "/admin/login" in loc,
              "status=%s loc=%s" % (s, loc))
        check("退出后 asid 已清", not c3.cookies.get("asid"), str(c3.cookies))
        check("退出后 sid 已清", not c3.cookies.get("sid"), str(c3.cookies))
        s, _h, b = c3.get("/admin")
        check("退出后 /admin 需重新登录（不再被弹回后台）", s == 302, "status=%s" % s)
        s, _h, b = c3.get("/admin/login")
        check("退出后 /admin/login → 200", s == 200, "status=%s" % s)
        con = sqlite3.connect(db_path, timeout=10)
        left = con.execute("SELECT COUNT(*) FROM sessions WHERE token IN (?,?)",
                           (asid_before or "", sid_before or "")).fetchone()[0]
        con.close()
        check("服务端两条会话已删除", left == 0, "残留=%d" % left)

        print("\n\033[36m\u25b6 11. \u627e\u56de\u5bc6\u7801 / \u91cd\u7f6e\u5bc6\u7801\033[0m")
        c4 = Client(PORT)
        c4.get("/login")
        s, _h, b = c4.get("/login")
        check("\u767b\u5f55\u9875\u542b\u300c\u5fd8\u8bb0\u5bc6\u7801\u300d\u5165\u53e3", 'href="/forgot"' in b,
              "len=%d" % len(b))
        s, _h, b = c4.get("/forgot")
        check("GET /forgot \u2192 200", s == 200, "status=%s" % s)
        s, _h, b = c4.post("/forgot", {"account": "no-such-user@example.com"})
        check("\u4e0d\u5b58\u5728\u7684\u8d26\u53f7\u4e5f\u8d70\u540c\u4e00\u6d41\u7a0b\uff08\u9632\u679a\u4e3e\uff09", s == 302,
              "status=%s" % s)
        con = sqlite3.connect(db_path, timeout=10)
        n0 = con.execute("SELECT COUNT(*) FROM password_resets").fetchone()[0]
        con.close()
        check("\u4e0d\u5b58\u5728\u7684\u8d26\u53f7\u4e0d\u751f\u6210\u4ee4\u724c", n0 == 0, "count=%d" % n0)
        s, _h, b = c4.post("/forgot", {"account": login})
        check("\u771f\u5b9e\u8d26\u53f7\u63d0\u4ea4\u627e\u56de \u2192 302", s == 302, "status=%s" % s)
        con = sqlite3.connect(db_path, timeout=10)
        row = con.execute("SELECT token, status FROM password_resets ORDER BY id DESC LIMIT 1").fetchone()
        con.close()
        check("\u5df2\u751f\u6210\u5f85\u7528\u91cd\u7f6e\u4ee4\u724c", bool(row) and row[1] == "pending", "row=%s" % (row,))
        token = row[0] if row else "x"
        s, _h, b = c4.get("/reset?token=" + token)
        check("GET /reset?token \u2192 200", s == 200 and "\u8bbe\u7f6e\u65b0\u5bc6\u7801" in b, "status=%s" % s)
        s, _h, b = c4.post("/reset", {"token": token, "password": "short", "password2": "short"})
        check("\u65b0\u5bc6\u7801\u8fc7\u77ed\u88ab\u62d2", s == 302, "status=%s" % s)
        s, _h, b = c4.post("/reset", {"token": token, "password": "NewPassw0rd", "password2": "Another1"})
        check("\u4e24\u6b21\u5bc6\u7801\u4e0d\u4e00\u81f4\u88ab\u62d2", s == 302, "status=%s" % s)
        s, _h, b = c4.post("/reset", {"token": token, "password": "NewPassw0rd", "password2": "NewPassw0rd"})
        check("\u4fee\u6539\u5bc6\u7801\u6210\u529f \u2192 302", s == 302, "status=%s" % s)
        c5 = Client(PORT)
        c5.get("/login")
        s, _h, b = c5.post("/login", {"login": login, "password": "NewPassw0rd"})
        check("\u65b0\u5bc6\u7801\u53ef\u767b\u5f55", bool(c5.cookies.get("sid")), "cookies=%s" % c5.cookies)
        c6 = Client(PORT)
        c6.get("/login")
        c6.post("/login", {"login": login, "password": "Passw0rd!23"})
        check("\u65e7\u5bc6\u7801\u5df2\u5931\u6548", not c6.cookies.get("sid"), "cookies=%s" % c6.cookies)
        s, _h, b = c4.get("/reset?token=" + token)
        check("\u4ee4\u724c\u4e00\u6b21\u6027\uff08\u518d\u6b21\u8bbf\u95ee 400\uff09", s == 400, "status=%s" % s)
        s, _h, b = c2.get("/admin/resets")
        check("\u540e\u53f0\u300c\u5bc6\u7801\u91cd\u7f6e\u300d\u9875 \u2192 200", s == 200, "status=%s" % s)
        check("\u540e\u53f0\u5217\u8868\u542b\u8be5\u7528\u6237", login in b, "len=%d" % len(b))
        check("\u540e\u53f0\u5217\u8868\u6e32\u67d3\u4e3a\u8868\u683c\u5355\u5143\u683c", "<td>" in b and "['" not in b,
              "has_td=%s has_repr=%s" % ("<td>" in b, "['" in b))
        s, _h, b = c2.get("/admin/settings")
        check("\u8bbe\u7f6e\u9875\u542b\u90ae\u4ef6\u9762\u677f", s == 200 and 'name="smtp_host"' in b, "status=%s" % s)

        # 阶段 12：页脚「账户」列跟着登录状态走（登录后不该再出现登录/注册）
        s, _h, b = c2.get("/")
        check("\u767b\u5f55\u540e\u9996\u9875\u9875\u811a\u65e0\u300c\u767b\u5f55\u300d\u94fe\u63a5", 'href="/login"' not in b,
              "len=%d" % len(b))
        check("\u767b\u5f55\u540e\u9875\u811a\u663e\u793a\u7528\u6237\u4e2d\u5fc3", 'href="/user"' in b, "len=%d" % len(b))
        s, _h, b = c2.get("/products")
        check("\u767b\u5f55\u540e\u4ea7\u54c1\u9875\u9875\u811a\u65e0\u767b\u5f55\u94fe\u63a5", 'href="/login"' not in b, "status=%s" % s)
        c_guest = Client(PORT)
        s, _h, b = c_guest.get("/")
        check("\u6e38\u5ba2\u9996\u9875\u9875\u811a\u6709\u767b\u5f55\u4e0e\u6ce8\u518c", 'href="/login"' in b and 'href="/register"' in b,
              "status=%s" % s)
        s, _h, b = c_guest.get("/pay/not-exist")
        check("\u652f\u4ed8\u9875\u9875\u811a\u4e0d\u5f15\u5bfc\u767b\u5f55", 'href="/login"' not in b, "status=%s" % s)

        # 阶段 13：认证页顶栏不重复摆「免费注册」（只有登录页才有两个按钮）
        s, _h, b = c_guest.get("/login")
        check("\u767b\u5f55\u9875\u9876\u680f\u6709\u767b\u5f55\u4e0e\u6ce8\u518c\u4e24\u4e2a\u6309\u94ae",
              'href="/login"' in b and "\u514d\u8d39\u6ce8\u518c" in b, "status=%s" % s)
        s, _h, b = c_guest.get("/forgot")
        check("\u627e\u56de\u5bc6\u7801\u9875\u9876\u680f\u65e0\u514d\u8d39\u6ce8\u518c\u6309\u94ae", "\u514d\u8d39\u6ce8\u518c" not in b,
              "status=%s" % s)
        check("\u627e\u56de\u5bc6\u7801\u9875\u4e5f\u65e0\u7acb\u5373\u6ce8\u518c\u94fe\u63a5", "\u7acb\u5373\u6ce8\u518c" not in b,
              "len=%d" % len(b))
        check("\u627e\u56de\u5bc6\u7801\u9875\u4fdd\u7559\u8fd4\u56de\u767b\u5f55", "\u8fd4\u56de\u767b\u5f55" in b, "len=%d" % len(b))
        s, _h, b = c_guest.get("/register")
        check("\u6ce8\u518c\u9875\u9876\u680f\u65e0\u514d\u8d39\u6ce8\u518c\u6309\u94ae", "\u514d\u8d39\u6ce8\u518c" not in b, "status=%s" % s)

        # 阶段 14：登录支持 邮箱 / 账号名 两种口径
        s, _h, b = c_guest.get("/login")
        check("\u767b\u5f55\u6807\u7b7e\u4e3a\u90ae\u7bb1/\u8d26\u53f7", "\u90ae\u7bb1 / \u8d26\u53f7" in b,
              "len=%d" % len(b))
        check("\u767b\u5f55\u5360\u4f4d\u63d0\u793a\u4e24\u79cd\u53e3\u5f84", "\u90ae\u7bb1\u6216\u8d26\u53f7\u540d" in b,
              "len=%d" % len(b))

        # 建一个用户，邮箱与账号名两种口径都要能登进来
        c14 = Client(PORT)
        c14.get("/register")  # 先拿 csrf cookie，否则 POST 会被 CSRF 挡成 400
        c14.post("/register", {"login": "tri@kj.test", "password": "TriPass1234",
                               "password2": "TriPass1234", "agree": "1"})
        con = sqlite3.connect(db_path, timeout=10)
        con.execute("UPDATE users SET name='三角色' WHERE email='tri@kj.test'")
        con.commit()
        con.close()
        for label, who in (("\u90ae\u7bb1", "tri@kj.test"), ("\u90ae\u7bb1\u5927\u5199", "TRI@KJ.TEST"),
                           ("\u8d26\u53f7\u540d", "\u4e09\u89d2\u8272")):
            cc = Client(PORT)
            cc.get("/login")  # 先拿 csrf cookie，否则 POST 会被 CSRF 挡成 400
            s, _h, b = cc.post("/login", {"login": who, "password": "TriPass1234"})
            check("\u767b\u5f55\u53e3\u5f84\uff1a%s" % label, s == 302 and bool(cc.cookies.get("sid")),
                  "status=%s login=%s" % (s, who))

        # 后台用户详情：邮箱字段必须是合法邮箱，用户名放昵称
        s, _h, b = c2.get("/admin/users/1")
        import re as _re
        m = _re.search(r'name="email"[^>]*value="([^"]*)"', b)
        check("\u7ba1\u7406\u5458\u90ae\u7bb1\u5b57\u6bb5\u4e0d\u662f\u7528\u6237\u540d",
              (m is None) or ("@" in m.group(1)) or (m.group(1) == ""),
              "value=%s" % (m.group(1) if m else "none"))

        # 阶段 15：全站只接支付宝当面付，前台任何页面都不该再出现微信/QQ/云闪付
        for path in ("/", "/products", "/help", "/login", "/register", "/forgot"):
            s, _h, b = c_guest.get(path)
            bad = [w for w in ("\u5fae\u4fe1", "QQ \u94b1\u5305", "\u4e91\u95ea\u4ed8") if w in b]
            check("\u9875\u9762 %s \u4e0d\u63d0\u5fae\u4fe1/QQ/\u4e91\u95ea\u4ed8" % path, not bad,
                  "status=%s \u547d\u4e2d=%s" % (s, bad))
        # 支付方式只认支付宝（模块级常量，无需建 Store）
        import sys as _sys
        _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if _root not in _sys.path:
            _sys.path.insert(0, _root)
        from app import payments as _pay
        check("支付方式标签只有支付宝",
              list(_pay.TYPE_LABELS) == ["alipay"], "labels=%s" % list(_pay.TYPE_LABELS))
        # 微信开关必须默认关（服务进程占着库，这里只读不建 Store）
        _con = sqlite3.connect(db_path, timeout=10)
        _row = _con.execute("SELECT value FROM settings WHERE key='epay_wxpay'").fetchone()
        _con.close()
        check("微信支付开关默认关闭",
              (_row[0] if _row else "0") == "0", "epay_wxpay=%s" % (_row[0] if _row else "none"))
        # 阶段 16：余额充值（建充值单 → 回调加余额 → 防重复入账）
        # 测试环境没配网关，充值表单不渲染 —— 先塞一套假的 epay 配置
        _c = sqlite3.connect(db_path, timeout=10)
        _epay_cfg = (("epay_url", "https://epay.example.test"), ("epay_api_url", ""),
                     ("epay_pid", "1001"), ("epay_key", "TESTKEY123456"),
                     ("epay_alipay", "1"), ("epay_sign_style", "legacy"))
        for _k, _v in _epay_cfg:
            _c.execute("INSERT INTO settings(key, value) VALUES(?, ?)"
                       " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (_k, _v))
        _c.commit()
        _c.close()
        c16 = Client(PORT)
        c16.get("/register")
        c16.post("/register", {"login": "rc@kj.test", "password": "RcPass12345",
                               "password2": "RcPass12345", "agree": "1"})
        s, _h, b = c16.get("/user/balance")
        check("余额页有充值入口", "/user/recharge" in b and "充值余额" in b,
              "status=%s len=%d" % (s, len(b)))
        s, _h, b = c16.get("/user/recharge")
        check("充值页可打开", s == 200 and "选择充值金额" in b, "status=%s" % s)
        check("充值页有预设金额", b.count('name="amount"') >= 5, "count=%d" % b.count('name="amount"'))
        check("充值页有自定义金额", 'name="amount_custom"' in b, "len=%d" % len(b))
        # 侧边导航高亮必须跟着走，否则点「充值」框框还停在「余额」上
        check("充值页侧边高亮在「充值」", 'side-link is-active" href="/user/recharge"' in b,
              "没高亮到 recharge")
        # 面板头里的按钮不能被 .panel-head a 染成灰字（白字按钮才是对的）
        _css = open(os.path.join(BASE, "web", "static", "shop.css"), encoding="utf-8").read()
        check("CSS 面板头只染纯文字链接", ".panel-head a:not(.btn)" in _css)
        check("CSS 告警条只染纯文字链接", ".alert a:not(.btn)" in _css)
        _vs = open(os.path.join(BASE, "app", "views_shop.py"), encoding="utf-8").read()
        check("余额页按钮带 btn-primary",
              'class="btn btn-sm btn-primary" href="/user/recharge"' in _vs)
        check("充值页侧边有「充值」项", 'href="/user/recharge">充值</a>' in b)
        # 顶栏下拉只留核心几项，其余功能走左侧边栏（两边不重复）
        _top = b[b.find('<div class="nav-menu">'):b.find('</div>', b.find('<div class="nav-menu">'))]
        check("顶栏下拉有用户中心", 'href="/user">用户中心' in _top, _top[:120])
        check("顶栏下拉有退出登录", 'nav-logout' in _top, _top[:120])
        check("顶栏下拉不重复「我的云主机」", '我的云主机' not in _top, _top[:120])
        check("顶栏下拉不重复「我的订单」", '我的订单' not in _top, _top[:120])
        check("顶栏下拉不重复「工单支持」", '工单支持' not in _top, _top[:120])
        # 「注册用户」要把管理员也算进来（否则明明有管理员却显示 0 个）
        _con2 = sqlite3.connect(os.path.join(data_dir, "cloud_hub.db"))
        _tot = _con2.execute("SELECT COUNT(*) FROM users WHERE status='active'").fetchone()[0]
        _con2.close()
        _hb2 = c_guest.get("/")[2]
        _pos = _hb2.find("注册用户")
        _num = _hb2[max(0, _pos - 80):_pos]
        check("首页注册用户数 = 账号总数", ("<%d+</strong>" % _tot) in _num or (">%d+<" % _tot) in _num,
              "库里 active=%s，页面片段=%s" % (_tot, _num[-70:]))
        check("首页注册用户不是 0", ">0+<" not in _num, _num[-70:])

        # 金额校验：0 / 负数 / 超上限都要被挡
        for bad in ("0", "-5", "99999"):
            cc = Client(PORT)
            cc.get("/login")
            cc.post("/login", {"login": "rc@kj.test", "password": "RcPass12345"})
            cc.get("/user/recharge")
            s, _h, _b = cc.post("/user/recharge", {"amount_custom": bad})
            check("充值金额 %s 被拒" % bad, s == 302, "status=%s" % s)

        # 建单：跳网关（302），订单落库 type=recharge
        cc = Client(PORT)
        cc.get("/login")
        cc.post("/login", {"login": "rc@kj.test", "password": "RcPass12345"})
        cc.get("/user/recharge")
        s, h, _b = cc.post("/user/recharge", {"amount": "100"})
        check("充值提交跳转网关", s == 302, "status=%s" % s)
        con = sqlite3.connect(db_path, timeout=10)
        row = con.execute("SELECT order_no, type, total_cents FROM orders"
                          " WHERE type='recharge' ORDER BY id DESC LIMIT 1").fetchone()
        check("充值单已入库", bool(row) and row[1] == "recharge" and row[2] == 10000, "row=%s" % (row,))
        order_no = row[0] if row else ""
        before = con.execute("SELECT balance_cents FROM users WHERE email='rc@kj.test'").fetchone()[0]
        con.close()

        # 模拟回调入账（等价 epay_notify 里的 _after_paid 分流）
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from app import core
        from app import views_shop as _vs
        from app.store import Store as _St2
        _st2 = _St2(data_dir=data_dir)   # 注意：第一个位置参数是 db 路径，不是目录
        _u = _st2.q1("SELECT * FROM users WHERE email='rc@kj.test'")
        _vs._after_paid(_st2, {"provisioner": None}, order_no)
        _after = _st2.q1("SELECT balance_cents FROM users WHERE id=?", (_u["id"],))["balance_cents"]
        check("充值到账加余额", _after - before == 10000, "before=%s after=%s" % (before, _after))
        _vs._after_paid(_st2, {"provisioner": None}, order_no)   # 重复回调
        _again = _st2.q1("SELECT balance_cents FROM users WHERE id=?", (_u["id"],))["balance_cents"]
        check("重复回调不重复加钱", _again == _after, "after=%s again=%s" % (_after, _again))
        _log = _st2.q1("SELECT * FROM balance_logs WHERE ref=? ORDER BY id DESC LIMIT 1", (order_no,))
        check("充值流水有记录", bool(_log) and _log["amount_cents"] == 10000,
              "log=%s" % (_log["reason"] if _log else "none"))
        _st2.conn.close()   # Store 没有 close()，只关线程连接

        # 阶段 17：自助续费 / 到期提醒 / 流量按月重置
        _st3 = _St2(data_dir=data_dir)
        _u3 = _st3.q1("SELECT * FROM users WHERE email='rc@kj.test'")
        _plan3 = _st3.q1("SELECT * FROM plans WHERE status='active' ORDER BY id LIMIT 1")
        _svc3 = _st3.service_create(
            _u3["id"], _plan3,
            {"id": 0, "order_no": "SMOKE-RENEW-1", "os_name": "Ubuntu 22.04"}, 1,
            ip="203.0.113.77", status="active")
        _sid3 = _svc3["id"]
        _expire_before = _st3.service_by_id(_sid3)["expire_at"]

        # 17.1 续费单落库，类型 renew，带 service_id
        _ro = _st3.renew_order_create(_u3["id"], _st3.service_by_id(_sid3), _plan3, 3)
        check("续费单类型是 renew", _ro.get("type") == "renew", "type=%s" % _ro.get("type"))
        check("续费单带 service_id", int(_ro.get("service_id") or 0) == _sid3,
              "service_id=%s sid=%s" % (_ro.get("service_id"), _sid3))
        check("续费单周期 3 个月", int(_ro.get("months") or 0) == 3, "months=%s" % _ro.get("months"))
        check("续费单金额 = 季价折算", int(_ro["total_cents"]) == _st3.plan_price(_plan3, 3),
              "total=%s" % _ro["total_cents"])
        check("续费单号以 RN 开头", str(_ro["order_no"]).startswith("RN"), "no=%s" % _ro["order_no"])

        # 17.2 付款后自动续期（走 _after_paid 的 renew 分支）
        class _FakeProv:
            """只验证 _after_paid 有没有把 renew 单交给 provisioner。"""
            def __init__(self, store):
                self.store = store
                self.called = []

            def renew(self, sid, months, operator_id=None, via_order=None):
                self.called.append((sid, months))
                base = core.parse_time(self.store.service_by_id(sid)["expire_at"]) or core.now()
                new_expire = core.add_months(max(base, core.now()), months).strftime("%Y-%m-%d %H:%M:%S")
                self.store.service_update(sid, expire_at=new_expire, remind_at=None)
                return True, "续费成功，到期时间 %s" % new_expire

            def enqueue(self, order_no):
                self.called.append(("enqueue", order_no))

        _prov = _FakeProv(_st3)
        _vs._after_paid(_st3, {"provisioner": _prov}, _ro["order_no"])
        check("续费单交给 provisioner", _prov.called == [(_sid3, 3)], "called=%s" % (_prov.called,))
        _expire_after = _st3.service_by_id(_sid3)["expire_at"]
        check("到期时间往后顺延", _expire_after > _expire_before,
              "before=%s after=%s" % (_expire_before, _expire_after))

        # 17.3 续费页与按钮（真实 HTTP）
        _c17 = Client(PORT)
        _c17.get("/login")
        _c17.post("/login", {"login": "rc@kj.test", "password": "RcPass12345"})
        s, _h, b = _c17.get("/user/services/%d" % _sid3)
        check("实例详情续费按钮指向续费页", ("/user/services/%d/renew" % _sid3) in b,
              "len=%d" % len(b))
        check("实例详情不再跳下单页买新机", ("/order/new?plan=" not in b), "len=%d" % len(b))
        s, _h, b = _c17.get("/user/services/%d/renew" % _sid3)
        check("续费页可打开", s == 200 and "选择时长" in b, "status=%s" % s)
        check("续费页四档时长", b.count('name="months"') == 4, "count=%d" % b.count('name="months"'))
        check("续费页说明顺延不新建", "不会新建机器" in b, "len=%d" % len(b))
        s, _h, _b = _c17.post("/user/services/%d/renew" % _sid3, {"months": "12"})
        check("续费提交跳支付页", s == 302, "status=%s" % s)
        _last = _st3.q1("SELECT * FROM orders WHERE type='renew' ORDER BY id DESC LIMIT 1")
        check("新续费单是 12 个月", int(_last["months"]) == 12, "months=%s" % _last["months"])

        # 17.4 到期提醒：同一到期周期只发一次
        _soon = (core.now() + core.timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
        _st3.service_update(_sid3, expire_at=_soon, remind_at=None, status="active")
        from app.provision import Provisioner as _Prov
        _pv = _Prov(_st3)
        _n1 = _pv.remind_expiring(3)
        check("到期前 3 天会提醒", _n1 >= 1, "sent=%d" % _n1)
        _n2 = _pv.remind_expiring(3)
        check("同一周期不重复提醒", _n2 == 0, "second=%d" % _n2)
        _reminded = _st3.service_by_id(_sid3).get("remind_at")
        check("remind_at 已记录", bool(_reminded), "remind_at=%s" % _reminded)

        # 17.5 流量按月重置
        _st3.service_update(_sid3, used_traffic_gb=12.5)
        _st3.x("UPDATE services SET traffic_reset_at=? WHERE id=?",
               ((core.now() - core.timedelta(days=40)).strftime("%Y-%m-%d %H:%M:%S"), _sid3))
        _r1 = _pv.reset_monthly_traffic(30)
        check("超 30 天会重置流量", _r1 >= 1, "reset=%d" % _r1)
        check("流量已清零", float(_st3.service_by_id(_sid3)["used_traffic_gb"]) == 0.0,
              "used=%s" % _st3.service_by_id(_sid3)["used_traffic_gb"])
        _r2 = _pv.reset_monthly_traffic(30)
        check("刚重置过不会立刻再清", _r2 == 0, "second=%d" % _r2)

        # 17.6 订单类型标签
        check("续费单在用户订单列表显示续费",
              "续费" in _vs._order_kind_label({"type": "renew"}),
              "label=%s" % _vs._order_kind_label({"type": "renew"}))
        check("充值单显示余额充值",
              _vs._order_kind_label({"type": "recharge"}) == "余额充值",
              "label=%s" % _vs._order_kind_label({"type": "recharge"}))
        _st3.conn.close()

        # 阶段 18：续费退款扣回时长 / 优惠码提示 / 资料邮箱校验
        _st4 = _St2(data_dir=data_dir)
        _u4 = _st4.q1("SELECT * FROM users WHERE email='rc@kj.test'")
        _plan4 = _st4.q1("SELECT * FROM plans WHERE status='active' ORDER BY id LIMIT 1")
        _svc4 = _st4.service_create(_u4["id"], _plan4,
                                    {"id": 0, "order_no": "SMOKE-RB-1"}, 1,
                                    ip="203.0.113.88", status="active")
        _sid4 = _svc4["id"]
        _exp_before = _st4.service_by_id(_sid4)["expire_at"]
        from app.provision import Provisioner as _Prov2
        _pv2 = _Prov2(_st4)

        # 18.1 续费 +3 月 → 退款扣回 -3 月
        _ok4, _ = _pv2.renew(_sid4, 3, _u4["id"])
        _exp_mid = _st4.service_by_id(_sid4)["expire_at"]
        check("续费后到期更晚", _exp_mid > _exp_before, "%s -> %s" % (_exp_before, _exp_mid))
        _ok5, _m5 = _pv2.rollback_renew(_sid4, 3, _u4["id"])
        _exp_back = _st4.service_by_id(_sid4)["expire_at"]
        check("退款扣回时长", _ok5 and _exp_back == _exp_before,
              "back=%s before=%s" % (_exp_back, _exp_before))

        # 18.2 扣回不会扣成负数时间（最多扣到当前）
        _ok6, _m6 = _pv2.rollback_renew(_sid4, 36, _u4["id"])
        _exp_floor = _st4.service_by_id(_sid4)["expire_at"]
        check("扣回不会早于当前时间", _ok6 and _exp_floor >= core.now_str()[:16],
              "expire=%s now=%s" % (_exp_floor, core.now_str()[:16]))
        _st4.service_update(_sid4, status="active")

        # 18.3 结算页优惠码提示
        _st4.x("INSERT INTO coupons(code, kind, value, min_cents, max_uses, used, per_user, status, created_at)"
               " VALUES(?,?,?,?,?,?,?,?,?)",
               ("SMOKE10", "percent", 1000, 0, 0, 0, 1, "active", core.now_str()))
        _hint = _vs._available_coupon_hint(_st4, _u4["id"])
        check("优惠码提示列出可用券", "SMOKE10" in _hint and "折扣" in _hint, "hint=%s" % _hint)
        _st4.x("UPDATE users SET realname='冒烟测试', realname_status='approved' WHERE id=?",
               (_u4["id"],))
        _c18 = Client(PORT)
        _c18.get("/login")
        _c18.post("/login", {"login": "rc@kj.test", "password": "RcPass12345"})
        s, _h, b = _c18.get("/order/new?plan=%d&months=1" % _plan4["id"])
        check("结算页显示可用优惠码", "SMOKE10" in b, "status=%s len=%d" % (s, len(b)))

        # 18.4 资料页邮箱格式校验（填错不能把自己锁在门外）
        s, _h, _b = _c18.post("/user/profile", {"name": "改个名", "email": "not-an-email"})
        check("资料页拒绝非法邮箱", s == 302, "status=%s" % s)
        _u4b = _st4.q1("SELECT email, name FROM users WHERE id=?", (_u4["id"],))
        check("非法邮箱没写进库", _u4b["email"] == "rc@kj.test", "email=%s" % _u4b["email"])
        s, _h, _b = _c18.post("/user/profile", {"name": "改个名", "email": "taken@kj.test"})
        _u4c = _st4.q1("SELECT name FROM users WHERE id=?", (_u4["id"],))
        check("资料页正常改名", _u4c["name"] == "改个名", "name=%s" % _u4c["name"])

        # 18.5 实例列表有续费快捷入口
        s, _h, b = _c18.get("/user/services")
        check("实例列表有续费按钮", ("/user/services/%d/renew" % _sid4) in b, "len=%d" % len(b))

        # 18.6 续费单退款走后台会扣回时长（端到端）
        _ro2 = _st4.renew_order_create(_u4["id"], _st4.service_by_id(_sid4), _plan4, 1)
        _st4.order_set_status(_ro2["order_no"], "paid")
        _pv2.renew(_sid4, 1, _u4["id"])
        _exp_r = _st4.service_by_id(_sid4)["expire_at"]
        _ca = Client(PORT)
        _ca.get("/admin/login")
        _ca.post("/admin/login", {"login": ADMIN_MAIL, "password": ADMIN_PASS})
        _ca.get("/admin/orders/" + _ro2["order_no"])
        _ca.post("/admin/orders/%s/refund" % _ro2["order_no"], {"reason": "冒烟测试退款"})
        _st4b = _St2(data_dir=data_dir)
        _ro2b = _st4b.q1("SELECT status FROM orders WHERE order_no=?", (_ro2["order_no"],))
        _exp_r2 = _st4b.service_by_id(_sid4)["expire_at"]
        check("后台退款把续费单标为已退款", _ro2b["status"] == "refunded",
              "status=%s" % (_ro2b["status"],))
        check("后台退续费单会扣回时长", _exp_r2 < _exp_r,
              "before=%s after=%s" % (_exp_r, _exp_r2))
        _st4b.conn.close()

        # 阶段 19：人工开通链路（付款通知 / 交付通知 / 各页面提示）
        from app import mailer as _ml
        from app import views_admin as _va

        # 19.1 _just_paid 只在这一单刚变成已支付时为 True
        _po = _st4.order_create(_u4["id"], _plan4, 1, "Debian 12", "smoke19",
                                None, {"remark": "人工开通冒烟"})
        _m1 = _st4.order_mark_paid(_po["order_no"], "SMOKE-PAY-19", "alipay", "{}")
        check("首次支付 _just_paid 为 True", bool((_m1 or {}).get("_just_paid")),
              "flag=%s" % ((_m1 or {}).get("_just_paid"),))
        _m2 = _st4.order_mark_paid(_po["order_no"], "SMOKE-PAY-19", "alipay", "{}")
        check("重复回调 _just_paid 为 False", not (_m2 or {}).get("_just_paid"),
              "flag=%s" % ((_m2 or {}).get("_just_paid"),))

        # 19.2 没配 SMTP 时通知函数返回失败但不抛异常
        _u19 = _st4.user_by_id(_u4["id"])
        try:
            _ok19, _msg19 = _ml.notify_order_paid(_st4, _po, _u19, _plan4)
            _ok20, _msg20 = _ml.notify_admin_new_order(_st4, _po, _u19, _plan4)
            _ok21, _msg21 = _ml.notify_service_ready(_st4, _st4.service_by_id(_sid4), _u19)
            _safe = True
        except Exception as exc:  # noqa: BLE001
            _safe = False
            _msg19 = str(exc)
        check("未配 SMTP 时通知不抛异常", _safe, "err=%s" % _msg19)
        check("未配 SMTP 时通知如实报失败", not _ok19 and bool(_msg19), "msg=%s" % _msg19)

        # 19.3 _after_paid 带 just_paid 不会炸（这里 order 已在 paid，走不到入队）
        try:
            _vs._after_paid(_st4, {"provisioner": _pv2}, _po["order_no"], just_paid=False)
            _ok22 = True
        except Exception as exc:  # noqa: BLE001
            _ok22 = False
            _err22 = exc
        check("_after_paid 兼容 just_paid 参数", _ok22, "err=%s" % ("" if _ok22 else _err22))

        # 19.4 用户订单页 paid 状态：说清在开通，且不给空的「查看我的云主机」
        # 复用 18.3 已登录的客户端（同一账号，避免重复登录触发限流）
        _c19 = _c18
        s, _h, b = _c19.get("/order/" + _po["order_no"])
        check("订单页提示正在开通", "正在为你开通" in b, "status=%s" % s)
        check("订单页 paid 不给空的实例入口", "查看我的云主机" not in b, "len=%d" % len(b))

        # 19.5 「我的云主机」有待开通订单时给提示条
        s, _h, b = _c19.get("/user/services")
        check("实例列表提示有机器在开通中", "正在开通中" in b, "status=%s" % s)

        # 19.6 IP / 账号 / 密码 一键复制
        s, _h, b = _c19.get("/user/services/%d" % _sid4)
        check("实例详情有一键复制按钮", 'data-copy="' in b and "已复制" in b, "status=%s" % s)
        check("空值不渲染复制按钮", _vs._copy_btn("") == "", "btn=%r" % _vs._copy_btn(""))

        # 19.7 后台：待开通卡片可点 + 订单列表「立即开通」入口 + 手动开通锚点
        s, _h, b = _ca.get("/admin")
        check("后台待开通卡片可点", 'stat-link' in b and "status=paid" in b, "status=%s" % s)
        s, _h, b = _ca.get("/admin/orders?status=paid")
        check("订单列表有立即开通入口", "立即开通" in b and "#manual" in b, "status=%s" % s)
        s, _h, b = _ca.get("/admin/orders/" + _po["order_no"])
        check("手动开通区块有锚点", 'id="manual"' in b, "status=%s" % s)

        # 19.8 月末计费日：加减月份能精确回到原日期
        _d31 = core.datetime(2026, 10, 31, 12, 0, 0)
        check("31 号加 1 月对齐到 11/30", core.add_months(_d31, 1).strftime("%Y-%m-%d") == "2026-11-30",
              "got=%s" % core.add_months(_d31, 1).strftime("%Y-%m-%d"))
        _d1130 = core.datetime(2026, 11, 30, 12, 0, 0)
        _mid = core.with_day(core.add_months(_d1130, 3), 30)
        check("11/30 加 3 月夹到 2/28", _mid.strftime("%Y-%m-%d") == "2027-02-28",
              "got=%s" % _mid.strftime("%Y-%m-%d"))
        _back = core.with_day(core.add_months(_mid, -3), 30)
        check("再用计费日减回 11/30", _back.strftime("%Y-%m-%d") == "2026-11-30",
              "got=%s" % _back.strftime("%Y-%m-%d"))
        check("计费日不会越界到 2/31", core.with_day(core.datetime(2027, 2, 10), 31).strftime("%Y-%m-%d")
              == "2027-02-28", "got=%s" % core.with_day(core.datetime(2027, 2, 10), 31).strftime("%Y-%m-%d"))

        _st4.conn.close()

    except Exception:  # noqa: BLE001
        traceback.print_exc()
        FAIL.append("测试脚本异常")
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=8)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
        log.close()

    print("\n" + "=" * 60)
    print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
    if FAIL:
        print("\n失败清单：")
        for f in FAIL:
            print("  - " + f)
        print("\n服务日志留在：%s" % log_path)
        print("数据目录：%s" % data_dir)
        return 1
    shutil.rmtree(tmp, ignore_errors=True)
    print("\033[32m全部通过 ✔\033[0m")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())