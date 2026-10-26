#!/usr/bin/env python3
"""KJ云主机 —— 数据层（SQLite，零依赖）。

所有业务数据访问集中在这里，views_*.py / payments.py / drivers 只调用本模块方法。
表结构见 SCHEMA，首次启动自动建表并写入默认配置。
"""

from __future__ import annotations

import os
import sqlite3
import threading

from . import core

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT UNIQUE,
    phone         TEXT,
    password_hash TEXT NOT NULL,
    salt          TEXT NOT NULL,
    name          TEXT DEFAULT '',
    role          TEXT NOT NULL DEFAULT 'user',
    status        TEXT NOT NULL DEFAULT 'active',
    balance_cents INTEGER NOT NULL DEFAULT 0,
    invite_code   TEXT UNIQUE,
    invited_by    INTEGER,
    verified      INTEGER NOT NULL DEFAULT 0,
    last_login_at TEXT,
    last_ip       TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_users_invited ON users(invited_by);

CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL,
    scope      TEXT NOT NULL DEFAULT 'web',
    ip         TEXT,
    user_agent TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS products (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT UNIQUE NOT NULL,
    name        TEXT NOT NULL,
    category    TEXT NOT NULL DEFAULT 'cloud',
    tagline     TEXT DEFAULT '',
    description TEXT DEFAULT '',
    icon        TEXT DEFAULT '☁',
    features    TEXT DEFAULT '[]',
    status      TEXT NOT NULL DEFAULT 'active',
    sort        INTEGER NOT NULL DEFAULT 100,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plans (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id        INTEGER NOT NULL,
    name              TEXT NOT NULL,
    cpu               INTEGER NOT NULL DEFAULT 2,
    memory_mb         INTEGER NOT NULL DEFAULT 2048,
    disk_gb           INTEGER NOT NULL DEFAULT 50,
    bandwidth_mbps    INTEGER NOT NULL DEFAULT 5,
    traffic_gb        INTEGER NOT NULL DEFAULT 1000,
    region            TEXT DEFAULT '香港',
    price_month_cents INTEGER NOT NULL DEFAULT 0,
    price_quarter_cents INTEGER NOT NULL DEFAULT 0,
    price_year_cents  INTEGER NOT NULL DEFAULT 0,
    stock             INTEGER NOT NULL DEFAULT 0,
    os_list           TEXT DEFAULT '[]',
    node_id           INTEGER,
    template_id       TEXT DEFAULT '',
    status            TEXT NOT NULL DEFAULT 'active',
    sort              INTEGER NOT NULL DEFAULT 100,
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_plans_product ON plans(product_id);

CREATE TABLE IF NOT EXISTS orders (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no       TEXT UNIQUE NOT NULL,
    user_id        INTEGER NOT NULL,
    type           TEXT NOT NULL DEFAULT 'purchase',
    status         TEXT NOT NULL DEFAULT 'pending',
    amount_cents   INTEGER NOT NULL DEFAULT 0,
    discount_cents INTEGER NOT NULL DEFAULT 0,
    total_cents    INTEGER NOT NULL DEFAULT 0,
    plan_id        INTEGER,
    service_id     INTEGER,
    qty            INTEGER NOT NULL DEFAULT 1,
    months         INTEGER NOT NULL DEFAULT 1,
    coupon_code    TEXT DEFAULT '',
    pay_method     TEXT DEFAULT 'alipay',
    pay_trade_no   TEXT DEFAULT '',
    os_name        TEXT DEFAULT '',
    hostname       TEXT DEFAULT '',
    remark         TEXT DEFAULT '',
    error_msg      TEXT DEFAULT '',
    paid_at        TEXT,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);

CREATE TABLE IF NOT EXISTS services (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    service_no     TEXT UNIQUE NOT NULL,
    user_id        INTEGER NOT NULL,
    plan_id        INTEGER,
    order_id       INTEGER,
    name           TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'provisioning',
    ip             TEXT DEFAULT '',
    ipv6           TEXT DEFAULT '',
    os_name        TEXT DEFAULT '',
    login_user     TEXT DEFAULT 'root',
    login_pass     TEXT DEFAULT '',
    cpu            INTEGER NOT NULL DEFAULT 0,
    memory_mb      INTEGER NOT NULL DEFAULT 0,
    disk_gb        INTEGER NOT NULL DEFAULT 0,
    bandwidth_mbps INTEGER NOT NULL DEFAULT 0,
    traffic_gb     INTEGER NOT NULL DEFAULT 0,
    used_traffic_gb REAL NOT NULL DEFAULT 0,
    node_id        INTEGER,
    upstream_id    TEXT DEFAULT '',
    upstream_meta  TEXT DEFAULT '{}',
    created_at     TEXT NOT NULL,
    expire_at      TEXT NOT NULL,
    last_sync_at   TEXT,
    remind_at      TEXT,
    traffic_reset_at TEXT,
    remark         TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_services_user ON services(user_id);
CREATE INDEX IF NOT EXISTS idx_services_status ON services(status);

CREATE TABLE IF NOT EXISTS tickets (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_no  TEXT UNIQUE NOT NULL,
    user_id    INTEGER NOT NULL,
    subject    TEXT NOT NULL,
    category   TEXT NOT NULL DEFAULT '技术',
    priority   TEXT NOT NULL DEFAULT 'normal',
    status     TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tickets_user ON tickets(user_id);

CREATE TABLE IF NOT EXISTS ticket_messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id  INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    is_staff   INTEGER NOT NULL DEFAULT 0,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tmsg_ticket ON ticket_messages(ticket_id);

CREATE TABLE IF NOT EXISTS coupons (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT UNIQUE NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'percent',
    value       INTEGER NOT NULL DEFAULT 0,
    min_cents   INTEGER NOT NULL DEFAULT 0,
    max_uses    INTEGER NOT NULL DEFAULT 0,
    used        INTEGER NOT NULL DEFAULT 0,
    per_user    INTEGER NOT NULL DEFAULT 1,
    starts_at   TEXT,
    expires_at  TEXT,
    status      TEXT NOT NULL DEFAULT 'active',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS coupon_uses (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    coupon_id  INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    order_no   TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nodes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    driver        TEXT NOT NULL DEFAULT 'manual',
    api_url       TEXT DEFAULT '',
    api_key       TEXT DEFAULT '',
    api_secret    TEXT DEFAULT '',
    extra         TEXT DEFAULT '{}',
    region        TEXT DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'active',
    last_check_at TEXT,
    last_check_msg TEXT DEFAULT '',
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no   TEXT NOT NULL,
    trade_no   TEXT DEFAULT '',
    method     TEXT DEFAULT '',
    amount_cents INTEGER NOT NULL DEFAULT 0,
    status     TEXT NOT NULL DEFAULT 'pending',
    raw        TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_payments_order ON payments(order_no);

CREATE TABLE IF NOT EXISTS announcements (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    body       TEXT NOT NULL,
    pinned     INTEGER NOT NULL DEFAULT 0,
    status     TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER,
    action     TEXT NOT NULL,
    target     TEXT DEFAULT '',
    detail     TEXT DEFAULT '',
    ip         TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at);

CREATE TABLE IF NOT EXISTS balance_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    amount_cents INTEGER NOT NULL,
    balance_after INTEGER NOT NULL DEFAULT 0,
    reason      TEXT DEFAULT '',
    ref         TEXT DEFAULT '',
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_balance_user ON balance_logs(user_id);

CREATE TABLE IF NOT EXISTS verifications (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    real_name    TEXT NOT NULL,
    id_type      TEXT NOT NULL DEFAULT 'idcard',
    id_no        TEXT NOT NULL,
    id_front     TEXT DEFAULT '',
    id_back      TEXT DEFAULT '',
    phone        TEXT DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'pending',
    note         TEXT DEFAULT '',
    reviewer_id  INTEGER,
    submitted_at TEXT NOT NULL,
    reviewed_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_verify_user ON verifications(user_id);
CREATE INDEX IF NOT EXISTS idx_verify_status ON verifications(status);

CREATE TABLE IF NOT EXISTS password_resets (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    token        TEXT NOT NULL UNIQUE,
    channel      TEXT NOT NULL DEFAULT 'manual',
    target       TEXT DEFAULT '',
    ip           TEXT DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'pending',
    created_at   TEXT NOT NULL,
    expires_at   TEXT NOT NULL,
    used_at      TEXT
);
CREATE INDEX IF NOT EXISTS idx_reset_token ON password_resets(token);
CREATE INDEX IF NOT EXISTS idx_reset_user ON password_resets(user_id);
"""

DEFAULT_SETTINGS = {
    "site_name": "KJ云主机",
    "site_subtitle": "高性价比云服务器 · 即时开通",
    "site_keywords": "云服务器,VPS,香港云服务器,美国云服务器,KJ云",
    "site_notice": "新用户注册即送 10 元代金券，工单 7×24 小时响应。",
    "site_footer": "KJ云主机 · 稳定 · 快速 · 值得信赖",
    "contact_qq": "",
    "contact_email": "support@example.com",
    "contact_wechat": "",
    "register_enabled": "1",
    "invite_bonus_cents": "500",
    "order_expire_minutes": "120",
    "expire_remind_days": "3",
    "traffic_reset_days": "30",
    "currency": "CNY",
    "epay_url": "https://5.180.98.145:8004",
    "epay_api_url": "http://pay-hub:8003",
    "epay_pid": "",
    "epay_key": "",
    "epay_alipay": "1",
    "epay_wxpay": "0",
    "epay_qqpay": "0",
    "manual_pay_text": "如需对公转账或线下付款，请提交工单联系客服。",
    "auto_provision": "1",
    "default_node_id": "0",
    "ticket_enabled": "1",
    "require_realname": "1",
    "realname_auto_approve": "0",
    "realname_notice": "根据《网络安全法》与主机实名制要求，购买云服务器前需完成实名认证。审核通常在 1 个工作日内完成。",
    "realname_required_types": "idcard,passport,hkmo,taiwan",
    "tos": "1. 禁止用于任何违法违规用途。\n2. 服务开通后 24 小时内可申请退款（未违反使用条款）。\n3. 请自行做好数据备份，本平台不承担数据丢失责任。",
    "smtp_enabled": "0",
    "smtp_host": "",
    "smtp_port": "465",
    "smtp_user": "",
    "smtp_pass": "",
    "smtp_from": "",
    "smtp_ssl": "1",
    "reset_expire_minutes": "30",
}

ADMIN_SETTING_KEYS = list(DEFAULT_SETTINGS.keys())


class Store:
    """SQLite 封装。单文件库 + WAL，线程安全（每线程独立连接）。"""

    def __init__(self, path: str | None = None, data_dir: str | None = None):
        self.data_dir = data_dir or os.path.dirname(path or "")
        if not path:
            path = os.path.join(self.data_dir, "cloud_hub.db")
        self.path = path
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self._local = threading.local()
        self._write_lock = threading.Lock()
        self.init_db()

    # ------------------------------------------------------------ 连接
    @property
    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=10000")
            self._local.conn = conn
        return conn

    def q(self, sql: str, params: tuple | list = ()) -> list[dict]:
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def q1(self, sql: str, params: tuple | list = ()) -> dict | None:
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def scalar(self, sql: str, params: tuple | list = (), default=0):
        row = self.conn.execute(sql, params).fetchone()
        if row is None or row[0] is None:
            return default
        return row[0]

    def x(self, sql: str, params: tuple | list = ()) -> int:
        with self._write_lock:
            cur = self.conn.execute(sql, params)
            return cur.lastrowid or cur.rowcount


    # ------------------------------------------------------------ 初始化
    def init_db(self) -> None:
        with self._write_lock:
            self.conn.executescript(SCHEMA)
        self._migrate()
        for key, value in DEFAULT_SETTINGS.items():
            self.x("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (key, value))
        if not self.scalar("SELECT COUNT(*) FROM users WHERE role='admin'"):
            self.bootstrap_admin()

    def _migrate(self) -> None:
        """幂等迁移：老库里 users 表已存在，CREATE TABLE IF NOT EXISTS 不会补列，这里手动补。"""
        existing = {row["name"] for row in self.q("PRAGMA table_info(users)")}
        additions = [
            ("realname", "TEXT NOT NULL DEFAULT ''"),
            ("realname_status", "TEXT NOT NULL DEFAULT 'none'"),
        ]
        for name, ddl in additions:
            if name in existing:
                continue
            try:
                self.x("ALTER TABLE users ADD COLUMN %s %s" % (name, ddl))
                core.log("数据库迁移：users 表新增列 %s" % name)
            except sqlite3.OperationalError as exc:
                # 多进程同时启动时另一个进程可能已经加过这一列，重复列错误可以忽略
                if "duplicate column" not in str(exc).lower():
                    raise

        # services 表后加的两列（到期提醒 / 流量重置的「上次做的时间」）
        have = {row["name"] for row in self.q("PRAGMA table_info(services)")}
        for name, ddl in (("remind_at", "TEXT"), ("traffic_reset_at", "TEXT")):
            if name in have:
                continue
            try:
                self.x("ALTER TABLE services ADD COLUMN %s %s" % (name, ddl))
                core.log("数据库迁移：services 表新增列 %s" % name)
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    raise

    # ------------------------------------------------------------ 设置
    def settings(self) -> dict:
        return {r["key"]: r["value"] for r in self.q("SELECT key, value FROM settings")}

    def get(self, key: str, default: str = "") -> str:
        row = self.q1("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    def set(self, key: str, value) -> None:
        self.x(
            "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, "" if value is None else str(value)),
        )

    def set_many(self, data: dict) -> None:
        for key, value in data.items():
            self.set(key, value)

    def get_int(self, key: str, default: int = 0) -> int:
        return core.safe_int(self.get(key, ""), default)

    def get_bool(self, key: str, default: bool = False) -> bool:
        raw = self.get(key, "1" if default else "0").strip().lower()
        return raw in ("1", "true", "yes", "on")

    # ------------------------------------------------------------ 管理员引导
    def bootstrap_admin(self) -> None:
        # 本仓库是公开的，管理员口令/手机号一律不写死在代码里：
        # 用环境变量指定，没指定就随机生成并落到 data/INITIAL_ADMIN_PASSWORD.txt。
        login = os.environ.get("CLOUD_HUB_ADMIN_LOGIN") or "admin"
        password = os.environ.get("CLOUD_HUB_ADMIN_PASSWORD") or core.gen_token(12)
        name = os.environ.get("CLOUD_HUB_ADMIN_NAME") or "站点管理员"
        phone = os.environ.get("CLOUD_HUB_ADMIN_PHONE") or ""
        email = os.environ.get("CLOUD_HUB_ADMIN_EMAIL") or ""
        pwd_hash, salt = core.hash_password(password)
        now = core.now_str()
        # 只有真的是邮箱才写进 email 列，否则留空、把登录名放进昵称，
        # 免得后台「邮箱」字段显示成用户名（那样邮箱登录永远失败）。
        if not email and core.is_email(login):
            email = login
        if not core.is_email(email):
            email = None
        self.x(
            "INSERT INTO users(email, phone, password_hash, salt, name, role, status, invite_code, verified, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (email, phone or None, pwd_hash, salt, name if name != "站点管理员" else login,
             "admin", "active", "ADMIN" + core.gen_short(4), 1, now),
        )
        marker = os.path.join(self.data_dir, "INITIAL_ADMIN_PASSWORD.txt")
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write("后台账号: %s\n初始密码: %s\n请登录后立即修改。\n" % (login, password))
        core.log("首次启动：已生成管理员 %s，初始密码见 %s" % (login, marker))

    # ------------------------------------------------------------ 用户
    def user_by_id(self, uid) -> dict | None:
        return self.q1("SELECT * FROM users WHERE id=?", (uid,))

    def user_by_login(self, login: str) -> dict | None:
        """按 邮箱 / 账号名 查用户（不支持手机号，本站不绑定手机）。

        邮箱与账号名都不区分大小写。账号名只在「唯一命中」时才采用，
        避免两个用户同名时登错人的账号（安全问题）。
        """
        login = (login or "").strip()
        if not login:
            return None
        row = self.q1("SELECT * FROM users WHERE lower(email)=lower(?)", (login,))
        if row:
            return row
        rows = self.q("SELECT * FROM users WHERE lower(name)=lower(?)", (login,))
        return rows[0] if len(rows) == 1 else None

    def user_create(self, login: str, password: str, name: str = "", ip: str = "") -> dict:
        """建用户。login 是邮箱（本站不用手机号注册）。"""
        pwd_hash, salt = core.hash_password(password)
        now = core.now_str()
        is_mail = core.is_email(login)
        email = login if is_mail else None
        # 不是邮箱时，把 login 放到昵称里，保证还能靠「账号名」登进来
        display = name or (login.split("@")[0] if is_mail else login)
        invite = core.gen_short(8)
        while self.q1("SELECT id FROM users WHERE invite_code=?", (invite,)):
            invite = core.gen_short(8)
        uid = self.x(
            "INSERT INTO users(email, phone, password_hash, salt, name, invite_code, last_ip, created_at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (email, None, pwd_hash, salt, display, invite, ip, now),
        )
        return self.user_by_id(uid)

    def user_set_password(self, uid: int, password: str) -> None:
        pwd_hash, salt = core.hash_password(password)
        self.x("UPDATE users SET password_hash=?, salt=? WHERE id=?", (pwd_hash, salt, uid))

    def user_bind_inviter(self, uid: int, invite_code: str) -> dict | None:
        code = (invite_code or "").strip().upper()
        if not code:
            return None
        inviter = self.q1("SELECT * FROM users WHERE invite_code=?", (code,))
        if not inviter or inviter["id"] == uid:
            return None
        self.x("UPDATE users SET invited_by=? WHERE id=?", (inviter["id"], uid))
        return inviter

    def user_update(self, uid: int, **fields) -> None:
        if not fields:
            return
        allowed = {"name", "email", "phone", "status", "role", "verified", "last_login_at", "last_ip",
                   "realname", "realname_status"}
        sets, params = [], []
        for key, value in fields.items():
            if key in allowed:
                sets.append("%s=?" % key)
                params.append(value)
        if sets:
            params.append(uid)
            self.x("UPDATE users SET %s WHERE id=?" % ", ".join(sets), tuple(params))

    def user_balance_add(self, uid: int, cents: int, reason: str, ref: str = "") -> int:
        with self._write_lock:
            self.conn.execute("UPDATE users SET balance_cents = balance_cents + ? WHERE id=?", (cents, uid))
            after = self.scalar("SELECT balance_cents FROM users WHERE id=?", (uid,), 0)
            self.conn.execute(
                "INSERT INTO balance_logs(user_id, amount_cents, balance_after, reason, ref, created_at)"
                " VALUES(?,?,?,?,?,?)",
                (uid, cents, after, reason, ref, core.now_str()),
            )
            return after

    def user_list(self, keyword: str = "", limit: int = 50, offset: int = 0) -> list[dict]:
        if keyword:
            like = "%%%s%%" % keyword
            return self.q(
                "SELECT u.*, (SELECT COUNT(*) FROM services s WHERE s.user_id=u.id AND s.status!='terminated') AS service_count"
                " FROM users u WHERE u.email LIKE ? OR u.phone LIKE ? OR u.name LIKE ? OR u.id=?"
                " ORDER BY u.id DESC LIMIT ? OFFSET ?",
                (like, like, like, core.safe_int(keyword, -1), limit, offset),
            )
        return self.q(
            "SELECT u.*, (SELECT COUNT(*) FROM services s WHERE s.user_id=u.id AND s.status!='terminated') AS service_count"
            " FROM users u ORDER BY u.id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )

    def users_count(self, include_staff: bool = True) -> int:
        """账号总数。

        include_staff=True 时把管理员也算进来（管理员本来就是一个账号），
        首页「注册用户」和后台「用户」都用这个口径，避免出现「明明有管理员
        却显示 0 个用户」的怪现象。
        """
        if include_staff:
            return core.safe_int(self.scalar(
                "SELECT COUNT(*) FROM users WHERE status='active'"))
        return core.safe_int(self.scalar(
            "SELECT COUNT(*) FROM users WHERE role='user' AND status='active'"))

    # ------------------------------------------------------------ 实名认证
    def verify_of_user(self, user_id) -> dict | None:
        """该用户最近一次实名申请。"""
        return self.q1("SELECT * FROM verifications WHERE user_id=? ORDER BY id DESC LIMIT 1", (user_id,))

    def verify_by_id(self, vid) -> dict | None:
        return self.q1(
            "SELECT v.*, u.email, u.phone AS user_phone, u.name AS user_name"
            " FROM verifications v LEFT JOIN users u ON u.id=v.user_id WHERE v.id=?",
            (vid,),
        )

    def verify_submit(self, user_id: int, real_name: str, id_type: str, id_no: str,
                      phone: str = "", id_front: str = "", id_back: str = "") -> int:
        """新建一条待审核申请；同一用户旧的 pending 记录会被标记为已驳回。"""
        now = core.now_str()
        with self._write_lock:
            self.conn.execute(
                "UPDATE verifications SET status='rejected', note=?, reviewed_at=?"
                " WHERE user_id=? AND status='pending'",
                ("重复提交，已被新申请覆盖", now, user_id),
            )
            cur = self.conn.execute(
                "INSERT INTO verifications(user_id, real_name, id_type, id_no, id_front, id_back,"
                " phone, status, submitted_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (user_id, real_name, id_type, id_no, id_front, id_back, phone, "pending", now),
            )
            vid = cur.lastrowid
        self.user_update(user_id, realname=real_name, realname_status="pending")
        return vid

    def verify_approve(self, vid, reviewer_id, note: str = "") -> bool:
        row = self.q1("SELECT * FROM verifications WHERE id=?", (vid,))
        if not row:
            return False
        self.x(
            "UPDATE verifications SET status='approved', note=?, reviewer_id=?, reviewed_at=? WHERE id=?",
            (note or "", reviewer_id, core.now_str(), vid),
        )
        self.user_update(row["user_id"], realname=row["real_name"], realname_status="approved")
        return True

    def verify_reject(self, vid, reviewer_id, note: str) -> bool:
        row = self.q1("SELECT * FROM verifications WHERE id=?", (vid,))
        if not row:
            return False
        self.x(
            "UPDATE verifications SET status='rejected', note=?, reviewer_id=?, reviewed_at=? WHERE id=?",
            (note or "", reviewer_id, core.now_str(), vid),
        )
        self.user_update(row["user_id"], realname_status="rejected")
        return True

    def verifications(self, status: str = "", keyword: str = "", limit: int = 20, offset: int = 0) -> list[dict]:
        sql = ("SELECT v.*, u.email, u.name AS user_name, u.realname_status"
               " FROM verifications v LEFT JOIN users u ON u.id=v.user_id WHERE 1=1")
        params = []
        if status:
            sql += " AND v.status=?"
            params.append(status)
        if keyword:
            like = "%%%s%%" % keyword
            sql += " AND (v.real_name LIKE ? OR v.id_no LIKE ? OR u.email LIKE ? OR u.name LIKE ?)"
            params.extend([like, like, like, like])
        sql += " ORDER BY v.id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        return self.q(sql, tuple(params))

    def verifications_count(self, status: str = "", keyword: str = "") -> int:
        sql = "SELECT COUNT(*) FROM verifications v LEFT JOIN users u ON u.id=v.user_id WHERE 1=1"
        params = []
        if status:
            sql += " AND v.status=?"
            params.append(status)
        if keyword:
            like = "%%%s%%" % keyword
            sql += " AND (v.real_name LIKE ? OR v.id_no LIKE ? OR u.email LIKE ? OR u.name LIKE ?)"
            params.extend([like, like, like, like])
        return core.safe_int(self.scalar(sql, tuple(params)))

    def verify_pending_count(self) -> int:
        return core.safe_int(self.scalar("SELECT COUNT(*) FROM verifications WHERE status='pending'"))

    def realname_ok(self, user) -> bool:
        """当前用户是否满足下单的实名要求（设置关闭时一律放行）。"""
        if not self.get_bool("require_realname"):
            return True
        if not user:
            return False
        return (user.get("realname_status") or "none") == "approved"


    # ------------------------------------------------------------ 找回密码
    def reset_create(self, uid: int, channel: str = "manual", target: str = "", ip: str = "") -> dict:
        """生成一次性重置令牌，并把该用户其它未用令牌作废。"""
        minutes = max(5, min(1440, self.get_int("reset_expire_minutes", 30)))
        now = core.now()
        token = core.gen_token(24)
        with self._write_lock:
            self.conn.execute(
                "UPDATE password_resets SET status='expired' WHERE user_id=? AND status='pending'", (uid,))
            self.conn.execute(
                "INSERT INTO password_resets(user_id, token, channel, target, ip, status, created_at, expires_at)"
                " VALUES(?,?,?,?,?,'pending',?,?)",
                (uid, token, channel, (target or "")[:120], ip or "",
                 now.strftime("%Y-%m-%d %H:%M:%S"),
                 (now + core.timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")),
            )
            self.conn.commit()
        return self.q1("SELECT * FROM password_resets WHERE token=?", (token,)) or {}

    def reset_by_token(self, token: str) -> dict | None:
        if not token:
            return None
        return self.q1(
            "SELECT r.*, u.email, u.phone, u.name AS user_name FROM password_resets r"
            " LEFT JOIN users u ON u.id=r.user_id WHERE r.token=?", (token,))

    def reset_valid(self, token: str) -> dict | None:
        """令牌可用（存在、未用、未过期）时返回记录。"""
        row = self.reset_by_token(token)
        if not row:
            return None
        if row.get("status") != "pending":
            return None
        if (row.get("expires_at") or "") <= core.now_str():
            return None
        return row

    def reset_consume(self, rid: int) -> None:
        self.x("UPDATE password_resets SET status='used', used_at=? WHERE id=?", (core.now_str(), rid))

    def reset_requests(self, status: str = "", limit: int = 20, offset: int = 0) -> list[dict]:
        sql = ("SELECT r.*, u.email, u.phone, u.name AS user_name, u.status AS user_status"
               " FROM password_resets r LEFT JOIN users u ON u.id=r.user_id WHERE 1=1")
        params = []
        if status:
            sql += " AND r.status=?"
            params.append(status)
        sql += " ORDER BY r.id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        return self.q(sql, tuple(params))

    def reset_requests_count(self, status: str = "") -> int:
        sql = "SELECT COUNT(*) FROM password_resets WHERE 1=1"
        params = []
        if status:
            sql += " AND status=?"
            params.append(status)
        return core.safe_int(self.scalar(sql, tuple(params)))


    def session_delete_user(self, uid: int) -> int:
        with self._write_lock:
            cur = self.conn.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            return cur.rowcount or 0

    # ------------------------------------------------------------ 会话
    def session_create(self, uid: int, scope: str = "web", ip: str = "", ua: str = "") -> str:
        token = core.gen_token()
        now = core.now()
        self.x(
            "INSERT INTO sessions(token, user_id, scope, ip, user_agent, created_at, expires_at) VALUES(?,?,?,?,?,?,?)",
            (token, uid, scope, ip, (ua or "")[:200], now.strftime("%Y-%m-%d %H:%M:%S"),
             core.add_months(now, 1).strftime("%Y-%m-%d %H:%M:%S")),
        )
        return token

    def session_user(self, token: str, scope: str = "web") -> dict | None:
        if not token:
            return None
        row = self.q1(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id"
            " WHERE s.token=? AND s.scope=? AND s.expires_at > ? AND u.status='active'",
            (token, scope, core.now_str()),
        )
        return row

    def session_delete(self, token: str) -> None:
        self.x("DELETE FROM sessions WHERE token=?", (token,))

    def session_cleanup(self) -> int:
        with self._write_lock:
            cur = self.conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (core.now_str(),))
            return cur.rowcount or 0

    # ------------------------------------------------------------ 商品
    def products(self, only_active: bool = True) -> list[dict]:
        sql = "SELECT * FROM products" + (" WHERE status='active'" if only_active else "") + " ORDER BY sort ASC, id ASC"
        rows = self.q(sql)
        for row in rows:
            row["features"] = core.load_json(row.get("features"), [])
            row["plan_count"] = core.safe_int(
                self.scalar("SELECT COUNT(*) FROM plans WHERE product_id=? AND status='active'", (row["id"],))
            )
            row["min_price"] = core.safe_int(
                self.scalar("SELECT MIN(price_month_cents) FROM plans WHERE product_id=? AND status='active'", (row["id"],))
            )
        return rows

    def product_by_code(self, code: str) -> dict | None:
        row = self.q1("SELECT * FROM products WHERE code=? AND status='active'", (code,))
        if row:
            row["features"] = core.load_json(row.get("features"), [])
        return row

    def product_by_id(self, pid) -> dict | None:
        row = self.q1("SELECT * FROM products WHERE id=?", (pid,))
        if row:
            row["features"] = core.load_json(row.get("features"), [])
        return row

    def product_save(self, data: dict, pid: int | None = None) -> int:
        fields = {
            "code": data.get("code", ""),
            "name": data.get("name", ""),
            "category": data.get("category", "cloud"),
            "tagline": data.get("tagline", ""),
            "description": data.get("description", ""),
            "icon": data.get("icon", "☁"),
            "features": core.dump_json(data.get("features") or []),
            "status": data.get("status", "active"),
            "sort": core.safe_int(data.get("sort"), 100),
        }
        if pid:
            sets = ", ".join("%s=?" % k for k in fields)
            self.x("UPDATE products SET %s WHERE id=?" % sets, tuple(fields.values()) + (pid,))
            return pid
        fields["created_at"] = core.now_str()
        keys = ", ".join(fields)
        marks = ", ".join("?" * len(fields))
        return self.x("INSERT INTO products(%s) VALUES(%s)" % (keys, marks), tuple(fields.values()))

    # ------------------------------------------------------------ 套餐
    def plans(self, product_id=None, only_active: bool = True) -> list[dict]:
        sql = "SELECT * FROM plans WHERE 1=1"
        params: list = []
        if product_id:
            sql += " AND product_id=?"
            params.append(product_id)
        if only_active:
            sql += " AND status='active'"
        sql += " ORDER BY sort ASC, price_month_cents ASC, id ASC"
        rows = self.q(sql, tuple(params))
        for row in rows:
            row["os_list"] = core.load_json(row.get("os_list"), [])
        return rows

    def plan_by_id(self, pid) -> dict | None:
        row = self.q1("SELECT * FROM plans WHERE id=?", (pid,))
        if row:
            row["os_list"] = core.load_json(row.get("os_list"), [])
        return row

    def plan_save(self, data: dict, pid: int | None = None) -> int:
        fields = {
            "product_id": core.safe_int(data.get("product_id")),
            "name": data.get("name", ""),
            "cpu": core.safe_int(data.get("cpu"), 2),
            "memory_mb": core.safe_int(data.get("memory_mb"), 2048),
            "disk_gb": core.safe_int(data.get("disk_gb"), 50),
            "bandwidth_mbps": core.safe_int(data.get("bandwidth_mbps"), 5),
            "traffic_gb": core.safe_int(data.get("traffic_gb"), 1000),
            "region": data.get("region", "香港"),
            "price_month_cents": core.yuan_to_cents(data.get("price_month")),
            "price_quarter_cents": core.yuan_to_cents(data.get("price_quarter")),
            "price_year_cents": core.yuan_to_cents(data.get("price_year")),
            "stock": core.safe_int(data.get("stock"), 0),
            "os_list": core.dump_json(data.get("os_list") or []),
            "node_id": core.safe_int(data.get("node_id"), 0),
            "template_id": data.get("template_id", ""),
            "status": data.get("status", "active"),
            "sort": core.safe_int(data.get("sort"), 100),
        }
        if pid:
            sets = ", ".join("%s=?" % k for k in fields)
            self.x("UPDATE plans SET %s WHERE id=?" % sets, tuple(fields.values()) + (pid,))
            return pid
        fields["created_at"] = core.now_str()
        keys = ", ".join(fields)
        marks = ", ".join("?" * len(fields))
        return self.x("INSERT INTO plans(%s) VALUES(%s)" % (keys, marks), tuple(fields.values()))

    def plan_price(self, plan: dict, months: int) -> int:
        """按周期取价：>=12 月用年价折算，>=3 月用季价折算，否则月价。"""
        months = max(1, core.safe_int(months, 1))
        month = core.safe_int(plan.get("price_month_cents"))
        quarter = core.safe_int(plan.get("price_quarter_cents"))
        year = core.safe_int(plan.get("price_year_cents"))
        if months >= 12 and year:
            return int(round(year * months / 12.0))
        if months >= 3 and quarter:
            return int(round(quarter * months / 3.0))
        return month * months

    # ------------------------------------------------------------ 优惠码
    def coupon_by_code(self, code: str) -> dict | None:
        return self.q1("SELECT * FROM coupons WHERE code=?", ((code or "").strip().upper(),))

    def coupon_check(self, code: str, user_id: int, amount_cents: int) -> tuple[bool, str, dict | None]:
        coupon = self.coupon_by_code(code)
        if not coupon:
            return False, "优惠码不存在", None
        if coupon["status"] != "active":
            return False, "优惠码已停用", None
        if coupon["max_uses"] and coupon["used"] >= coupon["max_uses"]:
            return False, "优惠码已达使用上限", None
        if coupon["expires_at"] and coupon["expires_at"] < core.now_str():
            return False, "优惠码已过期", None
        if coupon["min_cents"] and amount_cents < coupon["min_cents"]:
            return False, "订单金额未达到使用门槛", None
        used = core.safe_int(self.scalar(
            "SELECT COUNT(*) FROM coupon_uses WHERE coupon_id=? AND user_id=?", (coupon["id"], user_id)
        ))
        if coupon["per_user"] and used >= coupon["per_user"]:
            return False, "该优惠码你已使用过", None
        return True, "", coupon

    def coupon_discount(self, coupon: dict, amount_cents: int) -> int:
        if not coupon:
            return 0
        if coupon["kind"] == "percent":
            return min(amount_cents, int(round(amount_cents * core.safe_int(coupon["value"]) / 100.0)))
        return min(amount_cents, core.safe_int(coupon["value"]))

    def coupon_consume(self, coupon: dict, user_id: int, order_no: str) -> None:
        with self._write_lock:
            self.conn.execute("UPDATE coupons SET used = used + 1 WHERE id=?", (coupon["id"],))
            self.conn.execute(
                "INSERT INTO coupon_uses(coupon_id, user_id, order_no, created_at) VALUES(?,?,?,?)",
                (coupon["id"], user_id, order_no, core.now_str()),
            )

    def coupons(self) -> list[dict]:
        return self.q("SELECT * FROM coupons ORDER BY id DESC")

    # ------------------------------------------------------------ 订单
    def order_create(self, user_id: int, plan: dict, months: int, os_name: str, hostname: str,
                     coupon: dict | None, extra: dict | None = None) -> dict:
        amount = self.plan_price(plan, months)
        discount = self.coupon_discount(coupon, amount) if coupon else 0
        order_no = core.gen_no("KJ", 4)
        now = core.now_str()
        oid = self.x(
            "INSERT INTO orders(order_no, user_id, type, status, amount_cents, discount_cents, total_cents,"
            " plan_id, qty, months, coupon_code, os_name, hostname, remark, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (order_no, user_id, "purchase", "pending", amount, discount, amount - discount, plan["id"], 1, months,
             (coupon or {}).get("code", ""), os_name, hostname, (extra or {}).get("remark", ""), now, now),
        )
        return self.order_by_id(oid)

    def recharge_create(self, user_id: int, amount_cents: int, remark: str = "") -> dict:
        """建一笔余额充值单（复用 orders 表，type='recharge'）。

        充值单没有套餐、不触发开通；付款回调后由 views_shop._after_paid()
        把金额加进 users.balance_cents。
        """
        order_no = core.gen_no("RC", 4)
        now = core.now_str()
        oid = self.x(
            "INSERT INTO orders(order_no, user_id, type, status, amount_cents, discount_cents, total_cents,"
            " plan_id, qty, months, coupon_code, os_name, hostname, remark, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (order_no, user_id, "recharge", "pending", amount_cents, 0, amount_cents,
             None, 1, 0, "", "", "", remark or "余额充值", now, now),
        )
        return self.order_by_id(oid)

    def renew_order_create(self, user_id: int, service: dict, plan: dict, months: int,
                           coupon: dict | None = None) -> dict:
        """建一笔续费单（type='renew'，带 service_id）。

        续费单不新建实例；付款回调后由 views_shop._after_paid() 调
        provisioner.renew() 给这台机器续期。
        """
        amount = self.plan_price(plan, months)
        discount = self.coupon_discount(coupon, amount) if coupon else 0
        order_no = core.gen_no("RN", 4)
        now = core.now_str()
        oid = self.x(
            "INSERT INTO orders(order_no, user_id, type, status, amount_cents, discount_cents, total_cents,"
            " plan_id, service_id, qty, months, coupon_code, os_name, hostname, remark, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (order_no, user_id, "renew", "pending", amount, discount, amount - discount,
             plan["id"], service["id"], 1, months, (coupon or {}).get("code", ""),
             "", service.get("name") or "", "续费 %s" % service.get("service_no", ""), now, now),
        )
        return self.order_by_id(oid)

    def balance_log_exists(self, ref: str) -> bool:
        """这笔外部单号是否已经入过账（防重复回调重复加钱）。"""
        if not ref:
            return False
        return bool(self.q1("SELECT id FROM balance_logs WHERE ref=? LIMIT 1", (ref,)))

    def order_by_no(self, order_no: str) -> dict | None:
        return self.q1("SELECT * FROM orders WHERE order_no=?", (order_no,))

    def order_by_id(self, oid) -> dict | None:
        return self.q1("SELECT * FROM orders WHERE id=?", (oid,))

    def order_detail(self, order_no: str) -> dict | None:
        order = self.order_by_no(order_no)
        if not order:
            return None
        order["plan"] = self.plan_by_id(order.get("plan_id"))
        order["product"] = self.product_by_id(order["plan"]["product_id"]) if order.get("plan") else None
        order["user"] = self.user_by_id(order["user_id"])
        order["service"] = self.q1("SELECT * FROM services WHERE order_id=?", (order["id"],))
        return order

    def order_mark_paid(self, order_no: str, trade_no: str = "", method: str = "", raw: str = "") -> dict | None:
        order = self.order_by_no(order_no)
        if not order:
            return None
        if order["status"] not in ("pending", "failed"):
            return order
        now = core.now_str()
        with self._write_lock:
            self.conn.execute(
                "UPDATE orders SET status='paid', pay_trade_no=?, pay_method=?, paid_at=?, updated_at=?"
                " WHERE order_no=? AND status IN ('pending','failed')",
                (trade_no, method or order.get("pay_method") or "", now, now, order_no),
            )
            self.conn.execute(
                "INSERT INTO payments(order_no, trade_no, method, amount_cents, status, raw, created_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (order_no, trade_no, method or "", order["total_cents"], "paid", (raw or "")[:4000], now),
            )
        return self.order_by_no(order_no)

    def order_set_status(self, order_no: str, status: str, error: str = "") -> None:
        self.x("UPDATE orders SET status=?, error_msg=?, updated_at=? WHERE order_no=?",
               (status, error[:500], core.now_str(), order_no))

    def orders(self, keyword: str = "", status: str = "", limit: int = 50, offset: int = 0) -> list[dict]:
        sql = ("SELECT o.*, u.email, u.name AS user_name, p.name AS plan_name"
               " FROM orders o LEFT JOIN users u ON u.id=o.user_id LEFT JOIN plans p ON p.id=o.plan_id WHERE 1=1")
        params: list = []
        if keyword:
            like = "%%%s%%" % keyword
            sql += " AND (o.order_no LIKE ? OR u.email LIKE ? OR o.pay_trade_no LIKE ?)"
            params += [like, like, like]
        if status:
            sql += " AND o.status=?"
            params.append(status)
        sql += " ORDER BY o.id DESC LIMIT ? OFFSET ?"
        params += [limit, offset]
        return self.q(sql, tuple(params))

    def orders_of_user(self, user_id: int, limit: int = 50) -> list[dict]:
        return self.q(
            "SELECT o.*, p.name AS plan_name FROM orders o LEFT JOIN plans p ON p.id=o.plan_id"
            " WHERE o.user_id=? ORDER BY o.id DESC LIMIT ?", (user_id, limit)
        )

    def order_close_stale(self, minutes: int) -> int:
        cutoff = (core.now() - core.timedelta(minutes=max(5, minutes))).strftime("%Y-%m-%d %H:%M:%S")
        with self._write_lock:
            cur = self.conn.execute(
                "UPDATE orders SET status='closed', updated_at=? WHERE status='pending' AND created_at < ?",
                (core.now_str(), cutoff),
            )
            return cur.rowcount or 0

    def order_stats(self) -> dict:
        return {
            "total": core.safe_int(self.scalar("SELECT COUNT(*) FROM orders")),
            "paid": core.safe_int(self.scalar("SELECT COUNT(*) FROM orders WHERE status IN ('paid','active')")),
            "pending": core.safe_int(self.scalar("SELECT COUNT(*) FROM orders WHERE status='pending'")),
            "revenue": core.safe_int(self.scalar(
                "SELECT SUM(total_cents) FROM orders WHERE status IN ('paid','active')")),
            "today_revenue": core.safe_int(self.scalar(
                "SELECT SUM(total_cents) FROM orders WHERE status IN ('paid','active') AND paid_at LIKE ?",
                (core.today_str() + "%",))),
            "month_revenue": core.safe_int(self.scalar(
                "SELECT SUM(total_cents) FROM orders WHERE status IN ('paid','active') AND paid_at LIKE ?",
                (core.now().strftime("%Y-%m") + "%",))),
        }

    def revenue_series(self, days: int = 14) -> list[dict]:
        out = []
        for i in range(days - 1, -1, -1):
            day = (core.now() - core.timedelta(days=i)).strftime("%Y-%m-%d")
            amount = core.safe_int(self.scalar(
                "SELECT SUM(total_cents) FROM orders WHERE status IN ('paid','active') AND paid_at LIKE ?",
                (day + "%",)))
            count = core.safe_int(self.scalar(
                "SELECT COUNT(*) FROM orders WHERE status IN ('paid','active') AND paid_at LIKE ?", (day + "%",)))
            out.append({"day": day[5:], "amount": amount, "count": count})
        return out

    # ------------------------------------------------------------ 服务（云主机）
    def service_create(self, user_id: int, plan: dict, order: dict, months: int,
                       ip: str = "", login_user: str = "root", login_pass: str = "",
                       node_id=None, upstream_id: str = "", status: str = "provisioning") -> dict:
        now = core.now()
        service_no = "kj" + core.gen_short(10)
        expire = core.add_months(now, months).strftime("%Y-%m-%d %H:%M:%S")
        sid = self.x(
            "INSERT INTO services(service_no, user_id, plan_id, order_id, name, status, ip, os_name, login_user,"
            " login_pass, cpu, memory_mb, disk_gb, bandwidth_mbps, traffic_gb, node_id, upstream_id,"
            " created_at, expire_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (service_no, user_id, plan["id"], order["id"],
             "%s-%s" % (plan["name"], core.gen_short(4)), status, ip,
             order.get("os_name") or "", login_user, login_pass,
             plan["cpu"], plan["memory_mb"], plan["disk_gb"], plan["bandwidth_mbps"], plan["traffic_gb"],
             node_id or plan.get("node_id") or 0, upstream_id,
             now.strftime("%Y-%m-%d %H:%M:%S"), expire),
        )
        return self.service_by_id(sid)

    def service_by_id(self, sid) -> dict | None:
        return self.q1("SELECT * FROM services WHERE id=?", (sid,))


    def service_detail(self, sid) -> dict | None:
        row = self.service_by_id(sid)
        if not row:
            return None
        row["plan"] = self.plan_by_id(row.get("plan_id"))
        row["node"] = self.node_by_id(row.get("node_id"))
        row["user"] = self.user_by_id(row["user_id"])
        return row

    def services_of_user(self, user_id: int) -> list[dict]:
        return self.q("SELECT * FROM services WHERE user_id=? AND status!='terminated'"
                      " ORDER BY id DESC", (user_id,))

    def services(self, keyword: str = "", status: str = "", limit: int = 50, offset: int = 0) -> list[dict]:
        sql = ("SELECT s.*, u.email, p.name AS plan_name FROM services s"
               " LEFT JOIN users u ON u.id=s.user_id LEFT JOIN plans p ON p.id=s.plan_id WHERE 1=1")
        params: list = []
        if keyword:
            like = "%%%s%%" % keyword
            sql += " AND (s.service_no LIKE ? OR s.ip LIKE ? OR u.email LIKE ? OR s.name LIKE ?)"
            params += [like, like, like, like]
        if status:
            sql += " AND s.status=?"
            params.append(status)
        sql += " ORDER BY s.id DESC LIMIT ? OFFSET ?"
        params += [limit, offset]
        return self.q(sql, tuple(params))

    def service_update(self, sid: int, **fields) -> None:
        allowed = {"status", "ip", "ipv6", "login_user", "login_pass", "os_name", "expire_at",
                   "used_traffic_gb", "last_sync_at", "remark", "node_id", "upstream_id", "upstream_meta",
                   "name", "remind_at", "traffic_reset_at"}
        sets, params = [], []
        for key, value in fields.items():
            if key in allowed:
                sets.append("%s=?" % key)
                params.append(value)
        if sets:
            params.append(sid)
            self.x("UPDATE services SET %s WHERE id=?" % ", ".join(sets), tuple(params))

    def service_stats(self) -> dict:
        return {
            "total": core.safe_int(self.scalar("SELECT COUNT(*) FROM services WHERE status!='terminated'")),
            "active": core.safe_int(self.scalar("SELECT COUNT(*) FROM services WHERE status='active'")),
            "provisioning": core.safe_int(self.scalar("SELECT COUNT(*) FROM services WHERE status='provisioning'")),
            "suspended": core.safe_int(self.scalar("SELECT COUNT(*) FROM services WHERE status='suspended'")),
            "expiring": core.safe_int(self.scalar(
                "SELECT COUNT(*) FROM services WHERE status='active' AND expire_at <= ?",
                ((core.now() + core.timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S"),))),
        }

    # ------------------------------------------------------------ 工单
    def ticket_create(self, user_id: int, subject: str, category: str, body: str, priority: str = "normal") -> dict:
        now = core.now_str()
        ticket_no = core.gen_no("T", 4)
        tid = self.x(
            "INSERT INTO tickets(ticket_no, user_id, subject, category, priority, status, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (ticket_no, user_id, subject[:120], category, priority, "open", now, now),
        )
        self.x("INSERT INTO ticket_messages(ticket_id, user_id, is_staff, body, created_at) VALUES(?,?,?,?,?)",
               (tid, user_id, 0, body, now))
        return self.ticket_by_id(tid)

    def ticket_by_id(self, tid) -> dict | None:
        return self.q1("SELECT * FROM tickets WHERE id=?", (tid,))


    def ticket_messages(self, tid: int) -> list[dict]:
        return self.q("SELECT m.*, u.email, u.name FROM ticket_messages m LEFT JOIN users u ON u.id=m.user_id"
                      " WHERE m.ticket_id=? ORDER BY m.id ASC", (tid,))

    def ticket_reply(self, tid: int, user_id: int, body: str, is_staff: int = 0) -> None:
        now = core.now_str()
        self.x("INSERT INTO ticket_messages(ticket_id, user_id, is_staff, body, created_at) VALUES(?,?,?,?,?)",
               (tid, user_id, is_staff, body, now))
        self.x("UPDATE tickets SET status=?, updated_at=? WHERE id=?",
               ("replied" if is_staff else "open", now, tid))

    def ticket_close(self, tid: int) -> None:
        self.x("UPDATE tickets SET status='closed', updated_at=? WHERE id=?", (core.now_str(), tid))

    def tickets(self, keyword: str = "", status: str = "", limit: int = 50, offset: int = 0) -> list[dict]:
        sql = ("SELECT t.*, u.email, (SELECT COUNT(*) FROM ticket_messages m WHERE m.ticket_id=t.id) AS msg_count"
               " FROM tickets t LEFT JOIN users u ON u.id=t.user_id WHERE 1=1")
        params: list = []
        if keyword:
            like = "%%%s%%" % keyword
            sql += " AND (t.ticket_no LIKE ? OR t.subject LIKE ? OR u.email LIKE ?)"
            params += [like, like, like]
        if status:
            sql += " AND t.status=?"
            params.append(status)
        sql += " ORDER BY t.updated_at DESC LIMIT ? OFFSET ?"
        params += [limit, offset]
        return self.q(sql, tuple(params))

    def tickets_of_user(self, user_id: int) -> list[dict]:
        return self.q("SELECT * FROM tickets WHERE user_id=? ORDER BY updated_at DESC", (user_id,))

    # ------------------------------------------------------------ 上游节点
    def nodes(self) -> list[dict]:
        rows = self.q("SELECT * FROM nodes ORDER BY id ASC")
        for row in rows:
            row["extra"] = core.load_json(row.get("extra"), {})
        return rows

    def node_by_id(self, nid) -> dict | None:
        row = self.q1("SELECT * FROM nodes WHERE id=?", (nid,))
        if row:
            row["extra"] = core.load_json(row.get("extra"), {})
        return row

    def node_save(self, data: dict, nid: int | None = None) -> int:
        fields = {
            "name": data.get("name", ""),
            "driver": data.get("driver", "manual"),
            "api_url": (data.get("api_url") or "").rstrip("/"),
            "api_key": data.get("api_key", ""),
            "api_secret": data.get("api_secret", ""),
            "extra": core.dump_json(core.load_json(data.get("extra_text"), {}) or {}),
            "region": data.get("region", ""),
            "status": data.get("status", "active"),
        }
        if nid:
            sets = ", ".join("%s=?" % k for k in fields)
            self.x("UPDATE nodes SET %s WHERE id=?" % sets, tuple(fields.values()) + (nid,))
            return nid
        fields["created_at"] = core.now_str()
        keys = ", ".join(fields)
        marks = ", ".join("?" * len(fields))
        return self.x("INSERT INTO nodes(%s) VALUES(%s)" % (keys, marks), tuple(fields.values()))

    def node_touch(self, nid: int, ok: bool, msg: str) -> None:
        self.x("UPDATE nodes SET last_check_at=?, last_check_msg=? WHERE id=?",
               (core.now_str(), msg[:300], nid))

    # ------------------------------------------------------------ 公告
    def announcements(self, only_active: bool = True, limit: int = 20) -> list[dict]:
        sql = "SELECT * FROM announcements" + (" WHERE status='active'" if only_active else "")
        sql += " ORDER BY pinned DESC, id DESC LIMIT ?"
        return self.q(sql, (limit,))

    def announcement_save(self, data: dict, aid: int | None = None) -> int:
        fields = {
            "title": data.get("title", ""),
            "body": data.get("body", ""),
            "pinned": core.safe_int(data.get("pinned"), 0),
            "status": data.get("status", "active"),
        }
        if aid:
            sets = ", ".join("%s=?" % k for k in fields)
            self.x("UPDATE announcements SET %s WHERE id=?" % sets, tuple(fields.values()) + (aid,))
            return aid
        fields["created_at"] = core.now_str()
        keys = ", ".join(fields)
        marks = ", ".join("?" * len(fields))
        return self.x("INSERT INTO announcements(%s) VALUES(%s)" % (keys, marks), tuple(fields.values()))

    def announcement_delete(self, aid: int) -> None:
        self.x("DELETE FROM announcements WHERE id=?", (aid,))

    # ------------------------------------------------------------ 日志
    def audit(self, user_id, action: str, target: str = "", detail: str = "", ip: str = "") -> None:
        self.x("INSERT INTO audit_logs(user_id, action, target, detail, ip, created_at) VALUES(?,?,?,?,?,?)",
               (user_id, action, target, detail[:1000], ip, core.now_str()))

    def audit_logs(self, limit: int = 100, keyword: str = "") -> list[dict]:
        if keyword:
            like = "%%%s%%" % keyword
            return self.q("SELECT a.*, u.email FROM audit_logs a LEFT JOIN users u ON u.id=a.user_id"
                          " WHERE a.action LIKE ? OR a.target LIKE ? OR a.detail LIKE ?"
                          " ORDER BY a.id DESC LIMIT ?", (like, like, like, limit))
        return self.q("SELECT a.*, u.email FROM audit_logs a LEFT JOIN users u ON u.id=a.user_id"
                      " ORDER BY a.id DESC LIMIT ?", (limit,))

    # ------------------------------------------------------------ 维护
    def backup_if_needed(self) -> str | None:
        """每天首次调用时备份数据库到 data/backups，保留最近 7 份。"""
        bdir = os.path.join(self.data_dir, "backups")
        os.makedirs(bdir, exist_ok=True)
        target = os.path.join(bdir, "cloud_hub-%s.db" % core.today_str())
        if os.path.exists(target):
            return None
        try:
            dest = sqlite3.connect(target)
            with dest:
                self.conn.backup(dest)
            dest.close()
        except Exception as exc:  # noqa: BLE001
            core.log("备份失败：%r" % exc, "WARN")
            return None
        backups = sorted(f for f in os.listdir(bdir) if f.startswith("cloud_hub-"))
        for old in backups[:-7]:
            try:
                os.remove(os.path.join(bdir, old))
            except OSError:
                pass
        return target

    def stats_overview(self) -> dict:
        return {
            "users": self.users_count(),
            "orders": self.order_stats(),
            "services": self.service_stats(),
            "tickets_open": core.safe_int(self.scalar("SELECT COUNT(*) FROM tickets WHERE status!='closed'")),
            "products": core.safe_int(self.scalar("SELECT COUNT(*) FROM products WHERE status='active'")),
            "nodes": core.safe_int(self.scalar("SELECT COUNT(*) FROM nodes WHERE status='active'")),
        }