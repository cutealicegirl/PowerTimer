# -*- coding: utf-8 -*-
"""PowerTimer（官方中文名「定时电源」）启动入口。

分层职责：
- app.py 只负责单实例、窗口与托盘生命周期，不再承载调度与 Win32 细节；
- src/config.py / src/scheduler.py / src/win32api.py / src/api.py 为可复用共享层；
- ui.html + ui/app.css + ui/app.js 为浅色主题界面。

历史踩坑：
- 托盘窗口/图标句柄在 64 位下必须完整传递（详见 src/win32api.py）；
- 重复启动不能直接退出，要 Show + Normal + Activate 唤回已有窗口，
  否则最小化到托盘后任务栏按钮不出现，用户以为软件没启动。
"""

import json
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from src import version  # noqa: E402
from src.api import Api  # noqa: E402
from src.config import DATA_DIR, Config, append_log, data_dir_hash  # noqa: E402
from src.localization import L  # noqa: E402
from src.scheduler import Scheduler  # noqa: E402
from src.win32api import (  # noqa: E402
    TrayIcon, activate_window, acquire_single_instance, dpi_scale, read_autostart,
)

# 版本同步第 3 处：与 src/version.py 单一真源做启动期断言，防止发布漂移。
APP_VERSION = "2.0.0"
assert APP_VERSION == version.APP_VERSION, "版本真源与入口不一致"

DRY_RUN = "--dry-run" in sys.argv
START_MINIMIZED = "--minimized" in sys.argv
WINDOW_TITLE = version.APP_NAME
ICON_PATH = os.path.join(BASE, "assets", "icon.ico")
HTML_PATH = os.path.join(BASE, "ui.html")
CSS_W, CSS_H = 1060, 790

APP = {"window": None, "force_quit": False, "tray": None}


def fit_window(window):
    """窗口就绪后校正尺寸（用 Win32 获取真实物理尺寸，避免最小化时属性失真）。"""
    try:
        from src.win32api import user32
        from ctypes import wintypes
        import ctypes

        for _ in range(2):
            time.sleep(1.0)
            hwnd = user32.FindWindowW(None, WINDOW_TITLE)
            if not hwnd or user32.IsIconic(hwnd):
                return
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            phys_w, phys_h = r.right - r.left, r.bottom - r.top
            cssw = window.evaluate_js("document.documentElement.clientWidth")
            cssh = window.evaluate_js("document.documentElement.clientHeight")
            if not cssw or not cssh or phys_w < 200:
                return
            if abs(cssw - CSS_W) <= 40 and abs(cssh - CSS_H) <= 40:
                return
            new_w = int(CSS_W * phys_w / cssw)
            new_h = int(CSS_H * phys_h / cssh)
            user32.SetWindowPos(hwnd, 0, 0, 0,
                                max(900, min(new_w, 2400)),
                                max(660, min(new_h, 1600)),
                                0x0002 | 0x0004 | 0x0010)
    except Exception:
        append_log("窗口尺寸校正失败，沿用默认尺寸")


def main():
    first, _ = acquire_single_instance(data_dir_hash())
    if not first:
        if not activate_window(WINDOW_TITLE):
            try:
                from src.win32api import user32
                user32.MessageBoxW(0, L.Get("err.alreadyRunning"), L.Get("tray.title"), 0x40)
            except Exception:
                pass
        return

    append_log("=== PowerTimer %s 启动 (dry_run=%s, data=%s) ===" % (
        APP_VERSION, DRY_RUN, DATA_DIR))
    cfg = Config()
    L.set_language(cfg.settings.get("language", "zh"))
    cfg.autostart = read_autostart()
    Scheduler.start(cfg, dry_run=DRY_RUN)
    api = Api(cfg, APP)

    import webview

    scale = dpi_scale()
    window = webview.create_window(
        WINDOW_TITLE,
        url=HTML_PATH,
        js_api=api,
        width=int(CSS_W * scale),
        height=int(CSS_H * scale),
        min_size=(int(900 * scale), int(650 * scale)),
        background_color="#F7F9FC",
        text_select=False,
        minimized=START_MINIMIZED,
    )
    APP["window"] = window
    api.bind_window(window)

    # 跨线程统一回 UI 的单一入口：调度线程只发信号，不直接操作 DOM。
    def dispatch_to_ui(payload=None):
        try:
            window.evaluate_js("window.__ptRefresh && window.__ptRefresh()")
        except Exception:
            pass

    cfg.subscribe("state", dispatch_to_ui)

    def sync_tray():
        tray = APP.get("tray")
        if not tray:
            return
        try:
            snap = Scheduler.snapshot()
            count = len(snap["tasks"])
            tip = (L.Fmt("tray.statusActive", count=count) if count
                   else L.Get("tray.statusIdle"))
            tray.set_tip(tip)
        except Exception:
            pass

    L.subscribe(lambda _lang: sync_tray())
    cfg.subscribe("state", lambda _payload: sync_tray())

    balloon_shown = {"v": False}

    def show_window():
        try:
            window.show()
            Scheduler.set_visible(True)
        except Exception:
            append_log("显示窗口失败")

    def quit_app():
        APP["force_quit"] = True
        try:
            window.destroy()
        except Exception:
            os._exit(0)

    def on_closing():
        if APP["force_quit"]:
            return True
        try:
            window.hide()
            Scheduler.set_visible(False)
        except Exception:
            append_log("隐藏窗口失败")
        tray = APP.get("tray")
        if tray and not balloon_shown["v"]:
            balloon_shown["v"] = True
            tray.notify(L.Get("tray.balloonTitle"), L.Get("tray.balloonText"))
        return False

    for event, visible in (("shown", True), ("restored", True),
                           ("hidden", False), ("minimized", False)):
        try:
            handler = (lambda _v: lambda: Scheduler.set_visible(_v))(visible)
            setattr(window.events, event, getattr(window.events, event) + handler)
        except Exception:
            pass
    try:
        window.events.closing += on_closing
    except Exception:
        append_log("注册关闭事件失败")

    tray = TrayIcon(ICON_PATH if os.path.isfile(ICON_PATH) else "")
    APP["tray"] = tray
    tray.start(show_window, quit_app)
    sync_tray()

    try:
        webview.start(fit_window, args=(window,),
                      icon=ICON_PATH if os.path.isfile(ICON_PATH) else None,
                      private_mode=False,
                      storage_path=os.path.join(BASE, ".webview"),
                      debug=False)
    except Exception:
        append_log("webview 启动异常")
    finally:
        Scheduler.stop()
        tray.remove()
        append_log("=== PowerTimer 退出 ===")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        append_log("启动异常")
        try:
            from src.win32api import user32
            user32.MessageBoxW(0, L.Get("err.startFailed"), L.Get("tray.title"), 0x10)
        except Exception:
            pass
