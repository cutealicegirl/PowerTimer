using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using PowerTimer.Models;
using Brush = System.Windows.Media.Brush;
using Brushes = System.Windows.Media.Brushes;
using Color = System.Windows.Media.Color;

namespace PowerTimer.Services;

public sealed class WallpaperMetrics
{
    public double Mean { get; set; }
    public double LightRatio { get; set; }
    public double ContrastRisk { get; set; }
    public string Tone => ThemeService.Decide(this).Tone;
    public double Scrim => ThemeService.Decide(this).Scrim;
}

/// <summary>
/// 图片背景自适应对比度：按 48×48 采样亮度分布，以 Mean*0.72 + LightRatio*0.28 决策深浅文字方案。
/// 之所以不用单一平均亮度：大面积亮斑配深色主体的照片会让平均失真，加入 LightRatio 与 ContrastRisk 更稳。
/// 所有动态色只改 Application.Current.Resources 中的画刷，界面一律 DynamicResource 绑定，
/// 杜绝图片背景下仍用固定 StaticResource 深绿强调字导致不可读。
/// </summary>
public static class ThemeService
{
    public static WallpaperMetrics Measure(string path)
    {
        var m = new WallpaperMetrics();
        try
        {
            var img = new BitmapImage();
            img.BeginInit();
            img.UriSource = new Uri(path, UriKind.Absolute);
            img.DecodePixelWidth = 48;
            img.DecodePixelHeight = 48;
            img.CacheOption = BitmapCacheOption.OnLoad;
            img.EndInit();
            img.Freeze();

            var wb = new WriteableBitmap(img);
            int w = wb.PixelWidth, h = wb.PixelHeight;
            var pixels = new byte[w * h * 4];
            wb.CopyPixels(pixels, w * 4, 0);
            double sum = 0, sumSq = 0, light = 0;
            int n = w * h;
            for (int i = 0; i < pixels.Length; i += 4)
            {
                double lum = (0.2126 * pixels[i + 2] + 0.7152 * pixels[i + 1] + 0.0722 * pixels[i]) / 255.0;
                sum += lum;
                sumSq += lum * lum;
                if (lum > 0.60) light++;
            }
            m.Mean = sum / n;
            m.LightRatio = light / n;
            m.ContrastRisk = Math.Sqrt(Math.Max(0, sumSq / n - m.Mean * m.Mean));
        }
        catch { m.Mean = 0.5; m.LightRatio = 0.5; }
        return m;
    }

    public static (string Tone, double Scrim, double UserScrim) Decide(WallpaperMetrics m, double requested = 0.12)
    {
        double score = m.Mean * 0.72 + m.LightRatio * 0.28;
        bool isDark = score < 0.50;
        // 深色图叠加 32%–62% 自适应暗层，高对比风险时加深；浅色图用轻度白层。
        double scrim = isDark
            ? Math.Min(0.62, Math.Max(0.32, 0.32 + (0.50 - score) * 0.60 + m.ContrastRisk * 0.15))
            : Math.Min(0.22, Math.Max(0.06, 0.06 + (1 - score) * 0.25));
        return (isDark ? "dark" : "light", scrim, requested);
    }

    public static void Apply(AppConfig cfg, out System.Windows.Media.Brush contrastBrush, out System.Windows.Media.Brush glowBrush)
    {
        var res = System.Windows.Application.Current.Resources;
        bool imageMode = cfg.BackgroundMode == "image" && !string.IsNullOrEmpty(cfg.WallpaperPath)
                         && File.Exists(cfg.WallpaperPath);
        if (!imageMode)
        {
            Set(res, "Bg", cfg.BackgroundColor);
            Set(res, "SidebarBg", "#FFFFFF");
            Set(res, "SideChipBg", "#F1F5F9");
            Set(res, "SideText", "#334155");
            Set(res, "SideTextSub", "#94A3B8");
            Set(res, "SideTipSub", "#64748B");
            Set(res, "SideTipAccent", "#059669");
            Set(res, "Card", "#FFFFFF");
            Set(res, "Border", "#E9EDF3");
            Set(res, "RowBg", "#FAFBFD");
            Set(res, "InputBg", "#FFFFFF");
            Set(res, "TextMain", "#111827");
            Set(res, "TextSub", "#6B7280");
            Set(res, "AccentText", "#059669");
            Set(res, "PopupBg", "#FFFFFF");
            Set(res, "StateOk", "#059669");
            Set(res, "StatePaired", "#0891B2");
            Set(res, "StateAuth", "#7C3AED");
            Set(res, "StateWarn", "#B45309");
            Set(res, "StateError", "#DC2626");
            Set(res, "StateInfo", "#0369A1");
            Set(res, "StateMuted", "#64748B");
            Set(res, "CardBorderThickness", new Thickness(1));
            contrastBrush = Brushes.Transparent;
            glowBrush = Brushes.Transparent;
            return;
        }

        var metrics = Measure(cfg.WallpaperPath);
        var decision = Decide(metrics, cfg.Scrim);
        bool dark = decision.Tone == "dark";
        // 图片背景下去掉分区底色与边框，让文字直接浮在照片上。
        Set(res, "SidebarBg", "#00000000");
        Set(res, "SideChipBg", "#00000000");
        Set(res, "Card", "#00000000");
        Set(res, "RowBg", "#00000000");
        Set(res, "InputBg", dark ? "#CC0F172A" : "#D9FFFFFF");
        Set(res, "Border", "#00000000");
        Set(res, "CardBorderThickness", new Thickness(0));
        Set(res, "TextMain", dark ? "#F8FAFC" : "#111827");
        Set(res, "TextSub", dark ? "#E2E8F0" : "#334155");
        Set(res, "SideText", dark ? "#F8FAFC" : "#111827");
        Set(res, "SideTextSub", dark ? "#E2E8F0" : "#475569");
        Set(res, "SideTipSub", dark ? "#E2E8F0" : "#334155");
        Set(res, "SideTipAccent", dark ? "#6EE7B7" : "#047857");
        Set(res, "AccentText", dark ? "#6EE7B7" : "#047857");
        Set(res, "PopupBg", dark ? "#1E293B" : "#FFFFFF"); // 下拉浮层始终不透明
        Set(res, "StateOk", dark ? "#6EE7B7" : "#047857");
        Set(res, "StatePaired", dark ? "#67E8F9" : "#0E7490");
        Set(res, "StateAuth", dark ? "#C4B5FD" : "#6D28D9");
        Set(res, "StateWarn", dark ? "#FCD34D" : "#B45309");
        Set(res, "StateError", dark ? "#FCA5A5" : "#B91C1C");
        Set(res, "StateInfo", dark ? "#93C5FD" : "#1D4ED8");
        Set(res, "StateMuted", dark ? "#CBD5E1" : "#475569");

        double alpha = dark ? decision.Scrim : Math.Max(0.06, cfg.Scrim);
        contrastBrush = new SolidColorBrush(Color.FromArgb(
            (byte)Math.Round(alpha * 255),
            dark ? (byte)2 : (byte)255,
            dark ? (byte)6 : (byte)255,
            dark ? (byte)16 : (byte)255));
        contrastBrush.Freeze();
        // 近黑高不透明柔光 / 白色柔光，保证边缘文字与照片局部亮斑都有足够对比度。
        glowBrush = new SolidColorBrush(Color.FromArgb(
            dark ? (byte)150 : (byte)90,
            dark ? (byte)0 : (byte)255,
            dark ? (byte)0 : (byte)255,
            dark ? (byte)0 : (byte)255));
        glowBrush.Freeze();
    }

    private static void Set(ResourceDictionary res, string key, object value)
    {
        try { res[key] = value is Color c ? new SolidColorBrush(c) : value; } catch { }
    }

    private static void Set(ResourceDictionary res, string key, string hex)
    {
        try
        {
            hex = hex.TrimStart('#');
            var color = Color.FromArgb(
                (byte)Convert.ToInt32(hex.Substring(0, 2), 16),
                (byte)Convert.ToInt32(hex.Substring(2, 2), 16),
                (byte)Convert.ToInt32(hex.Substring(4, 2), 16),
                (byte)Convert.ToInt32(hex.Substring(6, 2), 16));
            res[key] = new SolidColorBrush(color);
        }
        catch { }
    }
}
