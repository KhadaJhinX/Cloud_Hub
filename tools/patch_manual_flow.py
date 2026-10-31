#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把「人工开通」这条链做顺：

1. 付款成功 → 用户收到「已收到付款」邮件 + 管理员收到「有新单待开通」提醒
2. 管理员填完 IP/密码 → 用户收到「云主机已开通」邮件（含 IP/账号/密码）
3. 用户侧订单页 paid 状态明确写「正在人工开通」，不再误导去点空的「我的云主机」
4. 「我的云主机」有待开通订单时给提示条
5. 后台首页「待开通」卡片可点直达；订单列表 paid 行给「立即开通 →」
6. 服务详情 IP/密码可一键复制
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
    n = text.count(old)
    if n != count:
        sys.exit("FAIL %s：命中 %d 次（应为 %d）\n--- 片段 ---\n%s" % (label, n, count, old[:300]))
    return text.replace(old, new)


# ============================================================ 1. store.py
p = "app/store.py"
s = load(p)
old = '''    def order_mark_paid(self, order_no: str, trade_no: str = "", method: str = "", raw: str = "") -> dict | None:
        order = self.order_by_no(order_no)
        if not order:
            return None
        if order["status"] not in ("pending", "failed"):
            return order'''
new = '''    def order_mark_paid(self, order_no: str, trade_no: str = "", method: str = "", raw: str = "") -> dict | None:
        """标记已支付。返回的 dict 上带 `_just_paid`：True 表示这一单刚刚从待支付变成已支付。

        调用方靠它做「只发一次」的副作用（付款通知邮件），因为易支付会同时打
        notify 和 return 两个回调，不加标记会重复发信。
        """
        order = self.order_by_no(order_no)
        if not order:
            return None
        if order["status"] not in ("pending", "failed"):
            order["_just_paid"] = False
            return order'''
s = sub(s, old, new, "store.order_mark_paid 加 _just_paid")
old = '''                (order_no, trade_no, method or "", order["total_cents"], "paid", (raw or "")[:4000], now),
            )
        return self.order_by_no(order_no)'''
new = '''                (order_no, trade_no, method or "", order["total_cents"], "paid", (raw or "")[:4000], now),
            )
        fresh = self.order_by_no(order_no)
        if fresh:
            fresh["_just_paid"] = True
        return fresh'''
s = sub(s, old, new, "store.order_mark_paid 返回标记")
save(p, s)
print("OK app/store.py")

# ============================================================ 2. mailer.py
p = "app/mailer.py"
s = load(p)
anchor = '''def send_mail(store, to_addr: str, subject: str, body: str) -> tuple[bool, str]:'''
helpers = '''def _site_name(store) -> str:
    return store.get("site_name") or "KJ云主机"


def _site_url(store) -> str:
    return (store.get("site_url") or "").rstrip("/")


def _admin_inbox(store) -> str:
    """管理员收件地址：notify_email 优先，其次发信账号，最后 smtp_from。"""
    for key in ("notify_email", "smtp_from", "smtp_user"):
        value = (store.get(key) or "").strip()
        if core.is_email(value):
            return value
    return ""


def notify_order_paid(store, order: dict, user: dict, plan: dict) -> tuple[bool, str]:
    """付款成功：告诉用户钱收到了、正在开通，给个明确预期。"""
    to_addr = (user.get("email") or "").strip()
    if not core.is_email(to_addr):
        return False, "用户没填邮箱"
    site = _site_name(store)
    base = _site_url(store)
    subject = "【%s】已收到你的付款 · %s" % (site, order["order_no"])
    body = (
        "%s 你好：\\n\\n"
        "我们已经收到你的付款，订单已进入开通流程。\\n\\n"
        "订单号：%s\\n"
        "套餐：%s\\n"
        "金额：¥%s\\n\\n"
        "开通完成后你会再收到一封「你的云主机已开通」的邮件，里面有 IP、登录账号和初始密码。\\n"
        "一般 10 分钟内完成；超过 2 小时还没收到，请提交工单催一下。\\n\\n"
        "订单详情：%s/order/%s\\n\\n"
        "如果这笔付款不是你本人操作，请立刻联系我们。\\n"
    ) % (user.get("name") or "用户", order["order_no"], plan.get("name") or "-",
         core.money(order.get("total_cents")), base, order["order_no"])
    return send_mail(store, to_addr, subject, body)


def notify_service_ready(store, service: dict, user: dict) -> tuple[bool, str]:
    """实例交付：把 IP / 账号 / 初始密码发给用户。"""
    to_addr = (user.get("email") or "").strip()
    if not core.is_email(to_addr):
        return False, "用户没填邮箱"
    site = _site_name(store)
    base = _site_url(store)
    subject = "【%s】你的云主机已开通 · %s" % (site, service["service_no"])
    body = (
        "%s 你好：\\n\\n"
        "你的云主机已经开通，可以直接登录使用了。\\n\\n"
        "实例编号：%s\\n"
        "公网 IP：%s\\n"
        "登录用户：%s\\n"
        "初始密码：%s\\n"
        "到期时间：%s\\n\\n"
        "管理地址：%s/user/services/%s\\n\\n"
        "安全提醒：首次登录后请立刻改密码，并删掉这封邮件。\\n"
    ) % (user.get("name") or "用户", service["service_no"], service.get("ip") or "待分配",
         service.get("login_user") or "root", service.get("login_pass") or "（请找客服索取）",
         service.get("expire_at") or "-", base, service["id"])
    return send_mail(store, to_addr, subject, body)


def notify_admin_new_order(store, order: dict, user: dict, plan: dict) -> tuple[bool, str]:
    """提醒管理员：有新订单已付款，等着人工开通。"""
    to_addr = _admin_inbox(store)
    if not to_addr:
        return False, "没配置管理员收件邮箱"
    site = _site_name(store)
    base = _site_url(store)
    subject = "【%s】新订单待开通 · %s" % (site, order["order_no"])
    body = (
        "有一笔新订单已经付款，等待人工开通。\\n\\n"
        "订单号：%s\\n"
        "客户：%s（%s）\\n"
        "套餐：%s × %d 个月\\n"
        "金额：¥%s\\n\\n"
        "去后台填 IP 和密码：%s/admin/orders/%s\\n"
    ) % (order["order_no"], user.get("name") or "-", user.get("email") or "-",
         plan.get("name") or "-", core.safe_int(order.get("months"), 1),
         core.money(order.get("total_cents")), base, order["order_no"])
    return send_mail(store, to_addr, subject, body)


'''
if "def notify_order_paid" not in s:
    s = sub(s, anchor, helpers + anchor, "mailer 插入三个通知函数")
save(p, s)
print("OK app/mailer.py")

# ============================================================ 3. views_common.py
p = "app/views_common.py"
s = load(p)
old = (
    'def stat_card(label: str, value: str, hint: str = "", tone: str = "") -> str:\n'
    '    return (f\'<div class="stat {("stat-" + tone) if tone else ""}">\'\n'
    '            f\'<span class="stat-label">{core.esc(label)}</span>\'\n'
    '            f\'<strong class="stat-value">{value}</strong>\'\n'
    '            f\'<span class="stat-hint">{core.esc(hint)}</span></div>\')'
)
new = (
    'def stat_card(label: str, value: str, hint: str = "", tone: str = "", href: str = "") -> str:\n'
    '    cls = "stat" + ((" stat-" + tone) if tone else "")\n'
    '    inner = (f\'<span class="stat-label">{core.esc(label)}</span>\'\n'
    '             f\'<strong class="stat-value">{value}</strong>\'\n'
    '             f\'<span class="stat-hint">{core.esc(hint)}</span>\')\n'
    '    if href:\n'
    '        return f\'<a class="{cls} stat-link" href="{core.esc(href)}">{inner}</a>\'\n'
    '    return f\'<div class="{cls}">{inner}</div>\''
)
s = sub(s, old, new, "stat_card 支持 href")
save(p, s)
print("OK app/views_common.py")
