#!/usr/bin/env python3
"""KJ云主机 —— 启动入口。

用法：
    python3 run.py                     # 默认 0.0.0.0:8006
    PORT=8080 python3 run.py           # 指定端口
    DATA_DIR=/data python3 run.py      # 指定数据目录（容器里用）

环境变量：
    HOST / PORT            监听地址与端口（默认 0.0.0.0:8006）
    DATA_DIR               数据目录（默认 ./data）
    WEB_ROOT               静态资源目录（默认 ./web）
    CLOUD_HUB_ADMIN_PASSWORD  首次初始化时的管理员密码（不设则随机，写入 data/INITIAL_ADMIN_PASSWORD.txt）
    MAINTENANCE_INTERVAL   维护任务间隔秒数（默认 300）
"""

from __future__ import annotations

import os
import signal
import sys
import threading

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from app import __version__, core  # noqa: E402
from app.store import Store  # noqa: E402
from app.webapp import serve  # noqa: E402


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name) or default)
    except (TypeError, ValueError):
        return default


def maintenance_loop(store: Store, provisioner, interval: int, stop: threading.Event) -> None:
    """后台维护：关超时订单、处理到期实例、每日备份。"""
    while not stop.wait(interval):
        try:
            closed = store.order_close_stale(store.get_int("order_expire_minutes", 120))
            if closed:
                core.log("关闭超时订单 %d 笔" % closed)
        except Exception as exc:  # noqa: BLE001
            core.log("关闭超时订单失败：%s" % exc, "ERROR")
        try:
            marked = provisioner.expire_check() or {}
            changed = int(marked.get("suspend", 0)) + int(marked.get("terminate", 0))
            if changed:
                core.log("到期实例状态更新 %d 台（暂停 %d / 销毁 %d）"
                         % (changed, marked.get("suspend", 0), marked.get("terminate", 0)))
            if int(marked.get("remind", 0)):
                core.log("到期提醒已发出 %d 封" % int(marked.get("remind", 0)))
        except Exception as exc:  # noqa: BLE001
            core.log("到期检查失败：%s" % exc, "ERROR")
        try:
            reset = provisioner.reset_monthly_traffic(store.get_int("traffic_reset_days", 30))
            if reset:
                core.log("流量按月重置 %d 台" % reset)
        except Exception as exc:  # noqa: BLE001
            core.log("流量重置失败：%s" % exc, "ERROR")
        try:
            store.session_cleanup()
        except Exception as exc:  # noqa: BLE001
            core.log("清理会话失败：%s" % exc, "ERROR")
        try:
            path = store.backup_if_needed()
            if path:
                core.log("数据库已备份：%s" % path)
        except Exception as exc:  # noqa: BLE001
            core.log("数据库备份失败：%s" % exc, "ERROR")


def main() -> int:
    host = os.environ.get("HOST") or os.environ.get("CLOUD_HUB_HOST") or "0.0.0.0"
    port = _env_int("PORT", _env_int("CLOUD_HUB_PORT", 8006))
    data_dir = os.environ.get("DATA_DIR") or os.path.join(BASE_DIR, "data")
    web_root = os.environ.get("WEB_ROOT") or os.path.join(BASE_DIR, "web")
    interval = _env_int("MAINTENANCE_INTERVAL", 300)

    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(os.path.join(data_dir, "backups"), exist_ok=True)
    core.configure_log(os.path.join(data_dir, "cloud_hub.log"))

    store = Store(data_dir=data_dir)
    store.init_db()

    settings = store.settings()
    core.log("=" * 66)
    core.log("KJ云主机 v%s 启动中…" % __version__)
    core.log("数据目录 : %s" % data_dir)
    core.log("静态目录 : %s" % web_root)
    core.log("监听     : http://%s:%d" % (host, port))
    core.log("站点名称 : %s" % (settings.get("site_name") or "KJ云主机"))
    core.log("易支付   : %s (id=%s, 密钥%s)" % (
        settings.get("epay_url") or "-",
        settings.get("epay_pid") or "-",
        "已配置" if settings.get("epay_key") else "未配置"))
    core.log("=" * 66)

    server = serve(store, host, port, web_root)
    provisioner = getattr(server, "provisioner", None)

    stop = threading.Event()
    thread = None
    if provisioner is not None:
        thread = threading.Thread(target=maintenance_loop, args=(store, provisioner, interval, stop),
                                  name="maintenance", daemon=True)
        thread.start()

    def _shutdown(signum, _frame):
        core.log("收到信号 %s，正在退出…" % signum)
        stop.set()
        try:
            server.shutdown()
        except Exception:  # noqa: BLE001
            pass

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    try:
        server.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        try:
            server.server_close()
        except Exception:  # noqa: BLE001
            pass
        if provisioner is not None:
            try:
                provisioner.stop()
            except Exception:  # noqa: BLE001
                pass
        core.log("已退出")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())