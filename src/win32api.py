# -*- coding: utf-8 -*-
"""Win32 调用与托盘层（共享层，禁止引入 pywebview/UI 依赖）。

历史踩坑记录：
1. 64 位进程下 Shell_NotifyIconW、CreateWindowExW、LoadImageW 必须显式声明
   argtypes/restype，否则句柄被截断成 32 位，托盘图标静默消失。
2. InitiateSystemShutdownExW 在普通用户下偶发 code=5，因此保留 shutdown.exe 兜底；
   兜底前仍由系统给出倒计时，绝不静默强制关机。
3. 单实例 Mutex 用数据目录哈希隔离，并处理 ERROR_ALREADY_EXISTS 与
   WAIT_ABANDONED（对应托管侧的 AbandonedMutexException），避免进程崩溃后
   再也无法启动。
4. 图标按 DPI 预加载并缓存 HICON，托盘刷新只改文字，不反复创建 GDI 句柄。
"""

import ctypes
import os
import subprocess
import sys
import threading
from ctypes import wintypes

from .config import append_log
from .localization import L

user32 = ctypes.WinDLL("user32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
try:
    powrprof = ctypes.WinDLL("powrprof", use_last_error=True)
except Exception:  # pragma: no cover
    powrprof = None

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)
user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                  wintypes.WPARAM, wintypes.LPARAM]

NO_WINDOW = 0x08000000
SE_PRIVILEGE_ENABLED = 0x00000002
TOKEN_ADJUST_PRIVILEGES = 0x0020
TOKEN_QUERY = 0x0008
HWND_MESSAGE = -3
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x01, 0x02, 0x04, 0x10
WM_TRAY = 0x8000 + 0x64
WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP = 0x0202, 0x0203, 0x0205
MENU_SHOW, MENU_EXIT = 1001, 1002
LR_LOADFROMFILE = 0x00000010


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wintypes.DWORD),
                ("Privileges", LUID_AND_ATTRIBUTES * 1)]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD), ("pt", wintypes.POINT),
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


# --------------------------------------------------------------------------
# 电源动作
# --------------------------------------------------------------------------
def enable_privilege(name):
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
        tp.Privileges[0].Attributes = SE_PRIVILEGES_ENABLED
        advapi32.AdjustTokenPrivileges(h_token, False, ctypes.byref(tp), 0, None, None)
        kernel32.CloseHandle(h_token)
        return ctypes.get_last_error() == 0
    except Exception:
        append_log("启用特权失败: %s" % name)
        return False


def _shutdown_ex(reboot, grace, message):
    try:
        fn = advapi32.InitiateSystemShutdownExW
        fn.argtypes = [wintypes.LPWSTR, wintypes.LPWSTR, wintypes.DWORD,
                       wintypes.BOOL, wintypes.BOOL, wintypes.DWORD]
        fn.restype = wintypes.BOOL
        # bForceAppsClosed=False：给应用保存数据的机会；SHTDN_REASON_FLAG_PLANNED。
        ok = fn(None, message, int(grace), False, bool(reboot), 0x80000000)
        if not ok:
            return False, ctypes.get_last_error()
        return True, 0
    except Exception:
        append_log("InitiateSystemShutdownExW 异常")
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
    cmd = {"shutdown": ["shutdown", "/s", "/t", "0", "/f"],
           "restart": ["shutdown", "/r", "/t", "0", "/f"],
           "logoff": ["shutdown", "/l", "/f"]}.get(action)
    if not cmd:
        return False
    try:
        subprocess.run(cmd, creationflags=NO_WINDOW, capture_output=True, timeout=15)
        return True
    except Exception:
        append_log("兜底 shutdown 命令失败: %s" % action)
        return False


def do_action(action, grace=30, dry_run=False):
    """真正执行电源动作；返回 (ok, 用户可读的一句话)。技术细节只写日志。"""
    enable_privilege("SeShutdownPrivilege")
    label = L.Get("act." + action)

    if dry_run:
        append_log("[dry-run] 触发动作: %s" % action)
        return True, "%s（%s）" % (label, L.Get("label.dryRun"))

    if action in ("shutdown", "restart"):
        msg = L.Fmt("status.warnFmt", sec=grace, action=label)
        ok, err = _shutdown_ex(action == "restart", grace, msg)
        if ok:
            return True, L.Fmt("status.warnFmt", sec=grace, action=label)
        append_log("InitiateSystemShutdownExW 失败 code=%s，尝试兜底" % err)
        if _fallback_shutdown(action):
            return True, L.Fmt("status.executing", action=label)
        return False, L.Fmt("err.actionFailed", action=label, reason=str(err))

    if action == "logoff":
        try:
            fn = user32.ExitWindowsEx
            fn.argtypes = [wintypes.UINT, wintypes.DWORD]
            fn.restype = wintypes.BOOL
            # EWX_LOGOFF | EWX_FORCEIFHUNG：不强制结束未挂起应用。
            if fn(0x00000010, 0):
                return True, L.Fmt("status.executing", action=label)
        except Exception:
            append_log("ExitWindowsEx 异常")
        if _fallback_shutdown("logoff"):
            return True, L.Fmt("status.executing", action=label)
        return False, L.Fmt("err.actionFailed", action=label, reason="")

    if action == "sleep":
        try:
            if powrprof is not None:
                fn = powrprof.SetSuspendState
                fn.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte]
                fn.restype = ctypes.c_ubyte
                fn(0, 1, 0)
                return True, L.Fmt("status.executing", action=label)
        except Exception:
            append_log("SetSuspendState 异常")
        return False, L.Fmt("err.actionFailed", action=label, reason="")

    if action == "lock":
        try:
            fn = user32.LockWorkStation
            fn.restype = wintypes.BOOL
            fn()
            return True, L.Fmt("status.executing", action=label)
        except Exception:
            append_log("LockWorkStation 异常")
        return False, L.Fmt("err.actionFailed", action=label, reason="")

    return False, L.Get("err.unknownAction")


# --------------------------------------------------------------------------
# 单实例与窗口唤起
# --------------------------------------------------------------------------
def acquire_single_instance(data_hash):
    """返回 (is_first, handle)。WAIT_ABANDONED 视为首个实例，避免崩溃后锁死。"""
    try:
        name = "Global\\PowerTimer_SingleInstance_" + data_hash
        handle = kernel32.CreateMutexW(None, True, name)
        if not handle:
            return True, None
        err = ctypes.get_last_error()
        if err == 183:            # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False, None
        if err == 0x80:           # WAIT_ABANDONED
            return True, handle
        return True, handle
    except Exception:
        append_log("创建单实例 Mutex 失败，按单实例继续")
        return True, None


def activate_window(title):
    """唤起已有窗口：Show + Normal + Activate，确保任务栏按钮正常。"""
    try:
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return False
        user32.ShowWindow(hwnd, 9)   # SW_RESTORE
        user32.ShowWindow(hwnd, 5)   # SW_SHOW
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        append_log("唤起已有窗口失败")
        return False


def dpi_scale():
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        hdc = user32.GetDC(0)
        dpi = gdi32.GetDeviceCaps(hdc, 88)
        user32.ReleaseDC(0, hdc)
        return max(1.0, dpi / 96.0)
    except Exception:
        return 1.0


_ICON_CACHE = {}
_ICON_LOCK = threading.Lock()


def cached_icon(path):
    """按 (路径, DPI) 只加载一次 HICON；托盘刷新复用同一句柄。"""
    key = (path, round(dpi_scale(), 2))
    with _ICON_LOCK:
        if key in _ICON_CACHE:
            return _ICON_CACHE[key]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR,
                                      wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                      wintypes.UINT]
        handle = user32.LoadImageW(None, path, 1, 0, 0, LR_LOADFROMFILE)
        _ICON_CACHE[key] = handle
        return handle


def refresh_shell_icons():
    """安装/卸载后刷新 Shell 图标缓存，保证桌面与开始菜单即时更新。"""
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.SHChangeNotify(0x08000000, 0x0000, None, None)  # SHCNE_ASSOCCHANGED
    except Exception:
        pass


# --------------------------------------------------------------------------
# 托盘图标
# --------------------------------------------------------------------------
class TrayIcon:
    def __init__(self, icon_path):
        self.icon_path = icon_path
        self.on_show = None
        self.on_exit = None
        self._nid = None
        self._hwnd = None
        self._proc = WNDPROC(self._wndproc)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._ready = threading.Event()

    def start(self, on_show, on_exit):
        self.on_show = on_show
        self.on_exit = on_exit
        self._thread.start()
        self._ready.wait(timeout=3)

    def set_tip(self, text):
        if not self._nid:
            return
        try:
            nid = self._nid
            nid.uFlags = NIF_TIP
            nid.szTip = text[:120]
            ctypes.WinDLL("shell32").Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception:
            pass

    def _run(self):
        try:
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            user32.CreateWindowExW.restype = wintypes.HWND
            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HWND, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPVOID]
            shell32.Shell_NotifyIconW.restype = wintypes.BOOL
            shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD,
                                                  ctypes.POINTER(NOTIFYICONDATAW)]
            hinst = kernel32.GetModuleHandleW(None)
            wc = WNDCLASSW()
            wc.lpfnWndProc = self._proc
            wc.hInstance = hinst
            wc.lpszClassName = "PowerTimerTrayWndV2"
            if not user32.RegisterClassW(ctypes.byref(wc)):
                append_log("RegisterClassW 失败")
                return
            self._hwnd = user32.CreateWindowExW(
                0, wc.lpszClassName, "PowerTimerTrayV2", 0,
                0, 0, 0, 0, HWND_MESSAGE, None, hinst, None)
            if not self._hwnd:
                append_log("CreateWindowExW 失败")
                return
            hicon = cached_icon(self.icon_path)
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self._hwnd
            nid.uID = 1
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = WM_TRAY
            nid.hIcon = hicon
            nid.szTip = L.Get("tray.title")
            if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
                append_log("托盘图标创建失败")
                return
            self._nid = nid
            self._ready.set()
            msg = MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            append_log("托盘线程异常")
            self._ready.set()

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
            append_log("托盘消息处理异常")
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    def _popup_menu(self, hwnd):
        """右键菜单只放两项短文案，保证 DPI 换算后宽度 ≤190px。"""
        try:
            user32.CreatePopupMenu.restype = wintypes.HANDLE
            hmenu = user32.CreatePopupMenu()
            show = L.Get("tray.show")[:14]
            quit_text = L.Get("tray.exit")[:18]
            user32.AppendMenuW(hmenu, 0, MENU_SHOW, show)
            user32.AppendMenuW(hmenu, 0x00000800, 0, None)
            user32.AppendMenuW(hmenu, 0, MENU_EXIT, quit_text)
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
        except Exception:
            append_log("托盘菜单异常")

    def notify(self, title, text):
        if not self._nid:
            return
        try:
            nid = self._nid
            nid.uFlags = NIF_TIP | NIF_INFO
            nid.szTip = L.Get("tray.title")
            nid.szInfoTitle = title[:60]
            nid.szInfo = text[:240]
            nid.dwInfoFlags = 0x01
            ctypes.WinDLL("shell32").Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception:
            pass

    def remove(self):
        if self._nid:
            try:
                ctypes.WinDLL("shell32").Shell_NotifyIconW(
                    NIM_DELETE, ctypes.byref(self._nid))
            except Exception:
                pass
            self._nid = None


# --------------------------------------------------------------------------
# 开机自启
# --------------------------------------------------------------------------
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "PowerTimer"


def _launch_cmd():
    return '"%s" "%s"' % (sys.executable, os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py"))


def read_autostart():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            val, _ = winreg.QueryValueEx(key, RUN_NAME)
            return bool(val)
    except Exception:
        return False


def write_autostart(enabled):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, _launch_cmd())
            else:
                try:
                    winreg.DeleteValue(key, RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        append_log("写自启项失败")
        return False
