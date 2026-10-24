#!/usr/bin/env python3
"""云厂商驱动：阿里云 ECS / 腾讯云 CVM / 分销型上游（白手起家 0168 等）。

阿里云与腾讯云走官方 OpenAPI，用你的 AccessKey 直接在自己的账号下开机器转售；
`baishouqijia` 是分销型上游的预设模板，接口路径/字段在后台「上游节点」里可改。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import urllib.parse
import uuid

from .. import core
from .base import BaseDriver


class AliyunECSDriver(BaseDriver):
    """阿里云 ECS OpenAPI（RPC 风格，HMAC-SHA1 签名）。"""

    driver_id = "aliyun"
    label = "阿里云 ECS"
    description = "用阿里云 AccessKey 直接开通/管理 ECS 实例，按量或包年包月均可。"
    supports_create = True
    supports_power = True
    supports_reinstall = True
    fields = [
        {"key": "api_url", "label": "接入点", "placeholder": "https://ecs.cn-hongkong.aliyuncs.com"},
        {"key": "api_key", "label": "AccessKeyId", "placeholder": "LTAI..."},
        {"key": "api_secret", "label": "AccessKeySecret", "placeholder": "...", "type": "password"},
        {"key": "extra_text", "label": "扩展配置（JSON）", "type": "textarea",
         "placeholder": '{"region_id":"cn-hongkong","zone_id":"cn-hongkong-c","image_id":"ubuntu_22_04_x64_20G_alibase_2024*","instance_type":"ecs.e-c1m2.large","security_group_id":"sg-xxx","vswitch_id":"vsw-xxx","internet_max_bandwidth_out":5,"charge_type":"PrePaid","period":1,"system_disk_category":"cloud_essd","spot_strategy":"NoSpot"}'},
    ]

    @staticmethod
    def _pe(value: str) -> str:
        return urllib.parse.quote(str(value), safe="~")

    def _sign(self, params: dict) -> str:
        items = sorted(params.items())
        canonical = "&".join("%s=%s" % (self._pe(k), self._pe(v)) for k, v in items)
        string_to_sign = "GET&%2F&" + self._pe(canonical)
        key = (self.api_secret + "&").encode()
        digest = hmac.new(key, string_to_sign.encode(), hashlib.sha1).digest()
        return base64.b64encode(digest).decode()

    def _api(self, action: str, biz: dict | None = None, version: str = "2014-05-26"):
        params = {
            "Action": action, "Format": "JSON", "Version": version,
            "AccessKeyId": self.api_key, "SignatureMethod": "HMAC-SHA1",
            "SignatureVersion": "1.0", "SignatureNonce": uuid.uuid4().hex,
            "Timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        for k, v in (biz or {}).items():
            if v is not None and v != "":
                params[k] = v
        params["Signature"] = self._sign(params)
        url = (self.api_url or "https://ecs.cn-hongkong.aliyuncs.com") + "/?" + core.query_string(params)
        status, text = self.request("GET", url, timeout=30)
        try:
            payload = json.loads(text)
        except (TypeError, ValueError):
            return None, "阿里云响应异常（HTTP %s）：%s" % (status, text[:200])
        if payload.get("Code") and payload.get("Message"):
            return None, "%s: %s" % (payload.get("Code"), payload.get("Message"))
        return payload, ""

    def test(self):
        payload, err = self._api("DescribeRegions")
        if payload is None:
            return False, err
        regions = payload.get("Regions", {}).get("Region") or []
        return True, "阿里云连通正常，可用地域 %d 个" % len(regions)

    def create(self, plan, order, service):
        image = self.extra.get("image_id") or "ubuntu_22_04_x64_20G_alibase_2024*"
        biz = {
            "RegionId": self.extra.get("region_id") or "cn-hongkong",
            "ZoneId": self.extra.get("zone_id") or "",
            "ImageId": image,
            "InstanceType": self.extra.get("instance_type") or "ecs.e-c1m2.large",
            "SecurityGroupId": self.extra.get("security_group_id") or "",
            "VSwitchId": self.extra.get("vswitch_id") or "",
            "InstanceName": (order.get("hostname") or service.get("service_no") or "kj-ecs")[:60],
            "InternetMaxBandwidthOut": core.safe_int(self.extra.get("internet_max_bandwidth_out"),
                                                    core.safe_int(plan.get("bandwidth_mbps"), 5)),
            "InternetChargeType": "PayByTraffic",
            "SystemDisk.Category": self.extra.get("system_disk_category") or "cloud_essd",
            "SystemDisk.Size": max(20, core.safe_int(plan.get("disk_gb"), 40)),
            "InstanceChargeType": self.extra.get("charge_type") or "PrePaid",
            "Period": core.safe_int(self.extra.get("period"), 1),
            "Amount": 1,
            "Password": core.gen_short(14) + "aA1!",
        }
        biz = {k: v for k, v in biz.items() if v not in ("", None)}
        payload, err = self._api("RunInstances", biz)
        if payload is None:
            return {"ok": False, "msg": err, "upstream_id": "", "ip": ""}
        ids = payload.get("InstanceIdSets", {}).get("InstanceIdSet") or []
        iid = ids[0] if ids else ""
        return {"ok": True, "upstream_id": iid, "ip": "", "login_user": "root",
                "login_pass": biz.get("Password", ""), "msg": "ECS 已创建：%s（IP 约 30 秒后可在实例详情查看）" % iid}

    def power(self, service, action):
        mapping = {"start": "StartInstance", "stop": "StopInstance", "reboot": "RebootInstance", "hardstop": "StopInstance"}
        act = mapping.get(action)
        if not act:
            return False, "不支持的操作"
        biz = {"InstanceId": service.get("upstream_id") or "",
               "RegionId": self.extra.get("region_id") or "cn-hongkong"}
        if action == "hardstop":
            biz["ForceStop"] = "true"
        payload, err = self._api(act, biz)
        if payload is None:
            return False, err
        return True, "已执行 %s" % action

    def reinstall(self, service, os_name):
        image = self.extra.get("image_id") or "ubuntu_22_04_x64_20G_alibase_2024*"
        password = core.gen_short(14) + "aA1!"
        payload, err = self._api("ReplaceSystemDisk", {
            "InstanceId": service.get("upstream_id") or "", "ImageId": image, "Password": password,
        })
        if payload is None:
            return False, err
        return True, "系统盘已重置，新密码：%s" % password

    def query(self, service):
        payload, err = self._api("DescribeInstances", {
            "InstanceIds": json.dumps([service.get("upstream_id") or ""]),
            "RegionId": self.extra.get("region_id") or "cn-hongkong",
        })
        if payload is None:
            return {"ok": False, "msg": err}
        items = payload.get("Instances", {}).get("Instance") or []
        if not items:
            return {"ok": False, "msg": "实例不存在"}
        inst = items[0]
        status = str(inst.get("Status") or "").lower()
        ip = ""
        public = (inst.get("PublicIpAddress") or {}).get("IpAddress") or []
        if public:
            ip = public[0]
        eip = (inst.get("EipAddress") or {}).get("IpAddress")
        ip = ip or eip or ""
        return {"ok": True, "status": "active" if status in ("running", "") else "suspended",
                "ip": ip, "used_traffic_gb": 0, "msg": ""}

    def destroy(self, service):
        self._api("StopInstance", {"InstanceId": service.get("upstream_id") or "",
                                   "RegionId": self.extra.get("region_id") or "cn-hongkong",
                                   "ForceStop": "true"})
        payload, err = self._api("DeleteInstance", {"InstanceId": service.get("upstream_id") or "",
                                                    "RegionId": self.extra.get("region_id") or "cn-hongkong"})
        if payload is None:
            return False, err
        return True, "ECS 已释放"


class TencentCVMDriver(BaseDriver):
    """腾讯云 CVM（TC3-HMAC-SHA256 签名）。"""

    driver_id = "tencent"
    label = "腾讯云 CVM"
    description = "用腾讯云 SecretId/SecretKey 开通和管理云服务器 CVM。"
    supports_create = True
    supports_power = True
    supports_reinstall = True
    fields = [
        {"key": "api_url", "label": "接入点", "placeholder": "https://cvm.tencentcloudapi.com"},
        {"key": "api_key", "label": "SecretId", "placeholder": "AKID..."},
        {"key": "api_secret", "label": "SecretKey", "placeholder": "...", "type": "password"},
        {"key": "extra_text", "label": "扩展配置（JSON）", "type": "textarea",
         "placeholder": '{"region":"ap-hongkong","zone":"ap-hongkong-2","image_id":"img-xxx","instance_type":"S5.MEDIUM4","security_group_id":"sg-xxx","vpc_id":"vpc-xxx","subnet_id":"subnet-xxx","internet_max_bandwidth_out":5}'},
    ]

    def _api(self, action: str, body: dict, service: str = "cvm", version: str = "2017-03-12"):
        host = (self.api_url or "https://cvm.tencentcloudapi.com").replace("https://", "").replace("http://", "")
        endpoint = host or "cvm.tencentcloudapi.com"
        region = self.extra.get("region") or "ap-hongkong"
        payload = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
        ts = int(time.time())
        date = time.strftime("%Y-%m-%d", time.gmtime(ts))
        content_type = "application/json; charset=utf-8"
        canonical_headers = "content-type:%s\nhost:%s\nx-tc-action:%s\n" % (content_type, endpoint, action.lower())
        signed_headers = "content-type;host;x-tc-action"
        hashed = hashlib.sha256(payload.encode()).hexdigest()
        canonical_request = "\n".join(["POST", "/", "", canonical_headers, signed_headers, hashed])
        credential_scope = "%s/%s/tc3_request" % (date, service)
        string_to_sign = "\n".join([
            "TC3-HMAC-SHA256", str(ts), credential_scope,
            hashlib.sha256(canonical_request.encode()).hexdigest(),
        ])

        def _hmac(key: bytes, msg: str) -> bytes:
            return hmac.new(key, msg.encode(), hashlib.sha256).digest()

        secret_date = _hmac(("TC3" + self.api_secret).encode(), date)
        secret_service = _hmac(secret_date, service)
        secret_signing = _hmac(secret_service, "tc3_request")
        signature = hmac.new(secret_signing, string_to_sign.encode(), hashlib.sha256).hexdigest()
        authorization = ("TC3-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s"
                         % (self.api_key, credential_scope, signed_headers, signature))
        headers = {
            "Authorization": authorization, "Content-Type": content_type,
            "Host": endpoint, "X-TC-Action": action, "X-TC-Timestamp": str(ts),
            "X-TC-Version": version, "X-TC-Region": region,
        }
        status, text = self.request("POST", "https://" + endpoint, data=None, headers=headers, timeout=30)
        # request() 会把 data=None 当无 body，这里手工补 body
        import urllib.request
        req = urllib.request.Request("https://" + endpoint, data=payload.encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            return None, "腾讯云请求失败：%s" % exc
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return None, "腾讯云响应异常：%s" % raw[:200]
        resp = data.get("Response") or {}
        if resp.get("Error"):
            return None, "%s: %s" % (resp["Error"].get("Code"), resp["Error"].get("Message"))
        return resp, ""

    def test(self):
        payload, err = self._api("DescribeRegions", {})
        if payload is None:
            return False, err
        total = payload.get("TotalCount") or len(payload.get("RegionSet") or [])
        return True, "腾讯云连通正常，可用地域 %s 个" % total

    def create(self, plan, order, service):
        password = core.gen_short(14) + "aA1!"
        body = {
            "Placement": {"Zone": self.extra.get("zone") or "ap-hongkong-2"},
            "ImageId": self.extra.get("image_id") or "",
            "InstanceType": self.extra.get("instance_type") or "S5.MEDIUM4",
            "InstanceName": (order.get("hostname") or service.get("service_no") or "kj-cvm")[:60],
            "InstanceChargeType": "PREPAID",
            "InstanceChargePrepaid": {"Period": core.safe_int(self.extra.get("period"), 1), "RenewFlag": "NOTIFY_AND_MANUAL_RENEW"},
            "SystemDisk": {"DiskType": "CLOUD_PREMIUM", "DiskSize": max(20, core.safe_int(plan.get("disk_gb"), 50))},
            "InternetAccessible": {
                "InternetMaxBandwidthOut": core.safe_int(self.extra.get("internet_max_bandwidth_out"),
                                                         core.safe_int(plan.get("bandwidth_mbps"), 5)),
                "PublicIpAssigned": True, "InternetChargeType": "TRAFFIC_POSTPAID_BY_HOUR",
            },
            "LoginSettings": {"Password": password},
            "SecurityGroupIds": [self.extra.get("security_group_id")] if self.extra.get("security_group_id") else [],
        }
        if self.extra.get("vpc_id"):
            body["VirtualPrivateCloud"] = {"VpcId": self.extra["vpc_id"], "SubnetId": self.extra.get("subnet_id") or ""}
        payload, err = self._api("RunInstances", body)
        if payload is None:
            return {"ok": False, "msg": err, "upstream_id": "", "ip": ""}
        ids = payload.get("InstanceIdSet") or []
        return {"ok": True, "upstream_id": ids[0] if ids else "", "ip": "", "login_user": "root",
                "login_pass": password, "msg": "CVM 已创建"}

    def power(self, service, action):
        mapping = {"start": "StartInstances", "stop": "StopInstances", "reboot": "RebootInstances",
                   "hardstop": "StopInstances"}
        act = mapping.get(action)
        if not act:
            return False, "不支持的操作"
        body = {"InstanceIds": [service.get("upstream_id") or ""]}
        if action in ("stop", "hardstop"):
            body["StopType"] = "HARD" if action == "hardstop" else "SOFT"
        payload, err = self._api(act, body)
        if payload is None:
            return False, err
        return True, "已执行 %s" % action

    def reinstall(self, service, os_name):
        password = core.gen_short(14) + "aA1!"
        payload, err = self._api("ResetInstance", {
            "InstanceId": service.get("upstream_id") or "",
            "ImageId": self.extra.get("image_id") or "",
            "LoginSettings": {"Password": password},
        })
        if payload is None:
            return False, err
        return True, "重装已提交，新密码：%s" % password

    def query(self, service):
        payload, err = self._api("DescribeInstances", {"InstanceIds": [service.get("upstream_id") or ""]})
        if payload is None:
            return {"ok": False, "msg": err}
        items = payload.get("InstanceSet") or []
        if not items:
            return {"ok": False, "msg": "实例不存在"}
        inst = items[0]
        state = str(inst.get("InstanceState") or "").upper()
        ip = (inst.get("PublicIpAddresses") or [""])[0]
        return {"ok": True, "status": "active" if state in ("RUNNING", "") else "suspended",
                "ip": ip, "used_traffic_gb": 0, "msg": ""}

    def destroy(self, service):
        payload, err = self._api("TerminateInstances", {"InstanceIds": [service.get("upstream_id") or ""]})
        if payload is None:
            return False, err
        return True, "CVM 已销毁"


class BaishouqijiaDriver(BaseDriver):
    """分销型上游（白手起家 0168 类）预设模板。

    这类平台没有统一的公开 API 文档，做法是：登录其代理商后台 → 抓一次「开通实例」请求 →
    把 URL / 请求体字段 / 响应字段填到下面的表单里，即可自动开通。默认值只是示意。
    """

    driver_id = "baishouqijia"
    label = "分销上游（白手起家 0168 类）"
    description = ("粘贴代理商后台的接口地址与字段映射即可自动开通；支持 Bearer/自定义头鉴权。"
                   "接口未配置时自动回落到人工开通，不影响售卖。")
    supports_create = True
    supports_power = True
    supports_reinstall = False
    fields = [
        {"key": "api_url", "label": "上游接口根地址", "placeholder": "https://www.0168.cn/api"},
        {"key": "api_key", "label": "代理商 API Key / Token", "placeholder": "填入代理商后台的 API 密钥"},
        {"key": "api_secret", "label": "签名密钥（如有）", "placeholder": "可选", "type": "password"},
        {"key": "extra_text", "label": "接口模板（JSON）", "type": "textarea",
         "placeholder": '{"auth":"bearer","create":{"path":"/instance/create","method":"POST","body":{"product_id":"{template_id}","region":"{region}","cpu":"{cpu}","memory":"{memory_mb}","disk":"{disk_gb}","os":"{image}","hostname":"{hostname}"},"pick":{"id":"data.id","ip":"data.ip","password":"data.password"}},"power":{"path":"/instance/{upstream_id}/power","method":"POST","body":{"action":"{action}"}},"query":{"path":"/instance/{upstream_id}","method":"GET","pick":{"status":"data.status","ip":"data.ip"}},"destroy":{"path":"/instance/{upstream_id}","method":"DELETE"}}'},
    ]

    def __init__(self, node):
        super().__init__(node)
        from .builtin import GenericHTTPDriver
        self._impl = GenericHTTPDriver(node)

    def test(self):
        if not self.api_url:
            return True, "未配置上游接口：当前按人工开通运行（后台→上游节点→编辑可随时接入）"
        return self._impl.test()

    def create(self, plan, order, service):
        if not self.api_url or not isinstance(self.extra.get("create"), dict):
            return {"ok": True, "upstream_id": "MANUAL-%s" % service.get("service_no", ""), "ip": "",
                    "login_user": "root", "login_pass": core.gen_short(12),
                    "msg": "未配置上游接口，已转入人工开通队列"}
        return self._impl.create(plan, order, service)

    def power(self, service, action):
        if not self.api_url:
            return False, "未接入上游接口，无法远程操作"
        return self._impl.power(service, action)

    def query(self, service):
        if not self.api_url:
            return {"ok": True, "status": service.get("status") or "active",
                    "ip": service.get("ip") or "", "used_traffic_gb": 0, "msg": ""}
        return self._impl.query(service)

    def destroy(self, service):
        if not self.api_url:
            return True, "未接入上游接口，无需销毁"
        return self._impl.destroy(service)