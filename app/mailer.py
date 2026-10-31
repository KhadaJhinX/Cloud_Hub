# -*- coding: utf-8 -*-
"""邮件发送（仅标准库 smtplib）。站点未配置 SMTP 时返回失败，不影响主流程。"""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from . import core


def configured(store) -> bool:
    if not store.get_bool("smtp_enabled"):
        return False
    return bool((store.get("smtp_host") or "").strip()) and bool((store.get("smtp_user") or "").strip())


def _site_name(store) -> str:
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
        "%s 你好：\n\n"
        "我们已经收到你的付款，订单已进入开通流程。\n\n"
        "订单号：%s\n"
        "套餐：%s\n"
        "金额：¥%s\n\n"
        "开通完成后你会再收到一封「你的云主机已开通」的邮件，里面有 IP、登录账号和初始密码。\n"
        "一般 10 分钟内完成；超过 2 小时还没收到，请提交工单催一下。\n\n"
        "订单详情：%s/order/%s\n\n"
        "如果这笔付款不是你本人操作，请立刻联系我们。\n"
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
        "%s 你好：\n\n"
        "你的云主机已经开通，可以直接登录使用了。\n\n"
        "实例编号：%s\n"
        "公网 IP：%s\n"
        "登录用户：%s\n"
        "初始密码：%s\n"
        "到期时间：%s\n\n"
        "管理地址：%s/user/services/%s\n\n"
        "安全提醒：首次登录后请立刻改密码，并删掉这封邮件。\n"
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
        "有一笔新订单已经付款，等待人工开通。\n\n"
        "订单号：%s\n"
        "客户：%s（%s）\n"
        "套餐：%s × %d 个月\n"
        "金额：¥%s\n\n"
        "去后台填 IP 和密码：%s/admin/orders/%s\n"
    ) % (order["order_no"], user.get("name") or "-", user.get("email") or "-",
         plan.get("name") or "-", core.safe_int(order.get("months"), 1),
         core.money(order.get("total_cents")), base, order["order_no"])
    return send_mail(store, to_addr, subject, body)


def send_mail(store, to_addr: str, subject: str, body: str) -> tuple[bool, str]:
    """返回 (是否成功, 说明)。任何异常都收敛成失败，不抛出。"""
    if not configured(store):
        return False, "站点未配置邮件服务"
    if not core.is_email(to_addr):
        return False, "收件地址不是合法邮箱"

    host = (store.get("smtp_host") or "").strip()
    port = core.safe_int(store.get("smtp_port"), 465)
    user = (store.get("smtp_user") or "").strip()
    password = store.get("smtp_pass") or ""
    sender = (store.get("smtp_from") or user).strip()
    site = store.get("site_name") or "KJ云主机"
    use_ssl = store.get_bool("smtp_ssl")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((site, sender))
    msg["To"] = to_addr
    msg.set_content(body)

    try:
        if use_ssl:
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(host, port, timeout=15, context=ctx) as smtp:
                smtp.login(user, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as smtp:
                smtp.ehlo()
                try:
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                except smtplib.SMTPException:
                    pass
                smtp.login(user, password)
                smtp.send_message(msg)
        core.log("邮件已发送 -> %s（%s）" % (to_addr, subject))
        return True, "已发送"
    except Exception as exc:  # noqa: BLE001
        core.log("邮件发送失败 -> %s：%s" % (to_addr, exc), "warn")
        return False, "发送失败：%s" % exc
