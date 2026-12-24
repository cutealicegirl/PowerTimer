# -*- coding: utf-8 -*-
"""定时电源 PowerTimer —— 定时关机 / 重启 / 注销 / 睡眠 / 锁屏

界面：pywebview + WebView2（HTML/CSS 渲染）
系统调用：ctypes 直接调用 Win32 API，无需外部命令
"""

import base64
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from ctypes import wintypes
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE, "config.json")
LOG_PATH = os.path.join(BASE, "PowerTimer.log")
ICON_PATH = os.path.join(BASE, "assets", "icon.ico")
HTML_PATH = os.path.join(BASE, "ui.html")

DRY_RUN = "--dry-run" in sys.argv
START_MINIMIZED = "--minimized" in sys.argv
GRACE = 30  # 执行前系统级警示倒计时（秒），期间可取消
WINDOW_TITLE = "定时电源 · PowerTimer"
WP_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")

# 目标窗口尺寸（CSS 像素，实际像素按 DPI 缩放）
CSS_W, CSS_H = 1060, 790

# 全局应用状态（供托盘 / JS 桥使用）
APP = {"window": None, "force_quit": False, "tray": None}

ACTIONS = {
    "shutdown": "关机",
    "restart": "重启",
    "logoff": "注销",
    "sleep": "睡眠",
    "lock": "锁屏",
}
ACTION_ORDER = ["shutdown", "restart", "logoff", "sleep", "lock"]
WEEK_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW


def log(msg):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


# --------------------------------------------------------------------------
# Win32 调用
# --------------------------------------------------------------------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
try:
    powrprof = ctypes.WinDLL("powrprof", use_last_error=True)
except Exception:  # pragma: no cover
    powrprof = None

SE_PRIVILEGE_ENABLED = 0x00000002
TOKEN_ADJUST_PRIVILEGES = 0x0020
TOKEN_QUERY = 0x0008


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wintypes.DWORD),
                ("Privileges", LUID_AND_ATTRIBUTES * 1)]


def enable_privilege(name):
    """启用 SeShutdownPrivilege 等特权，失败不影响后续（普通用户默认拥有）"""
    try:
        h_token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(),
                                         TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
                                         ctypes.byref(h_token)):
            return False
        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(None, name, ctypes.byref(luid)):
            return False
        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
        advapi32.AdjustTokenPrivileges(h_token, False, ctypes.byref(tp), 0, None, None)
        return ctypes.get_last_error() == 0
    except Exception:
        log("enable_privilege 失败: " + traceback.format_exc())
        return False


def _shutdown_ex(reboot, grace, message):
    """InitiateSystemShutdownExW：关机/重启，带系统级倒计时（可被 Abort 取消）"""
    try:
        fn = advapi32.InitiateSystemShutdownExW
        fn.argtypes = [wintypes.LPWSTR, wintypes.LPWSTR, wintypes.DWORD,
                       wintypes.BOOL, wintypes.BOOL, wintypes.DWORD]
        fn.restype = wintypes.BOOL
        reason = 0x80000000  # SHTDN_REASON_FLAG_PLANNED
        # bForceAppsClosed=False：给应用保存数据的机会，被阻塞时系统会给出提示
        ok = fn(None, message, int(grace), False, bool(reboot), reason)
        if not ok:
            return False, ctypes.get_last_error()
        return True, 0
    except Exception:
        log("InitiateSystemShutdownExW 异常: " + traceback.format_exc())
        return False, -1


def abort_shutdown():
    try:
        fn = advapi32.AbortSystemShutdownW
        fn.argtypes = [wintypes.LPWSTR]
        fn.restype = wintypes.BOOL
        return bool(fn(None))
    except Exception:
        return False


def _fallback_shutdown(action):
    """API 失败时的兜底：调用系统 shutdown.exe"""
    cmd = {"shutdown": ["shutdown", "/s", "/t", "0", "/f"],
           "restart": ["shutdown", "/r", "/t", "0", "/f"],
           "logoff": ["shutdown", "/l", "/f"]}[action]
    try:
        subprocess.run(cmd, creationflags=NO_WINDOW, capture_output=True, timeout=15)
        return True
    except Exception:
        log("兜底 shutdown 失败: " + traceback.format_exc())
        return False


def do_action(action):
    """真正执行动作，返回 (ok, msg)"""
    enable_privilege("SeShutdownPrivilege")
    label = ACTIONS.get(action, action)

    if DRY_RUN:
        log("[dry-run] 触发动作: %s" % action)
        return True, "（演练模式）已模拟执行" + label

    if action in ("shutdown", "restart"):
        msg = "PowerTimer 计划任务：系统将在 %d 秒后%s" % (GRACE, label)
        ok, err = _shutdown_ex(action == "restart", GRACE, msg)
        if ok:
            return True, "已发起%s，%d 秒内可取消" % (label, GRACE)
        log("InitiateSystemShutdownExW 失败 code=%s，尝试兜底" % err)
        if _fallback_shutdown(action):
            return True, "已通过系统命令发起" + label
        return False, "发起%s失败（错误码 %s），可能需要管理员权限" % (label, err)

    if action == "logoff":
        try:
            fn = user32.ExitWindowsEx
            fn.argtypes = [wintypes.UINT, wintypes.DWORD]
            fn.restype = wintypes.BOOL
            if fn(0x00000000 | 0x00000010, 0):  # EWX_LOGOFF | EWX_FORCEIFHUNG
                return True, "正在注销"
        except Exception:
            log("ExitWindowsEx 异常: " + traceback.format_exc())
        if _fallback_shutdown("logoff"):
            return True, "正在注销"
        return False, "注销失败，可能需要管理员权限"

    if action == "sleep":
        try:
            if powrprof is not None:
                fn = powrprof.SetSuspendState
                fn.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte]
                fn.restype = ctypes.c_ubyte
                fn(0, 1, 0)  # 不休眠 → 睡眠
                return True, "已进入睡眠"
        except Exception:
            log("SetSuspendState 异常: " + traceback.format_exc())
        return False, "睡眠失败，可能被系统策略禁止"

    if action == "lock":
        try:
            fn = user32.LockWorkStation
            fn.restype = wintypes.BOOL
            fn()
            return True, "已锁定屏幕"
        except Exception:
            log("LockWorkStation 异常: " + traceback.format_exc())
            return False, "锁屏失败"

    return False, "未知动作"


# --------------------------------------------------------------------------
# 任务存储与调度
# --------------------------------------------------------------------------
def _parse_hhmm(text):
    h, m = text.split(":")
    return int(h), int(m)


def _fmt_when(ts, now=None):
    now = now or datetime.now()
    dt = datetime.fromtimestamp(ts)
    delta_days = (dt.date() - now.date()).days
    hm = dt.strftime("%H:%M")
    if delta_days == 0:
        return "今天 " + hm
    if delta_days == 1:
        return "明天 " + hm
    return "%d月%d日 %s" % (dt.month, dt.day, hm)


# --------------------------------------------------------------------------
# 托盘图标（Shell_NotifyIcon，纯 ctypes）
# --------------------------------------------------------------------------
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)
user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                  wintypes.WPARAM, wintypes.LPARAM]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD),
                ("pt", wintypes.POINT),
                ("lPrivate", wintypes.DWORD)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HANDLE), ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HANDLE),
                ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256),
                ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", GUID),
                ("hBalloonIcon", wintypes.HANDLE)]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x01, 0x02, 0x04, 0x10
WM_TRAY = 0x8000 + 0x64
WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP = 0x0202, 0x0203, 0x0205
HWND_MESSAGE = -3
MENU_SHOW, MENU_EXIT = 1001, 1002


class TrayIcon:
    def __init__(self):
        self.on_show = None
        self.on_exit = None
        self._nid = None
        self._hwnd = None
        self._proc = WNDPROC(self._wndproc)  # 持有引用防止 GC
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self, on_show, on_exit):
        self.on_show = on_show
        self.on_exit = on_exit
        self._thread.start()

    def _run(self):
        try:
            shell32 = ctypes.WinDLL("shell32")
            # 64 位下句柄必须完整传递，显式声明参数类型
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            user32.CreateWindowExW.restype = wintypes.HWND
            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HWND, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPVOID]
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR,
                                          wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                          wintypes.UINT]
            shell32.Shell_NotifyIconW.restype = wintypes.BOOL
            shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD,
                                                  ctypes.POINTER(NOTIFYICONDATAW)]
            hinst = kernel32.GetModuleHandleW(None)
            wc = WNDCLASSW()
            wc.lpfnWndProc = self._proc
            wc.hInstance = hinst
            wc.lpszClassName = "PowerTimerTrayWnd"
            if not user32.RegisterClassW(ctypes.byref(wc)):
                log("RegisterClassW 失败 err=%s" % ctypes.get_last_error())
                return
            self._hwnd = user32.CreateWindowExW(
                0, wc.lpszClassName, "PowerTimerTray", 0,
                0, 0, 0, 0, HWND_MESSAGE, None, hinst, None)
            if not self._hwnd:
                log("CreateWindowExW 失败 err=%s" % ctypes.get_last_error())
                return
            hicon = user32.LoadImageW(None, ICON_PATH, 1, 0, 0, 0x00000050)
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self._hwnd
            nid.uID = 1
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = WM_TRAY
            nid.hIcon = hicon
            nid.szTip = "定时电源 PowerTimer"
            if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
                log("托盘图标创建失败 err=%s" % ctypes.get_last_error())
                return
            self._nid = nid
            msg = MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            log("托盘线程异常: " + traceback.format_exc())

    def _wndproc(self, hwnd, msg, wp, lp):
        try:
            if msg == WM_TRAY:
                if lp in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    if self.on_show:
                        self.on_show()
                elif lp == WM_RBUTTONUP:
                    self._popup_menu(hwnd)
                return 0
            if msg == 0x0010:  # WM_CLOSE
                user32.DestroyWindow(hwnd)
                return 0
            if msg == 0x0002:  # WM_DESTROY
                self.remove()
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            log("托盘消息处理异常: " + traceback.format_exc())
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    def _popup_menu(self, hwnd):
        user32.CreatePopupMenu.restype = wintypes.HANDLE
        hmenu = user32.CreatePopupMenu()
        user32.AppendMenuW(hmenu, 0, MENU_SHOW, "显示主窗口")
        user32.AppendMenuW(hmenu, 0x00000800, 0, None)  # 分隔线
        user32.AppendMenuW(hmenu, 0, MENU_EXIT, "退出定时电源")
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)
        cmd = user32.TrackPopupMenu(hmenu, 0x0100 | 0x0002 | 0x0080,
                                    pt.x, pt.y, 0, hwnd, None)
        user32.PostMessageW(hwnd, 0, 0, 0)
        user32.DestroyMenu(hmenu)
        if cmd == MENU_SHOW and self.on_show:
            self.on_show()
        elif cmd == MENU_EXIT and self.on_exit:
            self.on_exit()

    def notify(self, title, text):
        """气泡提示"""
        if not self._nid:
            return
        nid = self._nid
        nid.uFlags |= NIF_INFO
        nid.szInfo = text
        nid.szInfoTitle = title
        nid.dwInfoFlags = 0x01  # NIIF_INFO
        ctypes.WinDLL("shell32").Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def remove(self):
        if self._nid:
            try:
                ctypes.WinDLL("shell32").Shell_NotifyIconW(
                    NIM_DELETE, ctypes.byref(self._nid))
            except Exception:
                pass
            self._nid = None


class Scheduler:
    def __init__(self):
        self.lock = threading.RLock()
        self.tasks = []
        self.os_deadline = 0.0          # 系统级关机倒计时截止时间
        self.os_action = None
        self.notice = None              # {"text":.., "kind":"ok|err", "ts":..}
        self.autostart = False
        self.auto_start_pending = False
        self._last_fire = {}
        self.settings = {"wallpaper": "", "scrim": 0.12, "ink": "#171A22",
                         "wallpaperVersion": 0.0}
        self.load()
        t = threading.Thread(target=self._loop, daemon=True)
        t.start()

    # ---------------- 持久化 ----------------
    def load(self):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.tasks = [t for t in data.get("tasks", []) if self._valid(t)]
            self.autostart = bool(data.get("autostart", False))
            st = data.get("settings", {}) or {}
            self.settings["wallpaper"] = str(st.get("wallpaper") or "")
            try:
                self.settings["scrim"] = max(0.0, min(0.60, float(st.get("scrim", 0.12))))
            except Exception:
                pass
            # 旧版默认 30% 遮罩太重，一次性迁移为新的 12% 清透默认
            if abs(self.settings["scrim"] - 0.30) < 0.001:
                self.settings["scrim"] = 0.12
            if re.fullmatch(r"#[0-9a-fA-F]{6}", str(st.get("ink") or "")):
                self.settings["ink"] = st["ink"]
            try:
                self.settings["wallpaperVersion"] = float(st.get("wallpaperVersion", 0))
            except Exception:
                pass
        except FileNotFoundError:
            self.tasks = []
        except Exception:
            log("读取配置失败: " + traceback.format_exc())
            self.tasks = []
        # 丢弃已过期的一次性任务
        now = time.time()
        keep = []
        for t in self.tasks:
            if t["kind"] == "once" and t["target"] < now - 5:
                continue
            keep.append(t)
        if len(keep) != len(self.tasks):
            self.tasks = keep
            self.save()
        self.autostart = read_autostart()

    def save(self):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump({"tasks": self.tasks, "autostart": self.autostart,
                           "settings": self.settings},
                          f, ensure_ascii=False, indent=2)
        except Exception:
            log("保存配置失败: " + traceback.format_exc())

    @staticmethod
    def _valid(t):
        return (isinstance(t, dict) and t.get("action") in ACTIONS
                and t.get("kind") in ("once", "daily", "workday")
                and ("target" in t if t.get("kind") == "once" else "time" in t))

    # ---------------- 计算下次执行时间 ----------------
    def next_ts(self, task, now=None):
        now = now or datetime.now()
        if task["kind"] == "once":
            return float(task["target"])
        h, m = _parse_hhmm(task["time"])
        days = set(task.get("days") or (range(7) if task["kind"] == "daily" else range(5)))
        for i in range(0, 9):
            d = now + timedelta(days=i)
            if d.weekday() not in days:
                continue
            cand = d.replace(hour=h, minute=m, second=0, microsecond=0)
            if cand > now + timedelta(seconds=1):
                return cand.timestamp()
        return now.timestamp() + 86400

    # ---------------- 调度循环 ----------------
    def _loop(self):
        while True:
            try:
                now = time.time()
                due = []
                with self.lock:
                    for t in list(self.tasks):
                        ts = self.next_ts(t)
                        if ts <= now:
                            key = t["id"]
                            if now - self._last_fire.get(key, 0) < 5:
                                continue
                            self._last_fire[key] = now
                            due.append(t)
                    for t in due:
                        if t["kind"] == "once":
                            self.tasks = [x for x in self.tasks if x["id"] != t["id"]]
                    if due:
                        self.save()
                for t in due:
                    self._fire(t)
                # 系统级倒计时结束的清理
                with self.lock:
                    if self.os_deadline and now > self.os_deadline + 5:
                        self.os_deadline = 0
                        self.os_action = None
            except Exception:
                log("调度循环异常: " + traceback.format_exc())
            time.sleep(0.5)

    def _fire(self, task):
        action = task["action"]
        label = ACTIONS[action]
        log("执行计划任务: %s %s" % (task["id"], action))
        ok, msg = do_action(action)
        if ok and action in ("shutdown", "restart") and not DRY_RUN:
            with self.lock:
                self.os_deadline = time.time() + GRACE
                self.os_action = action
        if not ok:
            self.notice = {"text": "执行%s失败：%s" % (label, msg), "kind": "err",
                           "ts": time.time()}
        else:
            self.notice = {"text": "已执行%s · %s" % (label, datetime.now().strftime("%H:%M:%S")),
                           "kind": "ok", "ts": time.time()}

    # ---------------- 对外操作 ----------------
    def add_relative(self, action, seconds):
        seconds = int(seconds)
        if action not in ACTIONS:
            return False, "未知动作"
        if seconds < 10:
            return False, "倒计时至少 10 秒"
        if seconds > 30 * 86400:
            return False, "倒计时最长 30 天"
        task = {"id": uuid.uuid4().hex[:8], "action": action, "kind": "once",
                "target": time.time() + seconds, "created": time.time()}
        with self.lock:
            self.tasks.append(task)
            self.save()
        return True, "将于 %s 执行%s" % (_fmt_when(task["target"]), ACTIONS[action])

    def add_at(self, action, hhmm, repeat):
        if action not in ACTIONS:
            return False, "未知动作"
        try:
            h, m = _parse_hhmm(hhmm)
            assert 0 <= h <= 23 and 0 <= m <= 59
        except Exception:
            return False, "时间格式不正确"
        if repeat not in ("once", "daily", "workday"):
            return False, "重复方式不正确"
        task = {"id": uuid.uuid4().hex[:8], "action": action,
                "created": time.time()}
        if repeat == "once":
            task["kind"] = "once"
            now = datetime.now()
            cand = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if cand <= now:
                cand += timedelta(days=1)
            task["target"] = cand.timestamp()
        else:
            task["kind"] = repeat
            task["time"] = "%02d:%02d" % (h, m)
            task["days"] = list(range(7)) if repeat == "daily" else list(range(5))
        with self.lock:
            self.tasks.append(task)
            self.save()
        when = _fmt_when(self.next_ts(task))
        return True, "已安排%s · %s" % (ACTIONS[action], when)

    def cancel(self, task_id):
        with self.lock:
            n = len(self.tasks)
            self.tasks = [t for t in self.tasks if t["id"] != task_id]
            self.save()
            if len(self.tasks) == n:
                return False, "任务不存在"
        return True, "已取消该计划"

    def cancel_all(self):
        with self.lock:
            n = len(self.tasks)
            self.tasks = []
            self.save()
            was_pending = bool(self.os_deadline)
            self.os_deadline = 0
            self.os_action = None
        if was_pending:
            abort_shutdown()
        return (n > 0), ("已取消 %d 个计划" % n if n else "没有可取消的计划")

    def abort_os_shutdown(self):
        ok = abort_shutdown()
        with self.lock:
            self.os_deadline = 0
            self.os_action = None
        return ok, ("已取消系统关机" if ok else "取消失败，系统可能已开始关机")

    # ---------------- 状态快照 ----------------
    def snapshot(self):
        now = time.time()
        out = []
        with self.lock:
            tasks = sorted(self.tasks, key=lambda t: self.next_ts(t))
            for t in tasks:
                ts = self.next_ts(t)
                if t["kind"] == "once":
                    kind_cn = "仅一次"
                    when = _fmt_when(ts)
                elif t["kind"] == "daily":
                    kind_cn = "每天"
                    when = "每天 " + t["time"]
                else:
                    kind_cn = "工作日"
                    when = "工作日 " + t["time"]
                out.append({
                    "id": t["id"], "action": t["action"],
                    "label": ACTIONS[t["action"]], "kind": kind_cn,
                    "when": when, "ts": ts, "remain": max(0, int(round(ts - now))),
                })
            return {
                "ok": True, "now": now, "tasks": out,
                "autostart": self.autostart,
                "osAbortIn": max(0, int(self.os_deadline - now)) if self.os_deadline else 0,
                "osAction": ACTIONS.get(self.os_action or "", ""),
                "notice": self.notice, "dryRun": DRY_RUN,
                "settings": dict(self.settings),
            }


# --------------------------------------------------------------------------
# 开机自启（HKCU Run）
# --------------------------------------------------------------------------
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "PowerTimer"


def _launch_cmd():
    return '"%s" "%s"' % (sys.executable, os.path.join(BASE, "app.py"))


def read_autostart():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, RUN_NAME)
            return bool(val)
    except Exception:
        return False


def write_autostart(enabled):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, _launch_cmd())
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        log("写自启失败: " + traceback.format_exc())
        return False


# --------------------------------------------------------------------------
# JS 桥
# --------------------------------------------------------------------------
class Api:
    def __init__(self, sched):
        self.sched = sched

    def get_state(self):
        try:
            return self.sched.snapshot()
        except Exception:
            log("get_state 异常: " + traceback.format_exc())
            return {"ok": False, "tasks": [], "now": time.time()}

    def add_relative(self, action, seconds):
        ok, msg = self.sched.add_relative(action, seconds)
        return {"ok": ok, "msg": msg}

    def add_at(self, action, hhmm, repeat):
        ok, msg = self.sched.add_at(action, hhmm, repeat)
        return {"ok": ok, "msg": msg}

    def cancel(self, task_id):
        ok, msg = self.sched.cancel(task_id)
        return {"ok": ok, "msg": msg}

    def cancel_all(self):
        ok, msg = self.sched.cancel_all()
        return {"ok": True, "msg": msg}

    def abort_shutdown(self):
        ok, msg = self.sched.abort_os_shutdown()
        return {"ok": ok, "msg": msg}

    def set_autostart(self, flag):
        ok = write_autostart(bool(flag))
        if ok:
            self.sched.autostart = bool(flag)
            self.sched.save()
        return {"ok": ok,
                "msg": ("已设置为开机自动运行" if flag else "已关闭开机自动运行") if ok
                else "设置失败（可能被安全软件拦截）"}

    # ---------------- 个性化 ----------------
    def set_theme(self, key, value):
        try:
            if key == "scrim":
                self.sched.settings["scrim"] = max(0.0, min(0.60, float(value)))
            elif key == "ink":
                v = str(value).strip()
                if not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
                    return {"ok": False, "msg": "颜色格式不正确"}
                self.sched.settings["ink"] = v
            elif key == "wallpaper":
                name = str(value or "")
                if name and not os.path.isfile(os.path.join(BASE, name)):
                    return {"ok": False, "msg": "壁纸文件不存在"}
                self.sched.settings["wallpaper"] = name
                self.sched.settings["wallpaperVersion"] = time.time()
            else:
                return {"ok": False, "msg": "未知设置项"}
            self.sched.save()
            return {"ok": True, "msg": "已保存",
                    "settings": dict(self.sched.settings)}
        except Exception:
            log("set_theme 异常: " + traceback.format_exc())
            return {"ok": False, "msg": "保存设置失败"}

    def choose_wallpaper(self):
        try:
            import webview
            win = APP.get("window")
            if not win:
                return {"ok": False, "msg": "窗口未就绪"}
            res = win.create_file_dialog(
                webview.OPEN_DIALOG, allow_multiple=False,
                file_types=("图片文件 (*.png;*.jpg;*.jpeg;*.bmp;*.webp)",
                            "所有文件 (*.*)"))
            if not res:
                return {"ok": False, "msg": "未选择图片"}
            src = res[0] if isinstance(res, (list, tuple)) else res
            ext = os.path.splitext(str(src))[1].lower() or ".png"
            if ext not in WP_EXTS:
                return {"ok": False, "msg": "不支持的图片格式"}
            name = "wallpaper" + (".jpg" if ext == ".jpeg" else ext)
            dest = os.path.join(BASE, name)
            shutil.copyfile(str(src), dest)
            # 清理旧壁纸文件
            for f in os.listdir(BASE):
                if f.startswith("wallpaper") and f != name and \
                        os.path.splitext(f)[1].lower() in WP_EXTS:
                    try:
                        os.remove(os.path.join(BASE, f))
                    except Exception:
                        pass
            self.sched.settings["wallpaper"] = name
            self.sched.settings["wallpaperVersion"] = time.time()
            self.sched.save()
            return {"ok": True, "msg": "壁纸已更新",
                    "settings": dict(self.sched.settings)}
        except Exception:
            log("choose_wallpaper 异常: " + traceback.format_exc())
            return {"ok": False, "msg": "选择图片失败"}

    def reset_wallpaper(self):
        return self.set_theme("wallpaper", "")

    def get_wallpaper(self):
        """返回壁纸的 data URL（仅在版本变化时由前端调用一次）"""
        name = self.sched.settings.get("wallpaper") or ""
        version = self.sched.settings.get("wallpaperVersion", 0)
        if not name:
            return {"version": version, "data": ""}
        path = os.path.join(BASE, name)
        try:
            ext = os.path.splitext(name)[1].lower().lstrip(".")
            mime = {"jpg": "jpeg", "jpeg": "jpeg"}.get(ext, ext)
            with open(path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("ascii")
            return {"version": version,
                    "data": "data:image/%s;base64,%s" % (mime, b64)}
        except Exception:
            log("读取壁纸失败: " + traceback.format_exc())
            return {"version": version, "data": ""}

    def exit_app(self):
        APP["force_quit"] = True
        try:
            if APP.get("window"):
                APP["window"].destroy()
        except Exception:
            os._exit(0)
        return {"ok": True, "msg": "正在退出"}


# --------------------------------------------------------------------------
# 启动
# --------------------------------------------------------------------------
def already_running():
    handle = kernel32.CreateMutexW(None, True, "Local\\PowerTimer_SingleInstance")
    if not handle:
        return False
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def system_dpi_scale():
    """获取系统 DPI 缩放比例（用于把 CSS 尺寸换算成物理像素）"""
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        hdc = user32.GetDC(0)
        dpi = gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
        user32.ReleaseDC(0, hdc)
        return max(1.0, dpi / 96.0)
    except Exception:
        return 1.0


def fit_window(window):
    """窗口就绪后校正尺寸（用 Win32 获取真实物理尺寸，避免最小化时属性失真）"""
    title = "定时电源 · PowerTimer"
    for _ in range(2):
        try:
            time.sleep(1.0)
            hwnd = user32.FindWindowW(None, title)
            if not hwnd or user32.IsIconic(hwnd):
                return
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            phys_w, phys_h = r.right - r.left, r.bottom - r.top
            cssw = window.evaluate_js("document.documentElement.clientWidth")
            cssh = window.evaluate_js("document.documentElement.clientHeight")
            if not cssw or not cssh or phys_w < 200:
                return
            if DRY_RUN:
                log("诊断: phys=%sx%s css=%sx%s dpr=%.2f actgrid=%s scrollW=%s" % (
                    phys_w, phys_h, cssw, cssh, phys_w / max(1, cssw),
                    window.evaluate_js("document.querySelector('.actgrid').offsetWidth"),
                    window.evaluate_js("document.documentElement.scrollWidth")))
            # 仅在明显偏离时校正
            if abs(cssw - CSS_W) <= 40 and abs(cssh - CSS_H) <= 40:
                return
            new_w = int(CSS_W * phys_w / cssw)
            new_h = int(CSS_H * phys_h / cssh)
            user32.SetWindowPos(hwnd, 0, 0, 0,
                                max(900, min(new_w, 2400)),
                                max(660, min(new_h, 1600)),
                                0x0002 | 0x0004 | 0x0010)  # NOMOVE|NOZORDER|NOACTIVATE
        except Exception:
            log("fit_window 异常: " + traceback.format_exc())
            return


def main():
    if not DRY_RUN and already_running():
        # 已在运行：把隐藏/最小化的窗口唤到前台，而不是弹提示
        try:
            hwnd = user32.FindWindowW(None, WINDOW_TITLE)
            if hwnd:
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.ShowWindow(hwnd, 5)  # SW_SHOW
                user32.SetForegroundWindow(hwnd)
            else:
                user32.MessageBoxW(0, "定时电源已在后台运行（可查看系统托盘图标）。",
                                   "定时电源", 0x40)
        except Exception:
            log("唤起已有实例失败: " + traceback.format_exc())
        return

    log("=== PowerTimer 启动 (dry_run=%s) ===" % DRY_RUN)
    sched = Scheduler()
    api = Api(sched)

    scale = system_dpi_scale()
    import webview
    window = webview.create_window(
        WINDOW_TITLE,
        url=HTML_PATH,
        js_api=api,
        width=int(CSS_W * scale), height=int(CSS_H * scale),
        min_size=(int(900 * scale), int(650 * scale)),
        background_color="#F4F5F9",
        text_select=False,
        minimized=START_MINIMIZED,
    )
    APP["window"] = window

    balloon_shown = {"v": False}

    def show_window():
        try:
            window.show()
        except Exception:
            log("显示窗口失败: " + traceback.format_exc())

    def quit_app():
        APP["force_quit"] = True
        try:
            window.destroy()
        except Exception:
            os._exit(0)

    def on_closing():
        # 点击 ×：不退出，隐藏到托盘后台继续运行
        if APP["force_quit"]:
            return True
        try:
            window.hide()
        except Exception:
            log("隐藏窗口失败: " + traceback.format_exc())
        tray = APP.get("tray")
        if tray and not balloon_shown["v"]:
            balloon_shown["v"] = True
            tray.notify("定时电源仍在后台运行",
                        "计划任务会继续执行。点击托盘图标可重新打开窗口。")
        return False

    try:
        window.events.closing += on_closing
    except Exception:
        log("注册关闭事件失败: " + traceback.format_exc())

    tray = TrayIcon()
    APP["tray"] = tray
    tray.start(show_window, quit_app)

    webview.start(fit_window, args=(window,),
                  icon=ICON_PATH if os.path.exists(ICON_PATH) else None,
                  private_mode=False,
                  storage_path=os.path.join(BASE, ".webview"),
                  debug=False)
    tray.remove()
    log("=== PowerTimer 退出 ===")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("启动异常: " + traceback.format_exc())
        try:
            user32.MessageBoxW(0, "定时电源启动失败：\n\n" + traceback.format_exc()[-800:],
                               "定时电源", 0x10)
        except Exception:
            pass
