#!/usr/bin/env python3
"""虚拟化平台驱动：Proxmox VE / Pterodactyl / Virtualizor。

这三个是自建上游的主流选择：先在自有服务器上装虚拟化平台，再用本驱动自动开通。
"""

from __future__ import annotations

import json
import time
import urllib.parse

from .. import core
from .base import BaseDriver


class ProxmoxDriver(BaseDriver):
    """Proxmox VE 7/8 API。支持 LXC 与 QEMU(KVM) 两种实例。"""

    driver_id = "proxmox"
    label = "Proxmox VE（自建 KVM/LXC）"
    description = "对接 PVE API：下单自动创建容器/虚拟机、电源管理、重装、销毁。"
    supports_create = True
    supports_power = True
    supports_reinstall = True
    fields = [
        {"key": "api_url", "label": "PVE 地址", "placeholder": "https://1.2.3.4:8006"},
        {"key": "api_key", "label": "API Token ID 或用户名", "placeholder": "root@pam 或 user@realm!tokenid"},
        {"key": "api_secret", "label": "Token Secret / 密码", "placeholder": "xxxxxxxx-xxxx-...", "type": "password"},
        {"key": "extra_text", "label": "扩展配置（JSON）", "type": "textarea",
         "placeholder": '{"node":"pve","kind":"lxc","storage":"local-lvm","bridge":"vmbr0","template":"local:vztmpl/ubuntu-22.04-standard_22.04-1_amd64.tar.zst","vmid_start":1000,"verify_tls":false}'},
    ]

    @property
    def kind(self) -> str:
        return str(self.extra.get("kind") or "lxc")

    @property
    def pve_node(self) -> str:
        return str(self.extra.get("node") or "pve")

    def _auth_headers(self) -> dict:
        # 支持两种：API Token（推荐）与 用户名+密码换 ticket
        if "!" in self.api_key:
            return {"Authorization": "PVEAPIToken=%s=%s" % (self.api_key, self.api_secret)}
        ticket = self._ticket()
        if not ticket:
            return {}
        return {"Cookie": "PVEAuthCookie=%s" % ticket, "CSRFPreventionToken": self._csrf}

    def _ticket(self) -> str:
        cached = getattr(self, "_ticket_cache", None)
        if cached and cached[1] > time.time():
            self._csrf = cached[2]
            return cached[0]
        import ssl
        data = urllib.parse.urlencode({"username": self.api_key, "password": self.api_secret}).encode()
        req_url = self.api_url + "/api2/json/access/ticket"
        ctx = None
        if not self.extra.get("verify_tls", False):
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        try:
            import urllib.request
            req = urllib.request.Request(req_url, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(req, timeout=20, context=ctx) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
            ticket = payload["data"]["ticket"]
            self._csrf = payload["data"]["CSRFPreventionToken"]
            self._ticket_cache = (ticket, time.time() + 3600, self._csrf)
            return ticket
        except Exception as exc:  # noqa: BLE001
            self._auth_error = str(exc)
            return ""

    def _api(self, method: str, path: str, data: dict | None = None, timeout: int = 30):
        headers = self._auth_headers()
        if not headers:
            return None, "PVE 认证失败：%s" % getattr(self, "_auth_error", "检查 API Token/用户名密码")
        url = self.api_url + "/api2/json" + path
        import ssl
        import urllib.request
        ctx = None
        if not self.extra.get("verify_tls", False):
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        body = None
        if data:
            body = urllib.parse.urlencode(data).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            if "!" not in self.api_key:
                headers["CSRFPreventionToken"] = getattr(self, "_csrf", "")
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
            return payload.get("data"), ""
        except Exception as exc:  # noqa: BLE001
            return None, "PVE 请求失败：%s" % exc

    def _next_vmid(self) -> int:
        start = core.safe_int(self.extra.get("vmid_start"), 1000)
        base = self.extra.get("vmid_start") or start
        payload, _ = self._api("GET", "/cluster/nextid")
        if payload:
            return core.safe_int(payload)
        return base + core.safe_int(time.time()) % 1000

    def test(self):
        payload, err = self._api("GET", "/nodes")
        if payload is None:
            return False, err
        names = [n.get("node") for n in payload if isinstance(n, dict)]
        return True, "PVE 连通正常，节点：%s" % ", ".join(names)

    def create(self, plan, order, service):
        vmid = self._next_vmid()
        storage = self.extra.get("storage") or "local-lvm"
        password = core.gen_short(14)
        hostname = (order.get("hostname") or service.get("service_no") or "kjvps").lower()[:32]
        if self.kind == "lxc":
            template = self.extra.get("template") or ""
            if not template:
                return {"ok": False, "msg": "未配置 LXC 模板（extra.template）", "upstream_id": "", "ip": ""}
            data = {
                "vmid": vmid, "hostname": hostname, "cores": plan.get("cpu") or 1,
                "memory": plan.get("memory_mb") or 1024, "swap": 512,
                "rootfs": "%s:%s" % (storage, max(4, core.safe_int(plan.get("disk_gb"), 20))),
                "net0": "name=eth0,bridge=%s,ip=dhcp" % (self.extra.get("bridge") or "vmbr0"),
                "ostemplate": template, "password": password,
                "features": str(self.extra.get("features") or "nesting=1"),
                "start": 1, "unprivileged": 1,
            }
            payload, err = self._api("POST", "/nodes/%s/lxc" % self.pve_node, data)
        else:
            data = {
                "vmid": vmid, "name": hostname, "cores": plan.get("cpu") or 1,
                "sockets": 1, "memory": plan.get("memory_mb") or 1024,
                "scsi0": "%s:%s" % (storage, max(10, core.safe_int(plan.get("disk_gb"), 20))),
                "net0": "virtio,bridge=%s" % (self.extra.get("bridge") or "vmbr0"),
                "ide2": "%s:cloudinit" % storage, "cipassword": password, "ciuser": "root",
                "ostype": "l26", "serial0": "socket", "vga": "serial0", "start": 1,
            }
            payload, err = self._api("POST", "/nodes/%s/qemu" % self.pve_node, data)
        if payload is None:
            return {"ok": False, "msg": err, "upstream_id": "", "ip": ""}
        # PVE 建机是异步任务，立即查一次状态；IP 由 DHCP 分配，稍后 sync 补齐
        return {"ok": True, "upstream_id": str(vmid), "ip": "", "login_user": "root",
                "login_pass": password, "msg": "PVE 任务已提交（vmid=%s），IP 稍后自动同步" % vmid}

    def _status_path(self, vmid: str, suffix: str) -> str:
        kind = "lxc" if self.kind == "lxc" else "qemu"
        return "/nodes/%s/%s/%s/%s" % (self.pve_node, kind, vmid, suffix)

    def power(self, service, action):
        vmid = str(service.get("upstream_id") or "")
        if not vmid:
            return False, "实例缺少 upstream_id"
        mapping = {"start": "start", "stop": "shutdown", "reboot": "reboot", "hardstop": "stop"}
        pve_action = mapping.get(action)
        if not pve_action:
            return False, "不支持的操作：%s" % action
        payload, err = self._api("POST", self._status_path(vmid, "status/" + pve_action))
        if payload is None:
            return False, err
        return True, "已执行 %s" % action

    def reinstall(self, service, os_name):
        # PVE 重装 = 销毁重建，这里保守地只返回指引，避免误删
        return False, "PVE 重装需重建实例，请在后台用「重装」流程手动执行（避免误删数据）"

    def query(self, service):
        vmid = str(service.get("upstream_id") or "")
        if not vmid:
            return {"ok": False, "msg": "缺少 upstream_id"}
        payload, err = self._api("GET", self._status_path(vmid, "status/current"))
        if payload is None:
            return {"ok": False, "msg": err, "status": service.get("status") or "", "ip": service.get("ip") or ""}
        raw = str(payload.get("status") or "").lower()
        status = {"running": "active", "stopped": "suspended"}.get(raw, service.get("status") or "active")
        ip = service.get("ip") or ""
        if not ip:
            net, _ = self._api("GET", self._status_path(vmid, "interfaces") if self.kind != "lxc"
                               else self._status_path(vmid, "interfaces"))
            if isinstance(net, list):
                for item in net:
                    if item.get("name") in ("eth0", "net0") and item.get("inet"):
                        ip = str(item["inet"]).split("/")[0]
                        break
        netout = core.safe_float(payload.get("netout"))
        used_gb = round(netout / (1024 ** 3), 2) if netout else 0
        return {"ok": True, "status": status, "ip": ip, "used_traffic_gb": used_gb, "msg": ""}

    def destroy(self, service):
        vmid = str(service.get("upstream_id") or "")
        if not vmid:
            return False, "缺少 upstream_id"
        self._api("POST", self._status_path(vmid, "status/stop"))
        time.sleep(3)
        kind = "lxc" if self.kind == "lxc" else "qemu"
        payload, err = self._api("DELETE", "/nodes/%s/%s/%s" % (self.pve_node, kind, vmid))
        if payload is None:
            return False, err
        return True, "实例已销毁"


class PterodactylDriver(BaseDriver):
    """Pterodactyl 面板 Application API（游戏服/容器服场景，也可卖通用容器）。"""

    driver_id = "pterodactyl"
    label = "Pterodactyl 面板"
    description = "对接翼龙面板 Application API：自动建服、电源、重装、删除。"
    supports_create = True
    supports_power = True
    supports_reinstall = False
    fields = [
        {"key": "api_url", "label": "面板地址", "placeholder": "https://panel.example.com"},
        {"key": "api_key", "label": "Application API Key", "placeholder": "ptla_xxx", "type": "password"},
        {"key": "extra_text", "label": "扩展配置（JSON）", "type": "textarea",
         "placeholder": '{"nest_id":1,"egg_id":1,"docker_image":"ghcr.io/parkervcp/yolks:debian","startup":"","location_ids":[1],"allocation_id":0,"backup_limit":0,"database_limit":0,"memory_overallocate":0,"disk_overallocate":0}'},
    ]

    def _api(self, method: str, path: str, data: dict | None = None):
        headers = {"Authorization": "Bearer " + self.api_key, "Accept": "application/json"}
        return self.json_request(method, self.api_url + "/api/application" + path, data=data, headers=headers)

    def test(self):
        status, payload, text = self._api("GET", "/nodes")
        if status != 200 or not payload:
            return False, "面板认证/连通失败（HTTP %s）：%s" % (status, text[:200])
        nodes = payload.get("data") or []
        return True, "面板连通正常，节点数 %d" % len(nodes)

    def create(self, plan, order, service):
        alloc = core.safe_int(self.extra.get("allocation_id"))
        if not alloc:
            return {"ok": False, "msg": "未配置 allocation_id（面板里先建好可用端口分配）", "upstream_id": "", "ip": ""}
        user_id = core.safe_int(self.extra.get("user_id"), 1)
        body = {
            "name": (order.get("hostname") or service.get("service_no") or "kj-server")[:40],
            "user": user_id,
            "egg": core.safe_int(self.extra.get("egg_id"), 1),
            "docker_image": self.extra.get("docker_image") or "ghcr.io/parkervcp/yolks:debian",
            "startup": self.extra.get("startup") or "",
            "environment": core.load_json(self.extra.get("environment"), {}) or {},
            "limits": {"memory": plan.get("memory_mb") or 1024, "swap": 0,
                       "disk": max(1024, core.safe_int(plan.get("disk_gb"), 10) * 1024),
                       "cpu": max(1, core.safe_int(plan.get("cpu"), 1)) * 100, "io": 500, "threads": None},
            "feature_limits": {"databases": 0, "allocations": 1, "backups": core.safe_int(self.extra.get("backup_limit"), 0)},
            "allocation": {"default": alloc},
            "deploy": {"locations": self.extra.get("location_ids") or [1],
                       "dedicated_ip": False, "port_range": []},
            "start_on_completion": True,
        }
        status, payload, text = self._api("POST", "/servers", body)
        if status not in (200, 201) or not payload:
            return {"ok": False, "msg": "建服失败（HTTP %s）：%s" % (status, text[:300]), "upstream_id": "", "ip": ""}
        attrs = (payload.get("attributes") or {})
        sid = str(attrs.get("id") or "")
        conn = attrs.get("relationships", {}).get("allocations", {}).get("data") or []
        ip = ""
        if conn:
            ip = (conn[0].get("attributes") or {}).get("ip") or ""
        return {"ok": True, "upstream_id": sid, "ip": ip, "login_user": "panel",
                "login_pass": "", "msg": "面板已创建服务器 #%s" % sid}

    def power(self, service, action):
        sid = service.get("upstream_id") or ""
        if not sid:
            return False, "缺少 upstream_id"
        mapping = {"start": "start", "stop": "stop", "reboot": "restart", "hardstop": "kill"}
        signal = mapping.get(action)
        if not signal:
            return False, "不支持的操作"
        status, payload, text = self._api("POST", "/servers/%s/power" % sid, {"signal": signal})
        if status not in (200, 204):
            return False, "操作失败（HTTP %s）：%s" % (status, text[:200])
        return True, "已执行 %s" % action

    def query(self, service):
        sid = service.get("upstream_id") or ""
        status, payload, text = self._api("GET", "/servers/%s" % sid)
        if status != 200 or not payload:
            return {"ok": False, "msg": "查询失败", "status": service.get("status") or "", "ip": service.get("ip") or ""}
        attrs = payload.get("attributes") or {}
        state = str(((attrs.get("container") or {}).get("status")) or "").lower()
        return {"ok": True, "status": "active" if state in ("running", "") else "suspended",
                "ip": service.get("ip") or "", "used_traffic_gb": 0, "msg": ""}

    def destroy(self, service):
        sid = service.get("upstream_id") or ""
        status, payload, text = self._api("DELETE", "/servers/%s" % sid)
        if status not in (200, 204):
            return False, "删除失败（HTTP %s）：%s" % (status, text[:200])
        return True, "面板服务器已删除"


class VirtualizorDriver(BaseDriver):
    """Virtualizor 主控 API（KVM/OpenVZ VPS 销售常见）。"""

    driver_id = "virtualizor"
    label = "Virtualizor 主控"
    description = "对接 Virtualizor Admin API：创建 VPS、电源、重装、销毁。"
    supports_create = True
    supports_power = True
    supports_reinstall = True
    fields = [
        {"key": "api_url", "label": "主控地址", "placeholder": "https://master.example.com:4085"},
        {"key": "api_key", "label": "API Key", "placeholder": "admin api key", "type": "password"},
        {"key": "api_secret", "label": "API Pass", "placeholder": "admin api pass", "type": "password"},
        {"key": "extra_text", "label": "扩展配置（JSON）", "type": "textarea",
         "placeholder": '{"serid":1,"plid":1,"osid":7,"ips":["1.2.3.4"],"vps_serid":0}'},
    ]

    def _api(self, params: dict):
        params = dict(params)
        params.update({"api": "json", "apikey": self.api_key, "apipass": self.api_secret})
        status, text = self.request("POST", self.api_url + "/index.php", data=params, form=True, timeout=60)
        try:
            return json.loads(text), ""
        except (TypeError, ValueError):
            return None, "Virtualizor 响应异常（HTTP %s）：%s" % (status, text[:200])

    def test(self):
        payload, err = self._api({"act": "servers"})
        if payload is None:
            return False, err
        if str(payload.get("done", {})).lower() == "false" or payload.get("error"):
            return False, "主控返回失败：%s" % str(payload)[:200]
        return True, "主控连通正常"

    def _vps_params(self, plan, order, service) -> dict:
        return {
            "act": "addvs", "node_select": core.safe_int(self.extra.get("serid"), 1),
            "plid": core.safe_int(self.extra.get("plid"), 1),
            "osid": core.safe_int(self.extra.get("osid"), 7),
            "space": core.safe_int(plan.get("disk_gb"), 20),
            "ram": core.safe_int(plan.get("memory_mb"), 1024),
            "cores": core.safe_int(plan.get("cpu"), 1),
            "bandwidth": core.safe_int(plan.get("traffic_gb"), 1000),
            "ips": ",".join(self.extra.get("ips") or []),
            "hostname": (order.get("hostname") or service.get("service_no") or "kjvps"),
            "password": core.gen_short(14),
        }

    def create(self, plan, order, service):
        params = self._vps_params(plan, order, service)
        payload, err = self._api(params)
        if payload is None:
            return {"ok": False, "msg": err, "upstream_id": "", "ip": ""}
        if str(payload.get("done", "")).lower() == "false" or payload.get("error"):
            return {"ok": False, "msg": "Virtualizor 建机失败：%s" % str(payload.get("msg") or payload)[:200],
                    "upstream_id": "", "ip": ""}
        vpsid = ""
        for key in ("vpsid", "vsid", "id"):
            if payload.get(key):
                vpsid = str(payload[key])
                break
        ips = self.extra.get("ips") or []
        return {"ok": True, "upstream_id": vpsid, "ip": ips[0] if ips else "",
                "login_user": "root", "login_pass": params["password"], "msg": "Virtualizor 建机成功"}

    def power(self, service, action):
        mapping = {"start": "start", "stop": "stop", "reboot": "restart", "hardstop": "poweroff"}
        act = mapping.get(action)
        if not act:
            return False, "不支持的操作"
        payload, err = self._api({"act": act, "vpsid": service.get("upstream_id") or ""})
        if payload is None:
            return False, err
        return True, "已执行 %s" % action

    def reinstall(self, service, os_name):
        payload, err = self._api({"act": "rebuild", "vpsid": service.get("upstream_id") or "",
                                  "osid": core.safe_int(self.extra.get("osid"), 7)})
        if payload is None:
            return False, err
        return True, "重装已提交"

    def query(self, service):
        payload, err = self._api({"act": "vps", "vpsid": service.get("upstream_id") or ""})
        if payload is None:
            return {"ok": False, "msg": err}
        info = payload.get("info") or {}
        raw = str((info.get("status") or "")).lower()
        return {"ok": True, "status": "active" if "on" in raw else "suspended",
                "ip": service.get("ip") or "", "used_traffic_gb": 0, "msg": ""}

    def destroy(self, service):
        payload, err = self._api({"act": "delete", "vpsid": service.get("upstream_id") or ""})
        if payload is None:
            return False, err
        return True, "VPS 已删除"