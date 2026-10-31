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

from . import core, mailer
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
        # 计费日：老数据没有 expire_day 就取当前到期日的日号
        anchor = core.safe_int(service.get("expire_day")) or base.day
        moved = core.add_months(max(base, core.now()), months)
        new_expire = core.with_day(moved, anchor).strftime("%Y-%m-%d %H:%M:%S")
        self.store.service_update(service_id, expire_at=new_expire, remind_at=None, expire_day=anchor,
                                  status="active" if service.get("status") == "suspended" else service.get("status"))
        self.store.audit(operator_id or service["user_id"], "renew", service["service_no"],
                         "+%d 月 -> %s" % (months, new_expire))
        return True, "续费成功，到期时间 %s" % new_expire

    def rollback_renew(self, service_id: int, months: int, operator_id=None) -> tuple[bool, str]:
        """续费单退款时把加的时间扣回去。

        扣到「不超过当前时间」为止（最多扣成已过期，不会扣成负数月的荒唐值）；
        如果扣完已经过期，状态跟着改成 suspended，跟到期巡检的口径一致。
        """
        months = max(1, core.safe_int(months, 1))
        service = self.store.service_by_id(service_id)
        if not service:
            return False, "实例不存在"
        base = core.parse_time(service.get("expire_at"))
        if not base:
            return False, "实例没有到期时间"
        # 减月份同样按计费日算，否则从被月末夹过的日期往回退会少几天
        # （11/30 续 3 月 → 2/28，直接从 2/28 减 3 月会得到 11/28，白丢 2 天）
        anchor = core.safe_int(service.get("expire_day")) or base.day
        new_expire = core.with_day(core.add_months(base, -months), anchor)
        floor = core.now()
        if new_expire < floor:
            new_expire = floor
        status = service.get("status")
        if new_expire <= floor and status == "active":
            status = "suspended"
        self.store.service_update(service_id, expire_at=new_expire.strftime("%Y-%m-%d %H:%M:%S"),
                                  remind_at=None, status=status)
        self.store.audit(operator_id or service["user_id"], "renew_rollback", service["service_no"],
                         "-%d 月 -> %s" % (months, new_expire.strftime("%Y-%m-%d %H:%M:%S")))
        return True, "已扣回 %d 个月，到期时间 %s" % (months, new_expire.strftime("%Y-%m-%d %H:%M:%S"))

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
    def remind_expiring(self, days: int = 3) -> int:
        """到期前 N 天发一封提醒邮件。同一到期周期只发一次（靠 services.remind_at 去重）。

        发信失败也写 remind_at，避免每 10 分钟重试轰炸（失败会打日志，运营能看见）。
        """
        days = max(1, core.safe_int(days, 3))
        now = core.now()
        deadline = (now + core.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")
        rows = self.store.q(
            "SELECT s.*, u.email, u.name AS user_name FROM services s"
            " LEFT JOIN users u ON u.id = s.user_id"
            " WHERE s.status='active' AND s.expire_at > ? AND s.expire_at <= ?"
            # 提醒窗口是「到期前 N 天」；remind_at 早于窗口起点才说明这轮还没提醒过
            "   AND (s.remind_at IS NULL OR s.remind_at < datetime(s.expire_at, ?))",
            (now_str, deadline, "-%d days" % days))
        sent = 0
        site = self.store.get("site_name") or "KJ云主机"
        site_url = (self.store.get("site_url") or "").rstrip("/")
        for row in rows:
            left = core.days_left(row["expire_at"])
            subject = "【%s】%s 还有 %s 天到期" % (site, row["service_no"], left)
            body = (
                "%s 你好：\n\n"
                "你的云主机 %s（%s）将在 %s 到期，还有 %s 天。\n"
                "到期后实例会被暂停，超过 7 天未续费将被销毁且数据不可恢复。\n\n"
                "续费地址：%s/user/services/%s/renew\n\n"
                "如果已经续费，请忽略这封邮件。\n"
            ) % (row["user_name"] or "用户", row["name"], row["service_no"],
                 row["expire_at"], left, site_url, row["id"])
            ok, msg = mailer.send_mail(self.store, row["email"] or "", subject, body)
            if not ok:
                core.log("到期提醒发信失败 %s（%s）：%s"
                         % (row["service_no"], row["email"] or "无邮箱", msg), "WARN")
            self.store.x("UPDATE services SET remind_at=? WHERE id=?", (now_str, row["id"]))
            self.store.audit(row["user_id"], "expire_remind", row["service_no"],
                             "%s 天，发信%s" % (left, "成功" if ok else "失败"))
            sent += 1
        return sent

    def reset_monthly_traffic(self, days: int = 30) -> int:
        """流量按月清零：距上次重置满 N 天就把 used_traffic_gb 归零。

        用「上次重置时间 + N 天」判断而不是自然月，避开 2 月/31 天边界；
        新建实例 traffic_reset_at 为空，第一次巡检补上（不会误清，此时用量本来就是 0）。
        """
        days = max(1, core.safe_int(days, 30))
        now = core.now()
        cutoff = (now - core.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")
        rows = self.store.q(
            "SELECT id, user_id, service_no, used_traffic_gb FROM services"
            " WHERE status IN ('active','suspended')"
            "   AND (traffic_reset_at IS NULL OR traffic_reset_at <= ?)",
            (cutoff,))
        done = 0
        for row in rows:
            used = core.safe_float(row["used_traffic_gb"])
            if used > 0:
                self.store.audit(row["user_id"], "traffic_reset", row["service_no"],
                                 "清零 %.2f GB" % used)
            self.store.x(
                "UPDATE services SET used_traffic_gb=0, traffic_reset_at=? WHERE id=?",
                (now_str, row["id"]))
            done += 1
        return done

    def expire_check(self) -> dict:
        """到期处理：到期前 3 天提醒、到期即暂停、超 7 天销毁。由主循环每 10 分钟调用。"""
        now_str = core.now_str()
        marked = {"suspend": 0, "terminate": 0, "remind": 0}
        try:
            marked["remind"] = self.remind_expiring(self.store.get_int("expire_remind_days", 3))
        except Exception as exc:  # noqa: BLE001
            core.log("到期提醒失败：%s" % exc, "ERROR")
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