#!/usr/bin/env python3
"""内置驱动：手动开通 / 通用 HTTP 上游。

`generic_http` 是万能适配器：把上游的 create/power/reinstall/query 映射成可配置的
URL + HTTP 方法 + 请求字段模板 + 响应字段路径，不写代码就能接一家新的云厂商。
适用于「白手起家(0168.cn)」「魔方云」「Zkeys」这类提供 REST/JSON 接口的分销上游。
"""

from __future__ import annotations

import json
import re

from .. import core
from .base import BaseDriver


class ManualDriver(BaseDriver):
    """人工开通：下单后进入「待开通」，管理员在后台填 IP/账号密码即成。"""

    driver_id = "manual"
    label = "人工开通（默认）"
    description = "无自动上游时使用：付款后订单进入待开通队列，管理员手动填机器信息。"
    supports_create = True
    supports_power = False
    supports_reinstall = False
    fields = [
        {"key": "api_url", "label": "面板地址（可选，仅备注）", "placeholder": "https://panel.example.com"},
        {"key": "extra_text", "label": "备注 / 开通说明", "placeholder": '{"note":"香港机房，开工单找 @运维"}', "type": "textarea"},
    ]

    def test(self):
        return True, "人工开通模式：无需上游 API，订单由管理员手动处理"

    def create(self, plan, order, service):
        return {
            "ok": True,
            "upstream_id": "MANUAL-%s" % service.get("service_no", ""),
            "ip": "",
            "login_user": "root",
            "login_pass": core.gen_short(12),
            "msg": "已进入人工开通队列",
        }


class GenericHTTPDriver(BaseDriver):
    """通用 HTTP 上游：全部靠 extra 里的 JSON 模板配置，改配置即接新上游。"""

    driver_id = "generic_http"
    label = "通用 HTTP 上游（自定义 API）"
    description = ("通过可配置的 URL/方法/参数模板对接任意 REST 上游；支持 {var} 变量替换与响应字段路径提取。"
                   "适配白手起家、魔方云、Zkeys 等 JSON 接口。")
    supports_create = True
    supports_power = True
    supports_reinstall = True
    fields = [
        {"key": "api_url", "label": "API 根地址", "placeholder": "https://api.example.com"},
        {"key": "api_key", "label": "API Key / 账号", "placeholder": "your-key"},
        {"key": "api_secret", "label": "API Secret / 密钥", "placeholder": "your-secret", "type": "password"},
        {"key": "extra_text", "label": "接口模板（JSON）", "type": "textarea",
         "placeholder": '{"auth":"header","auth_header":"X-API-KEY","create":{"path":"/v1/instances","method":"POST",'
                        '"body":{"cpu":"{cpu}","ram":"{memory_mb}","disk":"{disk_gb}","image":"{image}",'
                        '"region":"{region}","label":"{hostname}"},"pick":{"id":"data.id","ip":"data.ip"}},'
                        '"power":{"path":"/v1/instances/{upstream_id}/power","method":"POST","body":{"action":"{action}"}},'
                        '"query":{"path":"/v1/instances/{upstream_id}","method":"GET","pick":{"status":"data.status","ip":"data.ip"}},'
                        '"destroy":{"path":"/v1/instances/{upstream_id}","method":"DELETE"}}'},
    ]

    # -------------------------------------------------------- 模板渲染
    def _tpl(self, value, ctx: dict):
        if isinstance(value, str):
            def repl(match):
                key = match.group(1)
                return str(ctx.get(key, ""))
            rendered = re.sub(r"\{([a-z_0-9]+)\}", repl, value)
            return rendered
        if isinstance(value, dict):
            return {k: self._tpl(v, ctx) for k, v in value.items()}
        if isinstance(value, list):
            return [self._tpl(v, ctx) for v in value]
        return value

    def _pick(self, payload, path: str):
        if not path:
            return None
        cur = payload
        for part in str(path).split("."):
            if part == "":
                continue
            if isinstance(cur, dict):
                cur = cur.get(part)
            elif isinstance(cur, list) and part.isdigit():
                idx = int(part)
                cur = cur[idx] if idx < len(cur) else None
            else:
                return None
        return cur

    def _headers(self) -> dict:
        style = str(self.extra.get("auth") or "header")
        header_name = str(self.extra.get("auth_header") or "X-API-KEY")
        if style == "bearer":
            return {"Authorization": "Bearer %s" % self.api_key}
        if style == "query":
            return {}
        if style == "basic":
            import base64
            raw = "%s:%s" % (self.api_key, self.api_secret)
            return {"Authorization": "Basic " + base64.b64encode(raw.encode()).decode()}
        return {header_name: self.api_key} if self.api_key else {}

    def _call(self, action: str, ctx: dict, *, form: bool = False):
        conf = self.extra.get(action)
        if not isinstance(conf, dict) or not conf.get("path"):
            return None, "%s 接口未配置" % action
        path = self._tpl(conf.get("path"), ctx)
        url = path if path.startswith("http") else self.api_url + ("" if path.startswith("/") else "/") + path
        method = str(conf.get("method") or ("POST" if action != "query" else "GET")).upper()
        body = self._tpl(conf.get("body"), ctx) if conf.get("body") else None
        query = self._tpl(conf.get("query_params"), ctx) if conf.get("query_params") else None
        headers = self._headers()
        if query and isinstance(query, dict):
            sep = "&" if "?" in url else "?"
            url += sep + core.query_string(query)
        if action == "query" and method == "GET":
            body = None
        status, payload, text = self.json_request(method, url, data=body, headers=headers, form=form)
        if status == 0:
            return None, text
        if payload is None:
            return None, "响应非 JSON（HTTP %s）：%s" % (status, text[:200])
        ok_flag = conf.get("ok_path")
        if ok_flag:
            flag = self._pick(payload, ok_flag)
            if flag in (False, 0, "0", "false", "error"):
                err = self._pick(payload, conf.get("error_path") or "message") or "上游返回失败"
                return None, str(err)
        return payload, ""

    # -------------------------------------------------------- 契约实现
    def test(self):
        conf = self.extra.get("test")
        if not isinstance(conf, dict) or not conf.get("path"):
            return True, "未配置 test 接口，跳过连通性检查（保存后首次开通时验证）"
        payload, err = self._call("test", {"api_key": self.api_key})
        if payload is None:
            return False, err
        return True, "连通正常"

    def create(self, plan, order, service):
        ctx = {
            "cpu": plan.get("cpu"), "memory_mb": plan.get("memory_mb"), "disk_gb": plan.get("disk_gb"),
            "bandwidth_mbps": plan.get("bandwidth_mbps"), "traffic_gb": plan.get("traffic_gb"),
            "region": plan.get("region") or self.node.get("region") or "",
            "image": self.os_image(order.get("os_name") or ""),
            "os": order.get("os_name") or "",
            "hostname": order.get("hostname") or service.get("service_no"),
            "service_no": service.get("service_no"), "order_no": order.get("order_no"),
            "template_id": plan.get("template_id") or "",
        }
        payload, err = self._call("create", ctx)
        if payload is None:
            return {"ok": False, "msg": err, "upstream_id": "", "ip": ""}
        conf = self.extra.get("create") or {}
        pick = conf.get("pick") or {}
        upstream_id = self._pick(payload, pick.get("id") or "data.id")
        ip = self._pick(payload, pick.get("ip") or "data.ip") or ""
        user = self._pick(payload, pick.get("user") or "") or "root"
        password = self._pick(payload, pick.get("password") or "") or core.gen_short(12)
        return {"ok": True, "upstream_id": str(upstream_id or ""), "ip": str(ip),
                "login_user": str(user), "login_pass": str(password), "msg": "上游开通成功"}

    def power(self, service, action):
        ctx = {"upstream_id": service.get("upstream_id") or "", "action": action,
               "service_no": service.get("service_no")}
        payload, err = self._call("power", ctx)
        if payload is None:
            return False, err
        return True, "指令已下发"

    def reinstall(self, service, os_name):
        ctx = {"upstream_id": service.get("upstream_id") or "", "image": self.os_image(os_name),
               "os": os_name, "service_no": service.get("service_no")}
        payload, err = self._call("reinstall", ctx)
        if payload is None:
            return False, err
        return True, "重装已提交"

    def query(self, service):
        ctx = {"upstream_id": service.get("upstream_id") or "", "service_no": service.get("service_no")}
        payload, err = self._call("query", ctx)
        if payload is None:
            return {"ok": False, "msg": err, "status": service.get("status") or "", "ip": service.get("ip") or ""}
        conf = self.extra.get("query") or {}
        pick = conf.get("pick") or {}
        status_raw = str(self._pick(payload, pick.get("status") or "data.status") or "").lower()
        status_map = {"running": "active", "active": "active", "on": "active", "started": "active",
                      "stopped": "suspended", "off": "suspended", "suspended": "suspended",
                      "error": "failed", "failed": "failed"}
        return {
            "ok": True,
            "status": status_map.get(status_raw, service.get("status") or "active"),
            "ip": str(self._pick(payload, pick.get("ip") or "data.ip") or service.get("ip") or ""),
            "used_traffic_gb": core.safe_float(self._pick(payload, pick.get("traffic") or "")),
            "msg": "",
        }

    def destroy(self, service):
        ctx = {"upstream_id": service.get("upstream_id") or "", "service_no": service.get("service_no")}
        payload, err = self._call("destroy", ctx)
        if payload is None:
            return False, err
        return True, "上游资源已释放"