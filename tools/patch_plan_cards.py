# -*- coding: utf-8 -*-
"""8006 手机端套餐卡：把 9 列的套餐表在手机上换成卡片；并修正「自动开通」这类与实际不符的文案。

问题（390px 实测）：
  - /products 的套餐表 9 列，手机上一列只剩 ~58px，
    「入门型 2核 2G 香港 CN2」被挤成 4 行，最右侧「价格」「购买」直接滚出屏幕外；
  - 文案写着「下单后自动开通」，但实际是人工开通（nodes 表为空 → ManualDriver），
    FAQ 里还写「30 秒到 2 分钟」，与实际不符。

做法：
  - 桌面端继续用表格（.desk-only），手机端渲染卡片（.mob-only），服务端两份都出，CSS 切换；
  - 文案改成人工开通的真实描述。
"""
import io
import re
import sys

P = "app/views_shop.py"
CSS = "web/static/shop.css"

s = io.open(P, encoding="utf-8").read()
orig = s
steps = []


def sub1(name, old, new):
    global s
    if old not in s:
        print("FAIL %s：找不到锚点" % name)
        sys.exit(1)
    if s.count(old) != 1:
        print("FAIL %s：锚点命中 %d 次" % (name, s.count(old)))
        sys.exit(1)
    s = s.replace(old, new)
    steps.append(name)


# ---------------------------------------------------------------- 1) 新增卡片渲染助手
if "_plan_cards(" not in s:
    anchor = "def products_page(ctx):"
    helper = '''def _plan_cards(plans, empty_text: str = "该产品暂未配置套餐") -> str:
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
        cards.append(f\'\'\'<div class="plan-card">
  <div class="plan-card-top">
    <b>{core.esc(plan["name"])}</b>
    <span class="plan-card-price">¥{money(plan["price_month_cents"])}<span>/月</span></span>
  </div>
  <ul class="plan-card-specs">{spec_html}</ul>
  <div class="plan-card-foot">{stock}
    <a class="btn btn-primary btn-sm" href="/order/new?plan={plan["id"]}">立即选购</a>
  </div>
</div>\'\'\')
    return '<div class="plan-cards">%s</div>' % "".join(cards)


'''
    s = s.replace(anchor, helper + anchor, 1)
    steps.append("新增 _plan_cards()")

# ---------------------------------------------------------------- 2) products_page 用卡片 + 表格切换
sub1("products_page 表格外包 desk-only",
     """      {table(['套餐', 'CPU', '内存', '硬盘', '带宽', '流量', '价格', '库存', ''], rows, '该产品暂未配置套餐')}""",
     """      {_plan_cards(plans)}
      <div class="desk-only">{table(['套餐', 'CPU', '内存', '硬盘', '带宽', '流量', '价格', '库存', ''], rows, '该产品暂未配置套餐')}</div>""")

# ---------------------------------------------------------------- 3) product_detail 用卡片 + 表格切换
sub1("product_detail 表格外包 desk-only",
     """  {table(['套餐', '配置', '系统盘', '带宽/流量', '地域', '价格', ''], rows, '暂无套餐')}""",
     """  {_plan_cards(plans, "暂无套餐")}
  <div class="desk-only">{table(['套餐', '配置', '系统盘', '带宽/流量', '地域', '价格', ''], rows, '暂无套餐')}</div>""")

# ---------------------------------------------------------------- 4) 文案：自动开通 -> 人工开通
sub1("products 页头文案",
     """按月/季/年付费，随时升级；下单后自动开通。""",
     """按月/季/年付费，随时升级；付款后进入开通队列，通常几分钟内由人工完成。""")

sub1("FAQ 开通时长",
     """<details><summary>多久能开通？</summary><p>支付成功后系统自动调用上游创建实例，一般 30 秒到 2 分钟；若为人工开通机型，工单会在 30 分钟内处理。</p></details>""",
     """<details><summary>多久能开通？</summary><p>付款后订单进入开通队列，由人工为你创建实例并下发 IP 与初始密码，通常几分钟内完成，忙时不超过 2 小时。开通后会发邮件通知，「我的云主机」里也能看到服务器信息。</p></details>""")

sub1("FAQ 重装",
     """<details><summary>可以更换系统吗？</summary><p>可以，在「我的云主机」里点重装，选择目标系统即可（会清空数据，请先备份）。</p></details>""",
     """<details><summary>可以更换系统吗？</summary><p>可以。在「我的云主机」里点重装并选择目标系统，提交后由人工执行（会清空数据，请先备份）。</p></details>""")

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("views_shop.py 已改，共 %d 步：%s" % (len(steps), "、".join(steps)))

# ---------------------------------------------------------------- 5) CSS
c = io.open(CSS, encoding="utf-8").read()
if ".plan-cards" not in c:
    c = c.rstrip("\n") + """

/* ---- 手机端套餐卡：9 列的套餐表在 390px 下挤不下，价格和购买按钮会滚出屏幕 ---- */
.mob-only { display: none; }

.plan-cards {
  display: grid;
  gap: 10px;
  margin: 10px 0 2px;
}

.plan-card {
  border: 1px solid var(--line);
  background: var(--panel-2);
  border-radius: 14px;
  padding: 13px 14px;
}

.plan-card-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}

.plan-card-top b {
  font-size: 15.5px;
  color: var(--text);
}

.plan-card-price {
  font-size: 20px;
  font-weight: 800;
  color: var(--brand);
  white-space: nowrap;
}

.plan-card-price span {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-3);
  margin-left: 2px;
}

.plan-card-specs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 9px 0 11px;
  padding: 0;
  list-style: none;
}

.plan-card-specs li {
  font-size: 12px;
  color: var(--text-2);
  background: var(--panel-3);
  border-radius: 7px;
  padding: 3px 8px;
}

.plan-card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

@media (max-width: 720px) {
  .desk-only { display: none !important; }
  .mob-only { display: block; }
  .plan-cards { display: grid; }
}
"""
    io.open(CSS, "w", encoding="utf-8", newline="\n").write(c)
    print("shop.css 已追加套餐卡样式")
else:
    print("shop.css 已有套餐卡样式，跳过")
