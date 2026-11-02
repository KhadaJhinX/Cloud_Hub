# -*- coding: utf-8 -*-
"""UX 复核收尾：① 8006 首页 h1 去掉「3 分钟上线」这一具体时长承诺
                 ② 8006 面包屑链接手机端热区抬高到 28px"""
import io, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TS = time.strftime("%Y%m%d-%H%M%S")

def load(rel):
    p = os.path.join(ROOT, rel)
    with io.open(p, "r", encoding="utf-8", newline="") as f:
        return p, f.read()

def save(p, text, label):
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    print("[ok] %s" % label)

# ---------------------------------------------------------------- 1. h1 文案
P1 = "app/views_shop.py"
path, t = load(P1)
old = "<h1>高性价比<span class=\"grad\">云服务器</span><br>开箱即用，3 分钟上线</h1>"
new = "<h1>高性价比<span class=\"grad\">云服务器</span><br>开箱即用，付款后快速开通</h1>"
assert t.count(old) == 1, "h1 锚点命中 %d 次" % t.count(old)
save(path, t.replace(old, new), "views_shop.py h1: 3 分钟上线 -> 付款后快速开通")

# ------------------------------------------------------------- 2. 面包屑热区
P2 = "web/static/shop.css"
path, t = load(P2)
MARK = "/* ---- 移动端：面包屑热区 ---- */"
assert MARK not in t, "面包屑补丁已存在"
block = """

/* ---- 移动端：面包屑热区 ---- */
@media (max-width: 720px) {
  .breadcrumb { row-gap: 4px; }
  .breadcrumb a { display: inline-flex; align-items: center; min-height: 28px; padding: 0 5px; margin: 0 -5px; }
}
"""
t = t.rstrip("\n") + "\n" + block
save(path, t, "shop.css 追加面包屑移动端热区")

# ---------------------------------------------------------------- 自检
_, t1 = load(P1)
assert "3 分钟上线" not in t1, "h1 仍有残留"
assert "付款后快速开通" in t1
_, t2 = load(P2)
assert MARK in t2
print("\n== 自检通过 ==")
print("h1 含『付款后快速开通』: %s" % ("付款后快速开通" in t1))
print("shop.css 尾部块数: %d" % t2.count(MARK))
