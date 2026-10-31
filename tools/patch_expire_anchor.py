#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""修「续费再退款，到期时间回不到原样」的月末对齐 bug。

问题：add_months 会把不存在的日期夹到月末（11/30 + 3 月 = 2/28），
但减回去时从被夹过的日期算（2/28 - 3 月 = 11/28），于是用户白丢 2 天。
只在月末下单/续费时暴露，平时测不出来 —— 属于「今天恰好是 31 号」才炸的那类。

修法：services 表记住「计费日」（expire_day，第一次创建时的时间日），
      以后每次加减月份都用它把日号补回来。
"""

import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(rel):
    with io.open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def save(rel, text):
    with io.open(os.path.join(ROOT, rel), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def sub(text, old, new, label, count=1):
    hit = text.count(old)
    if hit != count:
        print("FAIL %s：命中 %d 次（期望 %d）" % (label, hit, count))
        sys.exit(1)
    print("  ok %s" % label)
    return text.replace(old, new, count)


# ============================================================ core.py
p = "app/core.py"
s = load(p)

if "def with_day(" not in s:
    s = sub(s,
            'def days_left(expire_at) -> int:',
            'def with_day(dt: datetime, day: int) -> datetime:\n'
            '    """把日期挪到某一天，目标月没这一天就对齐到月末（31 号 → 2/28）。\n'
            '\n'
            '    配合 services.expire_day 使用：加减月份后用它把被月末对齐吃掉的\n'
            '    日号补回来，保证「续费 N 月再退 N 月」能精确回到原日期。\n'
            '    """\n'
            '    day = max(1, int(day or dt.day))\n'
            '    last = (datetime(dt.year + (1 if dt.month == 12 else 0),\n'
            '                     dt.month % 12 + 1, 1) - timedelta(days=1)).day\n'
            '    return dt.replace(day=min(day, last))\n'
            '\n'
            '\n'
            'def days_left(expire_at) -> int:',
            "core 新增 with_day")
    save(p, s)
    print("OK app/core.py")
else:
    print("SKIP app/core.py（已有 with_day）")

# ============================================================ store.py
p = "app/store.py"
s = load(p)

# 1) 迁移：补 expire_day 列
s = sub(s,
        '        for name, ddl in (("remind_at", "TEXT"), ("traffic_reset_at", "TEXT")):',
        '        for name, ddl in (("remind_at", "TEXT"), ("traffic_reset_at", "TEXT"),\n'
        '                          ("expire_day", "INTEGER NOT NULL DEFAULT 0")):',
        "store 迁移补 expire_day 列")

# 2) service_create 写入计费日
s = sub(s,
        '        expire = core.add_months(now, months).strftime("%Y-%m-%d %H:%M:%S")\n'
        '        sid = self.x(\n'
        '            "INSERT INTO services(service_no, user_id, plan_id, order_id, name, status, ip, os_name, login_user,"\n'
        '            " login_pass, cpu, memory_mb, disk_gb, bandwidth_mbps, traffic_gb, node_id, upstream_id,"\n'
        '            " created_at, expire_at)"\n'
        '            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",',
        '        expire = core.add_months(now, months).strftime("%Y-%m-%d %H:%M:%S")\n'
        '        # expire_day 记「计费日」：月末下单时（如 31 号）目标月可能没有这一天，\n'
        '        # 记住原始日号，续费/退款时才能精确加减。\n'
        '        sid = self.x(\n'
        '            "INSERT INTO services(service_no, user_id, plan_id, order_id, name, status, ip, os_name, login_user,"\n'
        '            " login_pass, cpu, memory_mb, disk_gb, bandwidth_mbps, traffic_gb, node_id, upstream_id,"\n'
        '            " created_at, expire_at, expire_day)"\n'
        '            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",',
        "store service_create 插入 expire_day")

s = sub(s,
        '             now.strftime("%Y-%m-%d %H:%M:%S"), expire),\n'
        '        )\n'
        '        return self.service_by_id(sid)',
        '             now.strftime("%Y-%m-%d %H:%M:%S"), expire, now.day),\n'
        '        )\n'
        '        return self.service_by_id(sid)',
        "store service_create 传 now.day")

save(p, s)
print("OK app/store.py")

# ============================================================ provision.py
p = "app/provision.py"
s = load(p)

# renew：加减月份后用计费日把日号补回来
s = sub(s,
        '        base = core.parse_time(service.get("expire_at")) or core.now()\n'
        '        new_expire = core.add_months(max(base, core.now()), months).strftime("%Y-%m-%d %H:%M:%S")\n'
        '        self.store.service_update(service_id, expire_at=new_expire, remind_at=None,',
        '        base = core.parse_time(service.get("expire_at")) or core.now()\n'
        '        # 计费日：老数据没有 expire_day 就取当前到期日的日号\n'
        '        anchor = core.safe_int(service.get("expire_day")) or base.day\n'
        '        moved = core.add_months(max(base, core.now()), months)\n'
        '        new_expire = core.with_day(moved, anchor).strftime("%Y-%m-%d %H:%M:%S")\n'
        '        self.store.service_update(service_id, expire_at=new_expire, remind_at=None, expire_day=anchor,',
        "provision renew 用计费日")

# rollback_renew：同样用计费日
s = sub(s,
        '        base = core.parse_time(service.get("expire_at"))\n'
        '        if not base:\n'
        '            return False, "实例没有到期时间"\n'
        '        new_expire = core.add_months(base, -months)\n',
        '        base = core.parse_time(service.get("expire_at"))\n'
        '        if not base:\n'
        '            return False, "实例没有到期时间"\n'
        '        # 减月份同样按计费日算，否则从被月末夹过的日期往回退会少几天\n'
        '        # （11/30 续 3 月 → 2/28，直接从 2/28 减 3 月会得到 11/28，白丢 2 天）\n'
        '        anchor = core.safe_int(service.get("expire_day")) or base.day\n'
        '        new_expire = core.with_day(core.add_months(base, -months), anchor)\n',
        "provision rollback_renew 用计费日")

save(p, s)
print("OK app/provision.py")

print("\n月末对齐 bug 补丁完成")
