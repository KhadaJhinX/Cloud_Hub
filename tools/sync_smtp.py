# -*- coding: utf-8 -*-
"""把 Pay_Hub（KJ云支付）里的 SMTP 配置一次性导入本站。

本站与 8004 的邮件配置各自独立保存，互不影响。这个脚本只是「导入助手」：
当两个站想用同一个发信邮箱时，省得两边各填一遍。导入后本站仍可单独修改，
再跑本脚本会用 8004 的值覆盖回来。

用法：
    python3 tools/sync_smtp.py            # 同步
    python3 tools/sync_smtp.py --dry-run  # 只看会改成什么，不写库
    python3 tools/sync_smtp.py --test     # 同步后发一封测试信到 smtp_user

路径可用环境变量覆盖：
    PAY_DB    默认 /root/Pay_Hub/data/pay_hub.db
    CLOUD_DB  默认 /root/Cloud_Hub/data/cloud_hub.db
"""
from __future__ import annotations

import os
import sqlite3
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.environ.get("CLOUD_ROOT") or os.path.dirname(_HERE)
if not os.path.isdir(os.path.join(_ROOT, "app")):
    _ROOT = "/app"  # 容器内
sys.path.insert(0, _ROOT)

from app import mailer  # noqa: E402
from app.store import Store  # noqa: E402

PAY_DB = os.environ.get("PAY_DB", "/root/Pay_Hub/data/pay_hub.db")
CLOUD_DB = os.environ.get("CLOUD_DB", "/root/Cloud_Hub/data/cloud_hub.db")


def read_pay_smtp() -> dict:
    """只读打开 Pay_Hub 库，取 smtp_* 配置。"""
    if not os.path.exists(PAY_DB):
        raise SystemExit("找不到 Pay_Hub 数据库：%s（可用 PAY_DB 指定）" % PAY_DB)
    con = sqlite3.connect("file:%s?mode=ro" % PAY_DB, uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(
            "SELECT key, value FROM settings WHERE key LIKE 'smtp_%'").fetchall()
    finally:
        con.close()
    data = {}
    for row in rows:
        data[row["key"]] = (row["value"] or "").strip()
    return data


def norm_ssl(value: str) -> str:
    """Pay_Hub 的 smtp_ssl 可能是 ssl / starttls / 1 / 0，本站只认 1 和 0。"""
    text = (value or "").strip().lower()
    return "0" if text in ("0", "false", "no", "off", "starttls", "tls", "") else "1"


def main() -> int:
    dry = "--dry-run" in sys.argv
    want_test = "--test" in sys.argv

    pay = read_pay_smtp()
    if not pay.get("smtp_host") or not pay.get("smtp_user"):
        raise SystemExit("Pay_Hub 里还没配 SMTP（smtp_host / smtp_user 为空），先去 8004 后台填好")

    target = {
        "smtp_enabled": "1" if (pay.get("smtp_enabled") or "1") in ("1", "true", "on") else "0",
        "smtp_host": pay.get("smtp_host", ""),
        "smtp_port": pay.get("smtp_port") or "465",
        "smtp_ssl": norm_ssl(pay.get("smtp_ssl", "1")),
        "smtp_user": pay.get("smtp_user", ""),
        "smtp_pass": pay.get("smtp_pass", ""),
        # 发件地址用发信账号本身；显示名由 site_name 决定
        "smtp_from": pay.get("smtp_user", ""),
    }

    print("=== 从 Pay_Hub 读到的配置 ===")
    for key in ("smtp_enabled", "smtp_host", "smtp_port", "smtp_ssl", "smtp_user"):
        print("  %-14s = %s" % (key, target[key]))
    print("  %-14s = %s" % ("smtp_pass", "(已设置，%d 位)" % len(target["smtp_pass"])))
    print("  %-14s = %s" % ("smtp_from", target["smtp_from"]))

    if dry:
        print("\n[dry-run] 不写库")
        return 0

    store = Store(CLOUD_DB)
    store.init_db()
    store.set_many(target)
    print("\n=== 已写入 Cloud_Hub ===")
    for key in target:
        value = store.get(key) or ""
        shown = "(长度 %d)" % len(value) if key == "smtp_pass" else value
        print("  %-14s = %s" % (key, shown))
    print("  configured() = %s" % mailer.configured(store))

    if want_test:
        to_addr = store.get("smtp_user") or ""
        print("\n=== 发测试信到 %s ===" % to_addr)
        ok, msg = mailer.send_mail(
            store, to_addr, "KJ云主机 · 邮件配置测试",
            "这封邮件来自 KJ云主机（%s）。\n\n"
            "能收到说明 SMTP 已配好，客户在「忘记密码」提交后会直接收到重置邮件。\n"
            "配置与 KJ云支付（8004）同一套。\n" % (store.get("site_url") or ""))
        print("  结果：%s（%s）" % ("成功" if ok else "失败", msg))
        return 0 if ok else 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
