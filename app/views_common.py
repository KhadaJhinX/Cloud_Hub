#!/usr/bin/env python3
"""视图公共层：页面骨架、导航、提示条、表单与小组件。

views_shop.py 与 views_admin.py 都从这里拿 render()/nav()/flash_bar()，
保证两套界面的头部、字体、间距完全一致。
"""

from __future__ import annotations

import hashlib
import os

from . import core

BRAND = "KJ云主机"
# 只用于浏览器标签页后缀，站内显示仍用 BRAND
TAB_SUFFIX = "-KhadaJhin"

# ---------------------------------------------------------------- 静态资源版本

# 静态资源的指纹缓存：{文件名: (mtime, size, 指纹)}
# 用「文件内容 md5 前 8 位」做 ?v= 参数，CSS/JS 一改指纹就变，
# 浏览器缓存（max-age=86400）自动失效，不用再让用户手动强刷。
_ASSET_CACHE: dict[str, tuple[float, int, str]] = {}
# 与 webapp.py 的静态服务保持同一口径：静态文件位于 <web_root>/static/
_WEB_ROOT = os.path.join(
    os.environ.get("WEB_ROOT") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"),
    "static")


def asset_v(name: str) -> str:
    """返回静态资源的版本指纹；文件不存在时退回 "1"。"""
    path = os.path.join(_WEB_ROOT, name)
    try:
        st = os.stat(path)
    except OSError:
        return "1"
    hit = _ASSET_CACHE.get(name)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    try:
        with open(path, "rb") as fp:
            digest = hashlib.md5(fp.read()).hexdigest()[:8]
    except OSError:
        return "1"
    _ASSET_CACHE[name] = (st.st_mtime, st.st_size, digest)
    return digest

def icon_url() -> str:
    """品牌图标 URL（带内容指纹，换图标自动破缓存）"""
    return "/static/favicon.ico?v=" + asset_v("favicon.ico")


def logo_url() -> str:
    """导航/页脚的品牌图与头像用小尺寸 PNG（favicon.ico 是多尺寸大图标，当<img>用会拖慢首屏）。"""
    return "/static/logo-64.png?v=" + asset_v("logo-64.png")


def touch_icon_url() -> str:
    return "/static/apple-touch-icon.png?v=" + asset_v("apple-touch-icon.png")



# ---------------------------------------------------------------- 基础工具

def redirect(location: str, flash: dict | None = None) -> tuple[int, dict, str]:
    headers = {"Location": location}
    if flash:
        import json
        import urllib.parse
        headers["_set_cookie"] = "flash=%s; Path=/; Max-Age=30; SameSite=Lax" % urllib.parse.quote(
            json.dumps(flash, ensure_ascii=False))
    return 302, headers, ""


def redirect_with(store, location: str, level: str, message: str) -> tuple[int, dict, str]:
    return redirect(location, {"level": level, "text": message})


def html(body: str) -> str:
    return body


def csrf_field(ctx: dict) -> str:
    return '<input type="hidden" name="_csrf" value="%s">' % core.esc(ctx.get("csrf") or "")


def money(cents) -> str:
    return core.money(cents)


def pill(text: str, tone: str = "muted") -> str:
    return '<span class="pill pill-%s">%s</span>' % (tone, core.esc(text))


STATUS_MAP = {
    "pending": ("待支付", "warn"),
    "paid": ("已支付", "ok"),
    "provisioning": ("开通中", "info"),
    "active": ("运行中", "ok"),
    "failed": ("失败", "danger"),
    "refunded": ("已退款", "muted"),
    "closed": ("已关闭", "muted"),
    "suspended": ("已暂停", "warn"),
    "terminated": ("已销毁", "muted"),
    "open": ("待处理", "warn"),
    "replied": ("已回复", "info"),
}


def status_pill(status: str) -> str:
    label, tone = STATUS_MAP.get((status or "").strip(), (status or "-", "muted"))
    return pill(label, tone)


# 实名状态与订单状态共用 pending/approved/rejected，文案不同，单独一张表
REALNAME_STATUS_MAP = {
    "none": ("未认证", "muted"),
    "pending": ("审核中", "warn"),
    "approved": ("已认证", "ok"),
    "rejected": ("已驳回", "danger"),
}


def realname_pill(status: str) -> str:
    label, tone = REALNAME_STATUS_MAP.get((status or "none").strip(), ("未认证", "muted"))
    return pill(label, tone)


def flash_bar(ctx: dict) -> str:
    flash = ctx.get("flash") or {}
    if not flash or not flash.get("text"):
        return ""
    tone = flash.get("level") or "info"
    icon = {"ok": "✓", "warn": "!", "danger": "×", "info": "i"}.get(tone, "i")
    return ('<div class="flash flash-%s" role="status"><span class="flash-icon">%s</span>'
            '<span>%s</span></div>') % (tone, icon, core.esc(flash["text"]))


# ---------------------------------------------------------------- 页面骨架

def render(ctx: dict, title: str, body: str, *, active: str = "", wide: bool = False,
           css: str = "shop", description: str = "") -> tuple[int, dict, str]:
    settings = ctx.get("settings") or {}
    site = settings.get("site_name") or BRAND
    subtitle = settings.get("site_subtitle") or ""
    desc = description or settings.get("site_keywords") or subtitle
    # css 支持逗号分隔的多份样式表，按顺序引入（后者覆盖前者）
    # 浏览器标签页：首页只显示站名，其余为「页面名 · 站名」，统一加后缀
    tab = site + TAB_SUFFIX
    doc_title = (str(title) + " · " + tab) if title else tab
    sheets = [s.strip() for s in str(css).split(",") if s.strip()] or ["shop"]
    links = "\n".join('<link rel="stylesheet" href="/static/%s.css?v=%s">' % (core.esc(s), asset_v(s + ".css")) for s in sheets)
    body_cls = " ".join("theme-%s" % core.esc(s) for s in sheets)
    js_v = asset_v("app.js")
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#f6f8fc">
<title>{core.esc(doc_title)}</title>
<meta name="description" content="{core.esc(desc)}">
{links}
<link rel="icon" type="image/x-icon" href="{icon_url()}">
<link rel="apple-touch-icon" sizes="180x180" href="{touch_icon_url()}">
</head>
<body class="{body_cls}">
{nav(ctx, active)}
<main class="page{' page-wide' if wide else ''}">
{flash_bar(ctx)}
{body}
</main>
{footer(ctx)}
<script src="/static/app.js?v={js_v}" defer></script>
</body>
</html>"""
    return 200, {}, doc


def nav(ctx: dict, active: str = "") -> str:
    user = ctx.get("user") or {}
    settings = ctx.get("settings") or {}
    site = settings.get("site_name") or BRAND

    def link(href: str, label: str, key: str) -> str:
        cls = "nav-link is-active" if key == active else "nav-link"
        return '<a class="%s" href="%s">%s</a>' % (cls, href, label)

    if user:
        account = f"""
      <div class="nav-account">
        <a class="nav-user" href="/user">
          <span class="avatar"><img src="{logo_url()}" alt="" width="64" height="64"></span>
          <span class="nav-user-name">{core.esc(user.get('name') or user.get('email'))}</span>
        </a>
        <div class="nav-menu">
          <a href="/user">用户中心</a>
          <a href="/user/balance">余额 ¥{money(user.get('balance_cents'))}</a>
          {'<a href="/admin">管理后台</a>' if user.get('role') == 'admin' else ''}
          <a class="nav-logout" href="/logout">退出登录</a>
        </div>
      </div>"""
    else:
        # 认证页（找回密码 / 重置密码 / 注册）不再摆「免费注册」，
        # 否则和页面里已有的入口重复；只有登录页保留「登录 + 免费注册」两个按钮。
        path = str(ctx.get("path") or "")
        auth_side = path in ("/forgot", "/reset", "/register")
        register_btn = ("" if auth_side else
                        '<a class="btn btn-primary btn-sm" href="/register">免费注册</a>')
        account = """
      <div class="nav-actions">
        <a class="btn btn-ghost btn-sm" href="/login">登录</a>
        %s
      </div>""" % register_btn

    return f"""<header class="nav">
  <div class="nav-inner">
    <a class="brand" href="/">
      <img class="brand-mark" src="{logo_url()}" alt="{core.esc(site)}" width="34" height="34" decoding="async">
      <span class="brand-text"><b>{core.esc(site)}</b><em>{core.esc(settings.get('site_subtitle') or '云服务器')}</em></span>
    </a>
    <nav class="nav-links">
      {link('/', '首页', 'home')}
      {link('/products', '云服务器', 'products')}
      {link('/announcements', '公告', 'news')}
      {link('/help', '帮助中心', 'help')}
    </nav>
    {account}
  </div>
</header>"""


def footer(ctx: dict) -> str:
    settings = ctx.get("settings") or {}
    site = settings.get("site_name") or BRAND
    user = ctx.get("user") or {}
    if user:
        account_links = ('<a href="/user">用户中心</a>'
                         '<a href="/user/orders">我的订单</a>'
                         '<a href="/user/balance">账户余额</a>')
    else:
        account_links = '<a href="/login">登录</a><a href="/register">注册</a><a href="/user/orders">订单查询</a>'
    contacts = []
    if settings.get("contact_qq"):
        contacts.append("QQ：%s" % core.esc(settings["contact_qq"]))
    if settings.get("contact_wechat"):
        contacts.append("微信：%s" % core.esc(settings["contact_wechat"]))
    if settings.get("contact_email"):
        contacts.append("邮箱：%s" % core.esc(settings["contact_email"]))
    return f"""<footer class="footer">
  <div class="footer-inner">
    <div class="footer-brand">
      <div class="brand brand-footer"><img class="brand-mark" src="{logo_url()}" alt="" width="34" height="34" decoding="async"><b>{core.esc(site)}</b></div>
      <p>{core.esc(settings.get('site_footer') or '稳定 · 快速 · 值得信赖')}</p>
    </div>
    <div class="footer-cols">
      <div><h4>产品</h4><a href="/products">云服务器</a><a href="/products">高防线路</a><a href="/help">选型指南</a></div>
      <div><h4>支持</h4><a href="/help">帮助中心</a><a href="/user/tickets">提交工单</a><a href="/announcements">服务公告</a></div>
      <div><h4>账户</h4>{account_links}</div>
    </div>
  </div>
  <div class="footer-bottom">
    <span>© {core.now().year} {core.esc(site)} · 保留所有权利</span>
    <span>{' · '.join(contacts)}</span>
  </div>
</footer>"""


# ---------------------------------------------------------------- 小组件

def stat_card(label: str, value: str, hint: str = "", tone: str = "", href: str = "") -> str:
    cls = "stat" + ((" stat-" + tone) if tone else "")
    inner = (f'<span class="stat-label">{core.esc(label)}</span>'
             f'<strong class="stat-value">{value}</strong>'
             f'<span class="stat-hint">{core.esc(hint)}</span>')
    if href:
        return f'<a class="{cls} stat-link" href="{core.esc(href)}">{inner}</a>'
    return f'<div class="{cls}">{inner}</div>'


def empty_state(title: str, hint: str = "", action: str = "") -> str:
    return (f'<div class="empty"><div class="empty-icon">◌</div>'
            f'<h3>{core.esc(title)}</h3><p>{core.esc(hint)}</p>{action}</div>')


def table(headers: list[str], rows: list[str], empty: str = "暂无数据") -> str:
    head = "".join("<th>%s</th>" % core.esc(h) for h in headers)
    if not rows:
        return (f'<div class="table-wrap"><table class="table"><thead><tr>{head}</tr></thead></table>'
                f'<div class="table-empty">{core.esc(empty)}</div></div>')
    body = "".join("<tr>%s</tr>" % r for r in rows)
    return f'<div class="table-wrap"><table class="table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def field(label: str, name: str, value: str = "", *, type: str = "text", placeholder: str = "",
          required: bool = False, hint: str = "", rows: int = 4, options: list | None = None,
          step: str = "") -> str:
    attrs = 'name="%s" id="f-%s"' % (core.esc(name), core.esc(name))
    if required:
        attrs += " required"
    if placeholder:
        attrs += ' placeholder="%s"' % core.esc(placeholder)
    if step:
        attrs += ' step="%s"' % core.esc(step)
    if options:
        opts = "".join(
            '<option value="%s"%s>%s</option>' % (core.esc(v), " selected" if str(v) == str(value) else "", core.esc(l))
            for v, l in options)
        control = '<select class="input" %s>%s</select>' % (attrs, opts)
    elif type == "textarea":
        control = '<textarea class="input input-area" %s rows="%d">%s</textarea>' % (attrs, rows, core.esc(value))
    else:
        control = '<input class="input" type="%s" %s value="%s">' % (core.esc(type), attrs, core.esc(value))
    hint_html = '<span class="field-hint">%s</span>' % core.esc(hint) if hint else ""
    return (f'<label class="field"><span class="field-label">{core.esc(label)}</span>'
            f'{control}{hint_html}</label>')


def breadcrumb(items: list[tuple[str, str]]) -> str:
    parts = []
    for idx, (label, href) in enumerate(items):
        if idx:
            parts.append('<span class="crumb-sep">/</span>')
        if href:
            parts.append('<a href="%s">%s</a>' % (core.esc(href), core.esc(label)))
        else:
            parts.append('<span class="crumb-now">%s</span>' % core.esc(label))
    return '<div class="breadcrumb">%s</div>' % "".join(parts)