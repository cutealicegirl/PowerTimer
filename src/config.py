# -*- coding: utf-8 -*-
"""配置与状态签名（共享层，禁止引入任何 UI 依赖）。

设计原因：
1. 旧版把 config.json 直接写在程序目录，卸载或重装时容易连带丢失；
   现迁移到 %ProgramData%\\PowerTimer，并给 LocalSystem、Administrators、
   当前用户与活动控制台会话用户 SID 授权，避免不同上下文互相锁死文件。
2. 写文件一律先落 .tmp 再 os.replace：历史曾出现进程在写一半时被关机打断，
   配置文件变成半截 JSON 导致下次启动全部计划丢失。
3. SettingsSignature 只保留影响界面的字段，忽略统计字段（刷新次数、通知时间等），
   让轮询不会因为无关数字变化而重绘整张列表。
"""

import ctypes
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from ctypes import wintypes
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ACTIONS = ("shutdown", "restart", "logoff", "sleep", "lock")
REPEATS = ("once", "daily", "workday")
LANGUAGES = ("zh", "en", "ja")

# 统计字段：仅用于内部节流/诊断，绝不能参与界面签名。
STAT_KEYS = frozenset(("lastFireTs", "noticeTs", "pollCount", "lastRefreshTs"))


def _data_dir():
    """优先 %ProgramData%\\PowerTimer；授权失败时退回程序目录保证可用。"""
    try:
        root = os.environ.get("PROGRAMDATA") or r"C:\ProgramData"
        path = os.path.join(root, "PowerTimer")
        os.makedirs(path, exist_ok=True)
        if _ensure_acl(path):
            return path
    except Exception:
        pass
    # 兜底：原程序目录，保证权限受限时软件仍可运行。
    return BASE


def _active_console_sid():
    """取活动控制台会话用户 SID；非控制台或权限不足时返回空串（静默降级）。"""
    if os.name != "nt":
        return ""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        session = kernel32.WTSGetActiveConsoleSessionId()
        if session == 0xFFFFFFFF:
            return ""
        ptr = ctypes.c_void_p()
        size = wintypes.DWORD()
        # WTSUserName = 2
        if not wtsapi32.WTSQuerySessionInformationW(
                wtsapi32.WTS_CURRENT_SERVER_HANDLE, session, 2,
                ctypes.byref(ptr), ctypes.byref(size)):
            return ""
        user = ctypes.wstring_at(ptr.value)
        wtsapi32.WTSFreeMemory(ptr)
        if not user:
            return ""
        cb = wintypes.DWORD(0)
        advapi32.LookupAccountNameW(None, user, None, ctypes.byref(cb),
                                    None, None, None)
        sid_buf = ctypes.create_string_buffer(cb.value)
        domain = ctypes.create_unicode_buffer(256)
        use = wintypes.DWORD()
        if not advapi32.LookupAccountNameW(None, user, sid_buf, ctypes.byref(cb),
                                           domain, 256, ctypes.byref(use)):
            return ""
        str_sid = ctypes.c_wchar_p()
        if not advapi32.ConvertSidToStringSidW(sid_buf, ctypes.byref(str_sid)):
            return ""
        result = str_sid.value
        kernel32.LocalFree(ctypes.cast(str_sid, ctypes.c_void_p))
        return result or ""
    except Exception:
        return ""


def _ensure_acl(path):
    """给多上下文补齐读写权限；icacls 失败不阻断启动（静默降级）。"""
    if os.name != "nt":
        return True
    try:
        # 当前用户与活动控制台会话 SID（避免 SYSTEM 收紧权限后客户端失联）。
        import subprocess

        grants = ["*S-1-5-18:(OI)(CI)F",        # LocalSystem
                  "*S-1-5-32-544:(OI)(CI)F",     # Administrators
                  "*S-1-5-32-545:(OI)(CI)M"]     # Users，覆盖活动控制台会话
        # 当前用户 SID 通过 whoami /user 获取，避免依赖交互式登录名。
        try:
            out = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"],
                                 capture_output=True, text=True, timeout=5)
            m = re.search(r"S-1-5-21-\d+-\d+-\d+-\d+", out.stdout or "")
            if m:
                grants.append("*%s:(OI)(CI)F" % m.group(0))
        except Exception:
            pass
        sid = _active_console_sid()
        if sid and sid not in " ".join(grants):
            grants.append("*%s:(OI)(CI)F" % sid)
        cmd = ["icacls", path]
        for g in grants:
            cmd += ["/grant", g]
        cmd += ["/T", "/C"]
        subprocess.run(cmd, creationflags=0x08000000,
                       capture_output=True, timeout=10)
        return True
    except Exception:
        return False


DATA_DIR = _data_dir()
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
LOG_PATH = os.path.join(DATA_DIR, "PowerTimer.log")


def atomic_write_json(path, obj):
    """先写同目录 .tmp 再原子替换，避免半截文件。"""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def atomic_write_bytes(path, data):
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def append_log(message):
    """常开追加日志流：不截断、不缓存，崩溃前最后一条也能留下。"""
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"), message))
    except Exception:
        pass


_LOG_CACHE = {"key": None, "lines": []}


def read_log_lines(limit=120):
    """读取末尾日志供界面按级别着色；按 mtime/size 缓存，避免每秒重复读盘。"""
    try:
        st = os.stat(LOG_PATH)
        key = (st.st_size, st.st_mtime_ns, limit)
        if _LOG_CACHE["key"] == key:
            return list(_LOG_CACHE["lines"])
        with open(LOG_PATH, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()[-limit:]
        _LOG_CACHE.update({"key": key, "lines": lines})
        return list(lines)
    except Exception:
        return []


def default_settings():
    return {
        "wallpaper": "",
        "scrim": 0.12,           # 旧版默认 0.30 遮罩过重，迁移为 0.12 清透默认。
        "ink": "#171A22",
        "wallpaperVersion": 0.0,
        "language": "zh",
        "grace": 30,
    }


class Config:
    """全进程唯一的配置与任务容器，带事件广播与签名去重。"""

    def __init__(self):
        self.lock = threading.RLock()
        self.tasks = []
        self.settings = default_settings()
        self.autostart = False
        self._listeners = {}
        self._signature = None
        self._migrate_legacy()
        self.load()

    # ---------------- 事件驱动 ----------------
    def subscribe(self, event, handler):
        with self.lock:
            self._listeners.setdefault(event, []).append(handler)

    def emit(self, event, payload=None):
        with self.lock:
            handlers = list(self._listeners.get(event, ()))
        for fn in handlers:
            try:
                fn(payload)
            except Exception:
                append_log("事件处理异常(%s): %s" % (event, type(fn).__name__))

    # ---------------- 迁移与读写 ----------------
    def _migrate_legacy(self):
        """把旧版程序目录里的配置与壁纸搬进统一数据目录，只做一次。"""
        legacy = os.path.join(BASE, "config.json")
        if not os.path.isfile(legacy):
            return
        try:
            if os.path.abspath(CONFIG_PATH) == os.path.abspath(legacy):
                return
            copied = False
            if not os.path.exists(CONFIG_PATH):
                shutil.copy2(legacy, CONFIG_PATH)
                copied = True
            for name in os.listdir(BASE):
                if name.startswith("wallpaper") and os.path.splitext(name)[1].lower() in (
                        ".png", ".jpg", ".jpeg", ".bmp", ".webp"):
                    dst = os.path.join(DATA_DIR, name)
                    if not os.path.exists(dst):
                        shutil.copy2(os.path.join(BASE, name), dst)
                        copied = True
            if copied:
                append_log("已从程序目录迁移旧配置到数据目录")
        except Exception:
            append_log("迁移旧配置失败，沿用原配置路径")

    def load(self):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.tasks = [t for t in data.get("tasks", []) if self.valid_task(t)]
            st = data.get("settings", {}) or {}
            d = default_settings()
            d.update({k: v for k, v in st.items() if k in d})
            try:
                d["scrim"] = max(0.0, min(0.62, float(d["scrim"])))
            except Exception:
                d["scrim"] = 0.12
            if abs(d["scrim"] - 0.30) < 0.001:
                d["scrim"] = 0.12
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(d["ink"] or "")):
                d["ink"] = "#171A22"
            # 旧版壁纸专用默认洋红会污染浅色主题全局正文，一次性迁移为默认墨色。
            if str(d["ink"]).lower() == "#9d174d":
                d["ink"] = "#171A22"
            if d["language"] not in LANGUAGES:
                d["language"] = "zh"
            try:
                d["grace"] = max(5, min(120, int(d["grace"])))
            except Exception:
                d["grace"] = 30
            if d["wallpaper"] and not os.path.isfile(self.wallpaper_path(d["wallpaper"])):
                d["wallpaper"] = ""
            self.settings = d
            self.autostart = bool(data.get("autostart", False))
        except FileNotFoundError:
            self.tasks = []
        except Exception:
            append_log("读取配置失败，已使用安全默认值")
            self.tasks = []
        # 清理已过期的一次性任务，避免重启后立刻触发历史计划。
        now = time.time()
        keep = [t for t in self.tasks
                if t["kind"] != "once" or t["target"] >= now - 5]
        if len(keep) != len(self.tasks):
            self.tasks = keep
            self.save()
        self.emit("loaded")

    def save(self):
        with self.lock:
            payload = {
                "tasks": self.tasks,
                "autostart": self.autostart,
                "settings": self.settings,
            }
            ok = atomic_write_json(CONFIG_PATH, payload)
        if not ok:
            append_log("保存配置失败")
        return ok

    @staticmethod
    def valid_task(t):
        return (isinstance(t, dict)
                and t.get("action") in ACTIONS
                and t.get("kind") in REPEATS
                and ("target" in t if t.get("kind") == "once" else "time" in t))

    def wallpaper_path(self, name=None):
        name = self.settings.get("wallpaper", "") if name is None else name
        if not name or os.path.basename(name) != name:
            return ""
        return os.path.join(DATA_DIR, name)

    def signature(self, snapshot):
        """SettingsSignature：忽略统计字段，只有界面实质变化才重建列表。"""
        core = {
            "tasks": [(t["id"], t["action"], t["kind"], t.get("target"),
                       t.get("time"), tuple(t.get("days") or ())) for t in snapshot["tasks"]],
            "autostart": snapshot["autostart"],
            "osAbortIn": bool(snapshot["osAbortIn"]),
            "osAction": snapshot["osAction"],
            "language": snapshot["settings"]["language"],
            "wallpaperVersion": snapshot["settings"]["wallpaperVersion"],
            "scrim": snapshot["settings"]["scrim"],
            "ink": snapshot["settings"]["ink"],
            "grace": snapshot["settings"]["grace"],
        }
        raw = json.dumps(core, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def new_id():
    return uuid.uuid4().hex[:8]


def next_ts(task, now=None):
    """计算下一次执行时间；now 使用本地时区，避免系统时间跳变误差。"""
    now = now or datetime.now()
    if task["kind"] == "once":
        return float(task["target"])
    try:
        h, m = (int(x) for x in str(task["time"]).split(":"))
    except Exception:
        return now.timestamp() + 86400
    days = set(task.get("days") or (range(7) if task["kind"] == "daily" else range(5)))
    for i in range(0, 9):
        d = now + timedelta(days=i)
        if d.weekday() not in days:
            continue
        cand = d.replace(hour=h, minute=m, second=0, microsecond=0)
        if cand > now + timedelta(seconds=1):
            return cand.timestamp()
    return now.timestamp() + 86400


def data_dir_hash():
    """按数据目录哈希隔离单实例 Mutex，避免同一机器上不同数据目录互相抢占。"""
    return hashlib.sha256(os.path.abspath(DATA_DIR).encode("utf-8")).hexdigest()[:12]
