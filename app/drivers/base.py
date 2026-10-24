#!/usr/bin/env python3
"""上游驱动基类与注册表。

一个「上游」= 真正开出云主机的地方：可以是第三方云 API（阿里云/腾讯云/白手起家类分销）、
自建虚拟化（Proxmox VE / Pterodactyl / Virtualizor），也可以只是「人工开通」。

驱动统一契约（全部返回 (ok: bool, msg: str) 或 dict）：
    test(node)                    -> (ok, msg)            连通性自检
    create(plan, order, service)  -> dict                 开通
        {ok, upstream_id, ip, login_user, login_pass, msg}
    power(service, action)        -> (ok, msg)            start|stop|reboot|hardstop
    reinstall(service, os_name)   -> (ok, msg)
    renew(service, months)        -> (ok, msg)
    query(service)                -> dict                 {ok, status, ip, used_traffic_gb, msg}
    destroy(service)              -> (ok, msg)
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from .. import core

UA = "KJCloudHub/1.0"


class BaseDriver:
    driver_id = "base"
    label = "基础驱动"
    description = ""
    supports_create = True
    supports_power = False
    supports_reinstall = False
    # 后台配置表单：key / label / placeholder / type(text|password|textarea)
    fields: list[dict] = []

    def __init__(self, node: dict):
        self.node = node or {}
        self.node_id = core.safe_int(self.node.get("id"))
        self.api_url = (self.node.get("api_url") or "").rstrip("/")
        self.api_key = self.node.get("api_key") or ""
        self.api_secret = self.node.get("api_secret") or ""
        self.extra = self.node.get("extra") if isinstance(self.node.get("extra"), dict) else {}

    # ------------------------------------------------------------ HTTP 工具
    def request(self, method: str, url: str, *, data: dict | None = None, headers: dict | None = None,
                form: bool = False, timeout: int = 20) -> tuple[int, str]:
        hdrs = {"User-Agent": UA}
        if headers:
            hdrs.update(headers)
        body = None
        if data is not None:
            if form:
                body = core.query_string(data).encode("utf-8")
                hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
            else:
                body = json.dumps(data, ensure_ascii=False).encode("utf-8")
                hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, data=body, headers=hdrs, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")
        except urllib.error.URLError as exc:
            return 0, "连接失败: %s" % exc.reason
        except Exception as exc:  # noqa: BLE001
            return 0, "请求异常: %s" % exc

    def json_request(self, method: str, url: str, **kwargs) -> tuple[int, dict | list | None, str]:
        status, text = self.request(method, url, **kwargs)
        try:
            return status, json.loads(text), text
        except (TypeError, ValueError):
            return status, None, text

    # ------------------------------------------------------------ 默认实现
    def test(self) -> tuple[bool, str]:
        return True, "该驱动无需连通性检查"

    def create(self, plan: dict, order: dict, service: dict) -> dict:
        return {"ok": False, "msg": "该驱动不支持自动开通", "ip": "", "upstream_id": ""}

    def power(self, service: dict, action: str) -> tuple[bool, str]:
        return False, "该驱动不支持电源操作"

    def reinstall(self, service: dict, os_name: str) -> tuple[bool, str]:
        return False, "该驱动不支持重装系统"

    def renew(self, service: dict, months: int) -> tuple[bool, str]:
        return True, "无需上游续费"

    def query(self, service: dict) -> dict:
        return {"ok": True, "status": service.get("status") or "active",
                "ip": service.get("ip") or "", "used_traffic_gb": service.get("used_traffic_gb") or 0,
                "msg": ""}

    def destroy(self, service: dict) -> tuple[bool, str]:
        return True, "该驱动无需销毁上游资源"

    # ------------------------------------------------------------ 辅助
    def os_image(self, os_name: str) -> str:
        """把中文系统名映射到上游镜像标识；可在节点 extra.os_map 覆盖。"""
        mapping = {
            "CentOS 7.9": "centos7", "CentOS 8.5": "centos8",
            "Debian 11": "debian11", "Debian 12": "debian12",
            "Ubuntu 20.04": "ubuntu2004", "Ubuntu 22.04": "ubuntu2204", "Ubuntu 24.04": "ubuntu2404",
            "AlmaLinux 9": "almalinux9", "Rocky 9": "rocky9",
            "Windows Server 2019": "win2019", "Windows Server 2022": "win2022",
        }
        override = core.load_json(self.extra.get("os_map"), {})
        if isinstance(override, dict) and os_name in override:
            return str(override[os_name])
        return mapping.get((os_name or "").strip(), "ubuntu2204")


# ---------------------------------------------------------------- 注册表

def _registry() -> dict:
    from . import builtin, clouds, integrations
    drivers = {}
    for module in (builtin, integrations, clouds):
        for obj in vars(module).values():
            if isinstance(obj, type) and issubclass(obj, BaseDriver) and obj is not BaseDriver:
                drivers[obj.driver_id] = obj
    return drivers


def all_drivers() -> dict:
    return _registry()


def driver_choices() -> list[dict]:
    out = []
    for key, cls in _registry().items():
        out.append({"id": key, "label": cls.label, "description": cls.description,
                    "fields": cls.fields, "supports_power": cls.supports_power})
    return sorted(out, key=lambda d: (d["id"] != "manual", d["id"]))


def get_driver(node: dict | None):
    """node 为空或 driver 未知时回落到 manual（人工开通），保证下单永不卡死。"""
    if not node:
        from .builtin import ManualDriver
        return ManualDriver({})
    registry = _registry()
    cls = registry.get(node.get("driver") or "manual")
    if not cls:
        from .builtin import ManualDriver
        return ManualDriver(node)
    return cls(node)