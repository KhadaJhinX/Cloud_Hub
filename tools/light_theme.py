# -*- coding: utf-8 -*-
"""把 KJ云主机 的深色主题整体转换为白色（浅色）主题。

只改 web/static/shop.css、web/static/admin.css 与 app/views_shop.py 的错误页内联样式。
策略：
  1) 先把既有 rgba(255,255,255,a) 叠层换算成 rgba(15,23,42,a') —— 浅底需要更深的叠色
  2) 再把深色面板字面量整体换成白色/浅灰面板
  3) 最后改语义色（浅色系的文字色在浅底上对比度不足，换深色系）
幂等：重复执行不会二次破坏（检测到已是浅色就跳过）。
"""
import io
import os
import re
import shutil
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TS = time.strftime("%Y%m%d-%H%M%S")

# ---------------------------------------------------------------- 白 -> 墨
WHITE_TO_INK = {
    ".014": ".02", ".018": ".025", ".02": ".03", ".03": ".05", ".04": ".06",
    ".045": ".06", ".05": ".07", ".06": ".08", ".08": ".10", ".10": ".12",
    ".13": ".16", ".14": ".18", ".15": ".18", ".22": ".26", ".26": ".30", ".35": ".40",
}

# ---------------------------------------------------------------- 深面板 -> 浅面板
DARK_SURFACE = {
    "rgba(8, 12, 19, .5)":    "rgba(15, 23, 42, .035)",
    "rgba(8, 12, 19, .45)":   "rgba(15, 23, 42, .03)",
    "rgba(8, 12, 19, .72)":   "rgba(255, 255, 255, .82)",
    "rgba(8, 12, 19, .95)":   "rgba(255, 255, 255, .98)",
    "rgba(9, 13, 20, .45)":   "rgba(15, 23, 42, .03)",
    "rgba(11, 15, 23, .82)":  "rgba(255, 255, 255, .88)",
    "rgba(11, 15, 23, .9)":   "rgba(255, 255, 255, .93)",
    "rgba(13, 18, 28, .98)":  "rgba(255, 255, 255, .99)",
    "rgba(13, 18, 28, .96)":  "rgba(255, 255, 255, .98)",
    "rgba(13, 18, 28, .95)":  "rgba(255, 255, 255, .98)",
    "rgba(15, 21, 31, .97)":  "rgba(255, 255, 255, .98)",
    "rgba(16, 22, 33, .95)":  "rgba(255, 255, 255, .98)",
    "rgba(17, 23, 34, .9)":   "rgba(255, 255, 255, .95)",
    "rgba(17, 23, 34, .95)":  "rgba(255, 255, 255, .98)",
    "rgba(19, 26, 38, .5)":   "rgba(15, 23, 42, .035)",
    "rgba(19, 26, 38, .55)":  "rgba(15, 23, 42, .04)",
    "rgba(19, 26, 38, .92)":  "rgba(255, 255, 255, .96)",
    "rgba(19, 26, 38, .96)":  "rgba(255, 255, 255, .98)",
    "rgba(22, 31, 45, .5)":   "#ffffff",
    "rgba(22, 31, 45, .55)":  "#ffffff",
    "rgba(22, 31, 45, .9)":   "#ffffff",
    "rgba(24, 34, 49, .7)":   "#f7faff",
    "rgba(24, 34, 49, .8)":   "#f4f8ff",
    "rgba(24, 34, 49, .95)":  "#ffffff",
    "rgba(24, 34, 49, .97)":  "#ffffff",
    "rgba(27, 37, 54, .95)":  "#ffffff",
    "rgba(0, 0, 0, .9)":      "rgba(16, 24, 40, .10)",
    "rgba(0, 0, 0, .95)":     "rgba(16, 24, 40, .12)",
}

# ---------------------------------------------------------------- 浅底上对比度不足的文字色 -> 深色系
SEMANTIC = {
    "#6ce7f7": "#0284c7",   # a:hover
    "#c8f6ff": "#0e7490",   # btn-ghost 文字
    "#ffb4b4": "#b91c1c",   # btn-danger
    "#4ade80": "#15803d",   # pill-ok / stock-ok
    "#fbbf24": "#b45309",   # pill-warn / stat-warn
    "#f87171": "#b91c1c",   # pill-danger
    "#7cb2ff": "#1d4ed8",   # pill-info
    "#9beaf7": "#0e7490",   # 首页小标签
    "#b6f5cc": "#166534",   # flash-ok
    "#ffe0ab": "#92400e",   # flash-warn
    "#ffc7c7": "#b91c1c",   # flash-danger
    "#c3dcff": "#1d4ed8",   # flash-info
    "#fca5a5": "#b91c1c",   # admin 系列
    "#86efac": "#15803d",
    "#fcd34d": "#b45309",
    "#93c5fd": "#1d4ed8",
}

SHOP_ROOT = """\
:root {
  --bg: #f6f8fc; --bg-soft: #eef2f8; --panel: #ffffff; --panel-2: #f8fafd; --panel-3: #eef3fa;
  --line: rgba(15, 23, 42, .10); --line-strong: rgba(15, 23, 42, .18);
  --line-soft: rgba(15, 23, 42, .06); --text: #101828; --text-2: #55647c; --text-3: #71808f;
  --text-dim: #8a95a5; --brand: #2563eb; --brand-2: #0891b2; --accent: #0891b2; --ok: #16a34a;
  --warn: #d97706; --danger: #dc2626; --grad: linear-gradient(135deg, #3b82f6 0%, #22d3ee 100%);
  --grad-hover: linear-gradient(135deg, #4d90ff 0%, #38dcf2 100%);
  --grad-soft: linear-gradient(135deg, rgba(59, 130, 246, .12), rgba(34, 211, 238, .08));
  --grad-line: linear-gradient(90deg, transparent, rgba(8, 145, 178, .45), transparent); --radius-sm: 10px;
  --radius: 14px; --radius-lg: 16px; --radius-pill: 999px; --shadow-sm: 0 6px 18px -12px rgba(16, 24, 40, .22);
  --shadow: 0 20px 46px -28px rgba(16, 24, 40, .26);
  --glow: 0 0 0 1px rgba(8, 145, 178, .25), 0 14px 36px -20px rgba(8, 145, 178, .30);
  --font: -apple-system, "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  --mono: ui-monospace, "JetBrains Mono", Consolas, monospace; --head-h: 66px; --maxw: 1180px;
  --maxw-wide: 1400px; --gap: 20px; --tr: .18s ease; --tr-slow: .32s cubic-bezier(.22, .61, .36, 1);
}"""

ADMIN_ROOT_PAIRS = [
    ("--bg: #0b0f17;", "--bg: #f6f8fc;"),
    ("--bg-soft: #0e1420;", "--bg-soft: #eef2f8;"),
    ("--panel: #131a26;", "--panel: #ffffff;"),
    ("--panel-2: #182131;", "--panel-2: #f7f9fd;"),
    ("--line: rgba(255, 255, 255, .08);", "--line: rgba(15, 23, 42, .10);"),
    ("--line-strong: rgba(255, 255, 255, .14);", "--line-strong: rgba(15, 23, 42, .18);"),
    ("--text: #e6edf6;", "--text: #101828;"),
    ("--text-dim: #8b98ab;", "--text-dim: #5a6b85;"),
    ("--text-mute: #5f6b7d;", "--text-mute: #7c8899;"),
    ("--primary: #3b82f6;", "--primary: #2563eb;"),
    ("--primary-2: #22d3ee;", "--primary-2: #0891b2;"),
    ("--info: #60a5fa;", "--info: #2563eb;"),
    ("--shadow: 0 8px 28px rgba(0, 0, 0, .35);", "--shadow: 0 8px 28px rgba(16, 24, 40, .10);"),
]


def is_light(text):
    return "--bg: #f6f8fc" in text


def transform_css(text, name):
    if is_light(text):
        print("  [skip] %s 已经是浅色主题" % name)
        return text

    def w2i(m):
        a = "." + m.group(1).lstrip(".")
        return "rgba(15, 23, 42, %s)" % WHITE_TO_INK.get(a, a)

    text = re.sub(r"rgba\(255, 255, 255, (\.\d+)\)", w2i, text)

    for k, v in DARK_SURFACE.items():
        text = text.replace(k, v)

    for k, v in SEMANTIC.items():
        text = re.sub(re.escape(k) + r"\b", v, text, flags=re.I)

    return text


def fix_shop(text):
    text = transform_css(text, "shop.css")
    m = re.search(r":root \{.*?\n\}", text, re.S)
    if m and "--bg: #f6f8fc" not in m.group(0):
        text = text[:m.start()] + SHOP_ROOT + text[m.end():]
    text = text.replace("color-scheme: dark", "color-scheme: light")
    text = re.sub(r"color: ?#fff\b", "color: var(--text)", text)
    text = text.replace(
        ".btn-danger:hover { border-color: rgba(239, 68, 68, .7); background: rgba(239, 68, 68, .24); color: var(--text); }",
        ".btn-danger:hover { border-color: rgba(239, 68, 68, .7); background: rgba(239, 68, 68, .16); color: #b91c1c; }")
    text = text.replace("rgba(59, 130, 246, .16), transparent 62%", "rgba(59, 130, 246, .10), transparent 62%")
    text = text.replace("rgba(34, 211, 238, .10), transparent 60%", "rgba(34, 211, 238, .08), transparent 60%")
    return text


def fix_admin(text):
    text = transform_css(text, "admin.css")
    for k, v in ADMIN_ROOT_PAIRS:
        text = text.replace(k, v)
    text = re.sub(r"color: ?#fff\b", "color: var(--text)", text)
    text = text.replace(".btn:hover { background: #1e293b;", ".btn:hover { background: #e8eef8;")
    return text


def fix_error_page(text):
    text = text.replace("background:#0b1120;color:#e6edf6", "background:#f6f8fc;color:#101828")
    text = text.replace("background:#131a26;border:1px solid ", "background:#ffffff;border:1px solid ")
    text = text.replace("rgba(255,255,255,.08)", "rgba(15,23,42,.10)")
    return text


def apply(path, fn, label):
    full = os.path.join(ROOT, path)
    with io.open(full, encoding="utf-8") as f:
        src = f.read()
    out = fn(src)
    if out == src:
        print("  [skip] %s 无变化" % label)
        return False
    shutil.copy2(full, full + ".dark.bak-" + TS)
    with io.open(full, "w", encoding="utf-8", newline="\n") as f:
        f.write(out)
    print("  [ok]   %s 已转浅色（备份 %s.dark.bak-%s）" % (label, os.path.basename(full), TS))
    return True


if __name__ == "__main__":
    print("== KJ云主机 白色主题转换 ==")
    apply("web/static/shop.css", fix_shop, "shop.css")
    apply("web/static/admin.css", fix_admin, "admin.css")
    apply("app/views_shop.py", fix_error_page, "views_shop.py(错误页)")
    print("== 完成 ==")
