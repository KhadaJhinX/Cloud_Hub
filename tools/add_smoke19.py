#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给 tests/smoke_test.py 加阶段 19：人工开通链路的通知与提示。

覆盖：_just_paid 标记只置一次 / 付款与交付通知在未配 SMTP 时不炸 /
      用户订单页 paid 状态文案 / 「我的云主机」开通中提示 /
      IP 一键复制按钮 / 后台待开通卡片可点 / 订单列表「立即开通」入口 /
      手动开通区块锚点 / 月末计费日回滚。
"""

import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "tests", "smoke_test.py")

with io.open(PATH, encoding="utf-8") as fh:
    text = fh.read()

if "阶段 19" in text:
    print("SKIP：阶段 19 已存在")
    sys.exit(0)

ANCHOR = '''        check("后台退续费单会扣回时长", _exp_r2 < _exp_r,
              "before=%s after=%s" % (_exp_r, _exp_r2))
        _st4b.conn.close()
        _st4.conn.close()
'''

NEW = '''        check("后台退续费单会扣回时长", _exp_r2 < _exp_r,
              "before=%s after=%s" % (_exp_r, _exp_r2))
        _st4b.conn.close()

        # 阶段 19：人工开通链路（付款通知 / 交付通知 / 各页面提示）
        from app import mailer as _ml
        from app import views_admin as _va

        # 19.1 _just_paid 只在这一单刚变成已支付时为 True
        _po = _st4.order_create(_u4["id"], _plan4, 1, "Debian 12", "smoke19",
                                None, {"remark": "人工开通冒烟"})
        _m1 = _st4.order_mark_paid(_po["order_no"], "SMOKE-PAY-19", "alipay", "{}")
        check("首次支付 _just_paid 为 True", bool((_m1 or {}).get("_just_paid")),
              "flag=%s" % ((_m1 or {}).get("_just_paid"),))
        _m2 = _st4.order_mark_paid(_po["order_no"], "SMOKE-PAY-19", "alipay", "{}")
        check("重复回调 _just_paid 为 False", not (_m2 or {}).get("_just_paid"),
              "flag=%s" % ((_m2 or {}).get("_just_paid"),))

        # 19.2 没配 SMTP 时通知函数返回失败但不抛异常
        _u19 = _st4.user_by_id(_u4["id"])
        try:
            _ok19, _msg19 = _ml.notify_order_paid(_st4, _po, _u19, _plan4)
            _ok20, _msg20 = _ml.notify_admin_new_order(_st4, _po, _u19, _plan4)
            _ok21, _msg21 = _ml.notify_service_ready(_st4, _st4.service_by_id(_sid4), _u19)
            _safe = True
        except Exception as exc:  # noqa: BLE001
            _safe = False
            _msg19 = str(exc)
        check("未配 SMTP 时通知不抛异常", _safe, "err=%s" % _msg19)
        check("未配 SMTP 时通知如实报失败", not _ok19 and bool(_msg19), "msg=%s" % _msg19)

        # 19.3 _after_paid 带 just_paid 不会炸（这里 order 已在 paid，走不到入队）
        try:
            _vs._after_paid(_st4, {"provisioner": _pv2}, _po["order_no"], just_paid=False)
            _ok22 = True
        except Exception as exc:  # noqa: BLE001
            _ok22 = False
            _err22 = exc
        check("_after_paid 兼容 just_paid 参数", _ok22, "err=%s" % ("" if _ok22 else _err22))

        # 19.4 用户订单页 paid 状态：说清在开通，且不给空的「查看我的云主机」
        _c19 = Client(PORT)
        _c19.get("/login")
        _c19.post("/login", {"login": "rc@kj.test", "password": "RcPass12345"})
        s, _h, b = _c19.get("/order/" + _po["order_no"])
        check("订单页提示正在开通", "正在为你开通" in b, "status=%s" % s)
        check("订单页 paid 不给空的实例入口", "查看我的云主机" not in b, "len=%d" % len(b))

        # 19.5 「我的云主机」有待开通订单时给提示条
        s, _h, b = _c19.get("/user/services")
        check("实例列表提示有机器在开通中", "正在开通中" in b, "status=%s" % s)

        # 19.6 IP / 账号 / 密码 一键复制
        s, _h, b = _c19.get("/user/services/%d" % _sid4)
        check("实例详情有一键复制按钮", 'data-copy="' in b and "已复制" in b, "status=%s" % s)
        check("空值不渲染复制按钮", _vs._copy_btn("") == "", "btn=%r" % _vs._copy_btn(""))

        # 19.7 后台：待开通卡片可点 + 订单列表「立即开通」入口 + 手动开通锚点
        s, _h, b = _ca.get("/admin")
        check("后台待开通卡片可点", 'stat-link' in b and "status=paid" in b, "status=%s" % s)
        s, _h, b = _ca.get("/admin/orders?status=paid")
        check("订单列表有立即开通入口", "立即开通" in b and "#manual" in b, "status=%s" % s)
        s, _h, b = _ca.get("/admin/orders/" + _po["order_no"])
        check("手动开通区块有锚点", 'id="manual"' in b, "status=%s" % s)

        # 19.8 月末计费日：加减月份能精确回到原日期
        _d31 = core.datetime(2026, 10, 31, 12, 0, 0)
        check("31 号加 1 月对齐到 11/30", core.add_months(_d31, 1).strftime("%Y-%m-%d") == "2026-11-30",
              "got=%s" % core.add_months(_d31, 1).strftime("%Y-%m-%d"))
        _d1130 = core.datetime(2026, 11, 30, 12, 0, 0)
        _mid = core.with_day(core.add_months(_d1130, 3), 30)
        check("11/30 加 3 月夹到 2/28", _mid.strftime("%Y-%m-%d") == "2027-02-28",
              "got=%s" % _mid.strftime("%Y-%m-%d"))
        _back = core.with_day(core.add_months(_mid, -3), 30)
        check("再用计费日减回 11/30", _back.strftime("%Y-%m-%d") == "2026-11-30",
              "got=%s" % _back.strftime("%Y-%m-%d"))
        check("计费日不会越界到 2/31", core.with_day(core.datetime(2027, 2, 10), 31).strftime("%Y-%m-%d")
              == "2027-02-28", "got=%s" % core.with_day(core.datetime(2027, 2, 10), 31).strftime("%Y-%m-%d"))

        _st4.conn.close()
'''

if text.count(ANCHOR) != 1:
    print("FAIL：锚点命中 %d 次" % text.count(ANCHOR))
    sys.exit(1)

text = text.replace(ANCHOR, NEW, 1)
with io.open(PATH, "w", encoding="utf-8", newline="\n") as fh:
    fh.write(text)
print("已插入阶段 19")
