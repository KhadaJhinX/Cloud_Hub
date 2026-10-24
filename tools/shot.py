# -*- coding: utf-8 -*-
"""本地截图/巡检工具（在你自己电脑上跑，不在服务器上跑）。

服务器是 2 核 1.8G，装 Playwright 要 400MB 磁盘 + 每次开浏览器几百 MB 内存，
不值当。需要看页面效果时在本机跑这个脚本，直接截线上站点。

前提（本机，一次性）：
    pip install playwright        # 已有就跳过
    # 用系统已装的 Chrome，不需要 playwright install chromium

用法：
    python tools/shot.py                        # 首页 + 产品页 + 登录页
    python tools/shot.py /products /help        # 指定路径
    python tools/shot.py --admin /admin/settings # 带后台登录态
    python tools/shot.py --mobile /             # 手机视口 390x844
    python tools/shot.py --full /               # 整页（默认只截首屏）

后台账号从环境变量取，别写进代码（本仓库是公开的）：
    export CLOUD_ADMIN_LOGIN=你的账号
    export CLOUD_ADMIN_PASS=你的密码

输出到仓库内的 shots/ 目录（已在 .gitignore 里，不会入库）。
"""
from __future__ import annotations

import argparse
import os
import re
import sys

BASE = os.environ.get("CLOUD_BASE", "https://5.180.98.145:8006")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(os.path.dirname(HERE), "shots")


def fname(path, tag):
    s = re.sub(r"[^a-zA-Z0-9]+", "_", path).strip("_") or "home"
    return os.path.join(OUT_DIR, "pw_%s%s.png" % (tag, s))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*", default=None)
    ap.add_argument("--admin", action="store_true", help="先登录后台再截")
    ap.add_argument("--mobile", action="store_true", help="手机视口 390x844")
    ap.add_argument("--full", action="store_true", help="整页截图")
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("本机没装 playwright：pip install playwright")

    paths = args.paths or ["/", "/products", "/login"]
    os.makedirs(OUT_DIR, exist_ok=True)
    vw, vh = (390, 844) if args.mobile else (1440, 1200)
    tag = ("m_" if args.mobile else "") + ("adm_" if args.admin else "")

    login = os.environ.get("CLOUD_ADMIN_LOGIN", "")
    password = os.environ.get("CLOUD_ADMIN_PASS", "")
    if args.admin and not (login and password):
        sys.exit("--admin 需要先设 CLOUD_ADMIN_LOGIN / CLOUD_ADMIN_PASS 环境变量")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="chrome", headless=True,
            args=["--ignore-certificate-errors", "--force-prefers-reduced-motion"],
        )
        ctx = browser.new_context(
            viewport={"width": vw, "height": vh},
            ignore_https_errors=True, locale="zh-CN",
            timezone_id="Asia/Shanghai", reduced_motion="reduce",
        )
        page = ctx.new_page()

        if args.admin:
            page.goto(BASE + "/admin/login", wait_until="networkidle")
            page.fill('input[name="login"]', login)
            page.fill('input[name="password"]', password)
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            print("[登录] 当前地址 %s" % page.url)

        for path in paths:
            page.goto(BASE + path, wait_until="networkidle")
            page.wait_for_timeout(700)  # 等懒加载图与动画收敛
            out = fname(path, tag)
            page.screenshot(path=out, full_page=args.full)
            print("[OK] %-22s -> %s (%d bytes)"
                  % (path, os.path.basename(out), os.path.getsize(out)))

        browser.close()
    print("\n截图目录：%s" % OUT_DIR)


if __name__ == "__main__":
    sys.exit(main())
