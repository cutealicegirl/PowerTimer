using System.Text;
using PowerTimer.Models;

namespace PowerTimer.Services;

public sealed class LogEntry
{
    public string Time { get; set; } = "";
    public string Level { get; set; } = "INFO";
    public string Message { get; set; } = "";
}

/// <summary>常开追加日志流：只追加不截断，按 mtime/size 缓存读取，避免界面轮询反复读盘。</summary>
public sealed class Logger
{
    private readonly object _gate = new();
    private long _cachedSize = -1;
    private long _cachedTicks = -1;
    private List<LogEntry> _cache = new();
    public event Action<LogEntry>? EntryLogged;

    public void Write(string message, string level = "INFO")
    {
        try
        {
            Directory.CreateDirectory(AppConfig.DataDir);
            var line = "[" + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "] [" + level + "] " + message;
            lock (_gate)
            {
                File.AppendAllText(AppConfig.LogPath, line + Environment.NewLine, new UTF8Encoding(false));
                _cachedSize = -1;
            }
            try { EntryLogged?.Invoke(new LogEntry
            {
                Time = DateTime.Now.ToString("HH:mm:ss"),
                Level = level,
                Message = message
            }); } catch { }
        }
        catch { }
    }

    public void Info(string m) => Write(m, "INFO");
    public void Warn(string m) => Write(m, "WARN");
    public void Error(string m) => Write(m, "ERROR");
    public void Debug(string m) => Write(m, "DEBUG");

    public List<LogEntry> Tail(int limit = 120)
    {
        try
        {
            lock (_gate)
            {
                var info = new FileInfo(AppConfig.LogPath);
                if (!info.Exists) return new List<LogEntry>();
                if (_cachedSize == info.Length && _cachedTicks == info.LastWriteTimeUtc.Ticks)
                    return _cache.ToList();
                using var fs = new FileStream(AppConfig.LogPath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
                using var sr = new StreamReader(fs, Encoding.UTF8, true);
                var lines = new List<string>();
                while (!sr.EndOfStream)
                {
                    var line = sr.ReadLine();
                    if (!string.IsNullOrEmpty(line)) lines.Add(line);
                    if (lines.Count > limit) lines.RemoveAt(0);
                }
                _cache = lines.Select(Parse).ToList();
                _cachedSize = info.Length;
                _cachedTicks = info.LastWriteTimeUtc.Ticks;
                return _cache.ToList();
            }
        }
        catch { return new List<LogEntry>(); }
    }

    private static LogEntry Parse(string line)
    {
        var level = "INFO";
        var text = line;
        if (line.Contains("] [ERROR] ")) { level = "ERROR"; text = line.Split("] [ERROR] ", 2)[1]; }
        else if (line.Contains("] [WARN] ")) { level = "WARN"; text = line.Split("] [WARN] ", 2)[1]; }
        else if (line.Contains("] [DEBUG] ")) { level = "DEBUG"; text = line.Split("] [DEBUG] ", 2)[1]; }
        else if (line.Contains("] ")) { text = line.Split("] ", 2)[1]; }
        var time = line.StartsWith("[") && line.Length >= 20 ? line.Substring(1, 19) : "";
        return new LogEntry { Time = time, Level = level, Message = text };
    }
}
