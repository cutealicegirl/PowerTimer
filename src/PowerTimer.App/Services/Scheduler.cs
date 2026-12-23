using PowerTimer.Models;

namespace PowerTimer.Services;

/// <summary>
/// 静态调度服务 + 事件驱动：只维护配置与计划状态，状态签名变化才通知界面重建。
/// 之所以做执行前二次复核与连续确认：防止系统时钟抖动或轮询重叠造成误触发或重复执行。
/// </summary>
public static class Scheduler
{
    private static AppConfig _cfg = null!;
    private static Logger _log = null!;
    private static CancellationTokenSource? _cts;
    private static string _signature = "";
    private static bool _dryRun;
    private static bool _visible = true;
    private static readonly HashSet<string> _pendingConfirm = new();

    public static event Action? Changed;

    public static bool Visible
    {
        get => _visible;
        set { _visible = value; }
    }

    public static void Start(AppConfig cfg, Logger log, bool dryRun = false)
    {
        _cfg = cfg;
        _log = log;
        _dryRun = dryRun;
        _signature = cfg.SettingsSignature();
        _cts?.Cancel();
        _cts = new CancellationTokenSource();
        _ = Task.Run(() => Loop(_cts.Token));
    }

    public static void Stop()
    {
        try { _cts?.Cancel(); } catch { }
        _cts = null;
    }

    private static async Task Loop(CancellationToken ct)
    {
        while (!ct.IsCancellationRequested)
        {
            try { Tick(); } catch (Exception ex) { _log.Debug("轮询异常：" + ex.Message); }
            try { await Task.Delay(_visible ? 1000 : 3000, ct); } catch { break; }
        }
    }

    private static void EmitIfChanged()
    {
        var sig = _cfg.SettingsSignature();
        if (sig == _signature) return;
        _signature = sig;
        try { Changed?.Invoke(); } catch { }
    }

    public static void NotifyUi()
    {
        _cfg.LastRefreshText = DateTime.Now.ToString("HH:mm:ss");
        EmitIfChanged();
    }

    private static void Tick()
    {
        _cfg.PollCount++;
        var now = DateTime.Now;
        foreach (var task in _cfg.Tasks.ToList())
        {
            var due = NextOccurrence(task, now);
            if (due == null) continue;
            if ((due.Value - now).TotalSeconds > 0.5) continue;
            // 执行前二次复核：首次到点先登记，下一轮仍存在且已到期才真正执行，避免时钟抖动。
            if (_pendingConfirm.Add(task.Id))
            {
                _log.Debug("到点二次复核：" + task.Id);
                continue;
            }
            _pendingConfirm.Remove(task.Id);
            _cfg.Tasks.Remove(task);
            var action = task.Action;
            var grace = task.GraceSeconds > 0 ? task.GraceSeconds : _cfg.GraceSeconds;
            _cfg.Save();
            if (_dryRun)
            {
                _cfg.NoticeText = L.Fmt("status.dryRun", ("action", L.Get("act." + action)));
                _cfg.NoticeTone = "info";
                _log.Info("演练触发：" + action);
            }
            else
            {
                var r = PowerService.Run(action, grace, L.Get("app.brand"));
                _cfg.NoticeText = r.Ok
                    ? L.Fmt("status.executed", ("action", L.Get("act." + action)))
                    : L.Fmt("status.failed", ("action", L.Get("act." + action)));
                _cfg.NoticeTone = r.Ok ? "ok" : "error";
                _log.Write("执行 " + action + (r.Ok ? " 成功" : " 失败：" + r.Message), r.Ok ? "INFO" : "ERROR");
            }
            _cfg.NoticeTicks = DateTime.Now.Ticks;
        }
        EmitIfChanged();
    }

    /// <summary>按任务重复规则算出距今最近一次触发时刻；一次性任务过期即返回过去时刻。</summary>
    public static DateTime? NextOccurrence(PowerTask task, DateTime now)
    {
        if (task.Kind == "once")
            return new DateTime(task.TargetTicks, DateTimeKind.Local);
        var candidate = new DateTime(now.Year, now.Month, now.Day, task.Hour, task.Minute, 0);
        for (int i = 0; i < 8; i++)
        {
            bool match = task.Kind switch
            {
                "daily" => true,
                "workday" => candidate.DayOfWeek is not (DayOfWeek.Saturday or DayOfWeek.Sunday),
                "weekend" => candidate.DayOfWeek is DayOfWeek.Saturday or DayOfWeek.Sunday,
                "weekly" => candidate.DayOfWeek == DayOfWeek.Monday,
                _ => true
            };
            if (match && candidate >= now.AddSeconds(-1)) return candidate;
            candidate = candidate.AddDays(1);
        }
        return candidate;
    }

    public static (bool Ok, string Message) AddRelative(string action, int minutes)
    {
        if (minutes < 1 || minutes > 60 * 24 * 30) return (false, L.Get("err.invalidMinutes"));
        _cfg.Tasks.Add(new PowerTask
        {
            Action = action, Kind = "once",
            TargetTicks = DateTime.Now.AddMinutes(minutes).Ticks
        });
        _cfg.Save();
        EmitIfChanged();
        return (true, L.Get("msg.added"));
    }

    public static (bool Ok, string Message) AddAt(string action, string hhmm, string kind)
    {
        if (!TimeSpan.TryParse(hhmm, out var ts)) return (false, L.Get("err.invalidTime"));
        _cfg.Tasks.Add(new PowerTask
        {
            Action = action, Kind = kind, Hour = ts.Hours, Minute = ts.Minutes
        });
        _cfg.Save();
        EmitIfChanged();
        return (true, L.Get("msg.added"));
    }

    public static (bool Ok, string Message) Cancel(string id)
    {
        var count = _cfg.Tasks.RemoveAll(t => t.Id == id);
        _pendingConfirm.Remove(id);
        _cfg.Save();
        EmitIfChanged();
        return (count > 0, L.Get(count > 0 ? "msg.cancelled" : "err.notFound"));
    }

    public static (bool Ok, string Message) CancelAll()
    {
        _cfg.Tasks.Clear();
        _pendingConfirm.Clear();
        _cfg.Save();
        EmitIfChanged();
        return (true, L.Get("msg.cancelledAll"));
    }

    public static (bool Ok, string Message) AbortShutdown()
    {
        var ok = PowerService.AbortShutdown();
        return (ok, L.Get(ok ? "msg.aborted" : "err.abortFailed"));
    }

    public static List<(string Text, string Tone, string Target)> Checklist()
    {
        var list = new List<(string, string, string)>();
        if (!_cfg.Enabled)
            list.Add((L.Get("todo.disabled"), "amber", "run"));
        if (!_cfg.Autostart)
            list.Add((L.Get("todo.autostart"), "amber", "run"));
        if (_cfg.Tasks.Count == 0)
            list.Add((L.Get("todo.noTask"), "info", "countdown"));
        return list;
    }

    public static (PowerTask? Task, DateTime? When) NextTask()
    {
        var now = DateTime.Now;
        PowerTask? best = null;
        DateTime? when = null;
        foreach (var t in _cfg.Tasks)
        {
            var d = NextOccurrence(t, now);
            if (d != null && (when == null || d < when)) { best = t; when = d; }
        }
        return (best, when);
    }
}
