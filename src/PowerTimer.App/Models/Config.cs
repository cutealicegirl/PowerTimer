using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace PowerTimer.Models;

/// <summary>单条电源计划：既支持相对倒计时，也支持按时刻重复。</summary>
public sealed class PowerTask
{
    public string Id { get; set; } = Guid.NewGuid().ToString("N")[..10];
    public string Action { get; set; } = "shutdown";
    public string Kind { get; set; } = "once";
    public long TargetTicks { get; set; }
    public int Hour { get; set; } = 23;
    public int Minute { get; set; } = 0;
    public long CreatedTicks { get; set; } = DateTime.Now.Ticks;
    public int GraceSeconds { get; set; } = 30;
}

/// <summary>
/// 共享配置。之所以用 #if POWERTIMER_APP 隔离 WPF 类型：延续 BtUnlock 的规范，
/// 保证配置模型将来若被非 UI 的后台组件复用时不会把 PresentationCore 带进进程。
/// </summary>
public sealed class AppConfig
{
    public static string DataDir =>
        Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData) + "\\PowerTimer";

    public static string ConfigPath => Path.Combine(DataDir, "config.json");
    public static string LogPath => Path.Combine(DataDir, "PowerTimer.log");

    public string Language { get; set; } = "zh";
    public string BackgroundMode { get; set; } = "solid";
    public string BackgroundColor { get; set; } = "#F7F9FC";
    public string WallpaperPath { get; set; } = "";
    public double WallpaperOpacity { get; set; } = 0.35;
    public double Scrim { get; set; } = 0.12;
    public string Ink { get; set; } = "#171A22";
    public int GraceSeconds { get; set; } = 30;
    public bool Enabled { get; set; } = true;
    public bool Autostart { get; set; }
    public List<PowerTask> Tasks { get; set; } = new();

    [JsonIgnore]
    public int PollCount { get; set; }

    [JsonIgnore]
    public string LastRefreshText { get; set; } = "";

    [JsonIgnore]
    public string NoticeText { get; set; } = "";

    [JsonIgnore]
    public string NoticeTone { get; set; } = "ok";

    [JsonIgnore]
    public long NoticeTicks { get; set; }

    /// <summary>
    /// 签名去重：只纳入影响界面重建的字段，刻意忽略 PollCount 等统计字段，
    /// 避免每秒轮询让整个列表无条件重绘（历史上曾因此造成明显的界面卡顿）。
    /// </summary>
    public string SettingsSignature()
    {
        var parts = new List<string>
        {
            Language, BackgroundMode, BackgroundColor, WallpaperPath,
            WallpaperOpacity.ToString("0.000"), Scrim.ToString("0.000"), Ink,
            GraceSeconds.ToString(), Enabled.ToString(), Autostart.ToString(),
            NoticeText, NoticeTone
        };
        foreach (var t in Tasks)
            parts.Add(string.Join("|", t.Id, t.Action, t.Kind, t.TargetTicks,
                t.Hour, t.Minute, t.GraceSeconds));
        return string.Join(";", parts);
    }

    public static AppConfig Load()
    {
        var cfg = new AppConfig();
        try
        {
            Directory.CreateDirectory(DataDir);
            MigrateLegacy();
            if (File.Exists(ConfigPath))
            {
                var json = File.ReadAllText(ConfigPath, Encoding.UTF8);
                var loaded = JsonSerializer.Deserialize<AppConfig>(json);
                if (loaded != null) cfg = loaded;
            }
            // 校验旧配置中的非法颜色，避免历史上残留的洋红字色污染整套浅色主题。
            if (!System.Text.RegularExpressions.Regex.IsMatch(cfg.BackgroundColor ?? "", "^#[0-9a-fA-F]{6}$"))
                cfg.BackgroundColor = "#F7F9FC";
            if (!System.Text.RegularExpressions.Regex.IsMatch(cfg.Ink ?? "", "^#[0-9a-fA-F]{6}$"))
                cfg.Ink = "#171A22";
            cfg.Tasks ??= new List<PowerTask>();
            cfg.WallpaperPath ??= "";
            cfg.Language = cfg.Language switch { "en" => "en", "ja" => "ja", _ => "zh" };
        }
        catch { }
        return cfg;
    }

    public void Save()
    {
        try
        {
            Directory.CreateDirectory(DataDir);
            var tmp = ConfigPath + ".tmp";
            File.WriteAllText(tmp, JsonSerializer.Serialize(this, new JsonSerializerOptions
            {
                WriteIndented = true,
                DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull
            }), new UTF8Encoding(false));
            // 先写 .tmp 再 Move 覆盖，避免关机或断电打断时留下半截 JSON。
            File.Move(tmp, ConfigPath, true);
        }
        catch { }
    }

    /// <summary>把 Python 版留在程序目录的 config.json 与壁纸迁到 %ProgramData%，只迁一次。</summary>
    private static void MigrateLegacy()
    {
        try
        {
            var legacyDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Programs", "PowerTimer");
            var legacyCfg = Path.Combine(legacyDir, "config.json");
            if (File.Exists(legacyCfg) && !File.Exists(ConfigPath))
            {
                File.Copy(legacyCfg, ConfigPath, true);
                foreach (var file in Directory.EnumerateFiles(legacyDir, "wallpaper.*"))
                {
                    var ext = Path.GetExtension(file).ToLowerInvariant();
                    if (ext is ".png" or ".jpg" or ".jpeg" or ".bmp" or ".webp")
                    {
                        var dst = Path.Combine(DataDir, Path.GetFileName(file));
                        if (!File.Exists(dst)) File.Copy(file, dst, true);
                    }
                }
            }
            // 兼容旧版数据目录中的 config.json（与 WPF 版字段基本同构）。
            var oldCfg = Path.Combine(DataDir, "config.json");
            if (File.Exists(oldCfg) && new FileInfo(oldCfg).Length > 0)
                return;
        }
        catch { }
    }

    public static string DataDirHash() => Convert.ToHexString(
        SHA256.HashData(Encoding.UTF8.GetBytes(DataDir)))[..12];
}
