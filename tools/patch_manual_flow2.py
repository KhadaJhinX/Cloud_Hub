#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patch_manual_flow 的第 4-5 部分：views_shop.py 与 views_admin.py。

配合 patch_manual_flow.py（第 1-3 部分：store / mailer / views_common）一起用，
两个脚本都要跑，顺序无所谓，但都必须先跑完再部署。
"""

import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(rel):
    with io.open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def save(rel, text):
    with io.open(os.path.join(ROOT, rel), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def sub(text, old, new, label, count=1):
    hit = text.count(old)
    if hit != count:
        print("FAIL %s：命中 %d 次（期望 %d）" % (label, hit, count))
        sys.exit(1)
    print("  ok %s" % label)
    return text.replace(old, new, count)


# ============================================================ views_shop.py
p = "app/views_shop.py"
s = load(p)

# 4.1 余额支付：一定是「刚刚变成已支付」
s = sub(s,
        '        store.order_mark_paid(order["order_no"], "BALANCE-" + order["order_no"], "balance", "balance")\n'
        '        _after_paid(store, ctx, order["order_no"])\n'
        '        return redirect_with(store, "/order/" + order["order_no"], "ok", "支付成功，正在为你开通")',
        '        store.order_mark_paid(order["order_no"], "BALANCE-" + order["order_no"], "balance", "balance")\n'
        '        _after_paid(store, ctx, order["order_no"], just_paid=True)\n'
        '        return redirect_with(store, "/order/" + order["order_no"], "ok", "支付成功，正在为你开通")',
        "views_shop 余额支付传 just_paid")

# 4.2 主动查单确认到账
s = sub(s,
        '    store.order_mark_paid(order["order_no"], str(data.get("trade_no") or ""),\n'
        '                          str(data.get("type") or ""), core.dump_json(data))\n'
        '    _after_paid(store, ctx, order["order_no"])\n'
        '    core.log("主动查单确认到账：%s" % order["order_no"])',
        '    paid_order = store.order_mark_paid(order["order_no"], str(data.get("trade_no") or ""),\n'
        '                                       str(data.get("type") or ""), core.dump_json(data))\n'
        '    _after_paid(store, ctx, order["order_no"],\n'
        '                just_paid=bool((paid_order or {}).get("_just_paid")))\n'
        '    core.log("主动查单确认到账：%s" % order["order_no"])',
        "views_shop 查单确认传 just_paid")

# 4.3 易支付异步回调
s = sub(s,
        '    store.order_mark_paid(order_no, trade_no, params.get("type") or "", core.dump_json(params))\n'
        '    _after_paid(store, ctx, order_no)\n'
        '    core.log("易支付回调成功：%s trade_no=%s" % (order_no, trade_no))',
        '    paid_order = store.order_mark_paid(order_no, trade_no, params.get("type") or "",\n'
        '                                       core.dump_json(params))\n'
        '    _after_paid(store, ctx, order_no, just_paid=bool((paid_order or {}).get("_just_paid")))\n'
        '    core.log("易支付回调成功：%s trade_no=%s" % (order_no, trade_no))',
        "views_shop 回调传 just_paid")

# 4.4 易支付同步返回
s = sub(s,
        '        store.order_mark_paid(order_no, params.get("trade_no") or "", params.get("type") or "", core.dump_json(params))\n'
        '        _after_paid(store, ctx, order_no)\n'
        '    if not order:',
        '        paid_order = store.order_mark_paid(order_no, params.get("trade_no") or "",\n'
        '                                           params.get("type") or "", core.dump_json(params))\n'
        '        _after_paid(store, ctx, order_no, just_paid=bool((paid_order or {}).get("_just_paid")))\n'
        '    if not order:',
        "views_shop 同步返回传 just_paid")

# 4.5 _after_paid 加参数 + 新增 _notify_paid
s = sub(s,
        'def _after_paid(store, ctx, order_no: str) -> None:\n'
        '    """支付成功后的分流：充值单加余额，购买单入队开通。"""',
        'def _notify_paid(store, order: dict) -> None:\n'
        '    """付款成功后发两封邮件：用户「已收到付款」，管理员「有新单待开通」。\n'
        '\n'
        '    发信失败只打日志，绝不影响订单状态与开通流程。\n'
        '    """\n'
        '    plan = store.plan_by_id(order.get("plan_id")) or {}\n'
        '    user = store.user_by_id(order.get("user_id")) or {}\n'
        '    for label, func in (("用户", mailer.notify_order_paid),\n'
        '                        ("管理员", mailer.notify_admin_new_order)):\n'
        '        try:\n'
        '            ok, msg = func(store, order, user, plan)\n'
        '            if not ok:\n'
        '                core.log("%s付款通知未发出 %s：%s" % (label, order["order_no"], msg), "WARN")\n'
        '        except Exception as exc:  # noqa: BLE001\n'
        '            core.log("%s付款通知异常 %s：%s" % (label, order["order_no"], exc), "WARN")\n'
        '\n'
        '\n'
        'def _after_paid(store, ctx, order_no: str, just_paid: bool = False) -> None:\n'
        '    """支付成功后的分流：充值单加余额，购买单入队开通。"""',
        "views_shop _after_paid 签名与 _notify_paid")

# 4.6 在入队之前发通知（只有刚变成已支付才发，避免 notify+return 发两遍）
s = sub(s,
        '    if store.get_bool("auto_provision", True):\n'
        '        try:\n'
        '            ctx["provisioner"].enqueue(order_no)',
        '    # 付款通知：只在这一单刚变成已支付时发一次（易支付会同时打 notify 和 return）\n'
        '    if just_paid:\n'
        '        _notify_paid(store, order)\n'
        '    if store.get_bool("auto_provision", True):\n'
        '        try:\n'
        '            ctx["provisioner"].enqueue(order_no)',
        "views_shop 入队前插入通知")

# 4.7 订单详情：paid / provisioning 说清楚，别把人骗去空的「我的云主机」
s = sub(s,
        '    plan = order.get("plan") or {}\n'
        '    body = f"""\n'
        "{breadcrumb([('首页', '/'), ('我的订单', '/user/orders'), (order['order_no'], '')])}",
        '    plan = order.get("plan") or {}\n'
        '    wait_html = ""\n'
        '    if order["status"] == "paid":\n'
        '        wait_html = (\'<div class="alert alert-info">已收到付款，正在为你开通。\'\n'
        '                     \'开通完成后会发邮件给你（含 IP、账号、初始密码），也可以随时刷新本页看进度；\'\n'
        '                     \'超过 2 小时还没开通请提交工单催一下。</div>\')\n'
        '    elif order["status"] == "provisioning":\n'
        '        wait_html = \'<div class="alert alert-info">正在开通中，通常几分钟内完成。</div>\'\n'
        '    body = f"""\n'
        "{breadcrumb([('首页', '/'), ('我的订单', '/user/orders'), (order['order_no'], '')])}",
        "views_shop 订单详情 wait_html")

s = sub(s,
        "  {f'<div class=\"alert alert-warn\">开通失败：{core.esc(order[\"error_msg\"])}</div>' if order.get('error_msg') else ''}\n"
        '  <div class="btn-row">\n'
        "    {('<a class=\"btn btn-primary\" href=\"/pay/' + order['order_no'] + '\">去支付</a>') if order['status'] == 'pending' else ''}\n"
        "    {('<a class=\"btn btn-ghost\" href=\"/user/services\">查看我的云主机</a>') if order['status'] in ('active', 'paid') else ''}",
        "  {f'<div class=\"alert alert-warn\">开通失败：{core.esc(order[\"error_msg\"])}</div>' if order.get('error_msg') else ''}\n"
        '  {wait_html}\n'
        '  <div class="btn-row">\n'
        "    {('<a class=\"btn btn-primary\" href=\"/pay/' + order['order_no'] + '\">去支付</a>') if order['status'] == 'pending' else ''}\n"
        "    {('<a class=\"btn btn-ghost\" href=\"/user/services\">查看我的云主机</a>') if order['status'] == 'active' else ''}",
        "views_shop 订单详情按钮条件")

# 4.8 「我的云主机」有待开通订单时给提示
s = sub(s,
        'def user_services(ctx):\n'
        '    store = ctx["store"]\n'
        '    services = store.services_of_user(ctx["user"]["id"])',
        'def user_services(ctx):\n'
        '    store = ctx["store"]\n'
        '    services = store.services_of_user(ctx["user"]["id"])\n'
        '    waiting = core.safe_int(store.scalar(\n'
        '        "SELECT COUNT(*) FROM orders WHERE user_id=? AND type=\'purchase\'"\n'
        '        " AND status IN (\'paid\',\'provisioning\')", (ctx["user"]["id"],)))\n'
        '    wait_note = ""\n'
        '    if waiting:\n'
        '        wait_note = (\'<div class="alert alert-info">你有 %d 台云主机正在开通中。\'\n'
        '                     \'开通完成后会发邮件通知你（含 IP 和初始密码），稍等刷新本页即可看到。</div>\' % waiting)',
        "views_shop 我的云主机待开通查询")

s = sub(s,
        '    <div class="page-head"><h1>我的云主机</h1><a class="btn btn-primary btn-sm" href="/products">+ 新购</a></div>\n'
        "    {table(['实例', 'IP', '配置', '系统', '状态', '到期', ''], rows, '暂无云主机，去选购一台吧')}",
        '    <div class="page-head"><h1>我的云主机</h1><a class="btn btn-primary btn-sm" href="/products">+ 新购</a></div>\n'
        '    {wait_note}\n'
        "    {table(['实例', 'IP', '配置', '系统', '状态', '到期', ''], rows, '暂无云主机，去选购一台吧')}",
        "views_shop 我的云主机插入提示")

# 4.9 服务详情 IP / 账号 / 密码一键复制
s = sub(s,
        "    <div><span>公网 IP</span><b>{core.esc(service['ip'] or '分配中…')}</b></div>\n"
        "    <div><span>登录用户</span><b>{core.esc(service['login_user'])}</b></div>\n"
        "    <div><span>初始密码</span><b class=\"mono\">{core.esc(service['login_pass'] or '—')}</b></div>",
        "    <div><span>公网 IP</span><b class=\"mono\">{core.esc(service['ip'] or '分配中…')}</b>{_copy_btn(service['ip'])}</div>\n"
        "    <div><span>登录用户</span><b>{core.esc(service['login_user'])}</b>{_copy_btn(service['login_user'])}</div>\n"
        "    <div><span>初始密码</span><b class=\"mono\">{core.esc(service['login_pass'] or '—')}</b>{_copy_btn(service['login_pass'])}</div>",
        "views_shop 服务详情复制按钮")

s = sub(s,
        'def user_service_detail(ctx):',
        'def _copy_btn(value) -> str:\n'
        '    """一键复制小按钮。value 为空时不渲染，免得出现点了没反应的按钮。"""\n'
        '    text = str(value or "").strip()\n'
        '    if not text:\n'
        '        return ""\n'
        '    return (\'<button type="button" class="btn btn-sm btn-ghost copy-btn" data-copy="%s"\'\n'
        '            " onclick=\\"navigator.clipboard.writeText(this.dataset.copy);"\n'
        '            "this.textContent=\'已复制\'\\">复制</button>" % core.esc(text))\n'
        '\n'
        '\n'
        'def user_service_detail(ctx):',
        "views_shop 新增 _copy_btn")

save(p, s)
print("OK app/views_shop.py")

# ============================================================ views_admin.py
p = "app/views_admin.py"
s = load(p)

s = sub(s, "from . import core, views_shop", "from . import core, mailer, views_shop",
        "views_admin import mailer")

# 人工开通后发交付邮件
s = sub(s,
        '    store.order_set_status(order_no, "active", "")\n'
        '    store.audit(ctx["user"]["id"], "order_manual_open", order_no,\n'
        '                "service=%s ip=%s" % (service["service_no"], ip), ctx["ip"])\n'
        '    return redirect_with(store, "/admin/services/%d" % service["id"], "ok", "实例已创建，订单置为已开通")',
        '    store.order_set_status(order_no, "active", "")\n'
        '    store.audit(ctx["user"]["id"], "order_manual_open", order_no,\n'
        '                "service=%s ip=%s" % (service["service_no"], ip), ctx["ip"])\n'
        '    # 交付通知：把 IP / 账号 / 初始密码发给用户。发不出去也不能挡住开通本身。\n'
        '    buyer = order.get("user") or {}\n'
        '    sent, mail_msg = mailer.notify_service_ready(store, service, buyer)\n'
        '    store.audit(ctx["user"]["id"], "service_ready_mail", service["service_no"],\n'
        '                ("已发到 %s" % (buyer.get("email") or "-")) if sent else ("未发出：%s" % mail_msg),\n'
        '                ctx["ip"])\n'
        '    target = "/admin/services/%d" % service["id"]\n'
        '    if sent:\n'
        '        return redirect_with(store, target, "ok",\n'
        '                             "实例已创建，订单置为已开通；开通通知已发到 %s" % (buyer.get("email") or ""))\n'
        '    return redirect_with(store, target, "warn",\n'
        '                         "实例已创建，订单置为已开通；但开通通知没发出去（%s），请自己通知用户" % mail_msg)',
        "views_admin 人工开通发交付邮件")

# 后台首页「待开通」卡片可点直达
s = sub(s,
        '        stat_card("待开通", str(paid_waiting + provisioning), "已付款未交付", "warn"),',
        '        stat_card("待开通", str(paid_waiting + provisioning), "已付款未交付 · 点击处理", "warn",\n'
        '                  href="/admin/orders?status=paid"),',
        "views_admin 待开通卡片可点")

# 订单列表 paid 行给「立即开通 →」
s = sub(s,
        '    for order in orders:\n'
        '        rows.append(\n'
        "            \"<td><a href='/admin/orders/%s'><b>%s</b></a><div class='muted small'>%s</div></td>\"\n"
        '            "<td>%s<div class=\'muted small\'>%s</div></td>"\n'
        '            "<td>%s</td><td>¥%s</td><td>%s</td><td>%s</td>"\n'
        '            % (core.esc(order["order_no"]), core.esc(order["order_no"]),\n'
        '               core.esc(order.get("pay_trade_no") or "-"),\n'
        '               core.esc(_order_title(order)), core.esc(order.get("email") or "-"),\n'
        '               "%d 个月" % core.safe_int(order.get("months"), 1),\n'
        '               money(order.get("total_cents")), status_pill(order.get("status")),\n'
        '               core.fmt_time(order.get("created_at"))))',
        '    for order in orders:\n'
        '        status_html = status_pill(order.get("status"))\n'
        '        if order.get("status") == "paid":\n'
        '            # 人工开通的待办：列表上直接给个入口，不用点进去再找表单\n'
        '            status_html += ("<div class=\'muted small\'><a href=\'/admin/orders/%s#manual\'>"\n'
        '                            "立即开通 →</a></div>" % core.esc(order["order_no"]))\n'
        '        rows.append(\n'
        "            \"<td><a href='/admin/orders/%s'><b>%s</b></a><div class='muted small'>%s</div></td>\"\n"
        '            "<td>%s<div class=\'muted small\'>%s</div></td>"\n'
        '            "<td>%s</td><td>¥%s</td><td>%s</td><td>%s</td>"\n'
        '            % (core.esc(order["order_no"]), core.esc(order["order_no"]),\n'
        '               core.esc(order.get("pay_trade_no") or "-"),\n'
        '               core.esc(_order_title(order)), core.esc(order.get("email") or "-"),\n'
        '               "%d 个月" % core.safe_int(order.get("months"), 1),\n'
        '               money(order.get("total_cents")), status_html,\n'
        '               core.fmt_time(order.get("created_at"))))',
        "views_admin 订单列表立即开通入口")

# 手动开通区块加锚点，配合上面的 #manual
s = sub(s,
        '  <h3>手动开通 / 补录实例</h3>',
        '  <h3 id="manual">手动开通 / 补录实例</h3>',
        "views_admin 手动开通区块锚点")

save(p, s)
print("OK app/views_admin.py")

# ============================================================ shop.css
p = "web/static/shop.css"
s = load(p)
if ".stat-link" not in s:
    s = s.rstrip("\n") + """
/* 可点击的统计卡（后台「待开通」直达列表） */
.stat-link { text-decoration: none; color: inherit; }
.stat-link:hover { text-decoration: none; }
/* 服务详情里 IP / 账号 / 密码 的一键复制 */
.copy-btn { margin-left: 8px; padding: 2px 8px; font-size: 12px; vertical-align: middle; }
"""
    save(p, s)
    print("OK web/static/shop.css")
else:
    print("SKIP web/static/shop.css（已有）")

print("\n第 4-5 部分补丁应用完成")
