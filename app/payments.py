#!/usr/bin/env python3
"""支付对接：易支付协议（页面跳转 + 服务端查单 + 异步通知验签）。

本机 8004 端口就是自建的 KJ云支付（Pay_Hub）易支付网关，默认已指向它：
    浏览器跳转：settings.epay_url        （公网，一般 https://<IP>:8004）
    服务端查单：settings.epay_api_url    （容器内网，http://pay-hub:8003）
商户号 pid / 密钥 key 在 Pay_Hub 后台「商户」里创建后填入本系统后台。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from . import core

TYPE_LABELS = {"alipay": "支付宝", "wxpay": "微信支付", "qqpay": "QQ 钱包", "unionpay": "云闪付"}


class EpayClient:
    def __init__(self, store):
        self.store = store
        self.base = (store.get("epay_url", "") or "").rstrip("/")
        self.api_base = (store.get("epay_api_url", "") or self.base).rstrip("/")
        self.pid = store.get("epay_pid", "")
        self.key = store.get("epay_key", "")
        # 密钥拼接风格：standard = 末尾 &key=…（彩虹易支付口径）
        #               legacy   = 直接拼密钥（部分自建网关，如本机 Pay_Hub）
        self.sign_style = (store.get("epay_sign_style", "standard") or "standard").strip().lower()
        if self.sign_style not in ("standard", "legacy"):
            self.sign_style = "standard"

    # ------------------------------------------------------------ 是否可用
    @property
    def configured(self) -> bool:
        return bool(self.base and self.pid and self.key)

    def methods(self) -> list[dict]:
        out = []
        for method, label in TYPE_LABELS.items():
            if self.store.get_bool("epay_" + method, method in ("alipay", "wxpay")):
                out.append({"id": method, "label": label})
        return out

    # ------------------------------------------------------------ 下单
    def build_submit(self, order: dict, method: str, notify_url: str, return_url: str) -> str:
        """生成跳转到易支付收银台的完整 URL（GET 提交）。"""
        params = {
            "pid": self.pid,
            "type": method or "alipay",
            "out_trade_no": order["order_no"],
            "notify_url": notify_url,
            "return_url": return_url,
            "name": "云服务器订单 %s" % order["order_no"],
            "money": core.money(order["total_cents"]),
            "device": "pc",
            "sign_type": "MD5",
        }
        params["sign"] = core.epay_sign(params, self.key, style=self.sign_style)
        return "%s/submit.php?%s" % (self.base, core.query_string(params))


    # ------------------------------------------------------------ 验签
    def verify(self, params: dict) -> tuple[bool, str]:
        if not self.key:
            return False, "未配置支付密钥"
        if not core.epay_verify(params, self.key):
            return False, "签名校验失败"
        return True, ""

    # ------------------------------------------------------------ 查单
    def query(self, order_no: str) -> dict | None:
        url = "%s/api.php?act=query&pid=%s&key=%s&out_trade_no=%s" % (
            self.api_base, urllib.parse.quote(self.pid), urllib.parse.quote(self.key),
            urllib.parse.quote(order_no))
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            return None


