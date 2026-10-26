#!/usr/bin/env python3
"""KJ云主机 —— HTTP 服务与路由（Python 标准库，零依赖）。

路由表集中在 ROUTES，handler 全部是 views_*.py 里的函数，签名统一：

    def handler(ctx: dict) -> tuple[int, dict, bytes|str]

ctx 里带：store / req / user / settings / query / form / path / params / flash / csrf / ip / now
这样页面层只关心「取数据 + 拼 HTML」，不碰 socket。
"""

from __future__ import annotations

import http.server
import json
import os
import re
import socketserver
import time
import traceback
import urllib.parse

from . import core, payments, provision, views_admin, views_shop
from .store import Store

MAX_BODY = 8 * 1024 * 1024

# 免 CSRF 的 POST 路径：第三方支付网关的服务器端回调（不带浏览器 cookie）。
CSRF_EXEMPT = {
    "/epay/notify",
    "/notify",
    "/pay/notify",
}
STATIC_TYPES = {
    ".css": "text/css; charset=utf-8", ".js": "application/javascript; charset=utf-8",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".svg": "image/svg+xml", ".ico": "image/x-icon", ".webp": "image/webp",
    ".woff2": "font/woff2", ".woff": "font/woff", ".map": "application/json",
}

# ---------------------------------------------------------------- 路由表
# (method, 正则, handler, 是否需登录, 是否需管理员)
ROUTES: list[tuple] = []


def route(method: str, pattern: str, handler, auth: str = "public"):
    ROUTES.append((method.upper(), re.compile("^" + pattern + "$"), handler, auth))


def _register_routes() -> None:
    ROUTES.clear()
    # 前台
    route("GET", r"/", views_shop.home)
    route("GET", r"/products", views_shop.products_page)
    route("GET", r"/p/(?P<code>[A-Za-z0-9_-]+)", views_shop.product_detail)
    route("GET", r"/order/new", views_shop.checkout, "user")
    route("POST", r"/order/new", views_shop.checkout_submit, "user")
    route("GET", r"/order/(?P<no>[A-Za-z0-9]+)", views_shop.order_detail, "user")
    route("POST", r"/order/(?P<no>[A-Za-z0-9]+)/cancel", views_shop.order_cancel, "user")
    route("GET", r"/pay/(?P<no>[A-Za-z0-9]+)", views_shop.pay_page, "user")
    route("POST", r"/pay/(?P<no>[A-Za-z0-9]+)", views_shop.pay_submit, "user")
    route("POST", r"/pay/(?P<no>[A-Za-z0-9]+)/check", views_shop.pay_check, "user")
    route("GET", r"/epay/return", views_shop.epay_return)
    route("GET", r"/epay/notify", views_shop.epay_notify)
    route("POST", r"/epay/notify", views_shop.epay_notify)
    route("GET", r"/announcements", views_shop.announcements_page)
    route("GET", r"/help", views_shop.help_page)
    route("GET", r"/login", views_shop.login_page)
    route("POST", r"/login", views_shop.login_submit)
    route("GET", r"/register", views_shop.register_page)
    route("POST", r"/register", views_shop.register_submit)
    route("GET", r"/forgot", views_shop.forgot_page)
    route("POST", r"/forgot", views_shop.forgot_submit)
    route("GET", r"/reset", views_shop.reset_page)
    route("POST", r"/reset", views_shop.reset_submit)
    route("GET", r"/logout", views_shop.logout)
    # 用户中心
    route("GET", r"/user", views_shop.user_home, "user")
    route("POST", r"/user/profile", views_shop.user_profile_save, "user")
    route("POST", r"/user/password", views_shop.user_password_save, "user")
    route("GET", r"/user/services", views_shop.user_services, "user")
    route("GET", r"/user/services/(?P<sid>\d+)", views_shop.user_service_detail, "user")
    route("POST", r"/user/services/(?P<sid>\d+)/power", views_shop.user_service_power, "user")
    route("GET", r"/user/services/(?P<sid>\d+)/renew", views_shop.user_service_renew, "user")
    route("POST", r"/user/services/(?P<sid>\d+)/renew", views_shop.user_service_renew_submit, "user")
    route("POST", r"/user/services/(?P<sid>\d+)/reinstall", views_shop.user_service_reinstall, "user")
    route("GET", r"/user/orders", views_shop.user_orders, "user")
    route("GET", r"/user/balance", views_shop.user_balance, "user")
    route("GET", r"/user/recharge", views_shop.user_recharge, "user")
    route("POST", r"/user/recharge", views_shop.user_recharge_submit, "user")
    route("GET", r"/user/tickets", views_shop.user_tickets, "user")
    route("POST", r"/user/tickets", views_shop.user_ticket_create, "user")
    route("GET", r"/user/tickets/(?P<tid>\d+)", views_shop.user_ticket_detail, "user")
    route("POST", r"/user/tickets/(?P<tid>\d+)/reply", views_shop.user_ticket_reply, "user")
    route("POST", r"/user/tickets/(?P<tid>\d+)/close", views_shop.user_ticket_close, "user")
    route("GET", r"/user/invite", views_shop.user_invite, "user")
    route("GET", r"/user/verify", views_shop.user_verify, "user")
    route("POST", r"/user/verify", views_shop.user_verify_submit, "user")
    # 后台
    route("GET", r"/admin", views_admin.dashboard, "admin")
    route("GET", r"/admin/login", views_admin.login_page)
    route("POST", r"/admin/login", views_admin.login_submit)
    route("GET", r"/admin/logout", views_admin.logout)
    route("GET", r"/admin/orders", views_admin.orders_page, "admin")
    route("GET", r"/admin/orders/(?P<no>[A-Za-z0-9]+)", views_admin.order_detail, "admin")
    route("POST", r"/admin/orders/(?P<no>[A-Za-z0-9]+)/provision", views_admin.order_provision, "admin")
    route("POST", r"/admin/orders/(?P<no>[A-Za-z0-9]+)/manual", views_admin.order_manual_open, "admin")
    route("POST", r"/admin/orders/(?P<no>[A-Za-z0-9]+)/markpaid", views_admin.order_mark_paid, "admin")
    route("POST", r"/admin/orders/(?P<no>[A-Za-z0-9]+)/refund", views_admin.order_refund, "admin")
    route("GET", r"/admin/services", views_admin.services_page, "admin")
    route("GET", r"/admin/services/(?P<sid>\d+)", views_admin.service_detail, "admin")
    route("POST", r"/admin/services/(?P<sid>\d+)/power", views_admin.service_power, "admin")
    route("POST", r"/admin/services/(?P<sid>\d+)/sync", views_admin.service_sync, "admin")
    route("POST", r"/admin/services/(?P<sid>\d+)/renew", views_admin.service_renew, "admin")
    route("POST", r"/admin/services/(?P<sid>\d+)/reinstall", views_admin.service_reinstall, "admin")
    route("POST", r"/admin/services/(?P<sid>\d+)/destroy", views_admin.service_destroy, "admin")
    route("POST", r"/admin/services/(?P<sid>\d+)/status", views_admin.service_status, "admin")
    route("GET", r"/admin/users", views_admin.users_page, "admin")
    route("GET", r"/admin/users/(?P<uid>\d+)", views_admin.user_detail, "admin")
    route("POST", r"/admin/users/(?P<uid>\d+)/balance", views_admin.user_balance_adjust, "admin")
    route("POST", r"/admin/users/(?P<uid>\d+)/status", views_admin.user_status_set, "admin")
    route("POST", r"/admin/users/(?P<uid>\d+)/password", views_admin.user_password_reset, "admin")
    route("GET", r"/admin/resets", views_admin.resets_page, "admin")
    route("GET", r"/admin/verifications", views_admin.verifications_page, "admin")
    route("GET", r"/admin/verifications/(?P<vid>\d+)", views_admin.verification_detail, "admin")
    route("POST", r"/admin/verifications/(?P<vid>\d+)/approve", views_admin.verification_approve, "admin")
    route("POST", r"/admin/verifications/(?P<vid>\d+)/reject", views_admin.verification_reject, "admin")
    route("GET", r"/admin/products", views_admin.products_page, "admin")
    route("GET", r"/admin/products/new", views_admin.product_edit, "admin")
    route("GET", r"/admin/products/(?P<pid>\d+)", views_admin.product_edit, "admin")
    route("POST", r"/admin/products/save", views_admin.product_save, "admin")
    route("POST", r"/admin/products/(?P<pid>\d+)/delete", views_admin.product_delete, "admin")
    route("GET", r"/admin/plans", views_admin.plans_page, "admin")
    route("GET", r"/admin/plans/new", views_admin.plan_edit, "admin")
    route("GET", r"/admin/plans/(?P<pid>\d+)", views_admin.plan_edit, "admin")
    route("POST", r"/admin/plans/save", views_admin.plan_save, "admin")
    route("POST", r"/admin/plans/(?P<pid>\d+)/delete", views_admin.plan_delete, "admin")
    route("GET", r"/admin/nodes", views_admin.nodes_page, "admin")
    route("GET", r"/admin/nodes/new", views_admin.node_edit, "admin")
    route("GET", r"/admin/nodes/(?P<nid>\d+)", views_admin.node_edit, "admin")
    route("POST", r"/admin/nodes/save", views_admin.node_save, "admin")
    route("POST", r"/admin/nodes/(?P<nid>\d+)/test", views_admin.node_test, "admin")
    route("POST", r"/admin/nodes/(?P<nid>\d+)/delete", views_admin.node_delete, "admin")
    route("GET", r"/admin/coupons", views_admin.coupons_page, "admin")
    route("POST", r"/admin/coupons/save", views_admin.coupon_save, "admin")
    route("POST", r"/admin/coupons/(?P<cid>\d+)/delete", views_admin.coupon_delete, "admin")
    route("GET", r"/admin/tickets", views_admin.tickets_page, "admin")
    route("GET", r"/admin/tickets/(?P<tid>\d+)", views_admin.ticket_detail, "admin")
    route("POST", r"/admin/tickets/(?P<tid>\d+)/reply", views_admin.ticket_reply, "admin")
    route("POST", r"/admin/tickets/(?P<tid>\d+)/close", views_admin.ticket_close, "admin")
    route("GET", r"/admin/announcements", views_admin.announcements_page, "admin")
    route("POST", r"/admin/announcements/save", views_admin.announcement_save, "admin")
    route("POST", r"/admin/announcements/(?P<aid>\d+)/delete", views_admin.announcement_delete, "admin")
    route("GET", r"/admin/settings", views_admin.settings_page, "admin")
    route("POST", r"/admin/settings", views_admin.settings_save, "admin")
    route("GET", r"/admin/logs", views_admin.logs_page, "admin")
    route("GET", r"/admin/backup", views_admin.backup_page, "admin")
    route("POST", r"/admin/backup", views_admin.backup_run, "admin")
    # API
    route("GET", r"/api/health", views_admin.api_health)
    route("GET", r"/api/plans", views_admin.api_plans)
    route("GET", r"/api/regions", views_admin.api_regions)


_register_routes()


# ---------------------------------------------------------------- Handler
class CloudHubHandler(http.server.BaseHTTPRequestHandler):
    server_version = "KJCloudHub/1.0"
    store: Store = None          # 由 serve() 注入
    provisioner = None
    web_root = ""

    # -------------------------------------------------- 基础
    def log_message(self, fmt, *args):  # noqa: A003
        core.log("%s %s" % (self.address_string(), fmt % args), "ACCESS")

    def _send(self, status: int, headers: dict, body) -> None:
        if not isinstance(body, (bytes, bytearray)):
            body = str(body or "").encode("utf-8")
        body = bytes(body)
        self.send_response(status)
        headers = headers or {}
        headers.setdefault("Content-Type", "text/html; charset=utf-8")
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        headers.setdefault("Cache-Control", "no-store")
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _redirect(self, location: str, status: int = 302) -> None:
        self._send(status, {"Location": location}, b"")

    # -------------------------------------------------- 请求解析
    def _parse(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        self.path_only = urllib.parse.unquote(parsed.path or "/")
        self.query = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).items()}
        self.form: dict = {}
        self.json_body: dict = {}
        length = core.safe_int(self.headers.get("Content-Length"), 0)
        if self.command in ("POST", "PUT", "PATCH") and length:
            if length > MAX_BODY:
                self._send(413, {}, "请求体过大")
                return
            raw = self.rfile.read(length)
            ctype = (self.headers.get("Content-Type") or "").lower()
            if "application/json" in ctype:
                try:
                    self.json_body = json.loads(raw.decode("utf-8", "replace")) or {}
                except (TypeError, ValueError):
                    self.json_body = {}
                self.form = dict(self.json_body)
            else:
                parsed_form = urllib.parse.parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
                self.form = {k: v[0] for k, v in parsed_form.items()}
        self.cookies = {}
        for chunk in (self.headers.get("Cookie") or "").split(";"):
            if "=" in chunk:
                key, _, value = chunk.partition("=")
                self.cookies[key.strip()] = urllib.parse.unquote(value.strip())

    def _client_ip(self) -> str:
        for header in ("X-Real-IP", "X-Forwarded-For"):
            value = self.headers.get(header)
            if value:
                return value.split(",")[0].strip()
        return self.client_address[0] if self.client_address else ""

    # -------------------------------------------------- 静态资源
    def _try_static(self) -> bool:
        if not self.path_only.startswith("/static/"):
            return False
        rel = self.path_only[len("/static/"):]
        if not rel or ".." in rel or "\\" in rel:
            self._send(404, {}, "Not Found")
            return True
        full = os.path.normpath(os.path.join(self.web_root, "static", rel))
        if not os.path.isfile(full):
            self._send(404, {"Content-Type": "text/plain; charset=utf-8"}, "Not Found")
            return True
        ext = os.path.splitext(full)[1].lower()
        ctype = STATIC_TYPES.get(ext, "application/octet-stream")
        try:
            with open(full, "rb") as fh:
                data = fh.read()
        except OSError:
            self._send(500, {}, "读取失败")
            return True
        cache = "public, max-age=86400" if ext in (".css", ".js", ".woff2", ".png", ".jpg", ".svg", ".webp") else "no-cache"
        self._send(200, {"Content-Type": ctype, "Cache-Control": cache}, data)
        return True

    # -------------------------------------------------- 统一入口
    def _handle(self) -> None:
        start = time.time()
        self._parse()
        if self._try_static():
            return
        if getattr(self, "path_only", None) is None:
            return

        method = self.command.upper()
        matched = None
        path_params: dict = {}
        for route_method, pattern, handler, auth in ROUTES:
            if route_method != method and not (method == "HEAD" and route_method == "GET"):
                continue
            match = pattern.match(self.path_only)
            if match:
                matched = (handler, auth)
                path_params = match.groupdict()
                break
        if not matched:
            if self.path_only.startswith("/api/"):
                self._send(404, {"Content-Type": "application/json"}, core.dump_json({"error": "not found"}))
            else:
                self._send(404, {}, views_shop.not_found_base(None))
            return

        handler, auth = matched
        user = self._current_user()
        if auth == "admin":
            if not user or user.get("role") != "admin":
                self._redirect("/admin/login?next=" + urllib.parse.quote(self.path_only))
                return
        elif auth == "user":
            if not user:
                self._redirect("/login?next=" + urllib.parse.quote(self.path_only + ("?" + urllib.parse.urlencode(self.query) if self.query else "")))
                return

        # CSRF：所有 POST 都要带 _csrf（后台/前台同一套 token）
        # 例外：第三方支付网关的服务端回调不携带浏览器 cookie，必须放行。
        if method == "POST" and self.path_only not in CSRF_EXEMPT:
            token = self.form.get("_csrf") or self.headers.get("X-CSRF-Token") or ""
            expected = self.cookies.get("csrf", "")
            if not expected or token != expected:
                self._send(400, {}, views_shop.error_page(None, "表单已过期", "请返回刷新页面后重试（CSRF 校验失败）。"))
                return

        csrf = self.cookies.get("csrf") or core.gen_short(24)
        ctx = {
            "store": self.store,
            "provisioner": self.provisioner,
            "user": user,
            "settings": self.store.settings(),
            "query": self.query,
            "form": self.form,
            "json": self.json_body,
            "params": path_params,
            "path": self.path_only,
            "ip": self._client_ip(),
            "ua": self.headers.get("User-Agent") or "",
            "csrf": csrf,
            "flash": self._read_flash(),
            "now": core.now_str(),
            "is_admin": bool(user and user.get("role") == "admin"),
            "cookies": dict(self.cookies),
            "epay": payments.EpayClient(self.store),
        }
        try:
            status, headers, body = handler(ctx)
        except Exception:  # noqa: BLE001
            core.log("500 %s %s\n%s" % (method, self.path_only, traceback.format_exc()), "ERROR")
            _es, _eh, _eb = views_shop.error_page(
                ctx, "服务器开小差了", "已记录错误日志，请稍后重试或提交工单。")
            status, headers, body = 500, _eh, _eb
        elapsed = int((time.time() - start) * 1000)
        core.log("%s %s -> %s (%dms)" % (method, self.path_only, status, elapsed))
        headers = dict(headers or {})
        cookies = headers.pop("_set_cookie", None)
        extra = []
        if cookies:
            for item in cookies if isinstance(cookies, list) else [cookies]:
                extra.append(("Set-Cookie", item))
        if not self.cookies.get("csrf"):
            extra.append(("Set-Cookie", "csrf=%s; Path=/; Max-Age=86400; SameSite=Lax" % csrf))
        if extra:
            headers["_extra_headers"] = extra
        self._send_final(status, headers, body)

    def _send_final(self, status: int, headers: dict, body) -> None:
        extra = headers.pop("_extra_headers", None) or []
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        headers.setdefault("Content-Type", "text/html; charset=utf-8")
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        headers.setdefault("Cache-Control", "no-store")
        for key, value in headers.items():
            self.send_header(key, value)
        for key, value in extra:
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    # -------------------------------------------------- 会话
    def _current_user(self) -> dict | None:
        """解析当前身份。/admin 前缀优先用管理员会话，其余优先普通会话。

        这样同一个浏览器里同时登录前台账号与后台管理员时互不干扰
        （否则 sid 会遮住 asid，导致管理员点进后台被弹回登录页）。
        """
        prefer_admin = self.path_only.startswith("/admin")
        order = (("asid", "admin"), ("sid", "web")) if prefer_admin else (("sid", "web"), ("asid", "admin"))
        for name, scope in order:
            token = self.cookies.get(name, "")
            if not token:
                continue
            user = self.store.session_user(token, scope)
            if user:
                return user
        return None

    def _read_flash(self) -> dict:
        raw = self.cookies.get("flash", "")
        if not raw:
            return {}
        try:
            data = json.loads(urllib.parse.unquote(raw))
            return data if isinstance(data, dict) else {}
        except (TypeError, ValueError):
            return {}

    # -------------------------------------------------- HTTP 方法
    def do_GET(self):  # noqa: N802
        self._handle()

    def do_HEAD(self):  # noqa: N802
        self._handle()

    def do_POST(self):  # noqa: N802
        self._handle()

    def do_PUT(self):  # noqa: N802
        self._handle()

    def do_DELETE(self):  # noqa: N802
        self._handle()


class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128


def serve(store: Store, host: str, port: int, web_root: str) -> ThreadedHTTPServer:
    handler = type("BoundHandler", (CloudHubHandler,), {"store": store, "web_root": web_root,
                                                        "provisioner": provision.Provisioner(store)})
    httpd = ThreadedHTTPServer((host, port), handler)
    # 把开通器挂到 server 上，run.py 才能取到它并启动后台维护线程
    httpd.provisioner = handler.provisioner
    handler.provisioner.start()
    return httpd