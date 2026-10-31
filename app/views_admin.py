#!/usr/bin/env python3
"""KJ云主机 —— 后台管理视图（路由 /admin*）。

约定：每个 handler 接收 ctx，返回 (status, headers, body)，与 views_shop.py 完全一致。
handler 名字必须与 webapp._register_routes() 里注册的名字逐字对应，改名前先查路由表。
页面骨架统一走 views_common.render(css="admin", wide=True)，样式由 web/static/admin.css 负责。
"""

from __future__ import annotations

import json
import os
import sqlite3
import urllib.parse

from . import core, mailer, views_shop
from .drivers import driver_choices, get_driver
from .views_common import (csrf_field, empty_state, field, money, pill, realname_pill, redirect,
                           redirect_with, render, stat_card, status_pill, table)

PER_PAGE = 20
SESSION_MAX_AGE = 2592000
OS_FALLBACK = ["Ubuntu 22.04", "Ubuntu 24.04", "Debian 12", "Debian 11", "CentOS 7.9",
               "AlmaLinux 9", "Rocky 9", "Windows Server 2022"]

NAV_ITEMS = [
    ("/admin", "仪表盘", "dashboard"),
    ("/admin/orders", "订单", "orders"),
    ("/admin/services", "云主机", "services"),
    ("/admin/users", "用户", "users"),
    ("/admin/resets", "密码重置", "resets"),
    ("/admin/verifications", "实名审核", "verifications"),
    ("/admin/products", "产品", "products"),
    ("/admin/plans", "套餐", "plans"),
    ("/admin/nodes", "节点 / 上游", "nodes"),
    ("/admin/coupons", "优惠券", "coupons"),
    ("/admin/tickets", "工单", "tickets"),
    ("/admin/announcements", "公告", "news"),
    ("/admin/settings", "设置", "settings"),
    ("/admin/logs", "操作日志", "logs"),
    ("/admin/backup", "数据备份", "backup"),
]

ORDER_STATUS = [("", "全部"), ("pending", "待支付"), ("paid", "已支付"), ("provisioning", "开通中"),
                ("active", "已开通"), ("failed", "失败"), ("refunded", "已退款"), ("closed", "已关闭")]
SERVICE_STATUS = [("", "全部"), ("provisioning", "开通中"), ("active", "运行中"),
                  ("suspended", "已暂停"), ("failed", "失败"), ("terminated", "已销毁")]
TICKET_STATUS = [("", "全部"), ("open", "待处理"), ("replied", "已回复"), ("closed", "已关闭")]
VERIFY_STATUS = [("", "全部"), ("pending", "待审核"), ("approved", "已通过"), ("rejected", "已驳回")]
USER_STATUS = [("active", "正常"), ("disabled", "禁用")]
USER_ROLE = [("user", "普通用户"), ("admin", "管理员")]
FLAG_OPTIONS = [("1", "开启"), ("0", "关闭")]


# ---------------------------------------------------------------- 公共零件

def _admin_nav(active: str) -> str:
    links = "".join(
        '<a class="side-link%s" href="%s">%s</a>' % (" is-active" if key == active else "", href, label)
        for href, label, key in NAV_ITEMS)
    return ('<nav class="side-nav"><div class="side-brand">管理后台</div>%s'
            '<div class="divider"></div><a class="side-link" href="/" target="_blank">查看前台 ↗</a>'
            '<a class="side-link" href="/admin/logout">退出登录</a></nav>') % links


def _page(ctx, title: str, body: str, active: str = "", *, status: int = 200):
    code, headers, doc = render(ctx, title, '<div class="dash">%s<div class="dash-main">%s</div></div>'
                                % (_admin_nav(active), body), active=active, wide=True, css="shop,admin")
    return status, headers, doc


def _error(ctx, title: str, hint: str = "", status: int = 404):
    body = f"""<div class="page-head"><h1>{core.esc(title)}</h1></div>
<section class="panel"><p class="muted">{core.esc(hint)}</p>
<div class="btn-row"><a class="btn btn-primary" href="/admin">返回后台首页</a></div></section>"""
    return _page(ctx, title, body, status=status)


def _pager(total: int, page: int, base: str, extra: dict | None = None) -> str:
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    if pages <= 1:
        return '<div class="pager"><span class="muted small">共 %d 条</span></div>' % total

    def url(target: int) -> str:
        params = {k: v for k, v in (extra or {}).items() if v not in ("", None)}
        params["page"] = target
        return base + "?" + urllib.parse.urlencode(params)

    parts = ['<span class="muted small">共 %d 条 · 第 %d/%d 页</span>' % (total, page, pages)]
    if page > 1:
        parts.append('<a class="btn btn-sm btn-ghost" href="%s">上一页</a>' % core.esc(url(page - 1)))
    for num in range(max(1, page - 2), min(pages, page + 2) + 1):
        cls = "btn btn-sm btn-primary" if num == page else "btn btn-sm btn-ghost"
        parts.append('<a class="%s" href="%s">%d</a>' % (cls, core.esc(url(num)), num))
    if page < pages:
        parts.append('<a class="btn btn-sm btn-ghost" href="%s">下一页</a>' % core.esc(url(page + 1)))
    return '<div class="pager">%s</div>' % "".join(parts)


def _page_no(ctx) -> int:
    return max(1, core.safe_int(ctx["query"].get("page"), 1))


def _driver_choices() -> list[dict]:
    try:
        return driver_choices()
    except Exception as exc:  # noqa: BLE001
        core.log("driver_choices 读取失败：%r" % exc, "WARN")
        return [{"id": "manual", "label": "人工开通（默认）", "description": "",
                 "fields": [], "supports_power": False}]


def _driver_field_options() -> list[tuple[str, str]]:
    return [(item["id"], item.get("label") or item["id"]) for item in _driver_choices()]


def _node_options(store, with_zero: bool = False) -> list[tuple[str, str]]:
    options = [("0", "（使用套餐默认）")] if with_zero else []
    for node in store.nodes():
        options.append((str(node["id"]), "%s（%s）" % (node.get("name") or node["id"], node.get("driver") or "-")))
    return options or [("0", "暂无节点")]


def _device_rows(pairs: list[tuple[str, str]]) -> str:
    cells = "".join("<div><span>%s</span><b>%s</b></div>" % (core.esc(k), v) for k, v in pairs)
    return '<div class="kv-grid">%s</div>' % cells


def _mode_of(form, name: str, allowed, default: str) -> str:
    value = (form.get(name) or "").strip()
    if allowed and value not in [a for a, _ in allowed]:
        return default
    return value or default


# ---------------------------------------------------------------- 后台登录

def login_page(ctx):
    user = ctx.get("user") or {}
    if user.get("role") == "admin":
        return redirect("/admin")
    body = f"""<div class="page-head"><h1>管理员登录</h1>
<p class="muted">仅限后台账号，普通用户请走前台登录。</p></div>
<section class="panel">
  <form method="post" action="/admin/login" class="form-grid">
    {csrf_field(ctx)}
    {field('管理员账号', 'login', ctx['query'].get('login', ''), required=True, placeholder='请输入管理员账号', hint='管理员账号或邮箱')}
    {field('密码', 'password', '', type='password', required=True, placeholder='后台密码')}
    <input type="hidden" name="next" value="{core.esc(ctx['query'].get('next', '/admin'))}">
    <button class="btn btn-primary btn-block" type="submit">进入后台</button>
  </form>
  <p class="muted small">忘记密码请联系站点负责人在服务器上重置。</p>
</section>"""
    code, headers, doc = render(ctx, "管理员登录", body, wide=False, css="shop,admin")
    return code, headers, doc


def login_submit(ctx):
    store = ctx["store"]
    form = ctx["form"]
    login = (form.get("login") or "").strip()
    password = form.get("password") or ""
    user = store.user_by_login(login)
    if not user or not core.verify_password(password, user["password_hash"], user["salt"]):
        store.audit(user["id"] if user else None, "admin_login_fail", login, "", ctx["ip"])
        return redirect_with(store, "/admin/login", "danger", "账号或密码错误")
    if user.get("role") != "admin":
        store.audit(user["id"], "admin_login_denied", login, "role=%s" % user.get("role"), ctx["ip"])
        return redirect_with(store, "/admin/login", "danger", "该账号没有后台权限")
    if user.get("status") != "active":
        store.audit(user["id"], "admin_login_disabled", login, "", ctx["ip"])
        return redirect_with(store, "/admin/login", "danger", "该账号已被禁用")
    token = store.session_create(user["id"], "admin", ctx["ip"], ctx["ua"])
    store.user_update(user["id"], last_login_at=core.now_str(), last_ip=ctx["ip"])
    store.audit(user["id"], "admin_login", login, "", ctx["ip"])
    target = form.get("next") or "/admin"
    if not target.startswith("/admin"):
        target = "/admin"
    _, headers, body = redirect(target)
    headers["_set_cookie"] = "asid=%s; Path=/; HttpOnly; Max-Age=%d; SameSite=Lax" % (token, SESSION_MAX_AGE)
    return 302, headers, body


def logout(ctx):
    """退出后台。

    管理员会话（asid）与前台会话（sid）同属一个账号体系，必须一起清掉：
    否则 sid 仍能让 /admin 通过鉴权，点退出后被弹回后台，看起来像"点了没反应"。
    """
    store = ctx["store"]
    user = ctx.get("user") or {}
    if user.get("id"):
        store.audit(user["id"], "admin_logout", "", "", ctx["ip"])
    cookies = ctx.get("cookies") or {}
    for name in ("asid", "sid"):
        token = cookies.get(name, "")
        if token:
            store.session_delete(token)
    _, headers, body = redirect("/admin/login")
    headers["_set_cookie"] = [
        "asid=; Path=/; Max-Age=0; HttpOnly",
        "sid=; Path=/; Max-Age=0; HttpOnly",
    ]
    return 302, headers, body


# ---------------------------------------------------------------- 仪表盘

def dashboard(ctx):
    store = ctx["store"]
    stats = store.stats_overview()
    order_stats = stats.get("orders") or {}
    svc_stats = stats.get("services") or {}
    paid_waiting = core.safe_int(store.scalar("SELECT COUNT(*) FROM orders WHERE status='paid'"))
    provisioning = core.safe_int(store.scalar("SELECT COUNT(*) FROM orders WHERE status='provisioning'"))

    cards = "".join([
        stat_card("今日营收", "¥" + money(order_stats.get("today_revenue")), "今日已收款", "accent"),
        stat_card("本月营收", "¥" + money(order_stats.get("month_revenue")),
                  "累计 ¥%s" % money(order_stats.get("revenue"))),
        stat_card("订单总数", str(order_stats.get("total", 0)),
                  "已支付 %d · 待支付 %d" % (order_stats.get("paid", 0), order_stats.get("pending", 0))),
        stat_card("云主机", str(svc_stats.get("total", 0)),
                  "运行中 %d · 开通中 %d" % (svc_stats.get("active", 0), svc_stats.get("provisioning", 0))),
        stat_card("注册用户", str(stats.get("users", 0)),
                  "在售产品 %d" % stats.get("products", 0)),
        stat_card("待开通", str(paid_waiting + provisioning), "已付款未交付 · 点击处理", "warn",
                  href="/admin/orders?status=paid"),
        stat_card("待处理工单", str(stats.get("tickets_open", 0)), "需要客服跟进", "warn"),
        stat_card("待审核实名", str(store.verify_pending_count()), "等待人工核验", "warn"),
        stat_card("7 天内到期", str(svc_stats.get("expiring", 0)), "请提醒用户续费", "warn"),
    ])

    series = store.revenue_series(7)
    peak = max([core.safe_int(point.get("amount")) for point in series] or [0])
    bars, labels = [], []
    for point in series:
        amount = core.safe_int(point.get("amount"))
        height = int(round(amount * 100.0 / peak)) if peak else 0
        height = max(2, min(100, height))
        bars.append('<div style="flex:1;display:flex;flex-direction:column;justify-content:flex-end;'
                    'height:100%%"><i style="height:%d%%;display:block;border-radius:4px 4px 0 0;'
                    'background:var(--accent,#3b82f6);opacity:%s" title="%s ¥%s"></i></div>'
                    % (height, "1" if amount else ".25", core.esc(point.get("day")), money(amount)))
        labels.append('<span style="flex:1;text-align:center">%s</span>' % core.esc(point.get("day")))
    chart = ('<div class="bar-chart" style="display:flex;align-items:flex-end;gap:10px;height:170px">%s</div>'
             '<div class="muted small" style="display:flex;gap:10px;margin-top:6px">%s</div>'
             % ("".join(bars), "".join(labels)))

    recent = store.orders(limit=8)
    rows = []
    for order in recent:
        rows.append(
            "<td><a href='/admin/orders/%s'>%s</a></td>"
            "<td>%s<div class='muted small'>%s</div></td>"
            "<td>%s</td><td>¥%s</td><td>%s</td><td>%s</td>"
            % (core.esc(order["order_no"]), core.esc(order["order_no"]),
               core.esc(_order_title(order)), core.esc(order.get("email") or "-"),
               "%d 个月" % core.safe_int(order.get("months"), 1), money(order.get("total_cents")),
               status_pill(order.get("status")), core.fmt_time(order.get("created_at"))))

    open_tickets = store.tickets(status="open", limit=6)
    ticket_rows = []
    for ticket in open_tickets:
        ticket_rows.append(
            "<td><a href='/admin/tickets/%d'>%s</a></td><td>%s</td><td>%s</td><td>%s</td>"
            % (core.safe_int(ticket["id"]), core.esc(ticket["subject"]),
               core.esc(ticket.get("email") or "-"), core.esc(ticket.get("category") or "-"),
               core.fmt_time(ticket.get("updated_at"))))

    body = f"""<div class="page-head"><h1>仪表盘</h1>
<p class="muted">数据快照 {core.esc(ctx['now'])} · 服务器 {core.esc(ctx['settings'].get('site_name') or '')}</p></div>
<div class="stat-grid">{cards}</div>
<section class="panel">
  <div class="panel-head"><h3>近 7 日营收</h3><span class="muted small">合计 ¥{money(sum(core.safe_int(p.get('amount')) for p in series))}</span></div>
  {chart}
</section>
<section class="panel">
  <div class="panel-head"><h3>最近订单</h3><a href="/admin/orders">全部订单 →</a></div>
  {table(['订单号', '套餐 / 用户', '周期', '金额', '状态', '下单时间'], rows, '暂无订单')}
</section>
<section class="panel">
  <div class="panel-head"><h3>待处理工单</h3><a href="/admin/tickets?status=open">全部工单 →</a></div>
  {table(['主题', '用户', '分类', '更新时间'], ticket_rows, '没有待处理工单')}
</section>"""
    return _page(ctx, "仪表盘", body, "dashboard")


# ---------------------------------------------------------------- 订单

def _order_title(order: dict) -> str:
    """订单列表/详情里那一列的名字：购买单是套餐名，充值单「余额充值」，续费单「续费 xxx」。"""
    kind = order.get("type")
    if kind == "recharge":
        return "余额充值"
    if kind == "renew":
        return "续费 %s" % (order.get("hostname") or order.get("plan_name") or "-")
    return order.get("plan_name") or "-"


def orders_page(ctx):
    store = ctx["store"]
    query = ctx["query"]
    keyword = (query.get("q") or "").strip()
    status = _mode_of(query, "status", ORDER_STATUS, "")
    page = _page_no(ctx)
    like = "%" + keyword + "%"
    total = core.safe_int(store.scalar(
        "SELECT COUNT(*) FROM orders o LEFT JOIN users u ON u.id=o.user_id"
        " WHERE (?='' OR o.order_no LIKE ? OR u.email LIKE ? OR o.pay_trade_no LIKE ?)"
        " AND (?='' OR o.status=?)",
        (keyword, like, like, like, status, status)))

    orders = store.orders(keyword=keyword, status=status, limit=PER_PAGE, offset=(page - 1) * PER_PAGE)
    rows = []
    for order in orders:
        status_html = status_pill(order.get("status"))
        if order.get("status") == "paid":
            # 人工开通的待办：列表上直接给个入口，不用点进去再找表单
            status_html += ("<div class='muted small'><a href='/admin/orders/%s#manual'>"
                            "立即开通 →</a></div>" % core.esc(order["order_no"]))
        rows.append(
            "<td><a href='/admin/orders/%s'><b>%s</b></a><div class='muted small'>%s</div></td>"
            "<td>%s<div class='muted small'>%s</div></td>"
            "<td>%s</td><td>¥%s</td><td>%s</td><td>%s</td>"
            % (core.esc(order["order_no"]), core.esc(order["order_no"]),
               core.esc(order.get("pay_trade_no") or "-"),
               core.esc(_order_title(order)), core.esc(order.get("email") or "-"),
               "%d 个月" % core.safe_int(order.get("months"), 1),
               money(order.get("total_cents")), status_html,
               core.fmt_time(order.get("created_at"))))

    status_options = "".join(
        '<option value="%s"%s>%s</option>' % (core.esc(value), " selected" if value == status else "", label)
        for value, label in ORDER_STATUS)
    body = f"""<div class="page-head"><h1>订单管理</h1><p class="muted">共 {total} 笔订单</p></div>
<section class="panel">
  <form method="get" action="/admin/orders" class="filter-row">
    <input class="input" type="text" name="q" value="{core.esc(keyword)}" placeholder="订单号 / 邮箱 / 交易号">
    <select class="input" name="status">{status_options}</select>
    <button class="btn btn-primary" type="submit">筛选</button>
    <a class="btn btn-ghost" href="/admin/orders">重置</a>
  </form>
</section>
<section class="panel">
  {table(['订单号', '套餐 / 用户', '周期', '实付', '状态', '下单时间'], rows, '没有符合条件的订单')}
  {_pager(total, page, '/admin/orders', {'q': keyword, 'status': status})}
</section>"""
    return _page(ctx, "订单管理", body, "orders")


def order_detail(ctx):
    store = ctx["store"]
    order_no = ctx["params"]["no"]
    order = store.order_detail(order_no)
    if not order:
        return _error(ctx, "订单不存在", "订单号 %s 没有找到。" % order_no)
    plan = order.get("plan") or {}
    product = order.get("product") or {}
    user = order.get("user") or {}
    service = order.get("service") or {}
    payments = store.q("SELECT * FROM payments WHERE order_no=? ORDER BY id DESC", (order_no,))
    pay_rows = [
        "<td>%s</td><td>%s</td><td>%s</td><td>¥%s</td><td>%s</td><td>%s</td>"
        % (core.fmt_time(p.get("created_at")), core.esc(p.get("trade_no") or "-"),
           core.esc(p.get("method") or "-"), money(p.get("amount_cents")),
           status_pill(p.get("status")), core.esc(core.truncate(p.get("raw") or "", 60)))
        for p in payments]

    device = _device_rows([
        ("订单号", core.esc(order["order_no"])),
        ("用户", "<a href='/admin/users/%d'>%s</a>" % (core.safe_int(order.get("user_id")),
                                                      core.esc(user.get("email") or "-"))),
        ("套餐", core.esc(plan.get("name") or "-")),
        ("产品", core.esc(product.get("name") or "-")),
        ("周期", "%d 个月" % core.safe_int(order.get("months"), 1)),
        ("系统", core.esc(order.get("os_name") or "-")),
        ("主机名", core.esc(order.get("hostname") or "-")),
        ("订单金额", "¥" + money(order.get("amount_cents"))),
        ("优惠抵扣", "-¥" + money(order.get("discount_cents"))),
        ("实付金额", "<span class='text-accent'>¥%s</span>" % money(order.get("total_cents"))),
        ("优惠码", core.esc(order.get("coupon_code") or "-")),
        ("支付方式", core.esc(order.get("pay_method") or "-")),
        ("支付时间", core.fmt_time(order.get("paid_at"))),
        ("下单时间", core.fmt_time(order.get("created_at"))),
    ])
    alert = ""
    if order.get("error_msg"):
        alert = '<div class="alert alert-danger">开通错误：%s</div>' % core.esc(order["error_msg"])
    svc_block = ""
    if service:
        svc_block = f"""<section class="panel">
  <div class="panel-head"><h3>已交付云主机</h3><a href="/admin/services/{core.safe_int(service['id'])}">进入管理 →</a></div>
  {_device_rows([("实例编号", core.esc(service.get('service_no') or '-')), ("状态", status_pill(service.get('status'))),
                 ("IP", core.esc(service.get('ip') or '待分配')), ("到期", core.fmt_time(service.get('expire_at')))])}
</section>"""

    kind = order.get("type") or "purchase"
    if kind in ("recharge", "renew"):
        # 充值单没有开通动作；续费单是给已有机器加时长，重跑会重复加月，所以不给这个按钮
        provision_btn = ""
    else:
        provision_btn = ('<form method="post" action="/admin/orders/%s/provision">%s'
                         '<button class="btn btn-sm" type="submit">重新触发开通</button></form>'
                         % (core.esc(order_no), csrf_field(ctx)))
    body = f"""<div class="page-head"><h1>订单 {core.esc(order['order_no'])}</h1>
<div class="btn-row">{status_pill(order.get('status'))}</div></div>
{alert}
<section class="panel">
  <div class="panel-head"><h3>订单信息</h3>
    <div class="btn-row">
      <form method="post" action="/admin/orders/{core.esc(order_no)}/markpaid">{csrf_field(ctx)}
        <button class="btn btn-sm btn-primary" type="submit" onclick="return confirm('确认手动标记为已支付？')">标记已支付</button></form>
      {provision_btn}
      <a class="btn btn-sm btn-ghost" href="/admin/orders">返回列表</a>
    </div>
  </div>
  {device}
</section>
{svc_block}
<section class="panel">
  <h3 id="manual">手动开通 / 补录实例</h3>
  <p class="muted small">人工开通机型：付款后在此填入上游分配的 IP 与初始密码，系统会创建实例并把订单置为已开通。</p>
  <form method="post" action="/admin/orders/{core.esc(order_no)}/manual" class="form-grid">
    {csrf_field(ctx)}
    {field('公网 IP', 'ip', '', placeholder='1.2.3.4')}
    {field('登录用户', 'login_user', 'root')}
    {field('初始密码', 'login_pass', '', placeholder='留空自动生成')}
    {field('备注', 'remark', '', placeholder='机房 / 线路说明')}
    <button class="btn btn-primary" type="submit">创建实例并标记已开通</button>
  </form>
</section>
<section class="panel">
  <h3>支付记录</h3>
  {table(['时间', '交易号', '方式', '金额', '状态', '原始回调'], pay_rows, '暂无支付记录')}
</section>
<section class="panel">
  <h3>关闭订单</h3>
  <p class="muted small">关闭后用户无法继续支付；若已支付需要退款请用下方退款按钮。</p>
  <form method="post" action="/admin/orders/{core.esc(order_no)}/refund" class="form-row">
    {csrf_field(ctx)}
    {field('退款原因', 'reason', '管理员手动退款', placeholder='会写入操作日志')}
    <button class="btn btn-danger" type="submit" onclick="return confirm('确认关闭并退款？款项将退回用户余额')">关闭并退款</button>
  </form>
</section>"""
    return _page(ctx, "订单详情", body, "orders")


def order_mark_paid(ctx):
    store = ctx["store"]
    order_no = ctx["params"]["no"]
    order = store.order_by_no(order_no)
    if not order:
        return redirect_with(store, "/admin/orders", "danger", "订单不存在")
    if order["status"] not in ("pending", "failed"):
        return redirect_with(store, "/admin/orders/" + order_no, "warn", "该订单已支付，无需重复标记")
    store.order_mark_paid(order_no, "ADMIN-" + core.gen_short(6), "manual", "admin-manual")
    store.audit(ctx["user"]["id"], "order_mark_paid", order_no, "manual", ctx["ip"])
    # 充值单要真的把钱加进余额（购买单则入队开通），统一走 views_shop 的分流
    views_shop._after_paid(store, ctx, order_no)
    tip = "已标记为已支付，余额已到账" if order.get("type") == "recharge" else "已标记为已支付"
    return redirect_with(store, "/admin/orders/" + order_no, "ok", tip)


def order_provision(ctx):
    store = ctx["store"]
    order_no = ctx["params"]["no"]
    order = store.order_by_no(order_no)
    if not order:
        return redirect_with(store, "/admin/orders", "danger", "订单不存在")
    if order["status"] not in ("paid", "failed", "provisioning"):
        return redirect_with(store, "/admin/orders/" + order_no, "warn", "只有已支付的订单才能开通")
    try:
        ctx["provisioner"].enqueue(order_no)
    except Exception as exc:  # noqa: BLE001
        store.order_set_status(order_no, "failed", "入队失败：%s" % exc)
        store.audit(ctx["user"]["id"], "order_provision_fail", order_no, str(exc), ctx["ip"])
        return redirect_with(store, "/admin/orders/" + order_no, "danger", "开通入队失败：%s" % exc)
    store.audit(ctx["user"]["id"], "order_provision", order_no, "enqueue", ctx["ip"])
    return redirect_with(store, "/admin/orders/" + order_no, "ok", "已重新加入开通队列")


def order_manual_open(ctx):
    store = ctx["store"]
    order_no = ctx["params"]["no"]
    order = store.order_detail(order_no)
    if not order:
        return redirect_with(store, "/admin/orders", "danger", "订单不存在")
    if order.get("service"):
        return redirect_with(store, "/admin/orders/" + order_no, "warn", "该订单已有实例，无需重复创建")
    if order["status"] not in ("paid", "failed", "provisioning"):
        return redirect_with(store, "/admin/orders/" + order_no, "warn", "订单未支付，不能开通")
    plan = order.get("plan")
    if not plan:
        return redirect_with(store, "/admin/orders/" + order_no, "danger", "套餐已删除，无法开通")
    form = ctx["form"]
    ip = (form.get("ip") or "").strip()
    login_user = (form.get("login_user") or "root").strip() or "root"
    login_pass = (form.get("login_pass") or "").strip() or core.gen_short(12)
    service = store.service_create(
        order["user_id"], plan, order, core.safe_int(order.get("months"), 1),
        ip=ip, login_user=login_user, login_pass=login_pass,
        node_id=core.safe_int(plan.get("node_id")), upstream_id="MANUAL-" + order_no,
        status="active")
    remark = (form.get("remark") or "").strip()
    if remark:
        store.service_update(service["id"], remark=remark[:200])
    store.order_set_status(order_no, "active", "")
    store.audit(ctx["user"]["id"], "order_manual_open", order_no,
                "service=%s ip=%s" % (service["service_no"], ip), ctx["ip"])
    # 交付通知：把 IP / 账号 / 初始密码发给用户。发不出去也不能挡住开通本身。
    buyer = order.get("user") or {}
    sent, mail_msg = mailer.notify_service_ready(store, service, buyer)
    store.audit(ctx["user"]["id"], "service_ready_mail", service["service_no"],
                ("已发到 %s" % (buyer.get("email") or "-")) if sent else ("未发出：%s" % mail_msg),
                ctx["ip"])
    target = "/admin/services/%d" % service["id"]
    if sent:
        return redirect_with(store, target, "ok",
                             "实例已创建，订单置为已开通；开通通知已发到 %s" % (buyer.get("email") or ""))
    return redirect_with(store, target, "warn",
                         "实例已创建，订单置为已开通；但开通通知没发出去（%s），请自己通知用户" % mail_msg)


def order_refund(ctx):
    store = ctx["store"]
    order_no = ctx["params"]["no"]
    order = store.order_by_no(order_no)
    if not order:
        return redirect_with(store, "/admin/orders", "danger", "订单不存在")
    if order["status"] in ("refunded", "closed"):
        return redirect_with(store, "/admin/orders/" + order_no, "warn", "该订单已关闭或已退款")
    reason = (ctx["form"].get("reason") or "管理员手动退款").strip()
    refund_cents = core.safe_int(order.get("total_cents"))
    if order["status"] in ("paid", "active", "provisioning", "failed") and refund_cents > 0:
        store.user_balance_add(order["user_id"], refund_cents,
                               "订单退款 %s：%s" % (order_no, reason), order_no)
        store.x("INSERT INTO payments(order_no, trade_no, method, amount_cents, status, raw, created_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (order_no, "REFUND-" + core.gen_short(6), order.get("pay_method") or "manual",
                 -refund_cents, "refunded", reason[:500], core.now_str()))
    store.order_set_status(order_no, "refunded", reason[:200])
    # 续费单退款：把加的时间扣回去，不然等于白送时长
    extra = ""
    if order.get("type") == "renew" and core.safe_int(order.get("service_id")):
        try:
            ok, msg = ctx["provisioner"].rollback_renew(
                core.safe_int(order["service_id"]), core.safe_int(order.get("months"), 1),
                ctx["user"]["id"])
            extra = "；" + (msg if ok else "时长扣回失败：" + msg)
        except Exception as exc:  # noqa: BLE001
            extra = "；时长扣回异常：%s" % exc
    store.audit(ctx["user"]["id"], "order_refund", order_no,
                "¥%s %s%s" % (money(refund_cents), reason, extra), ctx["ip"])
    return redirect_with(store, "/admin/orders/" + order_no, "ok",
                         "已退款 ¥%s 到用户余额%s" % (money(refund_cents), extra))


# ---------------------------------------------------------------- 云主机

def services_page(ctx):
    store = ctx["store"]
    query = ctx["query"]
    keyword = (query.get("q") or "").strip()
    status = _mode_of(query, "status", SERVICE_STATUS, "")
    page = _page_no(ctx)
    total = core.safe_int(store.scalar(
        "SELECT COUNT(*) FROM services s LEFT JOIN users u ON u.id=s.user_id"
        " WHERE (?='' OR s.service_no LIKE ? OR s.ip LIKE ? OR u.email LIKE ? OR s.name LIKE ?)"
        " AND (?='' OR s.status=?)",
        (keyword, "%" + keyword + "%", "%" + keyword + "%", "%" + keyword + "%",
         "%" + keyword + "%", status, status)))
    services = store.services(keyword=keyword, status=status, limit=PER_PAGE, offset=(page - 1) * PER_PAGE)
    rows = []
    for service in services:
        rows.append(
            "<td><a href='/admin/services/%d'><b>%s</b></a><div class='muted small'>%s</div></td>"
            "<td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            % (core.safe_int(service["id"]), core.esc(service.get("name") or "-"),
               core.esc(service.get("service_no") or "-"), core.esc(service.get("email") or "-"),
               core.esc(service.get("ip") or "待分配"),
               "%d核 / %dG / %dG" % (core.safe_int(service.get("cpu")), core.safe_int(service.get("memory_mb")) // 1024,
                                     core.safe_int(service.get("disk_gb"))),
               status_pill(service.get("status")),
               core.fmt_time(service.get("expire_at"), "%Y-%m-%d"),
               "%d 天" % core.days_left(service.get("expire_at"))))
    status_options = "".join(
        '<option value="%s"%s>%s</option>' % (core.esc(value), " selected" if value == status else "", label)
        for value, label in SERVICE_STATUS)
    body = f"""<div class="page-head"><h1>云主机管理</h1><p class="muted">共 {total} 台实例</p></div>
<section class="panel">
  <form method="get" action="/admin/services" class="filter-row">
    <input class="input" type="text" name="q" value="{core.esc(keyword)}" placeholder="实例编号 / IP / 用户邮箱 / 名称">
    <select class="input" name="status">{status_options}</select>
    <button class="btn btn-primary" type="submit">筛选</button>
    <a class="btn btn-ghost" href="/admin/services">重置</a>
  </form>
</section>
<section class="panel">
  {table(['实例', '用户', 'IP', '配置', '状态', '到期', '剩余'], rows, '没有符合条件的实例')}
  {_pager(total, page, '/admin/services', {'q': keyword, 'status': status})}
</section>"""
    return _page(ctx, "云主机管理", body, "services")


def service_detail(ctx):
    store = ctx["store"]
    sid = core.safe_int(ctx["params"]["sid"])
    service = store.service_detail(sid)
    if not service:
        return _error(ctx, "实例不存在", "实例 #%d 没有找到。" % sid)
    plan = service.get("plan") or {}
    node = service.get("node") or {}
    user = service.get("user") or {}
    os_list = plan.get("os_list") or OS_FALLBACK
    upstream_meta = ""
    raw_meta = core.load_json(service.get("upstream_meta"), {})
    if raw_meta:
        upstream_meta = ('<div class="panel"><h3>上游元数据</h3><pre class="mono small pre-line">%s</pre></div>'
                         % core.esc(json.dumps(raw_meta, ensure_ascii=False, indent=2)))
    device = _device_rows([
        ("实例编号", core.esc(service.get("service_no") or "-")),
        ("用户", "<a href='/admin/users/%d'>%s</a>" % (core.safe_int(service.get("user_id")),
                                                      core.esc(user.get("email") or "-"))),
        ("状态", status_pill(service.get("status"))),
        ("公网 IP", core.esc(service.get("ip") or "待分配")),
        ("IPv6", core.esc(service.get("ipv6") or "-")),
        ("登录用户", core.esc(service.get("login_user") or "-")),
        ("初始密码", "<span class='mono'>%s</span>" % core.esc(service.get("login_pass") or "—")),
        ("系统", core.esc(service.get("os_name") or "-")),
        ("配置", "%d 核 / %d GB / %d GB" % (core.safe_int(service.get("cpu")),
                                            core.safe_int(service.get("memory_mb")) // 1024,
                                            core.safe_int(service.get("disk_gb")))),
        ("带宽 / 流量", "%d Mbps / %.1f of %d GB" % (core.safe_int(service.get("bandwidth_mbps")),
                                                      core.safe_float(service.get("used_traffic_gb")),
                                                      core.safe_int(service.get("traffic_gb")))),
        ("套餐", core.esc(plan.get("name") or "-")),
        ("节点", core.esc(node.get("name") or "未绑定")),
        ("驱动", core.esc(node.get("driver") or "-")),
        ("上游 ID", core.esc(service.get("upstream_id") or "-")),
        ("创建时间", core.fmt_time(service.get("created_at"))),
        ("到期时间", "%s（剩余 %d 天）" % (core.fmt_time(service.get("expire_at")),
                                          core.days_left(service.get("expire_at")))),
        ("最近同步", core.fmt_time(service.get("last_sync_at"))),
        ("备注", core.esc(service.get("remark") or "-")),
    ])
    os_options = "".join('<option value="%s">%s</option>' % (core.esc(name), core.esc(name))
                         for name in os_list)
    current = (service.get("status") or "").strip()
    status_options = "".join(
        '<option value="%s"%s>%s</option>' % (core.esc(value), " selected" if value == current else "", label)
        for value, label in SERVICE_STATUS[1:])
    body = f"""<div class="page-head"><h1>{core.esc(service.get('name') or '实例')}</h1>
<p class="muted">{core.esc(service.get('service_no') or '')}</p></div>
<section class="panel">
  <div class="panel-head"><h3>实例信息</h3><a href="/admin/services">返回列表</a></div>
  {device}
  <div class="btn-row">
    <form method="post" action="/admin/services/{sid}/power">{csrf_field(ctx)}
      <input type="hidden" name="action" value="start"><button class="btn btn-sm" type="submit">开机</button></form>
    <form method="post" action="/admin/services/{sid}/power">{csrf_field(ctx)}
      <input type="hidden" name="action" value="stop"><button class="btn btn-sm" type="submit">关机</button></form>
    <form method="post" action="/admin/services/{sid}/power">{csrf_field(ctx)}
      <input type="hidden" name="action" value="reboot"><button class="btn btn-sm" type="submit">重启</button></form>
    <form method="post" action="/admin/services/{sid}/sync">{csrf_field(ctx)}
      <button class="btn btn-sm btn-primary" type="submit">同步状态</button></form>
  </div>
</section>
<section class="panel">
  <h3>续费</h3>
  <form method="post" action="/admin/services/{sid}/renew" class="form-row">
    {csrf_field(ctx)}
    {field('续费月数', 'months', '1', type='number', hint='按自然月顺延到期时间')}
    <button class="btn btn-primary" type="submit">提交续费</button>
  </form>
</section>
<section class="panel">
  <h3>重装系统</h3>
  <p class="muted small">重装会清空系统盘，请先与用户确认。</p>
  <form method="post" action="/admin/services/{sid}/reinstall" class="form-row">
    {csrf_field(ctx)}
    <select class="input" name="os_name">{os_options}</select>
    <button class="btn btn-danger" type="submit" onclick="return confirm('确认重装？系统盘数据将被清空')">立即重装</button>
  </form>
</section>
<section class="panel">
  <h3>手动改状态</h3>
  <form method="post" action="/admin/services/{sid}/status" class="form-row">
    {csrf_field(ctx)}
    <select class="input" name="status">{status_options}</select>
    <button class="btn btn-sm" type="submit">保存状态</button>
  </form>
</section>
<section class="panel">
  <h3>销毁实例</h3>
  <p class="muted small">会释放上游资源并把状态置为已销毁，不可恢复。</p>
  <form method="post" action="/admin/services/{sid}/destroy" class="form-row">
    {csrf_field(ctx)}
    <input type="hidden" name="confirm" value="1">
    <button class="btn btn-danger" type="submit" onclick="return confirm('确认销毁该实例？操作不可恢复')">销毁实例</button>
  </form>
</section>
{upstream_meta}"""
    return _page(ctx, "实例详情", body, "services")


def service_power(ctx):
    store = ctx["store"]
    sid = core.safe_int(ctx["params"]["sid"])
    action = (ctx["form"].get("action") or "").strip()
    if action not in ("start", "stop", "reboot", "hardstop"):
        return redirect_with(store, "/admin/services/%d" % sid, "danger", "不支持的电源操作")
    ok, msg = ctx["provisioner"].power(sid, action, ctx["user"]["id"])
    store.audit(ctx["user"]["id"], "service_power", str(sid), "%s -> %s" % (action, msg), ctx["ip"])
    return redirect_with(store, "/admin/services/%d" % sid, "ok" if ok else "danger", msg)


def service_sync(ctx):
    store = ctx["store"]
    sid = core.safe_int(ctx["params"]["sid"])
    ok, msg = ctx["provisioner"].sync(sid, ctx["user"]["id"])
    store.audit(ctx["user"]["id"], "service_sync", str(sid), msg, ctx["ip"])
    return redirect_with(store, "/admin/services/%d" % sid, "ok" if ok else "danger", msg)


def service_renew(ctx):
    store = ctx["store"]
    sid = core.safe_int(ctx["params"]["sid"])
    months = core.safe_int(ctx["form"].get("months"), 1, minimum=1, maximum=36)
    ok, msg = ctx["provisioner"].renew(sid, months, ctx["user"]["id"])
    store.audit(ctx["user"]["id"], "service_renew", str(sid), "%d 个月：%s" % (months, msg), ctx["ip"])
    return redirect_with(store, "/admin/services/%d" % sid, "ok" if ok else "danger",
                         msg or "已续费 %d 个月" % months)


def service_reinstall(ctx):
    store = ctx["store"]
    sid = core.safe_int(ctx["params"]["sid"])
    os_name = (ctx["form"].get("os_name") or "").strip()
    if not os_name:
        return redirect_with(store, "/admin/services/%d" % sid, "danger", "请选择要安装的系统")
    ok, msg = ctx["provisioner"].reinstall(sid, os_name, ctx["user"]["id"])
    store.audit(ctx["user"]["id"], "service_reinstall", str(sid), "%s：%s" % (os_name, msg), ctx["ip"])
    return redirect_with(store, "/admin/services/%d" % sid, "ok" if ok else "danger", msg)


def service_destroy(ctx):
    store = ctx["store"]
    sid = core.safe_int(ctx["params"]["sid"])
    if not (ctx["form"].get("confirm") or "").strip():
        return redirect_with(store, "/admin/services/%d" % sid, "warn", "请确认后再销毁")
    ok, msg = ctx["provisioner"].destroy(sid, ctx["user"]["id"], release_upstream=True)
    store.audit(ctx["user"]["id"], "service_destroy", str(sid), msg, ctx["ip"])
    return redirect_with(store, "/admin/services/%d" % sid, "ok" if ok else "danger", msg)


def service_status(ctx):
    store = ctx["store"]
    sid = core.safe_int(ctx["params"]["sid"])
    status = _mode_of(ctx["form"], "status", SERVICE_STATUS[1:], "")
    if not status:
        return redirect_with(store, "/admin/services/%d" % sid, "danger", "状态不合法")
    store.service_update(sid, status=status)
    store.audit(ctx["user"]["id"], "service_status", str(sid), status, ctx["ip"])
    return redirect_with(store, "/admin/services/%d" % sid, "ok", "状态已更新")


# ---------------------------------------------------------------- 用户

def users_page(ctx):
    store = ctx["store"]
    keyword = (ctx["query"].get("q") or "").strip()
    page = _page_no(ctx)
    if keyword:
        like = "%" + keyword + "%"
        total = core.safe_int(store.scalar(
            "SELECT COUNT(*) FROM users WHERE email LIKE ? OR phone LIKE ? OR name LIKE ? OR id=?",
            (like, like, like, core.safe_int(keyword, -1))))
    else:
        total = core.safe_int(store.scalar("SELECT COUNT(*) FROM users"))
    users = store.user_list(keyword=keyword, limit=PER_PAGE, offset=(page - 1) * PER_PAGE)
    rows = []
    for user in users:
        role = "管理员" if user.get("role") == "admin" else "用户"
        rows.append(
            "<td><a href='/admin/users/%d'><b>%s</b></a><div class='muted small'>#%d · %s</div></td>"
            "<td>%s</td><td>%s</td><td>¥%s</td><td>%d</td><td>%s</td><td>%s</td><td>%s</td>"
            % (core.safe_int(user["id"]), core.esc(user.get("name") or user.get("email") or "用户"),
               core.safe_int(user["id"]), role,
               core.esc(user.get("email") or "-"), core.esc(user.get("phone") or "-"),
               money(user.get("balance_cents")), core.safe_int(user.get("service_count")),
               realname_pill(user.get("realname_status")),
               status_pill("active" if user.get("status") == "active" else "closed"),
               core.fmt_time(user.get("created_at"), "%Y-%m-%d")))
    body = f"""<div class="page-head"><h1>用户管理</h1><p class="muted">共 {total} 个账号</p></div>
<section class="panel">
  <form method="get" action="/admin/users" class="filter-row">
    <input class="input" type="text" name="q" value="{core.esc(keyword)}" placeholder="登录名 / 邮箱 / 用户 ID">
    <button class="btn btn-primary" type="submit">搜索</button>
    <a class="btn btn-ghost" href="/admin/users">重置</a>
  </form>
</section>
<section class="panel">
  {table(['用户', '邮箱', '手机', '余额', '云主机', '实名', '状态', '注册时间'], rows, '没有符合条件的用户')}
  {_pager(total, page, '/admin/users', {'q': keyword})}
</section>"""
    return _page(ctx, "用户管理", body, "users")


def user_detail(ctx):
    store = ctx["store"]
    uid = core.safe_int(ctx["params"]["uid"])
    user = store.user_by_id(uid)
    if not user:
        return _error(ctx, "用户不存在", "用户 #%d 没有找到。" % uid)
    orders = store.orders_of_user(uid, 20)
    services = store.services_of_user(uid)
    logs = store.q("SELECT * FROM balance_logs WHERE user_id=? ORDER BY id DESC LIMIT 20", (uid,))

    order_rows = [
        "<td><a href='/admin/orders/%s'>%s</a></td><td>%s</td><td>¥%s</td><td>%s</td><td>%s</td>"
        % (core.esc(order["order_no"]), core.esc(order["order_no"]),
           core.esc(_order_title(order)), money(order.get("total_cents")),
           status_pill(order.get("status")), core.fmt_time(order.get("created_at")))
        for order in orders]
    service_rows = [
        "<td><a href='/admin/services/%d'>%s</a></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
        % (core.safe_int(service["id"]), core.esc(service.get("name") or "-"),
           core.esc(service.get("ip") or "待分配"), status_pill(service.get("status")),
           core.fmt_time(service.get("expire_at"), "%Y-%m-%d"),
           "%d 天" % core.days_left(service.get("expire_at")))
        for service in services]
    balance_rows = [
        "<td>%s</td><td class='%s'>%s¥%s</td><td>¥%s</td><td>%s</td>"
        % (core.fmt_time(log.get("created_at")),
           "text-accent" if core.safe_int(log.get("amount_cents")) > 0 else "text-danger",
           "+" if core.safe_int(log.get("amount_cents")) > 0 else "",
           money(abs(core.safe_int(log.get("amount_cents")))), money(log.get("balance_after")),
           core.esc(log.get("reason") or "-"))
        for log in logs]

    status_value = user.get("status") or "active"
    role_value = user.get("role") or "user"
    verify = store.verify_of_user(uid) or {}
    realname_rows = _device_rows([
        ("实名状态", realname_pill(user.get("realname_status"))),
        ("真实姓名", core.esc(core.mask_name(verify.get("real_name") or user.get("realname") or ""))),
        ("证件号码", '<span class="mono">%s</span>' % core.esc(core.mask_id(verify.get("id_no")))),
        ("最近提交", core.fmt_time(verify.get("submitted_at")) if verify.get("submitted_at") else "-"),
    ])
    verify_link = "/admin/verifications?q=" + urllib.parse.quote(user.get("email") or user.get("phone") or "")
    body = f"""<div class="page-head"><h1>{core.esc(user.get('name') or user.get('email') or '用户')}</h1>
<p class="muted">#%d · 注册于 {core.fmt_time(user.get('created_at'))} · 最近登录 {core.fmt_time(user.get('last_login_at'))}</p></div>
<div class="stat-grid">
  {stat_card('账户余额', '¥' + money(user.get('balance_cents')), '可用于下单/退款', 'accent')}
  {stat_card('云主机', str(len(services)), '在用实例')}
  {stat_card('订单', str(len(orders)), '最近 20 笔')}
  {stat_card('邀请码', core.esc(user.get('invite_code') or '-'), '邀请返利凭证')}
</div>
<section class="panel">
  <div class="panel-head"><h3>实名认证</h3><a class="btn btn-sm" href="{verify_link}">查看实名资料</a></div>
  {realname_rows}
</section>
<section class="panel">
  <div class="panel-head"><h3>资料与状态</h3><a href="/admin/users">返回列表</a></div>
  <form method="post" action="/admin/users/{uid}/status" class="form-grid">
    {csrf_field(ctx)}
    {field('昵称', 'name', user.get('name') or '')}
    {field('邮箱', 'email', user.get('email') or '')}
    {field('手机号', 'phone', user.get('phone') or '')}
    {field('账号状态', 'status', status_value, options=USER_STATUS)}
    {field('角色', 'role', role_value, options=USER_ROLE)}
    <button class="btn btn-primary" type="submit">保存资料</button>
  </form>
</section>
<section class="panel">
  <h3>调整余额</h3>
  <p class="muted small">正数加款、负数扣款，单位元，会写入余额流水。</p>
  <form method="post" action="/admin/users/{uid}/balance" class="form-grid">
    {csrf_field(ctx)}
    {field('变动金额（元）', 'amount', '', placeholder='100 或 -50', step='0.01', hint='负数为扣减')}
    {field('原因', 'reason', '管理员调整', placeholder='退款补差 / 补偿')}
    <button class="btn btn-primary" type="submit">提交变动</button>
  </form>
</section>
<section class="panel">
  <h3>重置密码</h3>
  <form method="post" action="/admin/users/{uid}/password" class="form-row">
    {csrf_field(ctx)}
    {field('新密码', 'password', '', type='password', placeholder='至少 8 位', hint='重置后请通知用户')}
    <button class="btn btn-danger" type="submit" onclick="return confirm('确认重置该用户密码？')">重置密码</button>
  </form>
</section>
<section class="panel"><h3>订单记录</h3>
  {table(['订单号', '套餐', '实付', '状态', '下单时间'], order_rows, '暂无订单')}</section>
<section class="panel"><h3>云主机</h3>
  {table(['实例', 'IP', '状态', '到期', '剩余'], service_rows, '暂无云主机')}</section>
<section class="panel"><h3>余额流水</h3>
  {table(['时间', '变动', '余额', '说明'], balance_rows, '暂无流水')}</section>"""
    return _page(ctx, "用户详情", body, "users")


def user_balance_adjust(ctx):
    store = ctx["store"]
    uid = core.safe_int(ctx["params"]["uid"])
    user = store.user_by_id(uid)
    if not user:
        return redirect_with(store, "/admin/users", "danger", "用户不存在")
    cents = core.yuan_to_cents(ctx["form"].get("amount"))
    if not cents:
        return redirect_with(store, "/admin/users/%d" % uid, "danger", "金额不能为 0")
    reason = (ctx["form"].get("reason") or "管理员调整").strip()
    after = store.user_balance_add(uid, cents, reason, "ADMIN-%d" % core.safe_int(ctx["user"]["id"]))
    store.audit(ctx["user"]["id"], "user_balance", str(uid),
                "%+d 分（%s）→ 余额 %d 分" % (cents, reason, after), ctx["ip"])
    return redirect_with(store, "/admin/users/%d" % uid, "ok",
                         "余额已调整，当前 ¥%s" % money(after))


def user_status_set(ctx):
    store = ctx["store"]
    uid = core.safe_int(ctx["params"]["uid"])
    user = store.user_by_id(uid)
    if not user:
        return redirect_with(store, "/admin/users", "danger", "用户不存在")
    form = ctx["form"]
    status = _mode_of(form, "status", USER_STATUS, user.get("status") or "active")
    role = _mode_of(form, "role", USER_ROLE, user.get("role") or "user")
    email_in = (form.get("email") or "").strip()
    phone_in = (form.get("phone") or "").strip()
    # 邮箱列只能放真正的邮箱：否则登录时「邮箱」这个口径永远用不上，
    # 后台还会显示成用户名，容易让人以为邮箱登录坏了。
    if email_in and not core.is_email(email_in):
        return redirect_with(store, "/admin/users/%d" % uid, "danger",
                             "邮箱格式不正确（要像 name@example.com）；用户名请填「昵称」")
    if phone_in and not core.is_phone(phone_in):
        return redirect_with(store, "/admin/users/%d" % uid, "danger",
                             "手机号格式不正确（11 位，1 开头）")
    fields = {"status": status, "role": role,
              "name": (form.get("name") or "").strip()[:40],
              "email": email_in or None,
              "phone": phone_in or None}
    try:
        store.user_update(uid, **fields)
    except sqlite3.IntegrityError:
        return redirect_with(store, "/admin/users/%d" % uid, "danger", "邮箱已存在，未保存")
    store.audit(ctx["user"]["id"], "user_update", str(uid),
                "status=%s role=%s" % (status, role), ctx["ip"])
    return redirect_with(store, "/admin/users/%d" % uid, "ok", "资料已保存")


def user_password_reset(ctx):
    store = ctx["store"]
    uid = core.safe_int(ctx["params"]["uid"])
    user = store.user_by_id(uid)
    if not user:
        return redirect_with(store, "/admin/users", "danger", "用户不存在")
    password = ctx["form"].get("password") or ""
    if len(password) < 8:
        return redirect_with(store, "/admin/users/%d" % uid, "danger", "新密码至少 8 位")
    store.user_set_password(uid, password)
    store.session_cleanup()
    store.audit(ctx["user"]["id"], "user_reset_password", str(uid), "", ctx["ip"])
    return redirect_with(store, "/admin/users/%d" % uid, "ok", "密码已重置，请通知用户")


# ---------------------------------------------------------------- 实名审核

def verifications_page(ctx):
    store = ctx["store"]
    query = ctx["query"]
    keyword = (query.get("q") or "").strip()
    status = _mode_of(query, "status", VERIFY_STATUS, "")
    page = _page_no(ctx)
    total = store.verifications_count(status=status, keyword=keyword)
    records = store.verifications(status=status, keyword=keyword, limit=PER_PAGE,
                                  offset=(page - 1) * PER_PAGE)
    rows = []
    for item in records:
        rows.append(
            "<td><a href='/admin/users/%d'><b>%s</b></a><div class='muted small'>#%d</div></td>"
            "<td>%s</td><td>%s</td><td class='mono'>%s</td><td>%s</td><td>%s</td>"
            "<td><a class='btn btn-sm' href='/admin/verifications/%d'>查看</a></td>"
            % (core.safe_int(item["user_id"]),
               core.esc(item.get("user_name") or item.get("email") or "用户"),
               core.safe_int(item["user_id"]), core.esc(item.get("real_name") or "-"),
               core.esc(core.id_type_label(item.get("id_type"))),
               core.esc(core.mask_id(item.get("id_no"))),
               realname_pill("approved" if item.get("status") == "approved"
                             else ("rejected" if item.get("status") == "rejected" else "pending")),
               core.fmt_time(item.get("submitted_at")), core.safe_int(item["id"])))
    status_options = "".join(
        '<option value="%s"%s>%s</option>' % (core.esc(value), " selected" if value == status else "", label)
        for value, label in VERIFY_STATUS)
    pending = store.verify_pending_count()
    body = f"""<div class="page-head"><h1>实名审核</h1>
<p class="muted">共 {total} 条申请 · 待审核 {pending} 条</p></div>
<section class="panel">
  <form method="get" action="/admin/verifications" class="filter-row">
    <input class="input" type="text" name="q" value="{core.esc(keyword)}" placeholder="姓名 / 证件号 / 用户邮箱">
    <select class="input" name="status">{status_options}</select>
    <button class="btn btn-primary" type="submit">筛选</button>
    <a class="btn btn-ghost" href="/admin/verifications">重置</a>
  </form>
</section>
<section class="panel">
  {table(['用户', '真实姓名', '证件类型', '证件号码', '状态', '提交时间', '操作'], rows, '没有符合条件的实名申请')}
  {_pager(total, page, '/admin/verifications', {'q': keyword, 'status': status})}
</section>"""
    return _page(ctx, "实名审核", body, "verifications")


def verification_detail(ctx):
    store = ctx["store"]
    vid = core.safe_int(ctx["params"]["vid"])
    item = store.verify_by_id(vid)
    if not item:
        return _error(ctx, "实名申请不存在", "申请 #%d 没有找到。" % vid)
    reviewer = store.user_by_id(item.get("reviewer_id")) if item.get("reviewer_id") else None
    if item.get("status") == "approved":
        status_html = realname_pill("approved")
    elif item.get("status") == "rejected":
        status_html = realname_pill("rejected")
    else:
        status_html = realname_pill("pending")
    rows = _device_rows([
        ("用户", "<a href='/admin/users/%d'>%s</a>" % (core.safe_int(item["user_id"]),
                                                     core.esc(item.get("email") or item.get("user_name") or "-"))),
        ("真实姓名", core.esc(item.get("real_name") or "-")),
        ("证件类型", core.esc(core.id_type_label(item.get("id_type")))),
        ("证件号码", '<span class="mono">%s</span>' % core.esc(item.get("id_no") or "-")),
        ("手机号", core.esc(item.get("phone") or "-")),
        ("状态", status_html),
        ("提交时间", core.fmt_time(item.get("submitted_at"))),
        ("审核时间", core.fmt_time(item.get("reviewed_at")) if item.get("reviewed_at") else "-"),
        ("审核人", core.esc((reviewer or {}).get("name") or (reviewer or {}).get("email") or "系统")),
        ("备注", core.esc(item.get("note") or "-")),
    ])
    if item.get("status") == "pending":
        action = f"""<section class="panel">
  <h3>审核操作</h3>
  <form method="post" action="/admin/verifications/{vid}/approve" class="btn-row">
    {csrf_field(ctx)}
    <button class="btn btn-primary" type="submit" onclick="return confirm('确认该用户实名资料无误？')">通过审核</button>
  </form>
  <form method="post" action="/admin/verifications/{vid}/reject" class="form-grid">
    {csrf_field(ctx)}
    {field('驳回原因', 'note', '', type='textarea', required=True, rows=3, placeholder='例如：证件照片模糊、姓名与证件不一致')}
    <div class="btn-row"><button class="btn btn-danger" type="submit">驳回申请</button></div>
  </form>
</section>"""
    else:
        action = '<div class="alert alert-ok">该申请已处理完毕，如需变更请让用户重新提交。</div>'
    body = f"""<div class="page-head"><h1>实名申请 #{vid}</h1>
<div class="btn-row"><a class="btn btn-ghost btn-sm" href="/admin/verifications">返回列表</a></div></div>
<section class="panel">
  <div class="panel-head"><h3>申请资料</h3>{status_html}</div>
  {rows}
</section>
{action}"""
    return _page(ctx, "实名申请 #%d" % vid, body, "verifications")


def verification_approve(ctx):
    store = ctx["store"]
    vid = core.safe_int(ctx["params"]["vid"])
    item = store.verify_by_id(vid)
    if not item:
        return redirect_with(store, "/admin/verifications", "danger", "申请不存在")
    if item.get("status") != "pending":
        return redirect_with(store, "/admin/verifications/%d" % vid, "warn", "该申请已处理过")
    note = (ctx["form"].get("note") or "").strip()
    store.verify_approve(vid, ctx["user"]["id"], note)
    store.audit(ctx["user"]["id"], "verify_approve", str(vid),
                "%s / %s" % (item.get("real_name") or "-", core.mask_id(item.get("id_no"))), ctx["ip"])
    return redirect_with(store, "/admin/verifications/%d" % vid, "ok", "已通过实名审核")


def verification_reject(ctx):
    store = ctx["store"]
    vid = core.safe_int(ctx["params"]["vid"])
    item = store.verify_by_id(vid)
    if not item:
        return redirect_with(store, "/admin/verifications", "danger", "申请不存在")
    if item.get("status") != "pending":
        return redirect_with(store, "/admin/verifications/%d" % vid, "warn", "该申请已处理过")
    note = (ctx["form"].get("note") or "").strip()
    if not note:
        return redirect_with(store, "/admin/verifications/%d" % vid, "danger", "请填写驳回原因")
    store.verify_reject(vid, ctx["user"]["id"], note)
    store.audit(ctx["user"]["id"], "verify_reject", str(vid),
                "%s / %s" % (item.get("real_name") or "-", note), ctx["ip"])
    return redirect_with(store, "/admin/verifications/%d" % vid, "ok", "已驳回该申请")



# ---------------------------------------------------------------- 产品

def products_page(ctx):
    store = ctx["store"]
    products = store.products(only_active=False)
    rows = []
    for product in products:
        features = product.get("features") or []
        rows.append(
            "<td><a href='/admin/products/%d'><b>%s</b></a><div class='muted small mono'>%s</div></td>"
            "<td>%s</td><td>%s</td><td>%d</td><td>¥%s</td><td>%s</td>"
            "<td><div class='btn-row'><a class='btn btn-sm' href='/admin/products/%d'>编辑</a>"
            "<form method='post' action='/admin/products/%d/delete'>%s"
            "<button class='btn btn-sm btn-danger' type='submit' onclick=\"return confirm('删除该产品？套餐会一并失效')\">删除</button>"
            "</form></div></td>"
            % (core.safe_int(product["id"]), core.esc(product.get("name") or "-"),
               core.esc(product.get("code") or "-"), core.esc(product.get("category") or "cloud"),
               core.esc(product.get("tagline") or "-"), len(features),
               money(product.get("min_price")), status_pill(product.get("status")),
               core.safe_int(product["id"]), core.safe_int(product["id"]), csrf_field(ctx)))
    body = f"""<div class="page-head"><h1>产品管理</h1>
<div class="btn-row"><a class="btn btn-primary btn-sm" href="/admin/products/new">+ 新建产品</a></div></div>
<section class="panel">
  {table(['产品', '分类', '卖点', '特色数', '起价', '状态', '操作'], rows, '还没有产品，先建一个吧')}
</section>
<p class="muted small">产品是「云服务器 / 高防 / 虚拟主机」这类大类，具体配置在「套餐」里维护。</p>"""
    return _page(ctx, "产品管理", body, "products")


def product_edit(ctx):
    store = ctx["store"]
    pid = core.safe_int(ctx["params"].get("pid"))
    product = store.product_by_id(pid) if pid else None
    if pid and not product:
        return _error(ctx, "产品不存在", "产品 #%d 没有找到。" % pid)
    product = product or {}
    features = product.get("features") or []
    body = f"""<div class="page-head"><h1>{'编辑产品' if pid else '新建产品'}</h1>
<a class="btn btn-ghost btn-sm" href="/admin/products">返回列表</a></div>
<section class="panel">
  <form method="post" action="/admin/products/save" class="form-grid">
    {csrf_field(ctx)}
    <input type="hidden" name="pid" value="{pid or ''}">
    {field('产品标识 code', 'code', product.get('code') or '', required=True, placeholder='cloud', hint='英文小写，前台 URL 用它')}
    {field('产品名称', 'name', product.get('name') or '', required=True, placeholder='云服务器')}
    {field('分类', 'category', product.get('category') or 'cloud', placeholder='cloud')}
    {field('图标', 'icon', product.get('icon') or '☁', placeholder='☁')}
    {field('一句话卖点', 'tagline', product.get('tagline') or '', placeholder='CN2 GIA 优化线路')}
    {field('排序', 'sort', product.get('sort') or 100, type='number', hint='数字越小越靠前')}
    {field('状态', 'status', product.get('status') or 'active', options=[('active', '上架'), ('hidden', '下架')])}
    {field('特色列表', 'features', chr(10).join(str(f) for f in features), type='textarea', rows=6,
           hint='每行一条，按顺序展示')}
    {field('详细描述', 'description', product.get('description') or '', type='textarea', rows=5)}
    <button class="btn btn-primary" type="submit">保存产品</button>
  </form>
</section>"""
    return _page(ctx, "产品编辑", body, "products")


def product_save(ctx):
    store = ctx["store"]
    form = ctx["form"]
    pid = core.safe_int(form.get("pid")) or None
    code = (form.get("code") or "").strip().lower()
    name = (form.get("name") or "").strip()
    if not code or not name:
        return redirect_with(store, "/admin/products", "danger", "产品标识和名称必填")
    features = [line.strip() for line in (form.get("features") or "").splitlines() if line.strip()]
    data = {
        "code": code, "name": name,
        "category": (form.get("category") or "cloud").strip() or "cloud",
        "tagline": (form.get("tagline") or "").strip(),
        "description": (form.get("description") or "").strip(),
        "icon": (form.get("icon") or "☁").strip()[:8] or "☁",
        "features": features,
        "status": _mode_of(form, "status", [("active", "上架"), ("hidden", "下架")], "active"),
        "sort": core.safe_int(form.get("sort"), 100),
    }
    try:
        pid = store.product_save(data, pid)
    except sqlite3.IntegrityError:
        return redirect_with(store, "/admin/products", "danger", "产品标识 %s 已存在" % code)
    store.audit(ctx["user"]["id"], "product_save", str(pid), "%s(%s)" % (name, code), ctx["ip"])
    return redirect_with(store, "/admin/products/%d" % pid, "ok", "已保存")


def product_delete(ctx):
    store = ctx["store"]
    pid = core.safe_int(ctx["params"]["pid"])
    product = store.product_by_id(pid)
    if not product:
        return redirect_with(store, "/admin/products", "danger", "产品不存在")
    store.x("UPDATE products SET status='hidden' WHERE id=?", (pid,))
    store.x("UPDATE plans SET status='hidden' WHERE product_id=?", (pid,))
    store.audit(ctx["user"]["id"], "product_delete", str(pid), product.get("name") or "", ctx["ip"])
    return redirect_with(store, "/admin/products", "ok", "产品已下架（历史订单不受影响）")


# ---------------------------------------------------------------- 套餐

def plans_page(ctx):
    store = ctx["store"]
    products = store.products(only_active=False)
    blocks = []
    for product in products:
        plans = store.plans(product["id"], only_active=False)
        rows = []
        for plan in plans:
            rows.append(
                "<td><a href='/admin/plans/%d'><b>%s</b></a></td><td>%s</td>"
                "<td>%d 核 / %d G / %d G</td><td>%d Mbps / %d GB</td>"
                "<td>¥%s</td><td>¥%s</td><td>¥%s</td><td>%d</td><td>%s</td>"
                "<td><div class='btn-row'><a class='btn btn-sm' href='/admin/plans/%d'>编辑</a>"
                "<form method='post' action='/admin/plans/%d/delete'>%s"
                "<button class='btn btn-sm btn-danger' type='submit' onclick=\"return confirm('删除该套餐？')\">删除</button>"
                "</form></div></td>"
                % (core.safe_int(plan["id"]), core.esc(plan.get("name") or "-"),
                   core.esc(plan.get("region") or "-"),
                   core.safe_int(plan.get("cpu")), core.safe_int(plan.get("memory_mb")) // 1024,
                   core.safe_int(plan.get("disk_gb")), core.safe_int(plan.get("bandwidth_mbps")),
                   core.safe_int(plan.get("traffic_gb")), money(plan.get("price_month_cents")),
                   money(plan.get("price_quarter_cents")), money(plan.get("price_year_cents")),
                   core.safe_int(plan.get("stock")), status_pill(plan.get("status")),
                   core.safe_int(plan["id"]), core.safe_int(plan["id"]), csrf_field(ctx)))
        blocks.append(f"""<section class="panel">
  <div class="panel-head"><h3>{core.esc(product.get('icon') or '☁')} {core.esc(product.get('name') or '')}</h3>
    <a class="btn btn-sm btn-primary" href="/admin/plans/new?product={core.safe_int(product['id'])}">+ 新建套餐</a></div>
  {table(['套餐', '地域', '配置', '带宽/流量', '月付', '季付', '年付', '库存', '状态', '操作'], rows, '该产品还没有套餐')}
</section>""")
    body = f"""<div class="page-head"><h1>套餐管理</h1>
<div class="btn-row"><a class="btn btn-primary btn-sm" href="/admin/plans/new">+ 新建套餐</a></div></div>
{''.join(blocks) or empty_state('还没有产品', '先到「产品」里创建一个产品，再配置套餐',
                                '<a class="btn btn-primary" href="/admin/products/new">新建产品</a>')}"""
    return _page(ctx, "套餐管理", body, "plans")


def plan_edit(ctx):
    store = ctx["store"]
    pid = core.safe_int(ctx["params"].get("pid"))
    plan = store.plan_by_id(pid) if pid else None
    if pid and not plan:
        return _error(ctx, "套餐不存在", "套餐 #%d 没有找到。" % pid)
    plan = plan or {}
    default_product = core.safe_int(ctx["query"].get("product"))
    products = store.products(only_active=False)
    product_options = [(str(product["id"]), "%s（%s）" % (product.get("name"), product.get("code")))
                       for product in products] or [("0", "暂无产品")]
    selected_product = str(core.safe_int(plan.get("product_id")) or default_product or 0)
    os_text = ", ".join(str(item) for item in (plan.get("os_list") or OS_FALLBACK))
    body = f"""<div class="page-head"><h1>{'编辑套餐' if pid else '新建套餐'}</h1>
<a class="btn btn-ghost btn-sm" href="/admin/plans">返回列表</a></div>
<section class="panel">
  <form method="post" action="/admin/plans/save" class="form-grid">
    {csrf_field(ctx)}
    <input type="hidden" name="pid" value="{pid or ''}">
    {field('所属产品', 'product_id', selected_product, options=product_options)}
    {field('套餐名称', 'name', plan.get('name') or '', required=True, placeholder='香港 CN2 · 2C2G')}
    {field('地域', 'region', plan.get('region') or '香港', placeholder='香港 / 美国 / 日本')}
    {field('CPU 核数', 'cpu', plan.get('cpu') or 2, type='number')}
    {field('内存 MB', 'memory_mb', plan.get('memory_mb') or 2048, type='number', hint='2048 = 2GB')}
    {field('硬盘 GB', 'disk_gb', plan.get('disk_gb') or 50, type='number')}
    {field('带宽 Mbps', 'bandwidth_mbps', plan.get('bandwidth_mbps') or 5, type='number')}
    {field('月流量 GB', 'traffic_gb', plan.get('traffic_gb') or 1000, type='number')}
    {field('月付价（元）', 'price_month', money(plan.get('price_month_cents')), step='0.01')}
    {field('季付价（元）', 'price_quarter', money(plan.get('price_quarter_cents')), step='0.01', hint='留 0 则按 3×月付')}
    {field('年付价（元）', 'price_year', money(plan.get('price_year_cents')), step='0.01', hint='留 0 则按 12×月付')}
    {field('库存', 'stock', plan.get('stock') or 0, type='number', hint='0 表示售罄')}
    {field('操作系统列表', 'os_list', os_text, type='textarea', rows=3, hint='英文逗号分隔，如 Ubuntu 22.04, Debian 12')}
    {field('绑定节点', 'node_id', str(core.safe_int(plan.get('node_id')) or 0), options=_node_options(store, True))}
    {field('上游模板 ID', 'template_id', plan.get('template_id') or '', hint='部分上游需要，可留空')}
    {field('排序', 'sort', plan.get('sort') or 100, type='number')}
    {field('状态', 'status', plan.get('status') or 'active', options=[('active', '在售'), ('hidden', '下架')])}
    <button class="btn btn-primary" type="submit">保存套餐</button>
  </form>
</section>"""
    return _page(ctx, "套餐编辑", body, "plans")


def plan_save(ctx):
    store = ctx["store"]
    form = ctx["form"]
    pid = core.safe_int(form.get("pid")) or None
    product_id = core.safe_int(form.get("product_id"))
    name = (form.get("name") or "").strip()
    if not product_id or not store.product_by_id(product_id):
        return redirect_with(store, "/admin/plans", "danger", "请选择所属产品")
    if not name:
        return redirect_with(store, "/admin/plans", "danger", "套餐名称必填")
    os_list = [item.strip() for item in (form.get("os_list") or "").replace("，", ",").split(",") if item.strip()]
    data = {
        "product_id": product_id, "name": name,
        "region": (form.get("region") or "香港").strip(),
        "cpu": core.safe_int(form.get("cpu"), 2), "memory_mb": core.safe_int(form.get("memory_mb"), 2048),
        "disk_gb": core.safe_int(form.get("disk_gb"), 50),
        "bandwidth_mbps": core.safe_int(form.get("bandwidth_mbps"), 5),
        "traffic_gb": core.safe_int(form.get("traffic_gb"), 1000),
        "price_month": form.get("price_month"), "price_quarter": form.get("price_quarter"),
        "price_year": form.get("price_year"),
        "stock": core.safe_int(form.get("stock"), 0),
        "os_list": os_list or list(OS_FALLBACK),
        "node_id": core.safe_int(form.get("node_id"), 0),
        "template_id": (form.get("template_id") or "").strip(),
        "status": _mode_of(form, "status", [("active", "在售"), ("hidden", "下架")], "active"),
        "sort": core.safe_int(form.get("sort"), 100),
    }
    pid = store.plan_save(data, pid)
    store.audit(ctx["user"]["id"], "plan_save", str(pid), "%s ¥%s/月" % (name, money(data["price_month"] and
                core.yuan_to_cents(data["price_month"]))), ctx["ip"])
    return redirect_with(store, "/admin/plans/%d" % pid, "ok", "已保存")


def plan_delete(ctx):
    store = ctx["store"]
    pid = core.safe_int(ctx["params"]["pid"])
    plan = store.plan_by_id(pid)
    if not plan:
        return redirect_with(store, "/admin/plans", "danger", "套餐不存在")
    store.x("UPDATE plans SET status='hidden' WHERE id=?", (pid,))
    store.audit(ctx["user"]["id"], "plan_delete", str(pid), plan.get("name") or "", ctx["ip"])
    return redirect_with(store, "/admin/plans", "ok", "套餐已下架")


# ---------------------------------------------------------------- 节点 / 上游

def nodes_page(ctx):
    store = ctx["store"]
    nodes = store.nodes()
    rows = []
    for node in nodes:
        rows.append(
            "<td><a href='/admin/nodes/%d'><b>%s</b></a><div class='muted small mono'>%s</div></td>"
            "<td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            "<td><div class='btn-row'>"
            "<form method='post' action='/admin/nodes/%d/test'>%s"
            "<button class='btn btn-sm btn-primary' type='submit'>测试连接</button></form>"
            "<a class='btn btn-sm' href='/admin/nodes/%d'>编辑</a>"
            "<form method='post' action='/admin/nodes/%d/delete'>%s"
            "<button class='btn btn-sm btn-danger' type='submit' onclick=\"return confirm('删除该节点？')\">删除</button>"
            "</form></div></td>"
            % (core.safe_int(node["id"]), core.esc(node.get("name") or "-"),
               core.esc(node.get("api_url") or "未配置 API"),
               core.esc(node.get("driver") or "-"), core.esc(node.get("region") or "-"),
               status_pill(node.get("status")),
               core.fmt_time(node.get("last_check_at")),
               core.esc(core.truncate(node.get("last_check_msg") or "-", 30)),
               core.safe_int(node["id"]), csrf_field(ctx), core.safe_int(node["id"]),
               core.safe_int(node["id"]), csrf_field(ctx)))
    drivers = _driver_choices()
    driver_rows = [
        "<td class='mono'>%s</td><td>%s</td><td>%s</td><td>%s</td>"
        % (core.esc(item["id"]), core.esc(item.get("label") or "-"),
           "支持" if item.get("supports_power") else "不支持（仅开通）",
           core.esc(item.get("description") or "-"))
        for item in drivers]
    body = f"""<div class="page-head"><h1>节点 / 上游管理</h1>
<div class="btn-row"><a class="btn btn-primary btn-sm" href="/admin/nodes/new">+ 新建节点</a></div></div>
<section class="panel">
  {table(['节点', '驱动', '地域', '状态', '最近检测', '结果', '操作'], rows, '还没有配置任何上游节点')}
</section>
<section class="panel">
  <h3>已安装的上游驱动</h3>
  <p class="muted small">驱动由 app/drivers/ 自动注册；新增上游只需加一个继承 BaseDriver 的类。</p>
  {table(['驱动 ID', '名称', '电源操作', '说明'], driver_rows, '没有可用驱动')}
</section>"""
    return _page(ctx, "节点管理", body, "nodes")


def node_edit(ctx):
    store = ctx["store"]
    nid = core.safe_int(ctx["params"].get("nid"))
    node = store.node_by_id(nid) if nid else None
    if nid and not node:
        return _error(ctx, "节点不存在", "节点 #%d 没有找到。" % nid)
    node = node or {}
    driver_id = node.get("driver") or "manual"
    extra = node.get("extra") if isinstance(node.get("extra"), dict) else {}
    extra_text = json.dumps(extra, ensure_ascii=False, indent=2) if extra else ""
    driver_options = _driver_field_options()
    if driver_id not in [value for value, _ in driver_options]:
        driver_options.append((driver_id, driver_id))
    matched = next((item for item in _driver_choices() if item["id"] == driver_id), None)
    field_hint = ""
    if matched and matched.get("fields"):
        field_hint = "该驱动需要的字段：" + "、".join(
            str(item.get("key")) for item in matched["fields"])
    body = f"""<div class="page-head"><h1>{'编辑节点' if nid else '新建节点'}</h1>
<a class="btn btn-ghost btn-sm" href="/admin/nodes">返回列表</a></div>
<section class="panel">
  <form method="post" action="/admin/nodes/save" class="form-grid">
    {csrf_field(ctx)}
    <input type="hidden" name="nid" value="{nid or ''}">
    {field('节点名称', 'name', node.get('name') or '', required=True, placeholder='香港 CN2 · 白手起家')}
    {field('驱动', 'driver', driver_id, options=driver_options, hint=field_hint or '选择上游驱动的实现')}
    {field('API 地址', 'api_url', node.get('api_url') or '', placeholder='https://api.example.com')}
    {field('API Key / 账号', 'api_key', node.get('api_key') or '')}
    {field('API Secret', 'api_secret', '', type='password', hint='留空表示不修改已保存的密钥')}
    {field('地域标记', 'region', node.get('region') or '', placeholder='香港')}
    {field('状态', 'status', node.get('status') or 'active', options=[('active', '启用'), ('disabled', '停用')])}
    {field('驱动配置（JSON）', 'extra_text', extra_text, type='textarea', rows=10,
           hint='通用 HTTP 驱动在这里配置 create/power/query 模板；人工开通可写备注')}
    <button class="btn btn-primary" type="submit">保存节点</button>
  </form>
</section>"""
    return _page(ctx, "节点编辑", body, "nodes")


def node_save(ctx):
    store = ctx["store"]
    form = ctx["form"]
    nid = core.safe_int(form.get("nid")) or None
    name = (form.get("name") or "").strip()
    if not name:
        return redirect_with(store, "/admin/nodes", "danger", "节点名称必填")
    extra_text = (form.get("extra_text") or "").strip()
    if extra_text:
        parsed = core.load_json(extra_text, None)
        if parsed is None or not isinstance(parsed, (dict, list)):
            return redirect_with(store, "/admin/nodes", "danger", "驱动配置不是合法的 JSON")
    old = store.node_by_id(nid) if nid else None
    api_secret = (form.get("api_secret") or "").strip()
    if not api_secret and old:
        api_secret = old.get("api_secret") or ""
    data = {
        "name": name,
        "driver": (form.get("driver") or "manual").strip() or "manual",
        "api_url": (form.get("api_url") or "").strip(),
        "api_key": (form.get("api_key") or "").strip(),
        "api_secret": api_secret,
        "extra_text": extra_text or "{}",
        "region": (form.get("region") or "").strip(),
        "status": _mode_of(form, "status", [("active", "启用"), ("disabled", "停用")], "active"),
    }
    nid = store.node_save(data, nid)
    store.audit(ctx["user"]["id"], "node_save", str(nid), "%s(%s)" % (name, data["driver"]), ctx["ip"])
    return redirect_with(store, "/admin/nodes/%d" % nid, "ok", "已保存")


def node_test(ctx):
    store = ctx["store"]
    nid = core.safe_int(ctx["params"]["nid"])
    node = store.node_by_id(nid)
    if not node:
        return redirect_with(store, "/admin/nodes", "danger", "节点不存在")
    try:
        ok, msg = get_driver(node).test()
    except Exception as exc:  # noqa: BLE001
        ok, msg = False, "驱动异常：%r" % exc
    store.node_touch(nid, bool(ok), str(msg))
    store.audit(ctx["user"]["id"], "node_test", str(nid), "%s：%s" % ("ok" if ok else "fail", msg), ctx["ip"])
    return redirect_with(store, "/admin/nodes", "ok" if ok else "danger",
                         "%s：%s" % (node.get("name") or nid, msg))


def node_delete(ctx):
    store = ctx["store"]
    nid = core.safe_int(ctx["params"]["nid"])
    node = store.node_by_id(nid)
    if not node:
        return redirect_with(store, "/admin/nodes", "danger", "节点不存在")
    in_use = core.safe_int(store.scalar("SELECT COUNT(*) FROM services WHERE node_id=? AND status!='terminated'",
                                        (nid,)))
    store.x("DELETE FROM nodes WHERE id=?", (nid,))
    store.audit(ctx["user"]["id"], "node_delete", str(nid),
                "%s（关联实例 %d）" % (node.get("name") or "", in_use), ctx["ip"])
    return redirect_with(store, "/admin/nodes", "ok", "节点已删除（关联实例 %d 台仍在运行）" % in_use)


# ---------------------------------------------------------------- 优惠券

def coupons_page(ctx):
    store = ctx["store"]
    edit_id = core.safe_int(ctx["query"].get("edit"))
    coupon = None
    for item in store.coupons():
        if core.safe_int(item["id"]) == edit_id:
            coupon = item
            break
    coupon = coupon or {}
    rows = []
    for item in store.coupons():
        kind_label = "折扣 %d%%" % core.safe_int(item.get("value")) if item.get("kind") == "percent" \
            else "立减 ¥%s" % money(item.get("value"))
        max_uses = core.safe_int(item.get("max_uses"))
        rows.append(
            "<td><b class='mono'>%s</b></td><td>%s</td><td>¥%s</td>"
            "<td>%d / %s</td><td>%d</td><td>%s</td><td>%s</td>"
            "<td><a class='btn btn-sm' href='/admin/coupons?edit=%d'>编辑</a></td>"
            % (core.esc(item.get("code") or "-"), kind_label, money(item.get("min_cents")),
               core.safe_int(item.get("used")), "不限" if not max_uses else str(max_uses),
               core.safe_int(item.get("per_user")), status_pill(item.get("status")),
               "%s → %s" % (core.fmt_time(item.get("starts_at"), "%Y-%m-%d") if item.get("starts_at") else "立即",
                            core.fmt_time(item.get("expires_at"), "%Y-%m-%d") if item.get("expires_at") else "长期"),
               core.safe_int(item["id"])))
    body = f"""<div class="page-head"><h1>优惠券管理</h1>
<p class="muted">折扣券按订单金额百分比抵扣，立减券按固定金额抵扣。</p></div>
<section class="panel">
  <h3>{'编辑优惠券 ' + core.esc(str(coupon.get('code') or '')) if coupon else '新建优惠券'}</h3>
  <form method="post" action="/admin/coupons/save" class="form-grid">
    {csrf_field(ctx)}
    <input type="hidden" name="cid" value="{core.safe_int(coupon.get('id'))}">
    {field('优惠码', 'code', coupon.get('code') or '', required=True, placeholder='NEW10', hint='自动转大写，唯一')}
    {field('类型', 'kind', coupon.get('kind') or 'percent',
           options=[('percent', '折扣（百分比）'), ('fixed', '立减（固定金额）')])}
    {field('数值', 'value', core.safe_int(coupon.get('value')), hint='折扣券填 10 表示 10%；立减券填元')}
    {field('最低门槛（元）', 'min_cents', money(coupon.get('min_cents')), step='0.01')}
    {field('总可用次数', 'max_uses', core.safe_int(coupon.get('max_uses')), type='number', hint='0 为不限')}
    {field('每人限用', 'per_user', core.safe_int(coupon.get('per_user')) or 1, type='number')}
    {field('生效时间', 'starts_at', coupon.get('starts_at') or '', placeholder='2026-01-01 00:00:00', hint='留空立即生效')}
    {field('失效时间', 'expires_at', coupon.get('expires_at') or '', placeholder='2026-12-31 23:59:59', hint='留空长期有效')}
    {field('状态', 'status', coupon.get('status') or 'active',
           options=[('active', '启用'), ('disabled', '停用')])}
    <button class="btn btn-primary" type="submit">保存优惠券</button>
  </form>
  <p class="muted small">已使用次数只读统计：{core.safe_int(coupon.get('used'))} 次。</p>
</section>
<section class="panel">
  {table(['优惠码', '类型', '门槛', '已用 / 上限', '每人限用', '状态', '有效期', '操作'], rows, '还没有优惠券')}
</section>"""
    return _page(ctx, "优惠券管理", body, "coupons")


def coupon_save(ctx):
    store = ctx["store"]
    form = ctx["form"]
    cid = core.safe_int(form.get("cid")) or None
    code = (form.get("code") or "").strip().upper()
    if not code:
        return redirect_with(store, "/admin/coupons", "danger", "优惠码不能为空")
    kind = _mode_of(form, "kind", [("percent", "折扣"), ("fixed", "立减")], "percent")
    if kind == "fixed":
        value = core.yuan_to_cents(form.get("value"))
    else:
        value = core.safe_int(form.get("value"), 0, minimum=0, maximum=100)
    if value <= 0:
        return redirect_with(store, "/admin/coupons", "danger", "面值必须大于 0")
    fields = {
        "code": code, "kind": kind, "value": value,
        "min_cents": core.yuan_to_cents(form.get("min_cents")),
        "max_uses": core.safe_int(form.get("max_uses"), 0),
        "per_user": core.safe_int(form.get("per_user"), 1, minimum=0),
        "starts_at": (form.get("starts_at") or "").strip() or None,
        "expires_at": (form.get("expires_at") or "").strip() or None,
        "status": _mode_of(form, "status", [("active", "启用"), ("disabled", "停用")], "active"),
    }
    try:
        if cid:
            sets = ", ".join("%s=?" % key for key in fields)
            store.x("UPDATE coupons SET %s WHERE id=?" % sets, tuple(fields.values()) + (cid,))
        else:
            fields["used"] = 0
            fields["created_at"] = core.now_str()
            keys = ", ".join(fields)
            marks = ", ".join("?" * len(fields))
            cid = store.x("INSERT INTO coupons(%s) VALUES(%s)" % (keys, marks), tuple(fields.values()))
    except sqlite3.IntegrityError:
        return redirect_with(store, "/admin/coupons", "danger", "优惠码 %s 已存在" % code)
    store.audit(ctx["user"]["id"], "coupon_save", code, "%s %d" % (kind, value), ctx["ip"])
    return redirect_with(store, "/admin/coupons", "ok", "已保存")


def coupon_delete(ctx):
    store = ctx["store"]
    cid = core.safe_int(ctx["params"]["cid"])
    row = store.q1("SELECT * FROM coupons WHERE id=?", (cid,))
    if not row:
        return redirect_with(store, "/admin/coupons", "danger", "优惠券不存在")
    store.x("DELETE FROM coupons WHERE id=?", (cid,))
    store.audit(ctx["user"]["id"], "coupon_delete", row.get("code") or str(cid), "", ctx["ip"])
    return redirect_with(store, "/admin/coupons", "ok", "优惠券已删除")


# ---------------------------------------------------------------- 工单

def tickets_page(ctx):
    store = ctx["store"]
    query = ctx["query"]
    keyword = (query.get("q") or "").strip()
    status = _mode_of(query, "status", TICKET_STATUS, "")
    page = _page_no(ctx)
    total = core.safe_int(store.scalar(
        "SELECT COUNT(*) FROM tickets t LEFT JOIN users u ON u.id=t.user_id"
        " WHERE (?='' OR t.ticket_no LIKE ? OR t.subject LIKE ? OR u.email LIKE ?) AND (?='' OR t.status=?)",
        (keyword, "%" + keyword + "%", "%" + keyword + "%", "%" + keyword + "%", status, status)))
    tickets = store.tickets(keyword=keyword, status=status, limit=PER_PAGE, offset=(page - 1) * PER_PAGE)
    rows = []
    for ticket in tickets:
        rows.append(
            "<td><a href='/admin/tickets/%d'><b>%s</b></a><div class='muted small mono'>%s</div></td>"
            "<td>%s</td><td>%s</td><td>%s</td><td>%d</td><td>%s</td>"
            % (core.safe_int(ticket["id"]), core.esc(ticket.get("subject") or "-"),
               core.esc(ticket.get("ticket_no") or "-"), core.esc(ticket.get("email") or "-"),
               core.esc(ticket.get("category") or "-"), status_pill(ticket.get("status")),
               core.safe_int(ticket.get("msg_count")), core.fmt_time(ticket.get("updated_at"))))
    status_options = "".join(
        '<option value="%s"%s>%s</option>' % (core.esc(value), " selected" if value == status else "", label)
        for value, label in TICKET_STATUS)
    body = f"""<div class="page-head"><h1>工单管理</h1><p class="muted">共 {total} 条工单</p></div>
<section class="panel">
  <form method="get" action="/admin/tickets" class="filter-row">
    <input class="input" type="text" name="q" value="{core.esc(keyword)}" placeholder="工单号 / 主题 / 用户邮箱">
    <select class="input" name="status">{status_options}</select>
    <button class="btn btn-primary" type="submit">筛选</button>
    <a class="btn btn-ghost" href="/admin/tickets">重置</a>
  </form>
</section>
<section class="panel">
  {table(['主题', '用户', '分类', '状态', '消息', '更新时间'], rows, '没有符合条件的工单')}
  {_pager(total, page, '/admin/tickets', {'q': keyword, 'status': status})}
</section>"""
    return _page(ctx, "工单管理", body, "tickets")


def ticket_detail(ctx):
    store = ctx["store"]
    tid = core.safe_int(ctx["params"]["tid"])
    ticket = store.ticket_by_id(tid)
    if not ticket:
        return _error(ctx, "工单不存在", "工单 #%d 没有找到。" % tid)
    user = store.user_by_id(ticket["user_id"]) or {}
    messages = store.ticket_messages(tid)
    bubbles = []
    for message in messages:
        staff = core.safe_int(message.get("is_staff"))
        who = "客服" if staff else (message.get("name") or message.get("email") or user.get("email") or "用户")
        bubbles.append(
            '<div class="msg%s"><div class="msg-head"><b>%s</b>'
            '<span class="muted small">%s</span></div><p class="pre-line">%s</p></div>'
            % (" msg-staff" if staff else "", core.esc(who),
               core.fmt_time(message.get("created_at")), core.esc(message.get("body") or "")))
    reply_form = "" if ticket["status"] == "closed" else f"""<form method="post" action="/admin/tickets/{tid}/reply">
    {csrf_field(ctx)}
    {field('回复用户', 'body', '', type='textarea', required=True, rows=5, placeholder='说明处理进度或索要信息')}
    <div class="btn-row">
      <button class="btn btn-primary" type="submit">发送回复</button>
      <button class="btn btn-ghost" type="submit" formaction="/admin/tickets/{tid}/close">关闭工单</button>
    </div>
  </form>"""
    body = f"""<div class="page-head"><h1>{core.esc(ticket['subject'])}</h1>
<p class="muted mono">{core.esc(ticket['ticket_no'])} · <a href="/admin/users/{core.safe_int(ticket['user_id'])}">{core.esc(user.get('email') or '-')}</a></p></div>
<section class="panel">
  <div class="panel-head"><h3>会话</h3>
    <div class="btn-row">{status_pill(ticket['status'])}<a class="btn btn-sm btn-ghost" href="/admin/tickets">返回列表</a></div>
  </div>
  {_device_rows([('分类', core.esc(ticket.get('category') or '-')), ('优先级', core.esc(ticket.get('priority') or '-')),
                 ('创建时间', core.fmt_time(ticket.get('created_at'))), ('更新时间', core.fmt_time(ticket.get('updated_at')))])}
  <div class="thread">{''.join(bubbles) or '<p class="muted">暂无消息</p>'}</div>
  {reply_form}
</section>"""
    return _page(ctx, "工单详情", body, "tickets")


def ticket_reply(ctx):
    store = ctx["store"]
    tid = core.safe_int(ctx["params"]["tid"])
    ticket = store.ticket_by_id(tid)
    if not ticket:
        return redirect_with(store, "/admin/tickets", "danger", "工单不存在")
    body_text = (ctx["form"].get("body") or "").strip()
    if not body_text:
        return redirect_with(store, "/admin/tickets/%d" % tid, "danger", "回复内容不能为空")
    store.ticket_reply(tid, ctx["user"]["id"], body_text, 1)
    store.audit(ctx["user"]["id"], "ticket_reply", ticket.get("ticket_no") or str(tid), "", ctx["ip"])
    return redirect_with(store, "/admin/tickets/%d" % tid, "ok", "已回复")


def ticket_close(ctx):
    store = ctx["store"]
    tid = core.safe_int(ctx["params"]["tid"])
    ticket = store.ticket_by_id(tid)
    if not ticket:
        return redirect_with(store, "/admin/tickets", "danger", "工单不存在")
    store.ticket_close(tid)
    store.audit(ctx["user"]["id"], "ticket_close", ticket.get("ticket_no") or str(tid), "", ctx["ip"])
    return redirect_with(store, "/admin/tickets/%d" % tid, "ok", "工单已关闭")


# ---------------------------------------------------------------- 公告

def announcements_page(ctx):
    store = ctx["store"]
    edit_id = core.safe_int(ctx["query"].get("edit"))
    items = store.announcements(only_active=False, limit=100)
    current = next((item for item in items if core.safe_int(item["id"]) == edit_id), None) or {}
    rows = []
    for item in items:
        rows.append(
            "<td><a href='/admin/announcements?edit=%d'><b>%s</b></a>%s</td>"
            "<td>%s</td><td>%s</td><td>%s</td>"
            "<td><form method='post' action='/admin/announcements/%d/delete'>%s"
            "<button class='btn btn-sm btn-danger' type='submit' onclick=\"return confirm('删除该公告？')\">删除</button>"
            "</form></td>"
            % (core.safe_int(item["id"]), core.esc(item.get("title") or "-"),
               ' <span class="badge">置顶</span>' if core.safe_int(item.get("pinned")) else "",
               core.esc(core.truncate(item.get("body") or "", 40)), status_pill(item.get("status")),
               core.fmt_time(item.get("created_at")), core.safe_int(item["id"]), csrf_field(ctx)))
    body = f"""<div class="page-head"><h1>公告管理</h1>
<p class="muted">公告会显示在前台首页与公告页，置顶的排在最前。</p></div>
<section class="panel">
  <h3>{'编辑公告' if current else '发布新公告'}</h3>
  <form method="post" action="/admin/announcements/save" class="form-grid">
    {csrf_field(ctx)}
    <input type="hidden" name="aid" value="{core.safe_int(current.get('id'))}">
    {field('标题', 'title', current.get('title') or '', required=True, placeholder='机房维护通知')}
    {field('状态', 'status', current.get('status') or 'active',
           options=[('active', '发布'), ('hidden', '草稿/隐藏')])}
    {field('置顶', 'pinned', str(core.safe_int(current.get('pinned'))), options=FLAG_OPTIONS)}
    {field('正文', 'body', current.get('body') or '', type='textarea', rows=8, required=True)}
    <button class="btn btn-primary" type="submit">保存公告</button>
  </form>
</section>
<section class="panel">
  {table(['标题', '摘要', '状态', '发布时间', '操作'], rows, '还没有公告')}
</section>"""
    return _page(ctx, "公告管理", body, "news")


def announcement_save(ctx):
    store = ctx["store"]
    form = ctx["form"]
    aid = core.safe_int(form.get("aid")) or None
    title = (form.get("title") or "").strip()
    content = (form.get("body") or "").strip()
    if not title or not content:
        return redirect_with(store, "/admin/announcements", "danger", "标题和正文都要填")
    data = {"title": title, "body": content,
            "pinned": 1 if (form.get("pinned") or "0").strip() == "1" else 0,
            "status": _mode_of(form, "status", [("active", "发布"), ("hidden", "隐藏")], "active")}
    aid = store.announcement_save(data, aid)
    store.audit(ctx["user"]["id"], "announcement_save", str(aid), title, ctx["ip"])
    return redirect_with(store, "/admin/announcements", "ok", "已保存")


def announcement_delete(ctx):
    store = ctx["store"]
    aid = core.safe_int(ctx["params"]["aid"])
    row = store.q1("SELECT * FROM announcements WHERE id=?", (aid,))
    if not row:
        return redirect_with(store, "/admin/announcements", "danger", "公告不存在")
    store.announcement_delete(aid)
    store.audit(ctx["user"]["id"], "announcement_delete", str(aid), row.get("title") or "", ctx["ip"])
    return redirect_with(store, "/admin/announcements", "ok", "公告已删除")


# ---------------------------------------------------------------- 系统设置

def settings_page(ctx):
    settings = ctx["settings"]
    store = ctx["store"]
    site_block = "".join([
        field('站点名称', 'site_name', settings.get('site_name') or ''),
        field('站点副标题', 'site_subtitle', settings.get('site_subtitle') or ''),
        field('站点 URL', 'site_url', settings.get('site_url') or '', placeholder='https://example.com',
              hint='生成支付回调地址用，需带协议'),
        field('绑定域名', 'domain', settings.get('domain') or '', placeholder='example.com'),
        field('首页公告条', 'site_notice', settings.get('site_notice') or '', type='textarea', rows=2),
        field('线下付款说明', 'manual_pay_text', settings.get('manual_pay_text') or '', type='textarea', rows=3),
        field('开放注册', 'register_enabled', settings.get('register_enabled') or '1', options=FLAG_OPTIONS),
    ])
    pay_block = "".join([
        field('易支付站点地址', 'epay_url', settings.get('epay_url') or '', placeholder='https://pay.example.com'),
        field('易支付 API 地址', 'epay_api_url', settings.get('epay_api_url') or '', placeholder='https://pay.example.com'),
        field('商户 PID', 'epay_pid', settings.get('epay_pid') or ''),
        field('商户密钥', 'epay_key', settings.get('epay_key') or '', type='password',
              hint='留空表示不修改'),
        field('启用支付宝', 'epay_alipay', settings.get('epay_alipay') or '1', options=FLAG_OPTIONS),
    ])
    mail_block = "".join([
        field('启用邮件发送', 'smtp_enabled', settings.get('smtp_enabled') or '0', options=FLAG_OPTIONS),
        field('SMTP 服务器', 'smtp_host', settings.get('smtp_host') or '', placeholder='smtp.qq.com'),
        field('SMTP 端口', 'smtp_port', settings.get('smtp_port') or '465', type='number'),
        field('使用 SSL', 'smtp_ssl', settings.get('smtp_ssl') or '1', options=FLAG_OPTIONS,
              hint='465 端口用 SSL；587 一般关闭 SSL 走 STARTTLS'),
        field('SMTP 账号', 'smtp_user', settings.get('smtp_user') or '', placeholder='you@qq.com'),
        field('SMTP 密码/授权码', 'smtp_pass', '', type='password',
              hint='已设置时留空表示不修改' if (settings.get('smtp_pass') or '') else 'QQ 邮箱要填「授权码」，不是登录密码'),
        field('发件人地址', 'smtp_from', settings.get('smtp_from') or '', placeholder='留空则用 SMTP 账号'),
        field('重置链接有效期（分钟）', 'reset_expire_minutes', settings.get('reset_expire_minutes') or '30',
              type='number', hint='5 ~ 1440'),
    ])
    biz_block = "".join([
        field('未支付订单超时（分钟）', 'order_expire_minutes', settings.get('order_expire_minutes') or '120',
              type='number', hint='超时后自动关闭'),
        field('到期前提醒（天）', 'expire_remind_days', settings.get('expire_remind_days') or '3',
              type='number', hint='到期前这么多天发一封提醒邮件，同一周期只发一次；填 0 关闭'),
        field('流量重置周期（天）', 'traffic_reset_days', settings.get('traffic_reset_days') or '30',
              type='number', hint='每这么多天把已用流量清零；填 0 关闭'),
        field('邀请奖励（元）', 'invite_bonus_cents', money(settings.get('invite_bonus_cents')), step='0.01'),
        field('自动开通（配置上游节点后生效）', 'auto_provision', settings.get('auto_provision') or '1', options=FLAG_OPTIONS),
        field('默认开通节点', 'default_node_id', settings.get('default_node_id') or '0',
              options=_node_options(store, True)),
        field('工单开关', 'ticket_enabled', settings.get('ticket_enabled') or '1', options=FLAG_OPTIONS),
    ])
    body = f"""<div class="page-head"><h1>系统设置</h1>
<p class="muted">修改后立即生效；密钥类字段留空表示保持原值。</p></div>
<form method="post" action="/admin/settings">
  {csrf_field(ctx)}
  <section class="panel">
    <div class="panel-head"><h3>站点信息</h3></div>
    <div class="form-grid">{site_block}</div>
  </section>
  <section class="panel">
    <div class="panel-head"><h3>支付配置</h3><span class="muted small">易支付 v1 接口</span></div>
    <div class="form-grid">{pay_block}</div>
    <p class="muted small">回调地址：{core.esc((settings.get('site_url') or '') + '/epay/notify')}</p>
  </section>
  <section class="panel">
    <div class="panel-head"><h3>邮件与找回密码</h3><span class="muted small">SMTP 可选，不配也能用</span></div>
    <div class="form-grid">{mail_block}</div>
    <p class="muted small">本站邮件配置独立保存在本站数据库里，与其他站点互不影响，改这里不会动到 8004。
      若想沿用「KJ云支付（8004）」那个邮箱，可执行 <span class="mono">python3 tools/sync_smtp.py</span> 一次性导入，
      导入后仍可在此单独修改（两者从此各管各的）。
      未配置 SMTP 时，用户提交的找回申请会进入「密码重置」页，由管理员把链接发给用户。</p>
  </section>
  <section class="panel">
    <div class="panel-head"><h3>业务参数</h3></div>
    <div class="form-grid">{biz_block}</div>
  </section>
  <section class="panel">
    <div class="panel-head"><h3>服务条款</h3></div>
    {field('条款正文', 'tos', settings.get('tos') or '', type='textarea', rows=10,
           hint='显示在帮助中心与下单页')}
  </section>
  <div class="btn-row"><button class="btn btn-primary" type="submit">保存设置</button></div>
</form>"""
    return _page(ctx, "系统设置", body, "settings")


def settings_save(ctx):
    store = ctx["store"]
    form = ctx["form"]
    text_keys = ["site_name", "site_subtitle", "site_url", "domain", "site_notice", "manual_pay_text",
                 "epay_url", "epay_api_url", "epay_pid", "tos",
                 "smtp_host", "smtp_user", "smtp_from"]
    flag_keys = ["register_enabled", "epay_alipay", "epay_wxpay", "epay_qqpay", "epay_unionpay",
                 "auto_provision", "ticket_enabled", "smtp_enabled", "smtp_ssl"]
    data = {}
    for key in text_keys:
        data[key] = (form.get(key) or "").strip()
    for key in flag_keys:
        data[key] = "1" if (form.get(key) or "0").strip() == "1" else "0"
    data["order_expire_minutes"] = str(max(5, core.safe_int(form.get("order_expire_minutes"), 120)))
    data["expire_remind_days"] = str(max(0, min(30, core.safe_int(form.get("expire_remind_days"), 3))))
    data["traffic_reset_days"] = str(max(0, min(365, core.safe_int(form.get("traffic_reset_days"), 30))))
    data["invite_bonus_cents"] = str(core.yuan_to_cents(form.get("invite_bonus_cents")))
    data["default_node_id"] = str(core.safe_int(form.get("default_node_id"), 0))
    data["smtp_port"] = str(max(1, core.safe_int(form.get("smtp_port"), 465)))
    data["reset_expire_minutes"] = str(max(5, min(1440, core.safe_int(form.get("reset_expire_minutes"), 30))))
    smtp_secret = (form.get("smtp_pass") or "").strip()
    if smtp_secret:
        data["smtp_pass"] = smtp_secret
    secret = (form.get("epay_key") or "").strip()
    if secret:
        data["epay_key"] = secret
    if not data.get("site_url"):
        data["site_url"] = ""
    store.set_many(data)
    store.audit(ctx["user"]["id"], "settings_save", "settings", ",".join(sorted(data)), ctx["ip"])
    return redirect_with(store, "/admin/settings", "ok", "设置已保存")



# ---------------------------------------------------------------- 密码重置

def resets_page(ctx):
    store = ctx["store"]
    status = (ctx["query"].get("status") or "").strip()
    page = _page_no(ctx)
    size = 20
    total = store.reset_requests_count(status)
    rows = store.reset_requests(status, size, (page - 1) * size)
    base = (store.get("site_url") or "").rstrip("/")
    now_s = core.now_str()

    def state_of(row):
        st = row.get("status") or "pending"
        if st == "pending":
            exp = core.fmt_time(row.get("expires_at"), "%Y-%m-%d %H:%M:%S")
            if exp != "-" and exp <= now_s:
                return ("已过期", "muted")
        return {
            "pending": ("待使用", "warn"),
            "used": ("已使用", "ok"),
            "expired": ("已作废", "muted"),
        }.get(st, (st, "muted"))

    body_rows = []
    for row in rows:
        label, tone = state_of(row)
        who = row.get("user_name") or row.get("email") or ("用户 #%s" % row.get("user_id"))
        link = (base + "/reset?token=" + (row.get("token") or "")) if label == "待使用" else "—"
        sub = row.get("email") or row.get("phone") or ""
        link_html = ('<span class="mono small" data-copy="%s" style="cursor:pointer;word-break:break-all">%s</span>'
                     % (core.esc(link), core.esc(link))) if link != "\u2014" else "\u2014"
        body_rows.append(
            "<td>%s</td>"
            "<td>%s<div class='muted small'>%s</div></td>"
            "<td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            % (core.esc(core.fmt_time(row.get("created_at"))),
               core.esc(who), core.esc(sub),
               core.esc(row.get("channel") or "manual"),
               core.esc(row.get("target") or ""),
               pill(label, tone),
               link_html,
               core.esc(core.fmt_time(row.get("expires_at")))))
    table_html = table(["申请时间", "用户", "渠道", "发往", "状态", "重置链接（点击复制）", "有效期至"],
                       body_rows, "暂无重置申请")
    filters = ('<div class="filter-row"><a class="btn btn-ghost" href="/admin/resets">全部</a>'
               '<a class="btn btn-ghost" href="/admin/resets?status=pending">待使用</a>'
               '<a class="btn btn-ghost" href="/admin/resets?status=used">已使用</a>'
               '<a class="btn btn-ghost" href="/admin/resets?status=expired">已作废</a></div>')
    body = f"""<div class="page-head"><h1>密码重置</h1>
<p class="muted">用户在「找回密码」提交的申请会出现在这里。核对身份后，把重置链接发给对方即可。</p></div>
<section class="panel">
  {filters}
  <p class="muted small">链接一次有效，过期时间由「系统设置 → 邮件与找回密码」控制；站点未配置邮件服务时，只能从这里取链接。</p>
  {table_html}
  {_pager(total, page, '/admin/resets', {'status': status})}
</section>"""
    return _page(ctx, "密码重置", body, "resets")

# ---------------------------------------------------------------- 操作日志

def logs_page(ctx):
    store = ctx["store"]
    keyword = (ctx["query"].get("q") or "").strip()
    page = _page_no(ctx)
    if keyword:
        like = "%" + keyword + "%"
        total = core.safe_int(store.scalar(
            "SELECT COUNT(*) FROM audit_logs WHERE action LIKE ? OR target LIKE ? OR detail LIKE ?",
            (like, like, like)))
    else:
        total = core.safe_int(store.scalar("SELECT COUNT(*) FROM audit_logs"))
    logs = store.q(
        "SELECT a.*, u.email FROM audit_logs a LEFT JOIN users u ON u.id=a.user_id"
        " WHERE (?='' OR a.action LIKE ? OR a.target LIKE ? OR a.detail LIKE ?)"
        " ORDER BY a.id DESC LIMIT ? OFFSET ?",
        (keyword, "%" + keyword + "%", "%" + keyword + "%", "%" + keyword + "%",
         PER_PAGE, (page - 1) * PER_PAGE))
    rows = []
    for log in logs:
        rows.append(
            "<td>%s</td><td class='mono'>%s</td><td>%s</td><td>%s</td><td>%s</td><td class='mono small'>%s</td>"
            % (core.fmt_time(log.get("created_at")), core.esc(log.get("action") or "-"),
               core.esc(log.get("email") or log.get("user_id") or "系统"),
               core.esc(log.get("target") or "-"),
               core.esc(core.truncate(log.get("detail") or "-", 80)),
               core.esc(log.get("ip") or "-")))
    body = f"""<div class="page-head"><h1>操作日志</h1><p class="muted">共 {total} 条记录</p></div>
<section class="panel">
  <form method="get" action="/admin/logs" class="filter-row">
    <input class="input" type="text" name="q" value="{core.esc(keyword)}" placeholder="动作 / 对象 / 详情关键字">
    <button class="btn btn-primary" type="submit">搜索</button>
    <a class="btn btn-ghost" href="/admin/logs">重置</a>
  </form>
</section>
<section class="panel">
  {table(['时间', '动作', '操作者', '对象', '详情', 'IP'], rows, '暂无日志')}
  {_pager(total, page, '/admin/logs', {'q': keyword})}
</section>"""
    return _page(ctx, "操作日志", body, "logs")


# ---------------------------------------------------------------- 数据备份

def _backup_dir(store) -> str:
    path = os.path.join(store.data_dir or ".", "backups")
    os.makedirs(path, exist_ok=True)
    return path


def backup_page(ctx):
    store = ctx["store"]
    folder = _backup_dir(store)
    entries = []
    try:
        names = sorted((name for name in os.listdir(folder) if name.endswith(".db")), reverse=True)
    except OSError as exc:
        names = []
        core.log("读取备份目录失败：%r" % exc, "WARN")
    for name in names[:50]:
        full = os.path.join(folder, name)
        try:
            stat = os.stat(full)
        except OSError:
            continue
        entries.append((name, stat.st_size, stat.st_mtime))
    rows = []
    for name, size, mtime in entries:
        rows.append(
            "<td class='mono'>%s</td><td>%.1f KB</td><td>%s</td>"
            % (core.esc(name), size / 1024.0, core.fmt_time(int(mtime))))
    body = f"""<div class="page-head"><h1>数据备份</h1>
<p class="muted">数据库文件：{core.esc(store.path)}</p></div>
<section class="panel">
  <div class="panel-head"><h3>立即备份</h3><span class="muted small">目录 {core.esc(folder)}</span></div>
  <form method="post" action="/admin/backup" class="form-row">
    {csrf_field(ctx)}
    <button class="btn btn-primary" type="submit">立即备份</button>
  </form>
  <p class="muted small">系统每天首次访问会自动备份一次并保留最近 7 份；手动备份会额外生成带时间戳的副本。</p>
</section>
<section class="panel">
  {table(['文件名', '大小', '生成时间'], rows, '还没有备份文件')}
</section>"""
    return _page(ctx, "数据备份", body, "backup")


def backup_run(ctx):
    store = ctx["store"]
    folder = _backup_dir(store)
    result = None
    try:
        result = store.backup_if_needed()
    except Exception as exc:  # noqa: BLE001
        core.log("自动备份失败：%r" % exc, "WARN")
    if not result:
        target = os.path.join(folder, "cloud_hub-manual-%s.db"
                              % core.now().strftime("%Y%m%d-%H%M%S"))
        suffix = 1
        while os.path.exists(target):
            suffix += 1
            target = os.path.join(folder, "cloud_hub-manual-%s-%d.db"
                                  % (core.now().strftime("%Y%m%d-%H%M%S"), suffix))
        try:
            dest = sqlite3.connect(target)
            with dest:
                store.conn.backup(dest)
            dest.close()
            result = target
        except Exception as exc:  # noqa: BLE001
            core.log("手动备份失败：%r" % exc, "ERROR")
            store.audit(ctx["user"]["id"], "backup_fail", "", str(exc), ctx["ip"])
            return redirect_with(store, "/admin/backup", "danger", "备份失败：%s" % exc)
    store.audit(ctx["user"]["id"], "backup", os.path.basename(result), "", ctx["ip"])
    return redirect_with(store, "/admin/backup", "ok", "备份完成：%s" % os.path.basename(result))


# =============================================================================
# 开放 API（健康检查 / 套餐 / 地域），供监控与前端二次开发使用
# =============================================================================

def _json(ctx, data, status: int = 200):
    return status, {"Content-Type": "application/json; charset=utf-8"}, core.dump_json(data)


def api_health(ctx):
    from . import __version__

    store = ctx["store"]
    info = {
        "ok": True,
        "version": __version__,
        "site": store.get("site_name"),
        "time": core.now_str(),
        "uptime": core.uptime_text(),
        "counts": {
            "products": len(store.products()),
            "plans": len(store.plans()),
            "orders": store.scalar("SELECT COUNT(*) FROM orders") or 0,
            "services": store.scalar("SELECT COUNT(*) FROM services") or 0,
            "users": store.users_count(),
        },
    }
    return _json(ctx, info)


def api_plans(ctx):
    store = ctx["store"]
    region = (ctx["query"].get("region") or "").strip()
    sql = ("SELECT p.id, p.product_id, p.name, p.region, p.cpu, p.memory_mb, p.disk_gb,"
           " p.bandwidth_mbps, p.traffic_gb, p.price_month_cents, p.price_quarter_cents,"
           " p.price_year_cents, p.stock, p.os_list,"
           " pr.name AS product_name, pr.code AS product_code"
           " FROM plans p LEFT JOIN products pr ON pr.id = p.product_id"
           " WHERE p.status='active' AND pr.status='active'")
    args: tuple = ()
    if region:
        sql += " AND p.region = ?"
        args = (region,)
    sql += " ORDER BY pr.sort, p.sort, p.id"
    rows = []
    for r in store.q(sql, args):
        item = dict(r)
        item["price_month"] = core.money(item["price_month_cents"])
        item["os_list"] = core.load_json(item.get("os_list"), [])
        rows.append(item)
    return _json(ctx, {"ok": True, "total": len(rows), "plans": rows})


def api_regions(ctx):
    store = ctx["store"]
    rows = store.q("SELECT region, COUNT(*) AS plans FROM plans"
                   " WHERE status='active' AND region IS NOT NULL AND region <> ''"
                   " GROUP BY region ORDER BY plans DESC")
    return _json(ctx, {"ok": True, "regions": [dict(r) for r in rows]})
