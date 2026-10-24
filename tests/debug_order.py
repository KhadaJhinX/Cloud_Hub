#!/usr/bin/env python3
"""最小复现：POST /order/new 为何 302 到 /user。打印原始响应头 + 服务端日志。"""
from __future__ import annotations

import http.client
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 18099
HOST = "127.0.0.1"


def wait_up(timeout=25.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            conn = http.client.HTTPConnection(HOST, PORT, timeout=1)
            conn.request("GET", "/api/health")
            conn.getresponse().read()
            conn.close()
            return True
        except Exception:
            time.sleep(0.2)
    return False


class C:
    def __init__(self):
        self.cookies = {}

    def _h(self):
        return "; ".join("%s=%s" % kv for kv in self.cookies.items())

    def req(self, method, path, body=None, headers=None):
        hdrs = {"Host": "%s:%d" % (HOST, PORT), "Connection": "close"}
        if self.cookies:
            hdrs["Cookie"] = self._h()
        if body is not None:
            data = urllib.parse.urlencode(body)
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = None
        if headers:
            hdrs.update(headers)
        conn = http.client.HTTPConnection(HOST, PORT, timeout=10)
        conn.request(method, path, body=data, headers=hdrs)
        r = conn.getresponse()
        raw = r.read()
        for k, v in r.getheaders():
            if k.lower() == "set-cookie":
                ck = v.split(";")[0]
                if "=" in ck:
                    n, val = ck.split("=", 1)
                    self.cookies[n.strip()] = val.strip()
        conn.close()
        return r.status, dict((k.lower(), v) for k, v in r.getheaders()), raw

    def get_csrf(self, path, body=None):
        s, h, b = self.req("GET", path)
        return self.cookies.get("csrf", "")


def main():
    tmp = tempfile.mkdtemp(prefix="kjdbg-")
    env = dict(os.environ)
    env.update({"PORT": str(PORT), "HOST": HOST, "DATA_DIR": tmp,
                "CLOUD_HUB_ADMIN_PASSWORD": "Debug!2024", "MAINTENANCE_INTERVAL": "9999",
                "PYTHONUNBUFFERED": "1"})
    log = open(os.path.join(tmp, "server.log"), "w+b")
    proc = subprocess.Popen([sys.executable, os.path.join(BASE, "run.py")], cwd=BASE,
                            env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        if not wait_up():
            print("服务未启动")
            log.flush()
            print(open(os.path.join(tmp, "server.log"), encoding="utf-8", errors="replace").read())
            return 1
        c = C()
        c.get_csrf("/register")
        s, h, b = c.req("POST", "/register", {
            "_csrf": c.cookies.get("csrf", ""), "login": "u@test.local",
            "password": "Passw0rd!", "password2": "Passw0rd!", "name": "测试", "agree": "on"})
        print("注册 ->", s, h.get("location"), b[:120])

        db = os.path.join(tmp, "cloud_hub.db")
        con = sqlite3.connect(db, timeout=10)
        con.execute("INSERT INTO products (code,name,category,tagline,description,icon,features,status,sort,created_at)"
                    " VALUES ('vps','测试VPS','vps','稳','稳','☁','[\"a\",\"b\"]','active',0,strftime('%s','now'))")
        pid = con.execute("SELECT id FROM products WHERE code='vps'").fetchone()[0]
        con.execute("INSERT INTO plans (product_id,name,cpu,memory_mb,disk_gb,bandwidth_mbps,traffic_gb,region,"
                    "price_month_cents,price_quarter_cents,price_year_cents,stock,os_list,node_id,status,sort,created_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'[]',0,'active',0,strftime('%s','now'))",
                    (pid, "基础型", 1, 1024, 20, 5, 500, "香港", 1000, 2700, 9600, 10))
        con.commit()
        plan_id = con.execute("SELECT id FROM plans").fetchone()[0]
        con.close()
        print("seed plan_id =", plan_id)

        # 余额：直接记账
        con = sqlite3.connect(db, timeout=10)
        uid = con.execute("SELECT id FROM users WHERE email='u@test.local'").fetchone()[0]
        con.execute("UPDATE users SET balance_cents=100000 WHERE id=?", (uid,))
        con.commit()
        con.close()

        s, h, b = c.req("GET", "/order/new?plan=%d" % plan_id)
        print("GET /order/new ->", s, len(b))
        csrf = c.cookies.get("csrf", "")
        print("csrf cookie =", csrf)
        print("页面里含 plan_id 隐藏域:", (b'name="plan_id"' in b))

        s, h, b = c.req("POST", "/order/new", {
            "_csrf": csrf, "plan_id": str(plan_id), "months": "1",
            "os_name": "Ubuntu 22.04", "hostname": "kj-test1", "coupon": ""})
        print("\n===== POST /order/new =====")
        print("status :", s)
        print("headers:", h)
        print("body   :", b[:400])
        loc = h.get("location", "")
        if loc:
            s2, h2, b2 = c.req("GET", loc)
            print("跟随 %s -> %s  len=%d" % (loc, s2, len(b2)))
        print("\n===== server.log =====")
        log.flush()
        print(open(os.path.join(tmp, "server.log"), encoding="utf-8", errors="replace").read()[-3000:])
        print("DATA_DIR =", tmp)
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())