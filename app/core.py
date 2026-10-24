#!/usr/bin/env python3
"""KJ云主机 —— 通用工具层（零依赖）。

只放无状态的工具函数：时间、金额、ID、密码、签名、日志、JSON、HTML 转义。
任何业务数据访问都在 store.py，任何页面渲染都在 views_*.py。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import random
import re
import secrets
import string
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
START_TS = int(time.time())

_LOG_PATH = None
_LOG_LOCK_ERR = 0


# ---------------------------------------------------------------- 时间

def now() -> datetime:
    return datetime.now(TZ)


def now_str(fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    return now().strftime(fmt)


def today_str() -> str:
    return now().strftime("%Y-%m-%d")


def ts() -> int:
    return int(time.time())


def fmt_time(value, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """接受 int 时间戳或 'YYYY-mm-dd HH:MM:SS' 字符串，返回格式化文本。"""
    if not value:
        return "-"
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(int(value), TZ).strftime(fmt)
    text = str(value).strip()
    if text.isdigit() and len(text) in (10, 13):
        # 兼容被写成字符串的时间戳（10 位秒 / 13 位毫秒）
        return datetime.fromtimestamp(int(text[:10]), TZ).strftime(fmt)
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:19], pattern).replace(tzinfo=TZ).strftime(fmt)
        except ValueError:
            continue
    return text


def parse_time(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(int(value), TZ)
    text = str(value).strip()
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:19], pattern).replace(tzinfo=TZ)
        except ValueError:
            continue
    return None


def add_months(dt: datetime, months: int) -> datetime:
    """按自然月顺延，月末自动对齐（1/31 + 1 月 = 2/28）。"""
    months = int(months or 0)
    if months == 0:
        return dt
    year = dt.year + (dt.month - 1 + months) // 12
    month = (dt.month - 1 + months) % 12 + 1
    day = dt.day
    while True:
        try:
            return dt.replace(year=year, month=month, day=day)
        except ValueError:
            day -= 1


def days_left(expire_at) -> int:
    dt = parse_time(expire_at)
    if not dt:
        return 0
    return max(0, math.ceil((dt - now()).total_seconds() / 86400))


# ---------------------------------------------------------------- 金额

def money(cents) -> str:
    """分 → "12.00"。"""
    try:
        cents = int(cents or 0)
    except (TypeError, ValueError):
        cents = 0
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return "%s%d.%02d" % (sign, cents // 100, cents % 100)


def yuan_to_cents(value) -> int:
    """容忍 "12.3" / "12.30元" / 12.3 的输入。"""
    if value is None or value == "":
        return 0
    text = str(value).strip().replace("元", "").replace(",", "").replace("￥", "").replace("¥", "")
    try:
        return int(round(float(text) * 100))
    except (TypeError, ValueError):
        return 0


def pct(part, whole) -> str:
    try:
        whole = float(whole)
        return "%.1f%%" % (float(part) * 100.0 / whole) if whole else "0.0%"
    except (TypeError, ValueError, ZeroDivisionError):
        return "0.0%"


# ---------------------------------------------------------------- 编号

def gen_no(prefix: str, digits: int = 4) -> str:
    """KJ20261024153012731A —— 前缀 + 秒级时间 + 随机。"""
    tail = "".join(random.choice(string.digits) for _ in range(digits))
    return "%s%s%s" % (prefix, now().strftime("%Y%m%d%H%M%S"), tail)


def gen_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def gen_short(n: int = 8) -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(n))


def gen_ip() -> str:
    return ".".join(str(random.randint(2, 253)) for _ in range(4))


# ---------------------------------------------------------------- 密码

def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120000)
    return digest.hex(), salt


def verify_password(password: str, stored_hash: str, salt: str) -> bool:
    if not stored_hash or not salt:
        return False
    calc, _ = hash_password(password, salt)
    return hmac.compare_digest(calc, stored_hash)


def password_strength(password: str) -> str:
    if len(password) < 8:
        return "weak"
    kinds = sum(bool(re.search(p, password)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    return "strong" if kinds >= 3 and len(password) >= 10 else "ok"


# ---------------------------------------------------------------- 签名（易支付）

def epay_sign(params: dict, key: str, upper: bool = False, style: str = "standard") -> str:
    """易支付 MD5 签名。

    剔除 sign/sign_type/空值，按 key 字典序拼 k=v&k=v，末尾接商户密钥。
    style 决定密钥怎么接（两种实现都真实存在于开源网关里）：
      standard —— 末尾 "&key=<密钥>"（彩虹易支付官方口径，默认）
      legacy   —— 直接拼接 "<密钥>"（部分自建网关的实现，如本机 Pay_Hub）
    """
    items = []
    for k in sorted(params.keys()):
        if k in ("sign", "sign_type"):
            continue
        v = params[k]
        if v is None or v == "":
            continue
        items.append("%s=%s" % (k, v))
    joined = "&".join(items)
    if not key:
        raw = joined
    elif style == "legacy":
        raw = joined + key
    else:
        raw = joined + "&key=" + key
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()
    return digest.upper() if upper else digest


def epay_verify(params: dict, key: str) -> bool:
    """验签：同时接受 standard / legacy 两种密钥拼接风格与大小写摘要。

    对外只需「这张回调是不是用我的密钥签的」，具体风格属于网关实现细节，
    放宽到两种可以避免换网关时静默丢弃回调。
    """
    sign = (params.get("sign") or "").strip()
    if not sign or not key:
        return False
    low = sign.lower()
    for style in ("standard", "legacy"):
        for upper in (False, True):
            expected = epay_sign(params, key, upper, style)
            if hmac.compare_digest(expected, sign.upper() if upper else low):
                return True
    return False


def query_string(params: dict) -> str:
    return urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})


# ---------------------------------------------------------------- 文本

def esc(value) -> str:
    if value is None:
        return ""
    text = str(value)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#x27;")
    )


def safe_int(value, default: int = 0, minimum: int | None = None, maximum: int | None = None) -> int:
    try:
        out = int(float(str(value).strip()))
    except (TypeError, ValueError, AttributeError):
        out = default
    if minimum is not None and out < minimum:
        out = minimum
    if maximum is not None and out > maximum:
        out = maximum
    return out


def safe_float(value, default: float = 0.0) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError, AttributeError):
        return default


def is_email(text: str) -> bool:
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$", (text or "").strip()))


def is_phone(text: str) -> bool:
    return bool(re.match(r"^1[3-9]\d{9}$", (text or "").strip()))


def mask_ip(ip: str) -> str:
    parts = (ip or "").split(".")
    if len(parts) == 4:
        return "%s.%s.*.*" % (parts[0], parts[1])
    return ip or "-"


def truncate(text: str, n: int = 80) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= n else text[: n - 1] + "…"


# ---------------------------------------------------------------- 实名认证

ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
ID_CHECKSUM = "10X98765432"
ID_TYPE_LABELS = {
    "idcard": "身份证",
    "passport": "护照",
    "hkmo": "港澳通行证",
    "taiwan": "台湾通行证",
}


def check_realname(name: str) -> tuple[bool, str]:
    """真实姓名：2~30 字，允许中文 / 英文字母 / 空格 / 间隔号 · / 点。"""
    name = (name or "").strip()
    if not name:
        return False, "请填写真实姓名"
    if len(name) < 2:
        return False, "姓名至少 2 个字"
    if len(name) > 30:
        return False, "姓名过长"
    if not re.match(r"^[\u4e00-\u9fa5a-zA-Z·.\s]+$", name):
        return False, "姓名只能包含中文、英文字母、空格或 ·"
    if not re.search(r"[\u4e00-\u9fa5a-zA-Z]", name):
        return False, "姓名格式不正确"
    return True, ""


def check_idcard(no: str) -> tuple[bool, str]:
    """身份证号：18 位按 GB 11643-1999 校验位，15 位只校格式与生日。"""
    no = (no or "").strip().upper()
    if not no:
        return False, "请填写证件号码"
    if re.match(r"^\d{15}$", no):
        try:
            datetime.strptime("19" + no[6:12], "%Y%m%d")
        except ValueError:
            return False, "身份证号中的出生日期无效"
        return True, ""
    if not re.match(r"^\d{17}[\dX]$", no):
        return False, "身份证号应为 18 位（末位可为 X）"
    try:
        birthday = datetime.strptime(no[6:14], "%Y%m%d")
    except ValueError:
        return False, "身份证号中的出生日期无效"
    if birthday.date() > datetime.now(TZ).date():
        return False, "出生日期不能晚于今天"
    if birthday.year < 1900:
        return False, "出生年份无效"
    total = sum(int(no[i]) * ID_WEIGHTS[i] for i in range(17))
    if ID_CHECKSUM[total % 11] != no[17]:
        return False, "身份证号校验位不正确，请核对"
    return True, ""


def check_id_document(no: str) -> tuple[bool, str]:
    """非身份证类证件（护照 / 港澳台通行证）：只做基本格式校验。"""
    no = (no or "").strip()
    if not no:
        return False, "请填写证件号码"
    if len(no) < 4 or len(no) > 32:
        return False, "证件号码长度应为 4~32 位"
    if not re.match(r"^[A-Za-z0-9\-]+$", no):
        return False, "证件号码只能包含字母、数字和连字符"
    return True, ""


def id_type_label(value: str) -> str:
    value = (value or "").strip()
    return ID_TYPE_LABELS.get(value, value or "-")


def mask_id(no: str) -> str:
    """证件号脱敏：长度 ≥ 8 时保留前 4 后 4，中间用 * 填满。"""
    no = (no or "").strip()
    if not no:
        return "-"
    if len(no) >= 8:
        return "%s%s%s" % (no[:4], "*" * (len(no) - 8), no[-4:])
    return "*" * len(no)


def mask_name(name: str) -> str:
    """姓名脱敏：保留首字，其余替换为 *。"""
    name = (name or "").strip()
    if not name:
        return "-"
    if len(name) == 1:
        return name
    return name[0] + "*" * (len(name) - 1)


# ---------------------------------------------------------------- JSON

def load_json(value, default=None):
    if value in (None, ""):
        return default if default is not None else {}
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default if default is not None else {}


def dump_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------- 日志

def configure_log(path: str | None) -> None:
    global _LOG_PATH
    _LOG_PATH = path
    if path:
        os.makedirs(os.path.dirname(path), exist_ok=True)


def log(msg: str, level: str = "INFO") -> None:
    line = "%s [%s] %s" % (now_str(), level, msg)
    print(line, flush=True)
    if _LOG_PATH:
        try:
            with open(_LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass


def uptime_text() -> str:
    delta = int(time.time()) - START_TS
    days, rem = divmod(delta, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return "%d天%d小时" % (days, hours)
    if hours:
        return "%d小时%d分" % (hours, minutes)
    return "%d分钟" % max(1, minutes)