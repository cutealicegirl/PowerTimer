using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using System.IO;
using Microsoft.Win32;
using PowerTimer.Models;
using PowerTimer.Services;
using Button = System.Windows.Controls.Button;
using CheckBox = System.Windows.Controls.CheckBox;
using Color = System.Windows.Media.Color;
using ColorConverter = System.Windows.Media.ColorConverter;
using OpenFileDialog = Microsoft.Win32.OpenFileDialog;

namespace PowerTimer.Views;

public partial class MainWindow : Window
{
    private static readonly string[] ActionKeys = { "shutdown", "restart", "logoff", "sleep", "lock" };
    private static readonly string[] RepeatKeys = { "daily", "workday", "weekend", "weekly" };
    private static readonly string[] Colors = { "#F7F9FC", "#EEF4FF", "#F0FDF4", "#FFF7ED", "#FDF2F8", "#1E293B" };
    private readonly DispatcherTimer _timer;
    private readonly bool _dryRun;
    private bool _forceQuit;
    private string _listSig = "";
    private string _logSig = "";
    private string _checklistSig = "";

    public MainWindow(bool dryRun = false)
    {
        InitializeComponent();
        _dryRun = dryRun;
        Title = L.Get("app.brand");
        InitCombos();
        ApplyTheme();
        ApplyLocalization();
        Scheduler.Changed += () => Dispatcher.BeginInvoke(Refresh);
        L.Changed += () => Dispatcher.BeginInvoke(() => { ApplyLocalization(); ApplyTheme(); Refresh(); });
        _timer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(1) };
        _timer.Tick += (_, _) => Refresh();
        _timer.Start();
        Closing += OnClosing;
        StateChanged += (_, _) => Scheduler.Visible = WindowState == WindowState.Normal && IsVisible;
        Refresh();
    }

    private void InitCombos()
    {
        RelAction.ItemsSource = ActionKeys.Select(a => L.Get("act." + a)).ToList();
        AbsAction.ItemsSource = ActionKeys.Select(a => L.Get("act." + a)).ToList();
        AbsKind.ItemsSource = RepeatKeys.Select(k => L.Get("repeat." + k)).ToList();
        LangCombo.ItemsSource = new List<(string Key, string Text)>
        {
            ("zh", "中文"), ("en", "English"), ("ja", "日本語")
        };
        LangCombo.DisplayMemberPath = "Text";
        LangCombo.SelectedValuePath = "Key";
        LangCombo.SelectedValue = App.Config.Language;
        BgCombo.ItemsSource = new List<(string Key, string Text)>
        {
            ("solid", L.Get("bg.solid")), ("image", L.Get("bg.image"))
        };
        BgCombo.DisplayMemberPath = "Text";
        BgCombo.SelectedValuePath = "Key";
        BgCombo.SelectedValue = App.Config.BackgroundMode;
        ColorCombo.ItemsSource = Colors.ToList();
        ColorCombo.SelectedItem = App.Config.BackgroundColor;
        OpacitySlider.Value = Math.Min(1, Math.Max(0.10, App.Config.WallpaperOpacity));
        ChkEnabled.IsChecked = App.Config.Enabled;
        ChkAutostart.IsChecked = App.Config.Autostart;
        GraceSeconds.Text = App.Config.GraceSeconds.ToString();
        RelAction.SelectedIndex = 0;
        AbsAction.SelectedIndex = 0;
        AbsKind.SelectedIndex = 0;
    }

    private void RefreshCombos()
    {
        int ri = RelAction.SelectedIndex, ai = AbsAction.SelectedIndex, ki = AbsKind.SelectedIndex;
        RelAction.ItemsSource = ActionKeys.Select(a => L.Get("act." + a)).ToList();
        AbsAction.ItemsSource = ActionKeys.Select(a => L.Get("act." + a)).ToList();
        AbsKind.ItemsSource = RepeatKeys.Select(k => L.Get("repeat." + k)).ToList();
        RelAction.SelectedIndex = Math.Max(0, ri);
        AbsAction.SelectedIndex = Math.Max(0, ai);
        AbsKind.SelectedIndex = Math.Max(0, ki);
        BgCombo.ItemsSource = new List<(string Key, string Text)>
        {
            ("solid", L.Get("bg.solid")), ("image", L.Get("bg.image"))
        };
        BgCombo.SelectedValue = App.Config.BackgroundMode;
    }

    private void ApplyLocalization()
    {
        Title = L.Get("app.brand");
        foreach (var el in FindVisualChildren<FrameworkElement>(this))
        {
            var uid = el.Uid;
            if (string.IsNullOrEmpty(uid)) continue;
            try
            {
                if (el is TextBlock tb) tb.Text = L.Get(uid);
                else if (el is Button btn) btn.Content = L.Get(uid);
                else if (el is CheckBox cb) cb.Content = L.Get(uid);
            }
            catch { }
        }
        DisclaimerA.Text = L.Get("app.disclaimer");
        DisclaimerB.Text = L.Get("app.disclaimer");
        RefreshCombos();
        Action_SelectionChanged(null, null);
    }

    private static IEnumerable<T> FindVisualChildren<T>(DependencyObject parent) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(parent); i++)
        {
            var child = VisualTreeHelper.GetChild(parent, i);
            if (child is T t) yield return t;
            foreach (var next in FindVisualChildren<T>(child)) yield return next;
        }
    }

    private void ApplyTheme()
    {
        try
        {
            ThemeService.Apply(App.Config, out var contrast, out var glow);
            ContrastLayer.Background = contrast;
            GlowLayer.Background = glow;
            if (App.Config.BackgroundMode == "image" && !string.IsNullOrEmpty(App.Config.WallpaperPath)
                && File.Exists(App.Config.WallpaperPath))
            {
                BgLayer.Background = new ImageBrush(new BitmapImage(new Uri(App.Config.WallpaperPath)))
                {
                    Stretch = Stretch.UniformToFill,
                    Opacity = Math.Min(1, Math.Max(0.10, App.Config.WallpaperOpacity))
                };
            }
            else
            {
                var color = (Color)ColorConverter.ConvertFromString(App.Config.BackgroundColor);
                BgLayer.Background = new SolidColorBrush(color);
            }
        }
        catch (Exception ex) { App.Log.Warn("主题应用失败：" + ex.Message); }
    }

    private void Refresh()
    {
        try
        {
            var cfg = App.Config;
            var (next, when) = Scheduler.NextTask();
            StatusTitle.Text = !cfg.Enabled ? L.Get("status.idle")
                : next == null ? L.Get("status.idle") : L.Get("status.scheduled");
            StatusTitle.SetResourceReference(TextBlock.ForegroundProperty,
                !cfg.Enabled ? "StateMuted" : next == null ? "StateWarn" : "StateOk");
            StatusNote.Text = _dryRun
                ? L.Fmt("status.lastRefresh", ("time", DateTime.Now.ToString("HH:mm:ss"))) + " · " + L.Get("run.dryRunHint")
                : L.Fmt("status.lastRefresh", ("time", DateTime.Now.ToString("HH:mm:ss")));
            StatusNext.Text = next == null || when == null
                ? L.Get("status.noNext")
                : L.Fmt("status.nextFmt", ("action", L.Get("act." + next.Action)),
                    ("when", when.Value.ToString("MM-dd HH:mm")), ("remain", ""));
            SlotNext.Text = when == null ? "--" : when.Value.ToString("MM-dd HH:mm");
            SlotRemain.Text = when == null ? "--" : FormatRemain(when.Value - DateTime.Now);
            SlotCount.Text = cfg.Tasks.Count.ToString();
            if (!string.IsNullOrEmpty(cfg.NoticeText))
                RelMsg.Text = cfg.NoticeText;

            RenderChecklist();
            RenderTasks();
            RenderLogs();
        }
        catch { }
    }

    private static string FormatRemain(TimeSpan span)
    {
        if (span.TotalSeconds <= 0) return "00:00:00";
        var h = (int)span.TotalHours;
        return string.Format("{0:00}:{1:00}:{2:00}", h, span.Minutes, span.Seconds);
    }

    private void RenderChecklist()
    {
        var items = Scheduler.Checklist();
        var sig = string.Join("|", items.Select(i => i.Text));
        if (sig == _checklistSig) return;
        _checklistSig = sig;
        var panel = new StackPanel();
        if (items.Count == 0)
        {
            var ok = new TextBlock { Text = L.Get("status.checklistDone"), FontSize = 12.5 };
            ok.SetResourceReference(TextBlock.ForegroundProperty, "StateOk");
            panel.Children.Add(ok);
        }
        foreach (var (text, tone, target) in items)
        {
            var row = new DockPanel { Margin = new Thickness(0, 0, 0, 6) };
            var btn = new Button
            {
                Content = L.Get("status.checklistJump"),
                Style = (Style)FindResource("TodoBtn"),
                Tag = target
            };
            btn.Click += (_, _) => Navigate(target);
            DockPanel.SetDock(btn, Dock.Right);
            row.Children.Add(btn);
            var tb = new TextBlock { Text = text, FontSize = 12.5, VerticalAlignment = VerticalAlignment.Center };
            tb.SetResourceReference(TextBlock.ForegroundProperty,
                tone == "amber" ? "StateWarn" : tone == "ok" ? "StateOk" : "StateInfo");
            row.Children.Add(tb);
            panel.Children.Add(row);
        }
        Checklist.ItemsSource = new List<UIElement> { panel };
    }

    private void RenderTasks()
    {
        var sig = string.Join("|", App.Config.Tasks.Select(t =>
            string.Join(",", t.Id, t.Action, t.Kind, t.Hour, t.Minute, t.TargetTicks)));
        if (sig == _listSig) return;
        _listSig = sig;
        var rows = new List<UIElement>();
        var now = DateTime.Now;
        foreach (var task in App.Config.Tasks.ToList())
        {
            var due = Scheduler.NextOccurrence(task, now);
            var when = due == null ? "--" : task.Kind == "once"
                ? due.Value.ToString("MM-dd HH:mm")
                : L.Fmt("repeat." + (RepeatKeys.Contains(task.Kind) ? task.Kind : "daily"));
            string detail = due == null ? "" :
                task.Kind == "once" ? L.Fmt("status.nextFmt", ("action", L.Get("act." + task.Action)),
                    ("when", due.Value.ToString("HH:mm")), ("remain", "")) :
                L.Fmt("sch.hint", ("action", L.Get("act." + task.Action)),
                    ("when", due.Value.ToString("HH:mm")), ("kind", L.Get("repeat." + task.Kind)));
            var row = new DockPanel { Margin = new Thickness(0, 0, 0, 8) };
            var cancel = new Button
            {
                Content = L.Get("sch.clear"),
                Style = (Style)FindResource("DangerBtn"),
                Tag = task.Id,
                Padding = new Thickness(8, 3, 8, 3)
            };
            cancel.Click += async (_, _) =>
            {
                var r = Scheduler.Cancel(task.Id);
                RelMsg.Text = r.Message;
                await Task.Delay(10);
            };
            DockPanel.SetDock(cancel, Dock.Right);
            row.Children.Add(cancel);
            var stack = new StackPanel();
            var t1 = new TextBlock { Text = detail, FontSize = 12.5 };
            t1.SetResourceReference(TextBlock.ForegroundProperty, "TextMain");
            var t2 = new TextBlock { Text = when, FontSize = 11 };
            t2.SetResourceReference(TextBlock.ForegroundProperty, "StateInfo");
            stack.Children.Add(t1);
            stack.Children.Add(t2);
            row.Children.Add(stack);
            rows.Add(row);
        }
        if (rows.Count == 0)
        {
            var empty = new TextBlock { Text = L.Get("tray.idle"), FontSize = 12 };
            empty.SetResourceReference(TextBlock.ForegroundProperty, "StateMuted");
            rows.Add(empty);
        }
        TaskList.ItemsSource = rows;
    }

    private void RenderLogs()
    {
        try
        {
            var logs = App.Log.Tail(60);
            var sig = logs.Count > 0 ? logs[0].Time + logs[0].Message + logs.Count : "";
            if (sig == _logSig) return;
            _logSig = sig;
            var blocks = logs.TakeLast(30).Reverse().Select(entry =>
            {
                var tb = new TextBlock { Text = entry.Time + "  " + entry.Message, FontSize = 11, Margin = new Thickness(0, 0, 0, 4) };
                tb.SetResourceReference(TextBlock.ForegroundProperty, entry.Level switch
                {
                    "ERROR" => "StateError", "WARN" => "StateWarn", "DEBUG" => "StateMuted", _ => "TextMain"
                });
                return (UIElement)tb;
            }).ToList();
            LogList.ItemsSource = blocks;
        }
        catch { }
    }

    private void Navigate(string target)
    {
        Tabs.SelectedIndex = target switch
        {
            "countdown" => 1,
            "schedule" => 2,
            "run" => 3,
            "appearance" => 4,
            _ => 5
        };
    }

    private void Nav_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button btn && int.TryParse(btn.Tag?.ToString(), out int index))
            Tabs.SelectedIndex = index;
    }

    private void Action_SelectionChanged(object? sender, SelectionChangedEventArgs? e)
    {
        try
        {
            var action = RelAction.SelectedIndex >= 0 ? ActionKeys[RelAction.SelectedIndex] : "shutdown";
            RelHint.Text = L.Fmt("cd.hint", ("action", L.Get("act." + action)));
            var abs = AbsAction.SelectedIndex >= 0 ? ActionKeys[AbsAction.SelectedIndex] : "shutdown";
            var kind = AbsKind.SelectedIndex >= 0 ? RepeatKeys[AbsKind.SelectedIndex] : "daily";
            AbsHint.Text = L.Fmt("sch.hint", ("action", L.Get("act." + abs)),
                ("when", AbsTime.Text), ("kind", L.Get("repeat." + kind)));
            RelHint.SetResourceReference(TextBlock.ForegroundProperty, "StateInfo");
            AbsHint.SetResourceReference(TextBlock.ForegroundProperty, "StateInfo");
        }
        catch { }
    }

    private void QuickMin_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button btn) RelMinutes.Text = btn.Tag?.ToString() ?? "30";
    }

    private void AddRelative_Click(object sender, RoutedEventArgs e)
    {
        if (!int.TryParse(RelMinutes.Text, out int min)) { RelMsg.Text = L.Get("err.invalidMinutes"); return; }
        var action = ActionKeys[Math.Max(0, RelAction.SelectedIndex)];
        var r = Scheduler.AddRelative(action, min);
        RelMsg.Text = r.Message;
        RelMsg.SetResourceReference(TextBlock.ForegroundProperty, r.Ok ? "StateOk" : "StateError");
        Refresh();
    }

    private void AddAt_Click(object sender, RoutedEventArgs e)
    {
        var action = ActionKeys[Math.Max(0, AbsAction.SelectedIndex)];
        var kind = AbsKind.SelectedIndex >= 0 ? RepeatKeys[AbsKind.SelectedIndex] : "";
        var r = Scheduler.AddAt(action, AbsTime.Text.Trim(), kind);
        AbsHint.Text = r.Message;
        AbsHint.SetResourceReference(TextBlock.ForegroundProperty, r.Ok ? "StateOk" : "StateError");
        Refresh();
    }

    private void CancelAll_Click(object sender, RoutedEventArgs e)
    {
        var r = Scheduler.CancelAll();
        RelMsg.Text = r.Message;
        Refresh();
    }

    private void Abort_Click(object sender, RoutedEventArgs e)
    {
        var r = Scheduler.AbortShutdown();
        RelMsg.Text = r.Message;
        RelMsg.SetResourceReference(TextBlock.ForegroundProperty, r.Ok ? "StateOk" : "StateError");
    }

    private void RunToggle_Click(object sender, RoutedEventArgs e)
    {
        App.Config.Enabled = ChkEnabled.IsChecked == true;
        bool auto = ChkAutostart.IsChecked == true;
        PowerService.SetAutostart(auto);
        App.Config.Autostart = PowerService.ReadAutostart();
        App.Config.Save();
        Scheduler.NotifyUi();
        RunMsg.Text = L.Get("msg.saved");
    }

    private void SaveRun_Click(object sender, RoutedEventArgs e)
    {
        if (int.TryParse(GraceSeconds.Text.Trim(), out int grace) && grace >= 0 && grace <= 600)
            App.Config.GraceSeconds = grace;
        App.Config.Save();
        Scheduler.NotifyUi();
        RunMsg.Text = L.Get("msg.saved");
    }

    private void RunNow_Click(object sender, RoutedEventArgs e)
    {
        var action = (sender as Button)?.Tag?.ToString() ?? "lock";
        var r = PowerService.Run(action, 0, L.Get("app.brand"));
        RunMsg.Text = r.Ok ? L.Fmt("status.executed", ("action", L.Get("act." + action))) : L.Get("err.actionFailed");
        App.Log.Write("手动执行 " + action + (r.Ok ? " 成功" : " 失败：" + r.Message), r.Ok ? "INFO" : "ERROR");
    }

    private void Lang_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (IsLoaded && LangCombo.SelectedValue is string lang)
        {
            App.Config.Language = lang;
            App.Config.Save();
            L.SetLanguage(lang);
        }
    }

    private void Bg_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!IsLoaded || BgCombo.SelectedValue is not string mode) return;
        App.Config.BackgroundMode = mode;
        App.Config.Save();
        ApplyTheme();
        Scheduler.NotifyUi();
    }

    private void Color_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!IsLoaded || ColorCombo.SelectedItem is not string color) return;
        App.Config.BackgroundColor = color;
        App.Config.Save();
        ApplyTheme();
        Scheduler.NotifyUi();
    }

    private void PickImage_Click(object sender, RoutedEventArgs e)
    {
        var dlg = new OpenFileDialog
        {
            Filter = "图片文件|*.png;*.jpg;*.jpeg;*.bmp;*.webp|所有文件|*.*",
            Title = L.Get("ap.pick")
        };
        if (dlg.ShowDialog() != true) { ApMsg.Text = L.Get("msg.pickCanceled"); return; }
        try
        {
            Directory.CreateDirectory(AppConfig.DataDir);
            var ext = Path.GetExtension(dlg.FileName).ToLowerInvariant();
            if (ext is not (".png" or ".jpg" or ".jpeg" or ".bmp" or ".webp"))
            { ApMsg.Text = L.Get("msg.wallpaperUnsupported"); return; }
            var dst = Path.Combine(AppConfig.DataDir, "wallpaper" + ext);
            var tmp = dst + ".tmp";
            File.Copy(dlg.FileName, tmp, true);
            File.Move(tmp, dst, true);
            App.Config.WallpaperPath = dst;
            App.Config.BackgroundMode = "image";
            App.Config.Save();
            BgCombo.SelectedValue = "image";
            ApplyTheme();
            ApMsg.Text = L.Get("msg.wallpaperUpdated");
            Scheduler.NotifyUi();
        }
        catch { ApMsg.Text = L.Get("msg.wallpaperMissing"); }
    }

    private void ResetImage_Click(object sender, RoutedEventArgs e)
    {
        App.Config.BackgroundMode = "solid";
        App.Config.Save();
        BgCombo.SelectedValue = "solid";
        ApplyTheme();
        ApMsg.Text = L.Get("msg.saved");
        Scheduler.NotifyUi();
    }

    private void Opacity_Changed(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (!IsLoaded) return;
        App.Config.WallpaperOpacity = Math.Min(1, Math.Max(0.10, OpacitySlider.Value));
        App.Config.Save();
        ApplyTheme();
    }

    private void OnClosing(object? sender, System.ComponentModel.CancelEventArgs e)
    {
        if (_forceQuit) return;
        e.Cancel = true;
        Hide();
        Scheduler.Visible = false;
        try { App.Tray?.Notify(L.Get("tray.title"), L.Get("tray.balloonText")); } catch { }
    }

    public void ForceClose()
    {
        _forceQuit = true;
        Close();
    }
}
