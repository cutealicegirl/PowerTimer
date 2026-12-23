# -*- coding: utf-8 -*-
"""调度服务（静态服务类 + 事件驱动）。

设计原因：
1. 快速轮询 + 滞回去抖 + 锁屏/关机前二次复核，兼顾「到点准时」与「防误触发」；
   历史曾因轮询重叠导致同一个计划在不同线程里触发两次。
2. 窗口可见时 1 秒刷新、隐藏或最小化时 4 秒降频，常开追加日志流不重复打开文件句柄。
3. 状态变化通过 SettingsSignature 去重，只有界面实质变化才广播重建；
   倒计时数字由前端按本地时钟平滑推进，避免每秒全表重绘。
"""

import threading
import time
from datetime import datetime, timedelta

from . import win32api
from .config import LOG_PATH, append_log, new_id, next_ts, read_log_lines
from .localization import L
from .theme import solid_tokens

VISIBLE_INTERVAL = 0.5
HIDDEN_INTERVAL = 2.0
FIRE_DEBOUNCE = 5.0


class Scheduler:
    cfg = None
    dry_run = False
    _running = False
    _stop_event = threading.Event()
    _thread = None
    _last_fire = {}
    _notice = None
    _os_deadline = 0.0
    _os_action = None
    _visible = True
    _poll_count = 0
    _last_refresh_ts = time.time()
    _lock = threading.RLock()

    @classmethod
    def start(cls, cfg, dry_run=False):
        if cls._running:
            return
        cls.cfg = cfg
        cls.dry_run = dry_run
        cls._running = True
        cls._stop_event.clear()
        cls._thread = threading.Thread(target=cls._loop, daemon=True, name="PowerTimerScheduler")
        cls._thread.start()

    @classmethod
    def stop(cls):
        cls._running = False
        cls._stop_event.set()

    @classmethod
    def set_visible(cls, visible):
        cls._visible = bool(visible)

    @classmethod
    def _wait(cls):
        interval = VISIBLE_INTERVAL if cls._visible else HIDDEN_INTERVAL
        cls._stop_event.wait(interval)

    # ---------------- 调度循环 ----------------
    @classmethod
    def _loop(cls):
        while cls._running:
            try:
                cls._tick()
            except Exception:
                append_log("调度循环异常")
            cls._wait()

    @classmethod
    def _tick(cls):
        now = time.time()
        due = []
        cfg = cls.cfg
        with cfg.lock, cls._lock:
            cls._poll_count += 1
            cls._last_refresh_ts = now
            for t in list(cfg.tasks):
                ts = next_ts(t, datetime.fromtimestamp(now))
                if ts > now:
                    continue
                key = t["id"]
                # 滞回区：5 秒内同一任务不重复触发，防止时钟抖动与重叠轮询。
                if now - cls._last_fire.get(key, 0) < FIRE_DEBOUNCE:
                    continue
                cls._last_fire[key] = now
                due.append(t)
            for t in due:
                if t["kind"] == "once":
                    cfg.tasks = [x for x in cfg.tasks if x["id"] != t["id"]]
            if due:
                cfg.save()
            if cls._os_deadline and now > cls._os_deadline + 5:
                cls._os_deadline = 0.0
                cls._os_action = None
        for t in due:
            cls._fire(t)

    @classmethod
    def _fire(cls, task):
        """锁屏/关机前二次复核：确认任务仍有效且系统倒计时未重复发起。"""
        action = task["action"]
        label = L.Get("act." + action)
        with cls.cfg.lock, cls._lock:
            if action in ("shutdown", "restart") and cls._os_deadline > time.time():
                append_log("系统倒计时仍在，跳过重复执行: %s" % action)
                return
            if task["kind"] == "once":
                still = any(x["id"] == task["id"] for x in cls.cfg.tasks)
                if still:
                    return
        append_log("执行计划任务: %s %s" % (task["id"], action))
        try:
            ok, msg = win32api.do_action(action, cls.cfg.settings["grace"], cls.dry_run)
        except Exception:
            ok, msg = False, L.Fmt("err.actionFailed", action=label, reason="")
            append_log("执行动作异常: %s" % action)
        if ok and action in ("shutdown", "restart") and not cls.dry_run:
            with cls._lock:
                cls._os_deadline = time.time() + cls.cfg.settings["grace"]
                cls._os_action = action
        with cls._lock:
            cls._notice = {
                "text": msg,
                "kind": "ok" if ok else "err",
                "ts": time.time(),
            }
        cls.cfg.emit("state", {"reason": "fire", "ok": ok})

    # ---------------- 对外操作 ----------------
    @classmethod
    def add_relative(cls, action, seconds):
        try:
            seconds = int(seconds)
        except Exception:
            return False, L.Get("err.badTime")
        if action not in ("shutdown", "restart", "logoff", "sleep", "lock"):
            return False, L.Get("err.unknownAction")
        if seconds < 10:
            return False, L.Get("err.minSeconds")
        if seconds > 30 * 86400:
            return False, L.Get("err.maxSeconds")
        now = time.time()
        task = {"id": new_id(), "action": action, "kind": "once",
                "target": now + seconds, "created": now}
        with cls.cfg.lock:
            cls.cfg.tasks.append(task)
            cls.cfg.save()
        cls.cfg.emit("state", {"reason": "add"})
        return True, L.Fmt("msg.addedRelative", when=cls._fmt_when(task["target"]),
                           action=L.Get("act." + action))

    @classmethod
    def add_at(cls, action, hhmm, repeat):
        if action not in ("shutdown", "restart", "logoff", "sleep", "lock"):
            return False, L.Get("err.unknownAction")
        try:
            h, m = (int(x) for x in str(hhmm).split(":"))
            assert 0 <= h <= 23 and 0 <= m <= 59
        except Exception:
            return False, L.Get("err.badTime")
        if repeat not in ("once", "daily", "workday"):
            return False, L.Get("err.badRepeat")
        task = {"id": new_id(), "action": action, "created": time.time()}
        if repeat == "once":
            now = datetime.now()
            cand = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if cand <= now:
                cand += timedelta(days=1)
            task["kind"] = "once"
            task["target"] = cand.timestamp()
        else:
            task["kind"] = repeat
            task["time"] = "%02d:%02d" % (h, m)
            task["days"] = list(range(7)) if repeat == "daily" else list(range(5))
        with cls.cfg.lock:
            cls.cfg.tasks.append(task)
            cls.cfg.save()
        cls.cfg.emit("state", {"reason": "add"})
        return True, L.Fmt("msg.addedAt", action=L.Get("act." + action),
                           when=cls._fmt_when(next_ts(task)))

    @classmethod
    def cancel(cls, task_id):
        with cls.cfg.lock:
            n = len(cls.cfg.tasks)
            cls.cfg.tasks = [t for t in cls.cfg.tasks if t["id"] != task_id]
            cls.cfg.save()
            if len(cls.cfg.tasks) == n:
                return False, L.Get("err.taskMissing")
        cls.cfg.emit("state", {"reason": "cancel"})
        return True, L.Get("tasks.removed")

    @classmethod
    def cancel_all(cls):
        with cls.cfg.lock:
            n = len(cls.cfg.tasks)
            cls.cfg.tasks = []
            cls.cfg.save()
            with cls._lock:
                was_pending = bool(cls._os_deadline)
                cls._os_deadline = 0.0
                cls._os_action = None
        if was_pending:
            win32api.abort_shutdown()
        cls.cfg.emit("state", {"reason": "cancel_all"})
        return True, (L.Fmt("tasks.removedAll", count=n) if n
                      else L.Get("tasks.noneToRemove"))

    @classmethod
    def abort_os_shutdown(cls):
        ok = win32api.abort_shutdown()
        with cls._lock:
            cls._os_deadline = 0.0
            cls._os_action = None
        cls.cfg.emit("state", {"reason": "abort"})
        return ok, (L.Get("msg.aborted") if ok else L.Get("msg.abortFailed"))

    # ---------------- 稳定推断与状态快照 ----------------
    @staticmethod
    def infer_type(task, when_ts=None):
        """根据类别、时刻与时长稳定推断用途，不确定时也给出最可能的猜测。"""
        action = L.Get("act." + task["action"])
        if task["kind"] == "once":
            created = task.get("created")
            if created and task["target"] - created <= 30 * 86400:
                sec = int(task["target"] - created)
                if sec <= 5 * 60:
                    return L.Get("rel.guessShort")
                if sec <= 20 * 60:
                    return L.Get("rel.guessBreak")
                if sec <= 45 * 60:
                    return L.Get("rel.guessNap")
                if sec <= 90 * 60:
                    return L.Get("rel.guessFocus")
                return L.Get("rel.guessLong")
            hour = datetime.fromtimestamp(when_ts or task["target"]).hour
            if hour >= 21 or hour < 5:
                return L.Fmt("abs.guessNight", action=action)
            return L.Fmt("abs.guessOnce", action=action)
        if task["kind"] == "workday":
            return L.Fmt("abs.guessWorkday", action=action)
        hour = int(str(task.get("time", "00:00")).split(":")[0])
        if hour >= 21 or hour < 5:
            return L.Fmt("abs.guessNight", action=action)
        return L.Fmt("abs.guessDaily", action=action)

    @staticmethod
    def _fmt_when(ts, now=None):
        now = now or datetime.now()
        dt = datetime.fromtimestamp(ts)
        days = (dt.date() - now.date()).days
        hm = dt.strftime("%H:%M")
        if days == 0:
            return L.Fmt("label.today") + " " + hm
        if days == 1:
            return L.Fmt("label.tomorrow") + " " + hm
        return "%d/%d %s" % (dt.month, dt.day, hm)

    @classmethod
    def snapshot(cls):
        now = time.time()
        cfg = cls.cfg
        with cfg.lock, cls._lock:
            tasks = sorted(cfg.tasks, key=lambda t: next_ts(t, datetime.fromtimestamp(now)))
            out = []
            for t in tasks:
                ts = next_ts(t, datetime.fromtimestamp(now))
                out.append({
                    "id": t["id"],
                    "action": t["action"],
                    "label": L.Get("act." + t["action"]),
                    "kind": L.Get("repeat." + t["kind"]),
                    "kindKey": t["kind"],
                    "when": cls._fmt_when(ts) if t["kind"] == "once"
                            else (L.Get("repeat." + t["kind"]) + " " + t["time"]),
                    "ts": ts,
                    "remain": max(0, int(round(ts - now))),
                    "guess": cls.infer_type(t, ts),
                })
            notice = dict(cls._notice) if cls._notice else None
            os_abort_in = max(0, int(cls._os_deadline - now)) if cls._os_deadline else 0
            os_action = L.Get("act." + cls._os_action) if cls._os_action else ""
            settings = dict(cfg.settings)
            autostart = cfg.autostart
            poll_count = cls._poll_count
            last_refresh = cls._last_refresh_ts
        checklist = []
        if not tasks:
            checklist.append({"key": "task", "text": L.Get("status.checklistTask"),
                              "tone": "amber", "view": "countdown",
                              "cta": L.Get("status.gotoCountdown")})
        if not autostart:
            checklist.append({"key": "autostart", "text": L.Get("status.checklistAutostart"),
                              "tone": "amber", "view": "run",
                              "cta": L.Get("status.gotoRun")})
        if not checklist:
            checklist.append({"key": "done", "text": L.Get("status.checklistDone"),
                              "tone": "green", "view": "status", "cta": ""})
        snap = {
            "ok": True,
            "now": now,
            "tasks": out,
            "autostart": autostart,
            "osAbortIn": os_abort_in,
            "osAction": os_action,
            "notice": notice,
            "checklist": checklist,
            "lastRefreshTs": last_refresh,
            "lastRefreshText": datetime.fromtimestamp(last_refresh).strftime("%H:%M:%S"),
            "pollCount": poll_count,
            "dryRun": cls.dry_run,
            "language": L.language,
            "settings": settings,
            "theme": solid_tokens(settings.get("ink", "#171A22")),
            "logLines": read_log_lines(60),
            "logPath": LOG_PATH,
        }
        snap["signature"] = cfg.signature(snap)
        return snap
