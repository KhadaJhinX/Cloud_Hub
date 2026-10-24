#!/usr/bin/env python3
"""实名认证（KYC）自检脚本：迁移幂等性 + 新表 / 新方法 / 新路由 / 新 handler 存在性。

    python3 tools/check_kyc.py

只读临时库，不碰线上 data/。
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from app import core, views_admin, views_shop  # noqa: E402
from app.store import Store  # noqa: E402
from app import webapp  # noqa: E402

STORE_METHODS = ["verify_of_user", "verify_by_id", "verify_submit", "verify_approve", "verify_reject",
                 "verifications", "verifications_count", "verify_pending_count", "realname_ok"]
CORE_FUNCS = ["check_realname", "check_idcard", "mask_id", "mask_name", "check_id_document", "id_type_label"]
SHOP_HANDLERS = ["user_verify", "user_verify_submit"]
ADMIN_HANDLERS = ["verifications_page", "verification_detail", "verification_approve", "verification_reject"]
ROUTES = ["/user/verify", "/admin/verifications", "/admin/verifications/(?P<vid>\\d+)",
          "/admin/verifications/(?P<vid>\\d+)/approve", "/admin/verifications/(?P<vid>\\d+)/reject"]

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("%s %s%s" % ("[OK]" if cond else "[NG]", name, (" | " + detail) if (detail and not cond) else ""))


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="kyc-check-")
    data = os.path.join(tmp, "data")
    os.makedirs(data, exist_ok=True)
    try:
        # ---- 迁移幂等：同一个库连跑两次
        first = Store(data_dir=data)
        cols1 = [row["name"] for row in first.q("PRAGMA table_info(users)")]
        second = Store(data_dir=data)
        second.init_db()
        cols2 = [row["name"] for row in second.q("PRAGMA table_info(users)")]
        check("连续两次 init_db 不报错", True)
        check("users 表新增 realname 列", "realname" in cols2, str(cols2))
        check("users 表新增 realname_status 列", "realname_status" in cols2, str(cols2))
        check("迁移幂等（列数不变 %d）" % len(cols1), len(cols1) == len(cols2), "%d -> %d" % (len(cols1), len(cols2)))
        check("verifications 表已建", bool(second.scalar(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='verifications'")))
        idx = {row["name"] for row in second.q("PRAGMA index_list(verifications)")}
        check("verifications 两个索引齐全", {"idx_verify_user", "idx_verify_status"} <= idx, str(idx))

        # ---- 设置项
        for key in ("require_realname", "realname_auto_approve", "realname_notice", "realname_required_types"):
            check("默认设置存在 %s = %s" % (key, second.get(key)[:24]), bool(second.get(key)))

        # ---- 方法 / 函数 / handler
        missing = [name for name in STORE_METHODS if not hasattr(second, name)]
        check("Store 实名方法 %d 个齐全" % len(STORE_METHODS), not missing, str(missing))
        missing = [name for name in CORE_FUNCS if not hasattr(core, name)]
        check("core 校验工具 %d 个齐全" % len(CORE_FUNCS), not missing, str(missing))
        missing = [name for name in SHOP_HANDLERS if not hasattr(views_shop, name)]
        check("前台 handler %d 个齐全" % len(SHOP_HANDLERS), not missing, str(missing))
        missing = [name for name in ADMIN_HANDLERS if not hasattr(views_admin, name)]
        check("后台 handler %d 个齐全" % len(ADMIN_HANDLERS), not missing, str(missing))

        # ---- 路由
        webapp._register_routes()
        registered = {}
        for method, regex, _handler, _auth in webapp.ROUTES:
            registered.setdefault(regex.pattern, []).append(method)
        for pattern in ROUTES:
            hit = registered.get("^" + pattern + "$") or []
            check("路由已注册 %s" % pattern, bool(hit), str(hit))

        # ---- 校验函数行为
        check("合法身份证 110101199003078515 通过", core.check_idcard("110101199003078515")[0])
        check("错校验位身份证被拒", not core.check_idcard("110101199003078516")[0])
        check("空姓名被拒", not core.check_realname("")[0])
        check("带数字姓名被拒", not core.check_realname("张三3")[0])
        check("mask_id 前 4 后 4", core.mask_id("110101199003078515") == "1101**********8515",
              core.mask_id("110101199003078515"))
        check("mask_name 保留首字", core.mask_name("张三") == "张*", core.mask_name("张三"))

        # ---- realname_ok 语义
        second.set("require_realname", "1")
        check("require_realname=1 且未认证 → 拦截", not second.realname_ok({"realname_status": "none"}))
        check("require_realname=1 且已认证 → 放行", second.realname_ok({"realname_status": "approved"}))
        second.set("require_realname", "0")
        check("require_realname=0 → 一律放行", second.realname_ok({"realname_status": "none"}))
        second.set("require_realname", "1")

        # ---- 提交流程
        user = second.user_create("kyc@example.com", "Passw0rd!23", "测试用户")
        vid = second.verify_submit(user["id"], "张三", "idcard", "110101199003078515", "13800138000")
        row = second.verify_by_id(vid)
        check("verify_submit 落库为 pending", row is not None and row["status"] == "pending")
        check("提交后用户状态 pending", second.user_by_id(user["id"])["realname_status"] == "pending")
        vid2 = second.verify_submit(user["id"], "张三", "idcard", "110101199003078515", "")
        old = second.verify_by_id(vid)
        check("重复提交把旧申请置为 rejected", old["status"] == "rejected", old["note"])
        check("verify_pending_count 只算 pending", second.verify_pending_count() == 1,
              str(second.verify_pending_count()))
        check("verify_approve 成功", second.verify_approve(vid2, 1, "资料清晰"))
        check("通过后用户状态 approved", second.user_by_id(user["id"])["realname_status"] == "approved")
        check("verifications 列表带出 email", bool(second.verifications()[0].get("email")))
        check("verifications_count 与列表一致",
              second.verifications_count() == len(second.verifications()))
        check("关键词筛选命中", second.verifications_count(keyword="张三") >= 1)
        check("状态筛选命中", second.verifications_count(status="approved") >= 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 56)
    print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败：%s" % "、".join(FAIL))
        return 1
    print("KYC 自检全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
