#!/usr/bin/env python3
"""前台视图：商城、下单、支付、用户中心、工单。

约定：每个函数接收 ctx，返回 (status, headers, body)。
"""

from __future__ import annotations


from . import core
from . import mailer
from .views_common import (breadcrumb, csrf_field, empty_state, field, money, realname_pill,
                           redirect, redirect_with, render, stat_card, status_pill, table)

OS_CHOICES = ["Ubuntu 22.04", "Ubuntu 24.04", "Debian 12", "Debian 11", "CentOS 7.9",
              "AlmaLinux 9", "Rocky 9", "Windows Server 2022"]
MONTH_OPTIONS = [(1, "1 个月"), (3, "3 个月（季付）"), (6, "6 个月"), (12, "12 个月（年付）")]


def _ok(ctx, title, body, **kwargs):
    return render(ctx, title, body, **kwargs)


# ---------------------------------------------------------------- 错误页

def error_page(ctx, title: str, hint: str = "", status: int = 400):
    body = f"""<section class="panel panel-center">
  <div class="result-icon">!</div>
  <h1>{core.esc(title)}</h1>
  <p class="muted">{core.esc(hint)}</p>
  <a class="btn btn-primary" href="/">返回首页</a>
</section>"""
    if ctx is None:
        # 无 ctx 时（框架层直接输出）只返回 HTML 字符串，避免调用方拿到三元组
        return (f"<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
                f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
                f"<title>{core.esc(title)} · {core.esc('KJ云主机-KhadaJhin')}</title>"
                f"<style>body{{margin:0;background:#f6f8fc;color:#101828;font-family:-apple-system,"
                f"'PingFang SC','Microsoft YaHei',sans-serif;display:flex;min-height:100vh;"
                f"align-items:center;justify-content:center;padding:24px}}"
                f".box{{max-width:460px;text-align:center;background:#ffffff;border:1px solid "
                f"rgba(15,23,42,.10);border-radius:16px;padding:36px 28px}}"
                f"h1{{font-size:20px;margin:0 0 10px}}p{{color:#55647c;margin:0 0 20px;line-height:1.7}}"
                f"a{{display:inline-block;padding:10px 20px;border-radius:10px;"
                f"background:linear-gradient(135deg,#2563eb,#0891b2);color:#ffffff;"
                f"font-weight:600;text-decoration:none}}</style></head><body><div class='box'>"
                f"<h1>{core.esc(title)}</h1><p>{core.esc(hint)}</p>"
                f"<a href='/'>返回首页</a></div></body></html>")
    _code, _headers, _doc = _ok(ctx, title, body)
    return status, _headers, _doc


def not_found_base(ctx):
    if ctx is None:
        return "<!DOCTYPE html><meta charset='utf-8'><title>404</title><p>页面不存在</p>"
    return _ok(ctx, "页面不存在", '<section class="panel panel-center"><div class="result-icon">404</div>'
                                 '<h1>没有找到这个页面</h1><p class="muted">链接可能已失效，或者商品已下架。</p>'
                                 '<a class="btn btn-primary" href="/">回到首页</a></section>')


# ---------------------------------------------------------------- 首页

def home(ctx):
    store = ctx["store"]
    products = store.products()
    announcements = store.announcements(limit=3)
    plans_all = store.plans()
    cheapest = min((p["price_month_cents"] for p in plans_all if p["price_month_cents"]), default=0)

    cards = []
    for product in products:
        plans = store.plans(product["id"])
        if not plans:
            continue
        low = min(p["price_month_cents"] for p in plans)
        specs = plans[0]
        feats = "".join("<li>%s</li>" % core.esc(f) for f in (product.get("features") or [])[:4])
        cards.append(f"""
    <article class="product-card">
      <div class="product-top">
        <span class="product-icon">{core.esc(product.get('icon') or '☁')}</span>
        <div>
          <h3>{core.esc(product['name'])}</h3>
          <p class="muted">{core.esc(product.get('tagline') or '')}</p>
        </div>
      </div>
      <div class="product-specs">
        <span>{specs['cpu']} 核</span><span>{specs['memory_mb'] // 1024} GB 内存</span>
        <span>{specs['disk_gb']} GB SSD</span><span>{specs['bandwidth_mbps']} Mbps</span>
      </div>
      <ul class="product-feats">{feats}</ul>
      <div class="product-foot">
        <div class="price"><em>¥</em>{money(low)}<span>/月起</span></div>
        <a class="btn btn-primary" href="/p/{core.esc(product['code'])}">立即选购</a>
      </div>
    </article>""")

    news = "".join(
        f'<a class="news-item" href="/announcements"><span class="news-date">{core.esc(core.fmt_time(a["created_at"], "%m-%d"))}</span>'
        f'<span class="news-title">{core.esc(a["title"])}</span></a>'
        for a in announcements) or '<p class="muted">暂无公告</p>'

    qq = (ctx["settings"].get("contact_qq") or "").strip()
    email = (ctx["settings"].get("contact_email") or "").strip()
    help_rows = ""
    if qq:
        help_rows += '<div><span>客服 QQ</span><span>%s</span></div>' % core.esc(qq)
    if email:
        help_rows += '<div><span>邮箱</span><span>%s</span></div>' % core.esc(email)
    help_rows += '<div><span>工单响应</span><span>平均 10 分钟</span></div>'

    body = f"""
<section class="hero">
  <div class="hero-glow"></div>
  <div class="hero-inner">
    <span class="hero-badge">分钟级开通 · 7×24 运维 · 支付宝扫码</span>
    <h1>高性价比<span class="grad">云服务器</span><br>开箱即用，付款后快速开通</h1>
    <p class="hero-sub">{core.esc(ctx['settings'].get('site_notice') or '注册即享新人优惠，SSD 云盘 + 独享带宽')}</p>
    <div class="hero-actions">
      <a class="btn btn-primary btn-lg" href="/products">浏览全部套餐</a>
      <a class="btn btn-ghost btn-lg" href="/register">免费注册</a>
    </div>
    <div class="hero-stats">
      <div><strong>{core.esc(str(store.users_count()))}+</strong><span>注册用户</span></div>
      <div><strong>{core.esc(str(len(plans_all)))}</strong><span>在售套餐</span></div>
      <div><strong>¥{money(cheapest)}</strong><span>每月起</span></div>
      <div><strong>99.9%</strong><span>可用性承诺</span></div>
    </div>
  </div>
</section>

<section class="section">
  <div class="notice-bar">
    <span class="notice-tag">站点公告</span>
    <div class="notice-body">{news}</div>
    <a class="notice-more" href="/announcements">全部公告 →</a>
  </div>
</section>

<section class="section">
  <div class="section-head"><h2>热门云服务器</h2><a class="link-more" href="/products">查看全部 →</a></div>
  <div class="product-grid">{''.join(cards) or empty_state('还没有上架套餐', '请先到后台添加产品与套餐')}</div>
</section>

<section class="section section-split">
  <div class="feature-list">
    <h2>为什么选择我们</h2>
    <div class="features">
      <div class="feature"><span class="feature-ico">⚡</span><h3>极速交付</h3><p>付款后订单立即进入开通队列，由人工创建实例并下发登录信息，通常几分钟内完成。</p></div>
      <div class="feature"><span class="feature-ico">🛡</span><h3>稳定线路</h3><p>CN2 GIA / BGP 优化线路，含基础 DDoS 防护。</p></div>
      <div class="feature"><span class="feature-ico">🌀</span><h3>自主面板</h3><p>开关机、重装系统、续费、查看流量，全部自助完成。</p></div>
      <div class="feature"><span class="feature-ico">💬</span><h3>工单响应</h3><p>技术工单平均 10 分钟内响应，节假日不间断。</p></div>
    </div>
  </div>
  <aside class="panel news-panel">
    <div class="panel-head"><h3>需要帮助？</h3></div>
    <p class="muted">不知道选哪个配置？把用途和预算告诉客服，我们给你选型建议。</p>
    <div class="help-list">{help_rows}</div>
    <a class="btn btn-ghost btn-block" href="/user/tickets">提交工单</a>
  </aside>
</section>
"""
    return _ok(ctx, "首页", body, active="home")


# ---------------------------------------------------------------- 产品

def _plan_cards(plans, empty_text: str = "该产品暂未配置套餐") -> str:
    """手机端的套餐卡：表格在 390px 宽下 9 列挤不下，价格和购买按钮会滚出屏幕。"""
    if not plans:
        return '<div class="plan-cards"><p class="muted small">%s</p></div>' % core.esc(empty_text)
    cards = []
    for plan in plans:
        stock = ('<span class="stock-ok">有货</span>' if plan["stock"] > 0
                 else '<span class="stock-no">售罄</span>')
        specs = [
            "%s 核" % plan["cpu"],
            "%d GB 内存" % (plan["memory_mb"] // 1024),
            "%s GB SSD" % plan["disk_gb"],
            "%s Mbps" % plan["bandwidth_mbps"],
            "%s GB/月流量" % plan["traffic_gb"],
        ]
        if plan.get("region"):
            specs.append(core.esc(plan["region"]))
        spec_html = "".join("<li>%s</li>" % core.esc(x) for x in specs)
        cards.append(f'''<div class="plan-card">
  <div class="plan-card-top">
    <b>{core.esc(plan["name"])}</b>
    <span class="plan-card-price">¥{money(plan["price_month_cents"])}<span>/月</span></span>
  </div>
  <ul class="plan-card-specs">{spec_html}</ul>
  <div class="plan-card-foot">{stock}
    <a class="btn btn-primary btn-sm" href="/order/new?plan={plan["id"]}">立即选购</a>
  </div>
</div>''')
    return '<div class="plan-cards">%s</div>' % "".join(cards)


def products_page(ctx):
    store = ctx["store"]
    products = store.products()
    blocks = []
    for product in products:
        plans = store.plans(product["id"])
        rows = []
        for plan in plans:
            rows.append(
                "<tr>"
                f"<td><b>{core.esc(plan['name'])}</b><div class='muted small'>{core.esc(plan['region'])}</div></td>"
                f"<td>{plan['cpu']} 核</td><td>{plan['memory_mb'] // 1024} GB</td>"
                f"<td>{plan['disk_gb']} GB</td><td>{plan['bandwidth_mbps']} Mbps</td>"
                f"<td>{plan['traffic_gb']} GB/月</td>"
                f"<td class='price-cell'>¥{money(plan['price_month_cents'])}<span>/月</span></td>"
                f"<td>{'<span class=\"stock-ok\">有货</span>' if plan['stock'] > 0 else '<span class=\"stock-no\">售罄</span>'}</td>"
                f"<td><a class='btn btn-primary btn-sm' href='/order/new?plan={plan['id']}'>购买</a></td>"
                "</tr>")
        blocks.append(f"""
    <section class="section" id="{core.esc(product['code'])}">
      <div class="section-head">
        <div><h2>{core.esc(product.get('icon') or '☁')} {core.esc(product['name'])}</h2>
        <p class="muted">{core.esc(product.get('description') or product.get('tagline') or '')}</p></div>
        <a class="link-more" href="/p/{core.esc(product['code'])}">详情 →</a>
      </div>
      {_plan_cards(plans)}
      <div class="desk-only">{table(['套餐', 'CPU', '内存', '硬盘', '带宽', '流量', '价格', '库存', ''], rows, '该产品暂未配置套餐')}</div>
    </section>""")
    body = f"""<div class="page-head"><h1>云服务器选型</h1><p class="muted">按月/季/年付费，随时升级；付款后进入开通队列，通常几分钟内由人工完成。</p></div>
{''.join(blocks) or empty_state('暂无在售产品', '管理员还没上架产品，请稍后再来。')}"""
    return _ok(ctx, "云服务器", body, active="products")


def product_detail(ctx):
    store = ctx["store"]
    product = store.product_by_code(ctx["params"]["code"])
    if not product:
        return error_page(ctx, "商品不存在", "该产品可能已下架，去列表看看其它机型。", 404)
    plans = store.plans(product["id"])
    rows = []
    for plan in plans:
        rows.append(
            "<tr>"
            f"<td><b>{core.esc(plan['name'])}</b></td>"
            f"<td>{plan['cpu']} 核 / {plan['memory_mb'] // 1024} GB</td>"
            f"<td>{plan['disk_gb']} GB SSD</td>"
            f"<td>{plan['bandwidth_mbps']} Mbps / {plan['traffic_gb']} GB</td>"
            f"<td>{core.esc(plan['region'])}</td>"
            f"<td class='price-cell'>¥{money(plan['price_month_cents'])}<span>/月</span></td>"
            f"<td><a class='btn btn-primary btn-sm' href='/order/new?plan={plan['id']}'>选购</a></td>"
            "</tr>")
    feats = "".join("<li>%s</li>" % core.esc(f) for f in (product.get("features") or []))
    body = f"""
{breadcrumb([('首页', '/'), ('云服务器', '/products'), (product['name'], '')])}
<section class="panel">
  <div class="product-hero">
    <span class="product-icon product-icon-lg">{core.esc(product.get('icon') or '☁')}</span>
    <div>
      <h1>{core.esc(product['name'])}</h1>
      <p class="muted">{core.esc(product.get('tagline') or '')}</p>
      <ul class="product-feats product-feats-row">{feats}</ul>
    </div>
  </div>
  <p class="product-desc">{core.esc(product.get('description') or '')}</p>
  {_plan_cards(plans, "暂无套餐")}
  <div class="desk-only">{table(['套餐', '配置', '系统盘', '带宽/流量', '地域', '价格', ''], rows, '暂无套餐')}</div>
</section>
<section class="section">
  <h2>常见问题</h2>
  <div class="faq">
    <details><summary>多久能开通？</summary><p>付款后订单进入开通队列，由人工为你创建实例并下发 IP 与初始密码，通常几分钟内完成，忙时不超过 2 小时。开通后会发邮件通知，「我的云主机」里也能看到服务器信息。</p></details>
    <details><summary>可以更换系统吗？</summary><p>可以。在「我的云主机」里点重装并选择目标系统，提交后由人工执行（会清空数据，请先备份）。</p></details>
    <details><summary>支持退款吗？</summary><p>开通后 24 小时内且未违反使用条款可申请原路退款，详见服务条款。</p></details>
  </div>
</section>"""
    return _ok(ctx, product["name"], body, active="products")


# ---------------------------------------------------------------- 下单

def checkout(ctx):
    store = ctx["store"]
    if not store.realname_ok(ctx["user"]):
        return redirect_with(store, "/user/verify", "warn", "购买云服务器前请先完成实名认证")
    plan_id = core.safe_int(ctx["query"].get("plan"))
    plan = store.plan_by_id(plan_id)
    if not plan or plan["status"] != "active":
        return redirect_with(store, "/products", "warn", "套餐不存在或已下架")
    if plan["stock"] <= 0:
        return redirect_with(store, "/products", "warn", "该套餐已售罄")
    product = store.product_by_id(plan["product_id"])
    months = core.safe_int(ctx["query"].get("months"), 1)
    if months not in (1, 3, 6, 12):
        months = 1
    amount = store.plan_price(plan, months)
    os_list = plan.get("os_list") or OS_CHOICES
    coupon_hint = _available_coupon_hint(store, ctx["user"]["id"])
    body = f"""
{breadcrumb([('首页', '/'), ('云服务器', '/products'), (product['name'] if product else '套餐', ''), ('确认订单', '')])}
<datalist id="os-list">{''.join('<option value="%s">' % core.esc(o) for o in os_list)}</datalist>
<section class="checkout-grid">
  <form class="panel" method="post" action="/order/new">
    {csrf_field(ctx)}
    <input type="hidden" name="plan_id" value="{plan['id']}">
    <h2>确认配置</h2>
    <div class="spec-summary">
      <div><span>CPU</span><b>{plan['cpu']} 核</b></div>
      <div><span>内存</span><b>{plan['memory_mb'] // 1024} GB</b></div>
      <div><span>硬盘</span><b>{plan['disk_gb']} GB SSD</b></div>
      <div><span>带宽</span><b>{plan['bandwidth_mbps']} Mbps</b></div>
      <div><span>流量</span><b>{plan['traffic_gb']} GB/月</b></div>
      <div><span>地域</span><b>{core.esc(plan['region'])}</b></div>
    </div>
    <div class="form-grid">
      {field('购买时长', 'months', str(months), options=[(v, l) for v, l in MONTH_OPTIONS])}
      {field('操作系统', 'os_name', os_list[0] if os_list else 'Ubuntu 22.04', options=[(o, o) for o in os_list])}
      {field('主机名', 'hostname', 'kj-vps-' + core.gen_short(4), placeholder='仅字母数字与短横线', hint='用于实例显示名，可留空')}
      {field('优惠码', 'coupon', '', placeholder='有优惠码填这里', hint=coupon_hint)}
    </div>
    <label class="checkbox"><input type="checkbox" required> 我已阅读并同意 <a href="/help#tos" target="_blank">服务条款</a></label>
    <button class="btn btn-primary btn-lg btn-block" type="submit">提交订单</button>
  </form>
  <aside class="panel panel-summary">
    <h3>订单摘要</h3>
    <div class="sum-row"><span>套餐</span><b>{core.esc(plan['name'])}</b></div>
    <div class="sum-row"><span>配置</span><b>{plan['cpu']}核 {plan['memory_mb'] // 1024}G {plan['disk_gb']}G</b></div>
    <div class="sum-row"><span>周期</span><b id="sum-months">{months} 个月</b></div>
    <div class="sum-row sum-total"><span>应付</span><b>¥<span id="sum-total">{money(amount)}</span></b></div>
    <p class="muted small">支持余额支付与支付宝扫码；付款后进入开通队列，通常几分钟内完成。</p>
    <div class="trust-list">
      <span>✓ 快速开通</span><span>✓ 24 小时可退</span><span>✓ 工单支持</span>
    </div>
  </aside>
</section>
<script>
(function(){{
  var prices = {{1:{plan['price_month_cents']/100},3:{(store.plan_price(plan,3))/100},6:{(store.plan_price(plan,6))/100},12:{(store.plan_price(plan,12))/100}}};
  var sel = document.querySelector('[name=months]'), out = document.getElementById('sum-total'), lab = document.getElementById('sum-months');
  if(!sel) return;
  sel.addEventListener('change', function(){{
    var v = parseInt(sel.value,10) || 1;
    out.textContent = (prices[v]||prices[1]).toFixed(2);
    lab.textContent = v + ' 个月';
  }});
}})();
</script>"""
    return _ok(ctx, "确认订单", body)


def checkout_submit(ctx):
    store = ctx["store"]
    user = ctx["user"]
    form = ctx["form"]
    if not store.realname_ok(user):
        return redirect_with(store, "/user/verify", "warn", "购买云服务器前请先完成实名认证")
    plan = store.plan_by_id(core.safe_int(form.get("plan_id")))
    if not plan or plan["status"] != "active":
        return redirect_with(store, "/products", "danger", "套餐不存在或已下架")
    months = core.safe_int(form.get("months"), 1)
    if months not in (1, 3, 6, 12):
        months = 1
    coupon = None
    code = (form.get("coupon") or "").strip().upper()
    if code:
        amount = store.plan_price(plan, months)
        ok, msg, coupon = store.coupon_check(code, user["id"], amount)
        if not ok:
            return redirect_with(store, "/order/new?plan=%d&months=%d" % (plan["id"], months), "danger", msg)
    hostname = (form.get("hostname") or "").strip()[:40] or ("kj-" + core.gen_short(6))
    order = store.order_create(user["id"], plan, months, form.get("os_name") or "", hostname, coupon)
    if coupon:
        store.coupon_consume(coupon, user["id"], order["order_no"])
    store.audit(user["id"], "create_order", order["order_no"], plan["name"], ctx["ip"])
    return redirect("/pay/" + order["order_no"])


_ORDER_KIND_LABELS = {"purchase": "新购", "renew": "续费", "recharge": "余额充值", "upgrade": "升级"}


def _order_kind_label(order: dict) -> str:
    return _ORDER_KIND_LABELS.get(str(order.get("type") or "purchase"), "新购")


def _traffic_reset_text(service: dict, store) -> str:
    """流量多久重置一次：下次重置时间 / 已关闭。"""
    days = store.get_int("traffic_reset_days", 30)
    if days <= 0:
        return "不自动重置"
    last = core.parse_time(service.get("traffic_reset_at") or "")
    if not last:
        return "每 %d 天" % days
    nxt = last + core.timedelta(days=days)
    return "每 %d 天（下次 %s）" % (days, nxt.strftime("%Y-%m-%d"))


def _available_coupon_hint(store, user_id: int, limit: int = 3) -> str:
    """结算页的优惠码提示：把当前能用的优惠码列出来（最多 3 个）。

    用户看不到自己有什么码是很常见的体验缺口 —— 全站券本来就该露出来。
    """
    now = core.now_str()
    rows = store.q(
        "SELECT * FROM coupons WHERE status='active'"
        " AND (max_uses=0 OR used < max_uses)"
        " AND (expires_at IS NULL OR expires_at='' OR expires_at >= ?)"
        " ORDER BY id DESC LIMIT 20", (now,))
    usable = []
    for row in rows:
        if core.safe_int(row["per_user"]) > 0:
            used = core.safe_int(store.scalar(
                "SELECT COUNT(*) FROM coupon_uses WHERE coupon_id=? AND user_id=?",
                (row["id"], user_id)))
            if used >= core.safe_int(row["per_user"]):
                continue
        usable.append(row)
        if len(usable) >= limit:
            break
    if not usable:
        return ""
    parts = []
    for row in usable:
        if row["kind"] == "percent":
            face = "%.0f%% 折扣" % (core.safe_int(row["value"]) / 100.0)
        else:
            face = "立减 ¥%s" % core.money(row["value"])
        if core.safe_int(row["min_cents"]):
            face += "（满 ¥%s）" % core.money(row["min_cents"])
        parts.append("%s %s" % (core.esc(row["code"]), face))
    return "可用：" + " · ".join(parts)


RENEW_TERMS = ((1, "1 个月"), (3, "3 个月"), (6, "6 个月"), (12, "1 年"))


def user_service_renew(ctx):
    """续费页：选时长 → 建续费单 → 去支付。"""
    store = ctx["store"]
    service = store.service_detail(core.safe_int(ctx["params"]["sid"]))
    if not service or service["user_id"] != ctx["user"]["id"]:
        return error_page(ctx, "实例不存在", "", 404)
    plan = service.get("plan") or {}
    rows = []
    for months, label in RENEW_TERMS:
        price = store.plan_price(plan, months) if plan else 0
        rows.append("""<form method="post" action="/user/services/%d/renew" class="renew-row">
      %s<input type="hidden" name="months" value="%d">
      <span class="renew-term">%s</span>
      <span class="renew-price">¥%s</span>
      <button class="btn btn-primary btn-sm" type="submit">续费</button>
    </form>""" % (service["id"], csrf_field(ctx), months, core.esc(label), core.money(price)))
    body = f"""
{breadcrumb([('用户中心', '/user'), ('我的云主机', '/user/services'), (service['name'], ''), ('续费', '')])}
<section class="panel">
  <div class="panel-head"><h1>续费 {core.esc(service['name'])}</h1>{status_pill(service['status'])}</div>
  <div class="kv-grid">
    <div><span>实例编号</span><b>{core.esc(service['service_no'])}</b></div>
    <div><span>当前套餐</span><b>{core.esc(plan.get('name') or '-')}</b></div>
    <div><span>到期时间</span><b>{core.fmt_time(service['expire_at'])}（{core.days_left(service['expire_at'])} 天）</b></div>
    <div><span>续费方式</span><b>在原到期时间上顺延，不会新建机器</b></div>
  </div>
  <p class="muted small">续费从「当前到期时间」往后加；已过期的实例续费后立即恢复可用。付款成功后自动生效，无需等待。</p>
</section>
<section class="panel">
  <h3>选择时长</h3>
  {''.join(rows)}
</section>"""
    return _ok(ctx, "续费 " + service["name"], body)


def user_service_renew_submit(ctx):
    store = ctx["store"]
    service = store.service_detail(core.safe_int(ctx["params"]["sid"]))
    if not service or service["user_id"] != ctx["user"]["id"]:
        return error_page(ctx, "实例不存在", "", 404)
    if service["status"] == "terminated":
        return redirect_with(store, "/user/services/%d" % service["id"], "danger",
                             "这台机器已销毁，不能再续费")
    plan = service.get("plan")
    if not plan:
        return redirect_with(store, "/user/services/%d" % service["id"], "danger", "套餐信息丢失，请联系客服")
    months = core.safe_int(ctx["form"].get("months"), 1)
    if months not in (1, 3, 6, 12):
        months = 1
    order = store.renew_order_create(ctx["user"]["id"], service, plan, months)
    store.audit(ctx["user"]["id"], "create_renew_order", order["order_no"],
                "%s +%d 月" % (service["service_no"], months), ctx["ip"])
    return redirect("/pay/" + order["order_no"])


def order_detail(ctx):
    store = ctx["store"]
    order = store.order_detail(ctx["params"]["no"])
    if not order or (order["user_id"] != ctx["user"]["id"] and ctx["user"].get("role") != "admin"):
        return error_page(ctx, "订单不存在", "请确认订单号是否正确", 404)
    plan = order.get("plan") or {}
    wait_html = ""
    if order["status"] == "paid":
        wait_html = ('<div class="alert alert-info">已收到付款，正在为你开通。'
                     '开通完成后会发邮件给你（含 IP、账号、初始密码），也可以随时刷新本页看进度；'
                     '超过 2 小时还没开通请提交工单催一下。</div>')
    elif order["status"] == "provisioning":
        wait_html = '<div class="alert alert-info">正在开通中，通常几分钟内完成。</div>'
    body = f"""
{breadcrumb([('首页', '/'), ('我的订单', '/user/orders'), (order['order_no'], '')])}
<section class="panel">
  <div class="panel-head"><h1>订单 {core.esc(order['order_no'])}</h1>{status_pill(order['status'])}</div>
  <div class="kv-grid">
    <div><span>类型</span><b>{_order_kind_label(order)}</b></div>
    <div><span>套餐</span><b>{core.esc(plan.get('name') or '-')}</b></div>
    <div><span>配置</span><b>{plan.get('cpu','-')}核 {int(plan.get('memory_mb',0))//1024 if plan else '-'}G {plan.get('disk_gb','-')}G</b></div>
    <div><span>周期</span><b>{order['months']} 个月</b></div>
    <div><span>下单时间</span><b>{core.fmt_time(order['created_at'])}</b></div>
    <div><span>订单金额</span><b>¥{money(order['amount_cents'])}</b></div>
    <div><span>优惠</span><b>-¥{money(order['discount_cents'])}</b></div>
    <div><span>实付</span><b class="text-accent">¥{money(order['total_cents'])}</b></div>
    <div><span>支付方式</span><b>{core.esc(order.get('pay_method') or '-')}</b></div>
  </div>
  {f'<div class="alert alert-warn">开通失败：{core.esc(order["error_msg"])}</div>' if order.get('error_msg') else ''}
  {wait_html}
  <div class="btn-row">
    {('<a class="btn btn-primary" href="/pay/' + order['order_no'] + '">去支付</a>') if order['status'] == 'pending' else ''}
    {('<a class="btn btn-ghost" href="/user/services">查看我的云主机</a>') if order['status'] == 'active' else ''}
  </div>
</section>
<section class="panel">
  <h3>开通流程</h3>
  <ol class="steps">
    <li class="{'done' if order['status'] != 'pending' else ''}">提交订单</li>
    <li class="{'done' if order['status'] in ('paid','provisioning','active') else ''}">完成支付</li>
    <li class="{'done' if order['status'] in ('provisioning','active') else ''}">上游创建实例</li>
    <li class="{'done' if order['status'] == 'active' else ''}">交付可用</li>
  </ol>
</section>"""
    return _ok(ctx, "订单详情", body)


def order_cancel(ctx):
    store = ctx["store"]
    order = store.order_by_no(ctx["params"]["no"])
    if not order or order["user_id"] != ctx["user"]["id"]:
        return redirect_with(store, "/user/orders", "danger", "订单不存在")
    if order["status"] == "pending":
        store.order_set_status(order["order_no"], "closed")
        store.audit(ctx["user"]["id"], "cancel_order", order["order_no"], "", ctx["ip"])
        return redirect_with(store, "/user/orders", "ok", "订单已取消")
    return redirect_with(store, "/order/" + order["order_no"], "warn", "该订单当前状态不能取消")


# ---------------------------------------------------------------- 支付

def pay_page(ctx):
    store = ctx["store"]
    order = store.order_detail(ctx["params"]["no"])
    if not order or order["user_id"] != ctx["user"]["id"]:
        return error_page(ctx, "订单不存在", "", 404)
    if order["status"] != "pending":
        return redirect_with(store, "/order/" + order["order_no"], "info", "该订单已支付或已关闭")
    epay = ctx["epay"]
    methods = epay.methods()
    balance = core.safe_int(ctx["user"].get("balance_cents"))
    method_cards = "".join(
        f'<label class="pay-method"><input type="radio" name="method" value="{m["id"]}"'
        f'{" checked" if i == 0 else ""}><span class="pm-name">{core.esc(m["label"])}</span></label>'
        for i, m in enumerate(methods))
    if not methods:
        method_cards = '<p class="muted">尚未配置在线支付方式，可用余额支付或联系客服。</p>'
    body = f"""
{breadcrumb([('首页', '/'), ('我的订单', '/user/orders'), ('收银台', '')])}
<section class="pay-grid">
  <form class="panel" method="post" action="/pay/{order['order_no']}">
    {csrf_field(ctx)}
    <h1>收银台</h1>
    <div class="pay-amount"><em>¥</em>{money(order['total_cents'])}</div>
    <p class="muted">订单号 {core.esc(order['order_no'])} · {core.esc((order.get('plan') or {}).get('name') or '')}</p>
    <div class="divider"></div>
    <h3>选择支付方式</h3>
    <div class="pay-methods">{method_cards}</div>
    <button class="btn btn-primary btn-lg btn-block" type="submit" name="method" value="online">前往支付</button>
  </form>
  <aside class="panel panel-summary">
    <h3>余额支付</h3>
    <p>当前余额：<b class="text-accent">¥{money(balance)}</b></p>
    <form method="post" action="/pay/{order['order_no']}">
      {csrf_field(ctx)}
      <input type="hidden" name="method" value="balance">
      <button class="btn btn-ghost btn-block" type="submit" {'disabled' if balance < order['total_cents'] else ''}>
        {'余额不足，差 ¥' + money(order['total_cents'] - balance) if balance < order['total_cents'] else '用余额支付 ¥' + money(order['total_cents'])}
      </button>
    </form>
    <div class="divider"></div>
    <h3>已经付过了？</h3>
    <p class="muted small">扫码付款后网关会自动回调入账。若几分钟仍未到账，点下面按钮主动查一次单（静态收款码必须用这个确认）。</p>
    <form method="post" action="/pay/{order['order_no']}/check">
      {csrf_field(ctx)}
      <button class="btn btn-block" type="submit">我已完成支付，刷新状态</button>
    </form>
    <div class="divider"></div>
    <p class="muted small">{core.esc(ctx['settings'].get('manual_pay_text') or '')}</p>
  </aside>
</section>"""
    return _ok(ctx, "收银台", body)


def pay_submit(ctx):
    store = ctx["store"]
    order = store.order_by_no(ctx["params"]["no"])
    if not order or order["user_id"] != ctx["user"]["id"]:
        return error_page(ctx, "订单不存在", "", 404)
    if order["status"] != "pending":
        return redirect_with(store, "/order/" + order["order_no"], "info", "该订单已支付或已关闭")

    method = (ctx["form"].get("method") or "online").strip()
    if method == "balance":
        balance = core.safe_int(ctx["user"].get("balance_cents"))
        if balance < order["total_cents"]:
            return redirect_with(store, "/pay/" + order["order_no"], "danger", "余额不足")
        store.user_balance_add(order["user_id"], -order["total_cents"], "订单支付 %s" % order["order_no"], order["order_no"])
        store.order_mark_paid(order["order_no"], "BALANCE-" + order["order_no"], "balance", "balance")
        _after_paid(store, ctx, order["order_no"], just_paid=True)
        return redirect_with(store, "/order/" + order["order_no"], "ok", "支付成功，正在为你开通")

    epay = ctx["epay"]
    if not epay.configured:
        return redirect_with(store, "/pay/" + order["order_no"], "danger",
                             "在线支付未配置（后台→设置→支付），可用余额支付")
    # 本站只接支付宝当面付，不管前端传什么都按 alipay 走
    pay_method = "alipay"
    root = (ctx["settings"].get("site_url") or "").rstrip("/")
    if not root:
        root = "https://%s" % (ctx["settings"].get("domain") or "")
    notify = root + "/epay/notify"
    back = root + "/epay/return"
    url = epay.build_submit(order, pay_method, notify, back)
    store.audit(order["user_id"], "pay_start", order["order_no"], pay_method, ctx["ip"])
    return redirect(url)


def pay_check(ctx):
    """主动查单：静态收款码没有异步回调，靠这里让买家自己触发确认。"""
    store = ctx["store"]
    order = store.order_by_no(ctx["params"]["no"])
    if not order or order["user_id"] != ctx["user"]["id"]:
        return error_page(ctx, "订单不存在", "请确认订单号是否正确", 404)
    if order["status"] != "pending":
        return redirect_with(store, "/order/" + order["order_no"], "info", "该订单已支付或已关闭")
    epay = ctx["epay"]
    if not epay.configured:
        return redirect_with(store, "/pay/" + order["order_no"], "danger", "在线支付未配置")
    data = epay.query(order["order_no"]) or {}
    if core.safe_int(data.get("code")) != 1:
        return redirect_with(store, "/pay/" + order["order_no"], "danger",
                             "查单失败：%s" % (data.get("msg") or "支付网关无响应"))
    paid = (core.safe_int(data.get("status")) == 1
            or str(data.get("trade_status") or "").upper() in ("TRADE_SUCCESS", "TRADE_FINISHED"))
    if not paid:
        return redirect_with(store, "/pay/" + order["order_no"], "warn",
                             "网关还没有收到这笔付款，请过一会儿再点一次；仍未到账请提交工单，我们会人工核对")
    paid_order = store.order_mark_paid(order["order_no"], str(data.get("trade_no") or ""),
                                       str(data.get("type") or ""), core.dump_json(data))
    _after_paid(store, ctx, order["order_no"],
                just_paid=bool((paid_order or {}).get("_just_paid")))
    core.log("主动查单确认到账：%s" % order["order_no"])
    return redirect_with(store, "/order/" + order["order_no"], "ok", "支付已确认，正在为你开通")


def _notify_paid(store, order: dict) -> None:
    """付款成功后发两封邮件：用户「已收到付款」，管理员「有新单待开通」。

    发信失败只打日志，绝不影响订单状态与开通流程。
    """
    plan = store.plan_by_id(order.get("plan_id")) or {}
    user = store.user_by_id(order.get("user_id")) or {}
    for label, func in (("用户", mailer.notify_order_paid),
                        ("管理员", mailer.notify_admin_new_order)):
        try:
            ok, msg = func(store, order, user, plan)
            if not ok:
                core.log("%s付款通知未发出 %s：%s" % (label, order["order_no"], msg), "WARN")
        except Exception as exc:  # noqa: BLE001
            core.log("%s付款通知异常 %s：%s" % (label, order["order_no"], exc), "WARN")


def _after_paid(store, ctx, order_no: str, just_paid: bool = False) -> None:
    """支付成功后的分流：充值单加余额，购买单入队开通。"""
    order = store.order_by_no(order_no)
    if not order:
        return
    if order.get("type") == "recharge":
        # 回调可能重复到达（notify + return 各来一次），靠 ref 唯一性防重复加钱
        if store.balance_log_exists(order_no):
            core.log("充值单 %s 已入过账，跳过" % order_no)
            return
        store.user_balance_add(order["user_id"], core.safe_int(order["total_cents"]),
                               "余额充值 %s" % order_no, order_no)
        core.log("余额充值到账：%s ¥%s" % (order_no, core.money(order["total_cents"])))
        return
    if order.get("type") == "renew":
        # 续费单：不新建实例，只给这台机器加时长
        sid = core.safe_int(order.get("service_id"))
        months = core.safe_int(order.get("months"), 1)
        try:
            ok, msg = ctx["provisioner"].renew(sid, months, order.get("user_id"), via_order=order)
        except Exception as exc:  # noqa: BLE001
            core.log("续费失败 %s：%s" % (order_no, exc), "ERROR")
            return
        if not ok:
            store.order_set_status(order_no, "failed", str(msg)[:300])
            core.log("续费失败 %s：%s" % (order_no, msg), "ERROR")
        else:
            core.log("续费成功：%s +%d 个月（%s）" % (order_no, months, msg))
        return
    # 付款通知：只在这一单刚变成已支付时发一次（易支付会同时打 notify 和 return）
    if just_paid:
        _notify_paid(store, order)
    if store.get_bool("auto_provision", True):
        try:
            ctx["provisioner"].enqueue(order_no)
        except Exception:  # noqa: BLE001
            core.log("开通入队失败 %s" % order_no, "WARN")


def epay_notify(ctx):
    store = ctx["store"]
    params = dict(ctx["query"])
    params.update(ctx["form"])
    epay = ctx["epay"]
    ok, msg = epay.verify(params)
    order_no = params.get("out_trade_no") or ""
    trade_no = params.get("trade_no") or ""
    if not ok:
        store.audit(None, "epay_notify_bad_sign", order_no, msg, ctx["ip"])
        return 200, {"Content-Type": "text/plain; charset=utf-8"}, "fail"
    order = store.order_by_no(order_no)
    if not order:
        return 200, {"Content-Type": "text/plain; charset=utf-8"}, "fail"
    paid_cents = core.yuan_to_cents(params.get("money"))
    if paid_cents and paid_cents < order["total_cents"]:
        store.audit(None, "epay_amount_mismatch", order_no, "%s < %s" % (paid_cents, order["total_cents"]), ctx["ip"])
        return 200, {"Content-Type": "text/plain; charset=utf-8"}, "fail"
    if str(params.get("trade_status") or "").upper() not in ("TRADE_SUCCESS", "TRADE_FINISHED", ""):
        return 200, {"Content-Type": "text/plain; charset=utf-8"}, "success"
    paid_order = store.order_mark_paid(order_no, trade_no, params.get("type") or "",
                                       core.dump_json(params))
    _after_paid(store, ctx, order_no, just_paid=bool((paid_order or {}).get("_just_paid")))
    core.log("易支付回调成功：%s trade_no=%s" % (order_no, trade_no))
    return 200, {"Content-Type": "text/plain; charset=utf-8"}, "success"


def epay_return(ctx):
    store = ctx["store"]
    params = dict(ctx["query"])
    epay = ctx["epay"]
    order_no = params.get("out_trade_no") or ""
    ok, _ = epay.verify(params)
    order = store.order_by_no(order_no)
    if ok and order and order["status"] == "pending" and str(params.get("trade_status") or "").upper() == "TRADE_SUCCESS":
        paid_order = store.order_mark_paid(order_no, params.get("trade_no") or "",
                                           params.get("type") or "", core.dump_json(params))
        _after_paid(store, ctx, order_no, just_paid=bool((paid_order or {}).get("_just_paid")))
    if not order:
        return redirect_with(store, "/user/orders", "warn", "未找到对应订单")
    level = "ok" if order.get("status") in ("paid", "provisioning", "active") else "info"
    return redirect_with(store, "/order/" + order_no, level, "支付已完成，正在处理")


# ---------------------------------------------------------------- 公告 / 帮助

def announcements_page(ctx):
    store = ctx["store"]
    items = store.announcements(only_active=True, limit=50)
    cards = "".join(f"""
    <article class="panel news-article">
      <div class="panel-head"><h3>{core.esc(a['title'])}</h3><span class="muted small">{core.fmt_time(a['created_at'])}</span></div>
      <p class="pre-line">{core.esc(a['body'])}</p>
    </article>""" for a in items) or empty_state("暂无公告")
    return _ok(ctx, "公告", f'<div class="page-head"><h1>服务公告</h1></div>{cards}', active="news")


def help_page(ctx):
    tos = ctx["settings"].get("tos") or ""
    body = f"""
<div class="page-head"><h1>帮助中心</h1><p class="muted">常见问题、开通流程与售后政策</p></div>
<section class="help-grid">
  <div class="panel">
    <h2>如何开通一台云服务器</h2>
    <ol class="steps steps-vertical">
      <li><b>注册账号</b>：邮箱注册，支持邀请码。</li>
      <li><b>选购套餐</b>：在「云服务器」页选择地域与配置。</li>
      <li><b>支付订单</b>：余额或支付宝扫码。</li>
      <li><b>等待开通</b>：付款后订单进入开通队列，由人工创建实例，通常几分钟内完成，忙时不超过 2 小时。开通后会发邮件通知。</li>
      <li><b>登录使用</b>：在「我的云主机」查看 IP 与初始密码。</li>
    </ol>
  </div>
  <div class="panel">
    <h2>售后与退款</h2>
    <div class="faq">
      <details><summary>可以退款吗？</summary><p>开通后 24 小时内、未违反条款可申请退款，按未使用天数折算。</p></details>
      <details><summary>流量超了会怎样？</summary><p>超出套餐流量后限速，可在用户中心升级或购买加油包。</p></details>
      <details><summary>数据会丢吗？</summary><p>请自行做好备份。销毁实例后数据不可恢复。</p></details>
    </div>
  </div>
</section>
<section class="panel" id="tos"><h2>服务条款</h2><p class="pre-line muted">{core.esc(tos)}</p></section>"""
    return _ok(ctx, "帮助中心", body, active="help")


# ---------------------------------------------------------------- 登录注册

def login_page(ctx):
    if ctx["user"]:
        return redirect("/user")
    return _ok(ctx, "登录", f"""
<section class="auth-wrap">
  <form class="panel auth-card" method="post" action="/login">
    {csrf_field(ctx)}
    <h1>欢迎回来</h1>
    <p class="muted">登录后可管理云主机与订单</p>
    {field('邮箱 / 账号', 'login', ctx['query'].get('login', ''), required=True, placeholder='邮箱或账号名')}
    {field('密码', 'password', '', type='password', required=True, placeholder='输入密码')}
    <input type="hidden" name="next" value="{core.esc(ctx['query'].get('next', '/user'))}">
    <button class="btn btn-primary btn-block btn-lg" type="submit">登录</button>
    <p class="auth-alt"><a href="/forgot">忘记密码？</a></p>
    <p class="auth-alt">还没有账号？<a href="/register">立即注册</a></p>
  </form>
</section>""")


def login_submit(ctx):
    store = ctx["store"]
    login = (ctx["form"].get("login") or "").strip()
    password = ctx["form"].get("password") or ""
    user = store.user_by_login(login)
    if not user or not core.verify_password(password, user["password_hash"], user["salt"]):
        store.audit(user["id"] if user else None, "login_fail", login, "", ctx["ip"])
        return redirect_with(store, "/login", "danger", "账号或密码错误")
    if user["status"] != "active":
        return redirect_with(store, "/login", "danger", "账号已被禁用，请联系客服")
    token = store.session_create(user["id"], "web", ctx["ip"], ctx["ua"])
    store.user_update(user["id"], last_login_at=core.now_str(), last_ip=ctx["ip"])
    store.audit(user["id"], "login", login, "", ctx["ip"])
    nxt = ctx["form"].get("next") or "/user"
    if not nxt.startswith("/"):
        nxt = "/user"
    _, headers, body = redirect(nxt)
    headers["_set_cookie"] = "sid=%s; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax" % token
    return 302, headers, body



# ---------------------------------------------------------------- 找回密码

def forgot_page(ctx):
    if ctx["user"]:
        return redirect("/user")
    return _ok(ctx, "找回密码", f"""
<section class="auth-wrap">
  <form class="panel auth-card" method="post" action="/forgot">
    {csrf_field(ctx)}
    <h1>找回密码</h1>
    <p class="muted">输入注册时填写的邮箱或账号名</p>
    {field('账号', 'account', ctx['query'].get('account', ''), required=True, placeholder='邮箱 / 账号')}
    <button class="btn btn-primary btn-block btn-lg" type="submit">提交申请</button>
    <p class="auth-alt">想起来了？<a href="/login">返回登录</a></p>
  </form>
</section>""")

def forgot_submit(ctx):
    store = ctx["store"]
    account = (ctx["form"].get("account") or "").strip()
    user = store.user_by_login(account) if account else None
    if user and user.get("status") == "active":
        target = user.get("email") or ""
        channel = "email" if core.is_email(target) else "manual"
        rec = store.reset_create(user["id"], channel, target, ctx["ip"])
        site = store.get("site_name") or "KJ云主机"
        link = ((store.get("site_url") or "").rstrip("/")) + "/reset?token=" + rec.get("token", "")
        minutes = store.get_int("reset_expire_minutes", 30)
        if channel == "email":
            mailer.send_mail(
                store, target, "【%s】找回密码" % site,
                "%s\n\n你正在找回 %s 的登录密码，请打开下面的链接设置新密码（%d 分钟内有效，仅可使用一次）：\n%s\n\n如果这不是你本人的操作，请忽略本邮件。"
                % (site, account, minutes, link))
        store.audit(user["id"], "reset_request", account, channel, ctx["ip"])
    # 无论账号是否存在都返回同一提示，避免被用来探测注册邮箱
    return redirect_with(
        store, "/forgot", "ok",
        "如果该账号存在，重置指引已经发出。若长时间未收到邮件，请提交工单或联系客服获取重置链接。")

def reset_page(ctx):
    store = ctx["store"]
    token = (ctx["query"].get("token") or "").strip()
    rec = store.reset_valid(token)
    if not rec:
        return error_page(ctx, "链接已失效", "该重置链接不存在、已被使用或已过期，请重新申请。", 400)
    who = rec.get("user_name") or rec.get("email") or ("用户 #%s" % rec.get("user_id"))
    return _ok(ctx, "重置密码", f"""
<section class="auth-wrap">
  <form class="panel auth-card" method="post" action="/reset">
    {csrf_field(ctx)}
    <h1>设置新密码</h1>
    <p class="muted">正在为 {core.esc(who)} 重置密码</p>
    <input type="hidden" name="token" value="{core.esc(token)}">
    {field('新密码', 'password', '', type='password', required=True, placeholder='至少 8 位', hint='建议字母+数字组合')}
    {field('确认新密码', 'password2', '', type='password', required=True, placeholder='再输入一次')}
    <button class="btn btn-primary btn-block btn-lg" type="submit">确认重置</button>
    <p class="auth-alt"><a href="/login">返回登录</a></p>
  </form>
</section>""")

def reset_submit(ctx):
    store = ctx["store"]
    token = (ctx["form"].get("token") or "").strip()
    rec = store.reset_valid(token)
    if not rec:
        return error_page(ctx, "链接已失效", "该重置链接不存在、已被使用或已过期，请重新申请。", 400)
    password = ctx["form"].get("password") or ""
    password2 = ctx["form"].get("password2") or ""
    if len(password) < 8:
        return redirect_with(store, "/reset?token=" + token, "danger", "密码至少 8 位")
    if password != password2:
        return redirect_with(store, "/reset?token=" + token, "danger", "两次输入的密码不一致")
    uid = core.safe_int(rec.get("user_id"))
    store.user_set_password(uid, password)
    store.reset_consume(rec["id"])
    store.session_delete_user(uid)
    store.audit(uid, "reset_password", str(uid), "by_token", ctx["ip"])
    return redirect_with(store, "/login", "ok", "密码已重置，请用新密码登录")

def register_page(ctx):
    if ctx["user"]:
        return redirect("/user")
    if not ctx["settings"].get("register_enabled", "1") == "1":
        return error_page(ctx, "暂停注册", "站点当前关闭了新用户注册，请联系客服。", 403)
    return _ok(ctx, "注册", f"""
<section class="auth-wrap">
  <form class="panel auth-card" method="post" action="/register">
    {csrf_field(ctx)}
    <h1>创建账号</h1>
    <p class="muted">注册即可下单购买云服务器</p>
    {field('邮箱', 'login', ctx['query'].get('login', ''), required=True, placeholder='you@example.com')}
    {field('昵称', 'name', '', placeholder='可留空')}
    {field('密码', 'password', '', type='password', required=True, placeholder='至少 8 位，建议字母+数字', hint='密码至少 8 位')}
    {field('重复密码', 'password2', '', type='password', required=True, placeholder='再输入一次')}
    {field('邀请码（可选）', 'invite', ctx['query'].get('invite', ''), placeholder='填写可享优惠')}
    <label class="checkbox"><input type="checkbox" name="agree" required> 我已阅读并同意 <a href="/help#tos">服务条款</a></label>
    <button class="btn btn-primary btn-block btn-lg" type="submit">注册</button>
    <p class="auth-alt">已有账号？<a href="/login">直接登录</a></p>
  </form>
</section>""")


def register_submit(ctx):
    store = ctx["store"]
    if not store.get_bool("register_enabled", True):
        return redirect_with(store, "/register", "danger", "站点已关闭注册")
    form = ctx["form"]
    login = (form.get("login") or "").strip()
    password = form.get("password") or ""
    if not core.is_email(login):
        return redirect_with(store, "/register", "danger", "请输入正确的邮箱地址（例如 name@example.com）")
    if len(password) < 8:
        return redirect_with(store, "/register", "danger", "密码至少 8 位")
    if password != (form.get("password2") or ""):
        return redirect_with(store, "/register", "danger", "两次输入的密码不一致")
    if store.user_by_login(login):
        return redirect_with(store, "/register", "danger", "该账号已注册，请直接登录")
    user = store.user_create(login, password, form.get("name") or "", ctx["ip"])
    inviter = store.user_bind_inviter(user["id"], form.get("invite") or "")
    if inviter:
        bonus = store.get_int("invite_bonus_cents", 500)
        if bonus > 0:
            store.user_balance_add(inviter["id"], bonus, "邀请返利：%s" % login, "INVITE-%d" % user["id"])
    store.audit(user["id"], "register", login, "invite_by=%s" % (inviter["id"] if inviter else ""), ctx["ip"])
    token = store.session_create(user["id"], "web", ctx["ip"], ctx["ua"])
    _, headers, body = redirect_with(store, "/user", "ok", "注册成功，欢迎加入！")
    headers["_set_cookie"] = "sid=%s; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax" % token
    return 302, headers, body


def logout(ctx):
    """退出登录：前台后台一起退，并删除服务端会话记录。"""
    store = ctx["store"]
    user = ctx.get("user") or {}
    if user.get("id"):
        store.audit(user["id"], "logout", "", "", ctx["ip"])
    cookies = ctx.get("cookies") or {}
    for name in ("sid", "asid"):
        token = cookies.get(name, "")
        if token:
            store.session_delete(token)
    _, headers, body = redirect("/")
    headers["_set_cookie"] = ["sid=; Path=/; Max-Age=0", "asid=; Path=/; Max-Age=0"]
    return 302, headers, body


# ---------------------------------------------------------------- 用户中心

def _user_nav(active: str) -> str:
    items = [("/user", "概览", "home"), ("/user/services", "我的云主机", "services"),
             ("/user/orders", "订单", "orders"), ("/user/balance", "余额", "balance"),
             ("/user/recharge", "充值", "recharge"),
             ("/user/verify", "实名认证", "verify"),
             ("/user/tickets", "工单", "tickets"), ("/user/invite", "邀请", "invite")]
    links = "".join('<a class="side-link%s" href="%s">%s</a>' % (" is-active" if k == active else "", h, l)
                    for h, l, k in items)
    return '<nav class="side-nav">%s</nav>' % links


def user_home(ctx):
    store = ctx["store"]
    user = ctx["user"]
    services = store.services_of_user(user["id"])
    orders = store.orders_of_user(user["id"], 5)
    tickets = store.tickets_of_user(user["id"])
    expire_soon = [s for s in services if s["status"] == "active" and core.days_left(s["expire_at"]) <= 7]
    need_verify = not store.realname_ok(user)
    realname_status = user.get("realname_status") or "none"
    cards = "".join(f"""
      <a class="svc-card" href="/user/services/{s['id']}">
        <div class="svc-top"><b>{core.esc(s['name'])}</b>{status_pill(s['status'])}</div>
        <div class="svc-meta"><span>{core.esc(s['ip'] or '分配中')}</span><span>{s['cpu']}核 {s['memory_mb']//1024}G</span></div>
        <div class="svc-foot"><span>到期 {core.fmt_time(s['expire_at'], '%Y-%m-%d')}</span><span>{core.days_left(s['expire_at'])} 天</span></div>
      </a>""" for s in services[:6])

    body = f"""
<div class="dash">
  {_user_nav('home')}
  <div class="dash-main">
    <div class="page-head">
      <div><h1>你好，{core.esc(user.get('name') or user.get('email'))}</h1>
      <p class="muted">账号 {core.esc(user.get('email') or user.get('phone') or '')}</p></div>
      <div class="head-actions"><a class="btn btn-sm btn-primary" href="/user/recharge">充值余额</a>
      <a class="btn btn-sm btn-ghost" href="/user/services">管理云主机</a></div>
    </div>
    <div class="stat-grid">
      {stat_card('账户余额', '¥' + money(user.get('balance_cents')), '可用于直接付款', 'accent')}
      {stat_card('云主机', str(len(services)), '运行中 %d 台' % len([s for s in services if s['status'] == 'active']))}
      {stat_card('未付款订单', str(len([o for o in orders if o['status'] == 'pending'])), '待支付', 'warn')}
      {stat_card('待处理工单', str(len([t for t in tickets if t['status'] != 'closed'])), '技术支持')}
    </div>
    {f"""<div class="alert alert-warn">你有 {len(expire_soon)} 台云主机 7 天内到期，请及时续费：""" +
     "".join(f' <a class="btn btn-sm btn-primary" href="/user/services/{x["id"]}/renew">'
             f'{core.esc(x["name"])}（{core.days_left(x["expire_at"])} 天）</a>' for x in expire_soon[:3]) +
     "</div>" if expire_soon else ''}
    {f'''<div class="alert alert-warn">你还没有完成实名认证（当前状态：{realname_status}），按主机实名制要求无法下单购买。
      <a class="btn btn-sm btn-primary" href="/user/verify">去认证</a></div>''' if need_verify else ''}
    <section class="panel">
      <div class="panel-head"><h3>我的云主机</h3><a href="/user/services">管理全部 →</a></div>
      <div class="svc-grid">{cards or empty_state('还没有云主机', '选购一台开始使用', '<a class="btn btn-primary" href="/products">去选购</a>')}</div>
    </section>
    <section class="panel">
      <div class="panel-head"><h3>最近订单</h3><a href="/user/orders">全部订单 →</a></div>
      {table(['订单号', '类型', '套餐', '金额', '状态', '时间', ''], [
        "<td><a href='/order/%s'>%s</a></td><td>%s</td><td>%s</td><td>¥%s</td><td>%s</td><td>%s</td><td>%s</td>" % (
            o['order_no'], o['order_no'], _order_kind_label(o),
            core.esc(o.get('plan_name') or '-'), money(o['total_cents']),
            status_pill(o['status']), core.fmt_time(o['created_at'], '%m-%d %H:%M'),
            ("<a class='btn btn-sm btn-primary' href='/pay/%s'>支付</a>" % o['order_no']) if o['status'] == 'pending' else "")
        for o in orders], '暂无订单')}
    </section>
  </div>
</div>"""
    return _ok(ctx, "用户中心", body, wide=True)


def user_profile_save(ctx):
    store = ctx["store"]
    user = ctx["user"]
    name = (ctx["form"].get("name") or "").strip()[:40]
    email = (ctx["form"].get("email") or "").strip()
    # 邮箱就是登录名：格式不对或已被别人占用，一律不写，避免把自己锁在门外
    if email and email.lower() != (user.get("email") or "").lower():
        if not core.is_email(email):
            return redirect_with(store, "/user", "danger", "邮箱格式不正确（要像 name@example.com）")
        other = store.q1("SELECT id FROM users WHERE lower(email)=lower(?) AND id<>?",
                         (email, user["id"]))
        if other:
            return redirect_with(store, "/user", "danger", "这个邮箱已经被别的账号用了")
    fields = {"name": name or user.get("name")}
    if email:
        fields["email"] = email
    store.user_update(user["id"], **fields)
    store.audit(user["id"], "profile_update", "", "改资料", ctx["ip"])
    return redirect_with(store, "/user", "ok", "资料已更新")


def user_password_save(ctx):
    store = ctx["store"]
    user = ctx["user"]
    old = ctx["form"].get("old_password") or ""
    new = ctx["form"].get("new_password") or ""
    if not core.verify_password(old, user["password_hash"], user["salt"]):
        return redirect_with(store, "/user", "danger", "原密码不正确")
    if len(new) < 8:
        return redirect_with(store, "/user", "danger", "新密码至少 8 位")
    store.user_set_password(user["id"], new)
    store.audit(user["id"], "change_password", "", "", ctx["ip"])
    return redirect_with(store, "/user", "ok", "密码已修改")


def user_services(ctx):
    store = ctx["store"]
    services = store.services_of_user(ctx["user"]["id"])
    waiting = core.safe_int(store.scalar(
        "SELECT COUNT(*) FROM orders WHERE user_id=? AND type='purchase'"
        " AND status IN ('paid','provisioning')", (ctx["user"]["id"],)))
    wait_note = ""
    if waiting:
        wait_note = ('<div class="alert alert-info">你有 %d 台云主机正在开通中。'
                     '开通完成后会发邮件通知你（含 IP 和初始密码），稍等刷新本页即可看到。</div>' % waiting)
    rows = []
    for s in services:
        rows.append(
            f"<td><a href='/user/services/{s['id']}'><b>{core.esc(s['name'])}</b></a>"
            f"<div class='muted small'>{core.esc(s['service_no'])}</div></td>"
            f"<td>{core.esc(s['ip'] or '分配中')}</td>"
            f"<td>{s['cpu']}核 / {s['memory_mb'] // 1024}G / {s['disk_gb']}G</td>"
            f"<td>{core.esc(s['os_name'] or '-')}</td>"
            f"<td>{status_pill(s['status'])}</td>"
            f"<td>{core.fmt_time(s['expire_at'], '%Y-%m-%d')}<div class='muted small'>{core.days_left(s['expire_at'])} 天</div></td>"
            f"<td class='row-btns'>"
            f"<a class='btn btn-sm' href='/user/services/{s['id']}'>管理</a>"
            + (f"<a class='btn btn-sm btn-primary' href='/user/services/{s['id']}/renew'>续费</a>"
               if s["status"] != "terminated" else "")
            + "</td>")
    body = f"""
<div class="dash">{_user_nav('services')}
  <div class="dash-main">
    <div class="page-head"><h1>我的云主机</h1><a class="btn btn-primary btn-sm" href="/products">+ 新购</a></div>
    {wait_note}
    {table(['实例', 'IP', '配置', '系统', '状态', '到期', ''], rows, '暂无云主机，去选购一台吧')}
  </div>
</div>"""
    return _ok(ctx, "我的云主机", body, wide=True)


def _copy_btn(value) -> str:
    """一键复制小按钮。value 为空时不渲染，免得出现点了没反应的按钮。"""
    text = str(value or "").strip()
    if not text:
        return ""
    return ('<button type="button" class="btn btn-sm btn-ghost copy-btn" data-copy="%s"'
            " onclick=\"navigator.clipboard.writeText(this.dataset.copy);"
            "this.textContent='已复制'\">复制</button>" % core.esc(text))


def user_service_detail(ctx):
    store = ctx["store"]
    service = store.service_detail(core.safe_int(ctx["params"]["sid"]))
    if not service or service["user_id"] != ctx["user"]["id"]:
        return error_page(ctx, "实例不存在", "", 404)
    os_list = (service.get("plan") or {}).get("os_list") or OS_CHOICES
    body = f"""
{breadcrumb([('用户中心', '/user'), ('我的云主机', '/user/services'), (service['name'], '')])}
<section class="panel">
  <div class="panel-head"><h1>{core.esc(service['name'])}</h1>{status_pill(service['status'])}</div>
  <div class="kv-grid">
    <div><span>实例编号</span><b>{core.esc(service['service_no'])}</b></div>
    <div><span>公网 IP</span><b class="mono">{core.esc(service['ip'] or '分配中…')}</b>{_copy_btn(service['ip'])}</div>
    <div><span>登录用户</span><b>{core.esc(service['login_user'])}</b>{_copy_btn(service['login_user'])}</div>
    <div><span>初始密码</span><b class="mono">{core.esc(service['login_pass'] or '—')}</b>{_copy_btn(service['login_pass'])}</div>
    <div><span>配置</span><b>{service['cpu']} 核 / {service['memory_mb'] // 1024} GB / {service['disk_gb']} GB</b></div>
    <div><span>带宽</span><b>{service['bandwidth_mbps']} Mbps</b></div>
    <div><span>已用流量</span><b>{service['used_traffic_gb']} / {service['traffic_gb']} GB</b></div>
    <div><span>流量重置</span><b>{_traffic_reset_text(service, store)}</b></div>
    <div><span>到期时间</span><b>{core.fmt_time(service['expire_at'])}（{core.days_left(service['expire_at'])} 天）</b></div>
  </div>
  <div class="btn-row">
    <form method="post" action="/user/services/{service['id']}/power">{csrf_field(ctx)}
      <input type="hidden" name="action" value="start"><button class="btn btn-sm" type="submit">开机</button></form>
    <form method="post" action="/user/services/{service['id']}/power">{csrf_field(ctx)}
      <input type="hidden" name="action" value="stop"><button class="btn btn-sm" type="submit">关机</button></form>
    <form method="post" action="/user/services/{service['id']}/power">{csrf_field(ctx)}
      <input type="hidden" name="action" value="reboot"><button class="btn btn-sm" type="submit">重启</button></form>
    <a class="btn btn-primary btn-sm" href="/user/services/{service['id']}/renew">续费</a>
  </div>
</section>
<section class="panel">
  <h3>重装系统</h3>
  <p class="muted small">重装会清空系统盘数据，请先备份。</p>
  <form method="post" action="/user/services/{service['id']}/reinstall" class="form-row">
    {csrf_field(ctx)}
    <select class="input" name="os_name">{''.join('<option>%s</option>' % core.esc(o) for o in os_list)}</select>
    <button class="btn btn-danger" type="submit" onclick="return confirm('确认重装？系统盘数据将被清空')">立即重装</button>
  </form>
</section>"""
    return _ok(ctx, service["name"], body)


def user_service_power(ctx):
    store = ctx["store"]
    sid = core.safe_int(ctx["params"]["sid"])
    service = store.service_by_id(sid)
    if not service or service["user_id"] != ctx["user"]["id"]:
        return error_page(ctx, "实例不存在", "", 404)
    action = (ctx["form"].get("action") or "").strip()
    if action not in ("start", "stop", "reboot"):
        return redirect_with(store, "/user/services/%d" % sid, "danger", "不支持的操作")
    ok, msg = ctx["provisioner"].power(sid, action, ctx["user"]["id"])
    return redirect_with(store, "/user/services/%d" % sid, "ok" if ok else "danger", msg)


def user_service_reinstall(ctx):
    store = ctx["store"]
    sid = core.safe_int(ctx["params"]["sid"])
    service = store.service_by_id(sid)
    if not service or service["user_id"] != ctx["user"]["id"]:
        return error_page(ctx, "实例不存在", "", 404)
    os_name = (ctx["form"].get("os_name") or "").strip()
    ok, msg = ctx["provisioner"].reinstall(sid, os_name, ctx["user"]["id"])
    return redirect_with(store, "/user/services/%d" % sid, "ok" if ok else "danger", msg)


def user_orders(ctx):
    store = ctx["store"]
    orders = store.orders_of_user(ctx["user"]["id"], 100)
    rows = []
    for o in orders:
        rows.append(
            f"<td><a href='/order/{o['order_no']}'>{core.esc(o['order_no'])}</a></td>"
            f"<td>{core.esc(_order_kind_label(o))}</td>"
            f"<td>{core.esc(o.get('plan_name') or '-')}</td><td>{o['months']} 个月</td>"
            f"<td>¥{money(o['total_cents'])}</td><td>{status_pill(o['status'])}</td>"
            f"<td>{core.fmt_time(o['created_at'], '%Y-%m-%d %H:%M')}</td>"
            f"<td>{('<a class=\"btn btn-sm btn-primary\" href=\"/pay/' + o['order_no'] + '\">支付</a>') if o['status'] == 'pending' else ''}</td>")
    body = f"""<div class="dash">{_user_nav('orders')}<div class="dash-main">
<div class="page-head"><h1>我的订单</h1></div>
{table(['订单号', '类型', '套餐', '周期', '金额', '状态', '下单时间', ''], rows, '暂无订单')}
</div></div>"""
    return _ok(ctx, "我的订单", body, wide=True)


RECHARGE_PRESETS = (10, 50, 100, 200, 500, 1000)
RECHARGE_MIN_CENTS = 100          # 最低 1 元
RECHARGE_MAX_CENTS = 500000       # 单笔上限 5000 元


def user_recharge(ctx):
    """充值页：选金额 → 走支付宝扫码 → 回调加余额。"""
    user = ctx["user"]
    epay = ctx["epay"]
    cards = "".join(
        '<label class="pay-method"><input type="radio" name="amount" value="%d"%s>'
        '<span class="pm-name">¥%d</span></label>' % (yuan, " checked" if i == 1 else "", yuan)
        for i, yuan in enumerate(RECHARGE_PRESETS))
    if epay.configured:
        pay_hint = ('<p class="muted small">付款成功后余额自动到账，通常几秒内；'
                    '若长时间未到账，可在「余额明细」里查看，或提交工单。</p>')
        pay_form = f"""<form method="post" action="/user/recharge" class="form-grid">
      {csrf_field(ctx)}
      <div class="recharge-grid">{cards}</div>
      {field('其他金额（元）', 'amount_custom', '', placeholder='如 30，最低 1 元，单笔上限 5000')}
      <button class="btn btn-primary" type="submit">去支付宝扫码支付</button>
    </form>"""
    else:
        pay_hint = '<p class="muted small">在线支付暂未配置，请联系客服充值。</p>'
        pay_form = ""
    body = f"""<div class="dash">{_user_nav('recharge')}<div class="dash-main">
<div class="page-head"><h1>余额充值</h1><p class="muted">充值后可直接用余额下单，无需每次扫码。</p></div>
<div class="stat-grid">{stat_card('当前余额', '¥' + money(user.get('balance_cents')), '可直接用于下单', 'accent')}</div>
<section class="panel">
  <h3>选择充值金额</h3>
  {pay_form}
  {pay_hint}
</section>
<p class="muted small"><a href="/user/balance">← 返回余额明细</a></p>
</div></div>"""
    return _ok(ctx, "余额充值", body, wide=True)


def user_recharge_submit(ctx):
    """建充值单 → 跳支付宝。"""
    store = ctx["store"]
    user = ctx["user"]
    epay = ctx["epay"]
    if not epay.configured:
        return redirect_with(store, "/user/recharge", "danger", "在线支付未配置，请联系客服充值")
    raw = (ctx["form"].get("amount_custom") or "").strip()
    if not raw:
        raw = (ctx["form"].get("amount") or "").strip()
    if not raw:
        return redirect_with(store, "/user/recharge", "danger", "请选择或填写充值金额")
    cents = core.yuan_to_cents(raw)
    if cents <= 0:
        return redirect_with(store, "/user/recharge", "danger", "充值金额不正确：%s" % raw)
    if cents < RECHARGE_MIN_CENTS:
        return redirect_with(store, "/user/recharge", "danger", "单笔充值最低 ¥%s" % core.money(RECHARGE_MIN_CENTS))
    if cents > RECHARGE_MAX_CENTS:
        return redirect_with(store, "/user/recharge", "danger", "单笔充值最多 ¥%s" % core.money(RECHARGE_MAX_CENTS))
    order = store.recharge_create(user["id"], cents)
    root = (ctx["settings"].get("site_url") or "").rstrip("/")
    if not root:
        root = "https://%s" % (ctx["settings"].get("domain") or "")
    url = epay.build_submit(order, "alipay", root + "/epay/notify", root + "/epay/return")
    store.audit(user["id"], "recharge_start", order["order_no"], "¥" + core.money(cents), ctx["ip"])
    core.log("发起余额充值：%s ¥%s" % (order["order_no"], core.money(cents)))
    return redirect(url)


def user_balance(ctx):
    store = ctx["store"]
    logs = store.q("SELECT * FROM balance_logs WHERE user_id=? ORDER BY id DESC LIMIT 100", (ctx["user"]["id"],))
    rows = [f"<td>{core.fmt_time(l['created_at'])}</td><td class='{'text-accent' if l['amount_cents'] > 0 else 'text-danger'}'>"
            f"{'+' if l['amount_cents'] > 0 else ''}¥{money(l['amount_cents'])}</td>"
            f"<td>¥{money(l['balance_after'])}</td><td>{core.esc(l['reason'])}</td>" for l in logs]
    body = f"""<div class="dash">{_user_nav('balance')}<div class="dash-main">
<div class="page-head"><h1>账户余额</h1></div>
<div class="stat-grid">{stat_card('当前余额', '¥' + money(ctx['user'].get('balance_cents')), '可直接用于下单', 'accent')}</div>
<section class="panel">
  <div class="panel-head"><h3>余额明细</h3>
    <a class="btn btn-sm btn-primary" href="/user/recharge">充值余额</a></div>
  {table(['时间', '变动', '余额', '说明'], rows, '暂无记录')}
  <p class="muted small">充值走支付宝扫码，付款成功后自动到账。</p></section>
</div></div>"""
    return _ok(ctx, "账户余额", body, wide=True)


def user_tickets(ctx):
    store = ctx["store"]
    tickets = store.tickets_of_user(ctx["user"]["id"])
    rows = [f"<td><a href='/user/tickets/{t['id']}'>{core.esc(t['subject'])}</a><div class='muted small'>{core.esc(t['ticket_no'])}</div></td>"
            f"<td>{core.esc(t['category'])}</td><td>{status_pill(t['status'])}</td>"
            f"<td>{core.fmt_time(t['updated_at'])}</td>" for t in tickets]
    body = f"""<div class="dash">{_user_nav('tickets')}<div class="dash-main">
<div class="page-head"><h1>工单支持</h1></div>
<section class="panel">
  <h3>提交新工单</h3>
  <form method="post" action="/user/tickets" class="form-grid">
    {csrf_field(ctx)}
    {field('主题', 'subject', '', required=True, placeholder='一句话描述问题')}
    {field('分类', 'category', '技术', options=[('技术', '技术问题'), ('财务', '账单/退款'), ('销售', '售前咨询'), ('其他', '其他')])}
    {field('详细描述', 'body', '', type='textarea', required=True, placeholder='请附上实例编号、错误信息、复现步骤')}
    <button class="btn btn-primary" type="submit">提交工单</button>
  </form>
</section>
<section class="panel"><h3>我的工单</h3>{table(['主题', '分类', '状态', '更新时间'], rows, '暂无工单')}</section>
</div></div>"""
    return _ok(ctx, "工单", body, wide=True)


def user_ticket_create(ctx):
    store = ctx["store"]
    subject = (ctx["form"].get("subject") or "").strip()
    body_text = (ctx["form"].get("body") or "").strip()
    if not subject or not body_text:
        return redirect_with(store, "/user/tickets", "danger", "主题和描述都要填")
    ticket = store.ticket_create(ctx["user"]["id"], subject, ctx["form"].get("category") or "技术", body_text)
    store.audit(ctx["user"]["id"], "ticket_create", ticket["ticket_no"], subject, ctx["ip"])
    return redirect_with(store, "/user/tickets/%d" % ticket["id"], "ok", "工单已提交")


def user_ticket_detail(ctx):
    store = ctx["store"]
    ticket = store.ticket_by_id(core.safe_int(ctx["params"]["tid"]))
    if not ticket or ticket["user_id"] != ctx["user"]["id"]:
        return error_page(ctx, "工单不存在", "", 404)
    messages = store.ticket_messages(ticket["id"])
    thread = "".join(
        f'<div class="msg {"msg-staff" if m["is_staff"] else ""}">'
        f'<div class="msg-head"><b>{core.esc("客服" if m["is_staff"] else (m.get("name") or m.get("email") or "我"))}</b>'
        f'<span class="muted small">{core.fmt_time(m["created_at"])}</span></div>'
        f'<p class="pre-line">{core.esc(m["body"])}</p></div>' for m in messages)
    body = f"""
{breadcrumb([('用户中心', '/user'), ('工单', '/user/tickets'), (ticket['ticket_no'], '')])}
<section class="panel">
  <div class="panel-head"><h1>{core.esc(ticket['subject'])}</h1>{status_pill(ticket['status'])}</div>
  <div class="thread">{thread}</div>
  {'' if ticket['status'] == 'closed' else f'''
  <form method="post" action="/user/tickets/{ticket['id']}/reply">
    {csrf_field(ctx)}
    {field('回复', 'body', '', type='textarea', required=True, placeholder='补充信息或追问')}
    <div class="btn-row">
      <button class="btn btn-primary" type="submit">发送</button>
      <button class="btn btn-ghost" type="submit" formaction="/user/tickets/{ticket['id']}/close">关闭工单</button>
    </div>
  </form>'''}
</section>"""
    return _ok(ctx, ticket["subject"], body)


def user_ticket_reply(ctx):
    store = ctx["store"]
    tid = core.safe_int(ctx["params"]["tid"])
    ticket = store.ticket_by_id(tid)
    if not ticket or ticket["user_id"] != ctx["user"]["id"]:
        return error_page(ctx, "工单不存在", "", 404)
    body_text = (ctx["form"].get("body") or "").strip()
    if body_text:
        store.ticket_reply(tid, ctx["user"]["id"], body_text, 0)
    return redirect_with(store, "/user/tickets/%d" % tid, "ok", "已发送")


def user_ticket_close(ctx):
    store = ctx["store"]
    tid = core.safe_int(ctx["params"]["tid"])
    ticket = store.ticket_by_id(tid)
    if ticket and ticket["user_id"] == ctx["user"]["id"]:
        store.ticket_close(tid)
    return redirect_with(store, "/user/tickets/%d" % tid, "ok", "工单已关闭")


def user_invite(ctx):
    store = ctx["store"]
    user = ctx["user"]
    invited = store.q("SELECT id, email, name, created_at FROM users WHERE invited_by=? ORDER BY id DESC", (user["id"],))
    bonus = store.get_int("invite_bonus_cents", 500)
    root = (ctx["settings"].get("site_url") or "").rstrip("/")
    link = "%s/register?invite=%s" % (root, user.get("invite_code") or "")
    rows = [f"<td>{core.esc(i.get('name') or i.get('email') or ('用户%d' % i['id']))}</td>"
            f"<td>{core.fmt_time(i['created_at'], '%Y-%m-%d')}</td><td>¥{money(bonus)}</td>" for i in invited]
    body = f"""<div class="dash">{_user_nav('invite')}<div class="dash-main">
<div class="page-head"><h1>邀请返利</h1><p class="muted">每邀请一位新用户注册，你获得 ¥{money(bonus)} 余额奖励</p></div>
<section class="panel">
  <h3>我的邀请码</h3>
  <div class="invite-box"><code id="invite-code">{core.esc(user.get('invite_code') or '')}</code>
  <button class="btn btn-sm" onclick="navigator.clipboard.writeText(document.getElementById('invite-code').textContent)">复制邀请码</button></div>
  <p class="muted small">邀请链接：<span class="mono">{core.esc(link)}</span></p>
</section>
<section class="panel"><h3>已邀请 {len(invited)} 人</h3>{table(['用户', '注册时间', '奖励'], rows, '还没有邀请记录')}</section>
</div></div>"""
    return _ok(ctx, "邀请返利", body, wide=True)


# ---------------------------------------------------------------- 实名认证

def _id_type_options(store) -> list:
    """按设置 realname_required_types 生成证件类型下拉项。"""
    raw = store.get("realname_required_types") or "idcard"
    options = []
    for item in str(raw).split(","):
        key = item.strip().lower()
        if key and key in core.ID_TYPE_LABELS:
            options.append((key, core.ID_TYPE_LABELS[key]))
    return options or [("idcard", core.ID_TYPE_LABELS["idcard"])]


def user_verify(ctx):
    store = ctx["store"]
    user = ctx["user"]
    record = store.verify_of_user(user["id"]) or {}
    status = user.get("realname_status") or "none"
    notice = store.get("realname_notice") or ""
    id_types = _id_type_options(store)
    blocks = []
    if notice:
        blocks.append('<div class="alert alert-warn">%s</div>' % core.esc(notice))
    if status == "approved":
        real_name = record.get("real_name") or user.get("realname") or ""
        blocks.append(f"""<section class="panel">
  <div class="panel-head"><h3>认证信息</h3>{realname_pill(status)}</div>
  <div class="kv-grid">
    <div><span>真实姓名</span><b>{core.esc(core.mask_name(real_name))}</b></div>
    <div><span>证件类型</span><b>{core.esc(core.id_type_label(record.get('id_type')))}</b></div>
    <div><span>证件号码</span><b class="mono">{core.esc(core.mask_id(record.get('id_no')))}</b></div>
    <div><span>认证时间</span><b>{core.fmt_time(record.get('reviewed_at') or record.get('submitted_at'))}</b></div>
  </div>
  <p class="muted small">实名信息已通过审核。如需变更认证资料，请提交工单联系客服。</p>
</section>""")
    else:
        if status == "pending":
            blocks.append('<div class="alert alert-warn">实名资料已提交，正在等待人工审核（通常 1 个工作日内完成）。'
                          '如需修改可以重新提交，旧申请会被新申请覆盖。</div>')
        elif status == "rejected":
            note = (record.get("note") or "").strip()
            blocks.append('<div class="alert alert-danger">上次提交未通过审核%s，请核对后重新提交。</div>'
                          % (("：" + core.esc(note)) if note else ""))
        blocks.append(f"""<section class="panel">
  <div class="panel-head"><h3>提交实名资料</h3><span class="muted small">资料仅用于实名核验，通过后即可下单</span></div>
  <form method="post" action="/user/verify" class="form-grid">
    {csrf_field(ctx)}
    {field('真实姓名', 'real_name', record.get('real_name') or user.get('realname') or '', required=True, placeholder='与证件一致的姓名')}
    {field('证件类型', 'id_type', record.get('id_type') or id_types[0][0], options=id_types)}
    {field('证件号码', 'id_no', '', required=True, placeholder='身份证 18 位，末位可为 X')}
    {field('手机号（选填）', 'phone', user.get('phone') or '', placeholder='便于审核时联系')}
    <div class="btn-row"><button class="btn btn-primary" type="submit">提交审核</button></div>
  </form>
</section>""")
    body = f"""<div class="dash">{_user_nav('verify')}<div class="dash-main">
<div class="page-head"><h1>实名认证</h1><p class="muted">当前状态：{realname_pill(status)}</p></div>
{''.join(blocks)}
</div></div>"""
    return _ok(ctx, "实名认证", body, wide=True)


def user_verify_submit(ctx):
    store = ctx["store"]
    user = ctx["user"]
    form = ctx["form"]
    real_name = (form.get("real_name") or "").strip()
    id_type = (form.get("id_type") or "").strip().lower()
    id_no = (form.get("id_no") or "").strip()
    phone = (form.get("phone") or "").strip()
    allowed = [key for key, _label in _id_type_options(store)]
    if id_type not in allowed:
        return redirect_with(store, "/user/verify", "danger", "请选择有效的证件类型")
    ok, msg = core.check_realname(real_name)
    if not ok:
        return redirect_with(store, "/user/verify", "danger", msg)
    if id_type == "idcard":
        ok, msg = core.check_idcard(id_no)
    else:
        ok, msg = core.check_id_document(id_no)
    if not ok:
        return redirect_with(store, "/user/verify", "danger", msg)
    if phone and not core.is_phone(phone):
        return redirect_with(store, "/user/verify", "danger", "手机号格式不正确")
    vid = store.verify_submit(user["id"], real_name, id_type, id_no, phone)
    store.audit(user["id"], "verify_submit", str(vid),
                "%s / %s" % (real_name, core.mask_id(id_no)), ctx["ip"])
    if store.get_bool("realname_auto_approve"):
        store.verify_approve(vid, 0, "系统自动通过（已开启免审核）")
        store.audit(user["id"], "verify_approve", str(vid), "auto", ctx["ip"])
        return redirect_with(store, "/user/verify", "ok", "实名认证已通过，现在可以下单了")
    return redirect_with(store, "/user/verify", "ok", "实名资料已提交，请等待审核")
