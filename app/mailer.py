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
