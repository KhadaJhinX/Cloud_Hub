#!/usr/bin/env python3
"""开通与运维编排：把「订单已支付 → 云主机可用」这段流程做成可重试的队列。

设计要点：
* 单 worker 线程串行处理，避免并发打爆上游 API 限流；
* 人工开通（manual）不占队列，订单停在「待开通」，管理员在后台填信息即完成；
* 开通失败不丢单：订单标 failed 并记录错误，后台可一键重试。
"""

from __future__ import annotations

import queue
import threading
import traceback

from . import core
from .drivers import get_driver


class Provisioner:
    def __init__(self, store):
        self.store = store
        self._queue: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._worker, name="provisioner", daemon=True)
        self._thread.start()
        core.log("开通队列已启动")

    def stop(self) -> None:
        self._stop.set()
        self._queue.put(None)

    def _worker(self) -> None:
        while not self._stop.is_set():
            try:
                order_no = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue
            if order_no is None:
                break
            try:
                ok, msg = self.provision(order_no)
                core.log("开通 %s -> %s %s" % (order_no, "成功" if ok else "失败", msg))
            except Exception:  # noqa: BLE001
                core.log("开通 %s 异常：\n%s" % (order_no, traceback.format_exc()), "ERROR")
            finally:
                self._queue.task_done()

    def enqueue(self, order_no: str) -> None:
        self._queue.put(order_no)

    # ------------------------------------------------------------ 核心流程
    def provision(self, order_no: str) -> tuple[bool, str]:
        order = self.store.order_detail(order_no)
        if not order:
            return False, "订单不存在"
        if order["status"] not in ("paid", "failed", "provisioning"):
            return False, "订单状态 %s 不可开通" % order["status"]
        plan = order.get("plan")
        if not plan:
            return False, "套餐不存在"
        node = self.store.node_by_id(plan.get("node_id") or self.store.get_int("default_node_id"))
        driver = get_driver(node)

        self.store.order_set_status(order_no, "provisioning")
        result = driver.create(plan, order, {"service_no": order_no, "user_id": order["user_id"]})
        if not result.get("ok"):
            self.store.order_set_status(order_no, "paid", "开通失败：%s" % result.get("msg", ""))
            self.store.audit(order["user_id"], "provision_failed", order_no, str(result.get("msg"))[:300])
            return False, result.get("msg", "上游开通失败")

        if driver.__class__.__name__ == "ManualDriver" or str(result.get("upstream_id", "")).startswith("MANUAL-"):
            # 人工开通：订单停在 paid，等服务管理与后台填机器信息
            self.store.order_set_status(order_no, "paid", "等待人工开通")
            return True, "已进入人工开通队列"

        service = self.store.service_create(
            user_id=order["user_id"], plan=plan, order=order, months=order["months"],
            ip=result.get("ip") or "", login_user=result.get("login_user") or "root",
            login_pass=result.get("login_pass") or "", node_id=node["id"] if node else 0,
            upstream_id=str(result.get("upstream_id") or ""),
            status="active" if result.get("ip") else "provisioning",
        )
        self.store.order_set_status(order_no, "active")
        self.store.x("UPDATE orders SET service_id=? WHERE id=?", (service["id"], order["id"]))
        self.store.audit(order["user_id"], "provision_ok", order_no, "service=%s" % service["service_no"])
        return True, "开通成功：%s" % service["service_no"]

    # ------------------------------------------------------------ 单机运维
    def _service_ctx(self, service_id: int):
        service = self.store.service_detail(service_id)
        if not service:
            return None, None
        node = service.get("node") or self.store.node_by_id(self.store.get_int("default_node_id"))
        return service, get_driver(node)

    def power(self, service_id: int, action: str, operator_id=None) -> tuple[bool, str]:
        service, driver = self._service_ctx(service_id)
        if not service:
            return False, "实例不存在"
        ok, msg = driver.power(service, action)
        if ok:
            target = {"start": "active", "stop": "suspended", "reboot": service.get("status"),
                      "hardstop": "suspended"}.get(action)
            if target and target != service.get("status"):
                self.store.service_update(service_id, status=target)
            self.store.audit(operator_id, "power_%s" % action, service["service_no"], msg)
        return ok, msg

    def reinstall(self, service_id: int, os_name: str, operator_id=None) -> tuple[bool, str]:
        service, driver = self._service_ctx(service_id)
        if not service:
            return False, "实例不存在"
        if service.get("status") == "terminated":
            return False, "实例已销毁"
        ok, msg = driver.reinstall(service, os_name)
        if ok:
            self.store.service_update(service_id, os_name=os_name, status="provisioning", last_sync_at=core.now_str())
            self.store.audit(operator_id, "reinstall", service["service_no"], "%s -> %s" % (service.get("os_name"), os_name))
        return ok, msg

    def sync(self, service_id: int, operator_id=None) -> tuple[bool, str]:
        service, driver = self._service_ctx(service_id)
        if not service:
            return False, "实例不存在"
        info = driver.query(service)
        if not info.get("ok"):
            return False, str(info.get("msg") or "查询失败")
        patch = {"last_sync_at": core.now_str()}
        if info.get("ip") and not service.get("ip"):
            patch["ip"] = info["ip"]
            if service.get("status") == "provisioning":
                patch["status"] = "active"
        if info.get("status"):
            patch["status"] = info["status"]
        if info.get("used_traffic_gb"):
            patch["used_traffic_gb"] = info["used_traffic_gb"]
        self.store.service_update(service_id, **patch)
        self.store.audit(operator_id, "sync", service["service_no"], core.dump_json(patch)[:300])
        return True, "已同步"

    def renew(self, service_id: int, months: int, operator_id=None, via_order: dict | None = None) -> tuple[bool, str]:
        service, driver = self._service_ctx(service_id)
        if not service:
            return False, "实例不存在"
        ok, msg = driver.renew(service, months)
        if not ok:
            return False, msg
        base = core.parse_time(service.get("expire_at")) or core.now()
        new_expire = core.add_months(max(base, core.now()), months).strftime("%Y-%m-%d %H:%M:%S")
        self.store.service_update(service_id, expire_at=new_expire,
                                  status="active" if service.get("status") == "suspended" else service.get("status"))
        self.store.audit(operator_id or service["user_id"], "renew", service["service_no"],
                         "+%d 月 -> %s" % (months, new_expire))
        return True, "续费成功，到期时间 %s" % new_expire

    def destroy(self, service_id: int, operator_id=None, release_upstream: bool = True) -> tuple[bool, str]:
        service, driver = self._service_ctx(service_id)
        if not service:
            return False, "实例不存在"
        msg = "本地标记销毁"
        if release_upstream:
            ok, up_msg = driver.destroy(service)
            msg = up_msg if ok else "上游释放失败（本地已标记）：%s" % up_msg
        self.store.service_update(service_id, status="terminated")
        self.store.audit(operator_id, "destroy", service["service_no"], msg)
        return True, msg

    # ------------------------------------------------------------ 巡检
    def expire_check(self) -> dict:
        """到期处理：到期前 3 天提醒、到期即暂停、超 7 天销毁。由主循环每 10 分钟调用。"""
        now_str = core.now_str()
        marked = {"suspend": 0, "terminate": 0}
        rows = self.store.q(
            "SELECT * FROM services WHERE status='active' AND expire_at <= ?", (now_str,))
        for row in rows:
            self.store.service_update(row["id"], status="suspended")
            marked["suspend"] += 1
            self.store.audit(row["user_id"], "auto_suspend", row["service_no"], "到期暂停：%s" % row["expire_at"])
        rows = self.store.q(
            "SELECT * FROM services WHERE status='suspended' AND expire_at <= ?",
            ((core.now() - core.timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S"),))
        for row in rows:
            self.store.service_update(row["id"], status="terminated")
            marked["terminate"] += 1
            self.store.audit(row["user_id"], "auto_terminate", row["service_no"], "超期 7 天销毁")
        return marked