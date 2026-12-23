# -*- coding: utf-8 -*-
"""JS 桥：全链路 try/catch 静默降级。

原则：
1. 任何设置、日志、图标或权限失败都不得导致崩溃；技术堆栈只写日志，
   返回给界面的一律是一句用户可读的话。
2. 壁纸按版本缓存 data URL，避免每秒轮询重复读盘与重复编码位图。
3. 语言切换触发 L.Changed，界面与托盘同步刷新。
"""

import base64
import os
import re
import time

from . import theme, win32api
from .config import DATA_DIR, append_log, atomic_write_bytes
from .localization import L
from .scheduler import Scheduler
from .version import APP_VERSION

WP_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")


class Api:
    def __init__(self, cfg, app_state=None):
        self.cfg = cfg
        self.app_state = app_state or {}
        self._wp_cache = {"version": None, "data": ""}
        self._window = None

    def bind_window(self, window):
        self._window = window

    @staticmethod
    def _ok(msg=None, **extra):
        out = {"ok": True, "msg": msg or L.Get("msg.saved")}
        out.update(extra)
        return out

    @staticmethod
    def _fail(msg=None):
        return {"ok": False, "msg": msg or L.Get("err.startFailed")}

    # ---------------- 状态与本地化 ----------------
    def get_state(self):
        try:
            return Scheduler.snapshot()
        except Exception:
            append_log("get_state 异常")
            return {"ok": False, "tasks": [], "settings": {}, "signature": ""}

    def get_locale(self):
        try:
            return {"ok": True, "language": L.language,
                    "strings": L.bundle(), "version": APP_VERSION}
        except Exception:
            append_log("get_locale 异常")
            return {"ok": False, "language": "zh", "strings": {}, "version": APP_VERSION}

    def fmt(self, uid, **kwargs):
        try:
            return {"ok": True, "text": L.Fmt(uid, **kwargs)}
        except Exception:
            return {"ok": False, "text": L.Get(uid)}

    def set_language(self, lang):
        try:
            if lang not in ("zh", "en", "ja"):
                return self._fail(L.Get("err.startFailed"))
            L.set_language(lang)
            self.cfg.settings["language"] = lang
            self.cfg.save()
            tray = self.app_state.get("tray")
            if tray:
                tray.set_tip(L.Get("tray.title"))
            self.cfg.emit("state", {"reason": "language"})
            return self._ok(L.Get("msg.saved"), language=L.language,
                            strings=L.bundle())
        except Exception:
            append_log("set_language 异常")
            return self._fail(L.Get("err.startFailed"))

    # ---------------- 计划操作 ----------------
    def add_relative(self, action, seconds):
        try:
            ok, msg = Scheduler.add_relative(action, seconds)
            return {"ok": ok, "msg": msg}
        except Exception:
            append_log("add_relative 异常")
            return self._fail(L.Get("err.startFailed"))

    def add_at(self, action, hhmm, repeat):
        try:
            ok, msg = Scheduler.add_at(action, hhmm, repeat)
            return {"ok": ok, "msg": msg}
        except Exception:
            append_log("add_at 异常")
            return self._fail(L.Get("err.startFailed"))

    def cancel(self, task_id):
        try:
            ok, msg = Scheduler.cancel(task_id)
            return {"ok": ok, "msg": msg}
        except Exception:
            append_log("cancel 异常")
            return self._fail(L.Get("err.startFailed"))

    def cancel_all(self):
        try:
            ok, msg = Scheduler.cancel_all()
            return {"ok": ok, "msg": msg}
        except Exception:
            append_log("cancel_all 异常")
            return self._fail(L.Get("err.startFailed"))

    def abort_shutdown(self):
        try:
            ok, msg = Scheduler.abort_os_shutdown()
            return {"ok": ok, "msg": msg}
        except Exception:
            append_log("abort_shutdown 异常")
            return self._fail(L.Get("msg.abortFailed"))

    def set_autostart(self, flag):
        try:
            target = bool(flag)
            if not win32api.write_autostart(target):
                return self._fail(L.Get("err.autostartFailed"))
            self.cfg.autostart = target
            self.cfg.save()
            self.cfg.emit("state", {"reason": "autostart"})
            return self._ok(L.Get("run.autostartOn" if target else "run.autostartOff"),
                            autostart=target)
        except Exception:
            append_log("set_autostart 异常")
            return self._fail(L.Get("err.autostartFailed"))

    def set_grace(self, seconds):
        try:
            v = max(5, min(120, int(seconds)))
            self.cfg.settings["grace"] = v
            self.cfg.save()
            self.cfg.emit("state", {"reason": "grace"})
            return self._ok(L.Get("msg.saved"), settings=dict(self.cfg.settings))
        except Exception:
            append_log("set_grace 异常")
            return self._fail(L.Get("err.startFailed"))

    def set_visible(self, visible):
        try:
            Scheduler.set_visible(bool(visible))
            return self._ok(L.Get("msg.reloaded"))
        except Exception:
            return self._ok()

    # ---------------- 外观与壁纸 ----------------
    def get_wallpaper(self):
        """只在版本变化时重新读盘编码，位图只加载一次缓存。"""
        try:
            name = self.cfg.settings.get("wallpaper") or ""
            version = self.cfg.settings.get("wallpaperVersion", 0)
            if not name:
                self._wp_cache = {"version": version, "data": ""}
                return {"version": version, "data": ""}
            if self._wp_cache["version"] == version and self._wp_cache["data"]:
                return {"version": version, "data": self._wp_cache["data"]}
            path = os.path.join(DATA_DIR, name)
            ext = os.path.splitext(name)[1].lower().lstrip(".")
            mime = {"jpg": "jpeg", "jpeg": "jpeg"}.get(ext, ext)
            with open(path, "rb") as fh:
                data = "data:image/%s;base64,%s" % (
                    mime, base64.b64encode(fh.read()).decode("ascii"))
            self._wp_cache = {"version": version, "data": data}
            return {"version": version, "data": data}
        except Exception:
            append_log("读取背景图片失败")
            return {"version": self.cfg.settings.get("wallpaperVersion", 0), "data": ""}

    def apply_wallpaper_metrics(self, mean, light_ratio, contrast_risk=0.0):
        """前端 48×48 采样后调用，由后端统一决策深浅文字与遮罩。"""
        try:
            return {"ok": True, **theme.decide(mean, light_ratio, contrast_risk)}
        except Exception:
            return {"ok": True, **theme.solid_tokens()}

    def set_theme(self, key, value):
        try:
            if key == "scrim":
                self.cfg.settings["scrim"] = max(0.0, min(0.62, float(value)))
            elif key == "ink":
                v = str(value).strip()
                if not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
                    return self._fail(L.Get("appear.colorInvalid"))
                self.cfg.settings["ink"] = v
            else:
                return self._fail(L.Get("err.startFailed"))
            self.cfg.save()
            self.cfg.emit("state", {"reason": "theme"})
            return self._ok(L.Get("msg.saved"), settings=dict(self.cfg.settings))
        except Exception:
            append_log("set_theme 异常")
            return self._fail(L.Get("err.startFailed"))

    def choose_wallpaper(self):
        try:
            if not self._window:
                return self._fail(L.Get("msg.windowNotReady"))
            import webview
            res = self._window.create_file_dialog(
                webview.OPEN_DIALOG, allow_multiple=False,
                file_types=("图片文件 (*.png;*.jpg;*.jpeg;*.bmp;*.webp)",
                            "所有文件 (*.*)"))
            if not res:
                return self._fail(L.Get("msg.pickCanceled"))
            src = res[0] if isinstance(res, (list, tuple)) else res
            ext = os.path.splitext(str(src))[1].lower() or ".png"
            if ext not in WP_EXTS:
                return self._fail(L.Get("msg.wallpaperUnsupported"))
            name = "wallpaper" + (".jpg" if ext == ".jpeg" else ext)
            with open(str(src), "rb") as fh:
                if not atomic_write_bytes(os.path.join(DATA_DIR, name), fh.read()):
                    return self._fail(L.Get("err.startFailed"))
            for f in os.listdir(DATA_DIR):
                if (f.startswith("wallpaper") and f != name
                        and os.path.splitext(f)[1].lower() in WP_EXTS):
                    try:
                        os.remove(os.path.join(DATA_DIR, f))
                    except Exception:
                        pass
            self.cfg.settings["wallpaper"] = name
            self.cfg.settings["wallpaperVersion"] = time.time()
            self._wp_cache = {"version": None, "data": ""}
            self.cfg.save()
            self.cfg.emit("state", {"reason": "wallpaper"})
            return self._ok(L.Get("msg.wallpaperUpdated"),
                            settings=dict(self.cfg.settings))
        except Exception:
            append_log("choose_wallpaper 异常")
            return self._fail(L.Get("msg.noFileDialog"))

    def reset_wallpaper(self):
        try:
            self.cfg.settings["wallpaper"] = ""
            self.cfg.settings["wallpaperVersion"] = time.time()
            self._wp_cache = {"version": None, "data": ""}
            self.cfg.save()
            self.cfg.emit("state", {"reason": "wallpaper"})
            return self._ok(L.Get("msg.saved"), settings=dict(self.cfg.settings))
        except Exception:
            append_log("reset_wallpaper 异常")
            return self._fail(L.Get("err.startFailed"))

    # ---------------- 帮助与退出 ----------------
    def get_desktop_shortcut(self):
        try:
            desktop = os.path.join(os.environ.get("USERPROFILE", ""), "Desktop")
            path = os.path.join(desktop, "定时电源.lnk")
            return {"ok": os.path.isfile(path), "path": path}
        except Exception:
            return {"ok": False, "path": ""}

    def get_project_url(self):
        return {"ok": False, "url": ""}

    def exit_app(self):
        self.app_state["force_quit"] = True
        try:
            if self._window:
                self._window.destroy()
        except Exception:
            pass
        return self._ok(L.Get("msg.exiting"))
