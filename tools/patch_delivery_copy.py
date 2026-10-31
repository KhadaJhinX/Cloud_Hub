# -*- coding: utf-8 -*-
"""统一 8006 交付口径文案。

背景：开通方式是人工（nodes 表为空 → ManualDriver），但站点上 7 处文案写着
「秒级交付 / 即时开通 / 支付后自动开通 / 通常 1 分钟内可用」，属于对买家的错误承诺。
实测一次真实下单：付款到管理员点「立即开通」是人工动作，买家会先看到「正在为你开通」。
"""
import io
import sys

EDITS = [
    ("app/store.py",
     '    "site_subtitle": "高性价比云服务器 · 即时开通",',
     '    "site_subtitle": "高性价比云服务器 · 付款后快速开通",'),

    ("app/views_shop.py",
     '<span class="hero-badge">即时开通 · 7×24 运维 · 支付宝扫码</span>',
     '<span class="hero-badge">分钟级开通 · 7×24 运维 · 支付宝扫码</span>'),

    ("app/views_shop.py",
     '<div class="feature"><span class="feature-ico">⚡</span><h3>秒级交付</h3><p>支付完成后自动调用上游 API 创建实例，通常 1 分钟内可用。</p></div>',
     '<div class="feature"><span class="feature-ico">⚡</span><h3>极速交付</h3><p>付款后订单立即进入开通队列，由人工创建实例并下发登录信息，通常几分钟内完成。</p></div>'),

    ("app/views_shop.py",
     '<p class="muted small">支持余额支付与支付宝扫码，支付后自动开通。</p>',
     '<p class="muted small">支持余额支付与支付宝扫码；付款后进入开通队列，通常几分钟内完成。</p>'),

    ("app/views_shop.py",
     '<span>✓ 即时开通</span>',
     '<span>✓ 快速开通</span>'),

    ("app/views_shop.py",
     '<li><b>等待开通</b>：自动开通通常 1 分钟内，人工开通 30 分钟内。</li>',
     '<li><b>等待开通</b>：付款后订单进入开通队列，由人工创建实例，通常几分钟内完成，忙时不超过 2 小时。开通后会发邮件通知。</li>'),

    ("app/views_admin.py",
     "field('支付后自动开通', 'auto_provision'",
     "field('自动开通（配置上游节点后生效）', 'auto_provision'"),

    ("tools/setup_site.py",
     "已付款订单一般数分钟内自动开通；若上游接口尚未配置，会转入人工开通，通常在 10 分钟内完成。",
     "已付款订单进入开通队列，由管理员人工创建实例并下发登录信息，通常几分钟内完成，忙时不超过 2 小时；开通后会发送邮件通知。"),
]

changed = []
for path, old, new in EDITS:
    s = io.open(path, encoding="utf-8").read()
    if new in s:
        print("SKIP %s（已是新文案）" % path)
        continue
    if old not in s:
        print("FAIL %s：找不到锚点 %r" % (path, old[:44]))
        sys.exit(1)
    if s.count(old) != 1:
        print("FAIL %s：锚点命中 %d 次" % (path, s.count(old)))
        sys.exit(1)
    io.open(path, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))
    changed.append("%s: %s" % (path, old[:18]))

print("已改 %d 处：" % len(changed))
for c in changed:
    print("  -", c)
