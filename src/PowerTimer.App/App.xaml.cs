using System.Threading;
using System.Windows;
using PowerTimer.Models;
using PowerTimer.Services;
using PowerTimer.Views;

namespace PowerTimer;

public partial class App : System.Windows.Application
{
    /// <summary>版本同步第 1 处：与 csproj、安装脚本、界面徽标、README、构建脚本保持一致。</summary>
    public const string Version = "3.0.0";

    public static AppConfig Config { get; } = AppConfig.Load();
    public static Logger Log { get; } = new();
    public static TrayIconService? Tray { get; private set; }

    private static Mutex? _mutex;
    private static EventWaitHandle? _showEvent;

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        AppDomain.CurrentDomain.UnhandledException += (_, a) =>
            Log.Error("未处理异常：" + (a.ExceptionObject as Exception)?.Message);
        DispatcherUnhandledException += (_, a) =>
        {
            Log.Error("界面异常：" + a.Exception.Message);
            a.Handled = true;
        };

        var parity = L.CheckParity();
        if (parity.Length > 0) Log.Warn("三语键不一致：" + string.Join(",", parity));
        L.SetLanguage(Config.Language);
        Log.Info("=== PowerTimer " + Version + " 启动 ===");

        // 按数据目录哈希隔离单实例标识，测试隔离不会误唤真实客户端。
        var key = AppConfig.DataDirHash();
        _mutex = new Mutex(true, "Global\\PowerTimerSingleInstance_" + key, out bool createdNew);
        _showEvent = new EventWaitHandle(false, EventResetMode.AutoReset,
            "Global\\PowerTimerShowWindow_" + key);
        if (!createdNew)
        {
            try { createdNew = _mutex.WaitOne(0); }
            catch (AbandonedMutexException) { createdNew = true; }
        }
        var args = e.Args.Select(a => a.ToLowerInvariant()).ToArray();
        bool dryRun = args.Contains("--dry-run");
        bool monitorMode = args.Contains("--monitor");
        if (!createdNew)
        {
            _showEvent.Set();
            Shutdown();
            return;
        }

        Directory.CreateDirectory(AppConfig.DataDir);
        SecureAcl.ProtectDirectory(AppConfig.DataDir, Log);
        Config.Autostart = PowerService.ReadAutostart();
        Scheduler.Start(Config, Log, dryRun);
        _ = Task.Run(() =>
        {
            while (_showEvent.WaitOne())
                Dispatcher.BeginInvoke(ShowMainWindow);
        });

        Tray = new TrayIconService(Config, ShowMainWindow, () =>
        {
            Scheduler.Stop();
            Tray?.Dispose();
            Current.Shutdown();
        });

        var window = new MainWindow(dryRun);
        if (monitorMode) window.WindowState = WindowState.Minimized;
        else window.Show();
        if (monitorMode) Tray.Notify(L.Get("app.brand"), L.Get("tray.minimized"));
    }

    /// <summary>从托盘或重复启动唤起窗口：Show + Normal + Activate，避免任务栏无按钮、窗口不出现。</summary>
    public static void ShowMainWindow()
    {
        var win = Current.Windows.OfType<MainWindow>().FirstOrDefault();
        if (win == null) { new MainWindow().Show(); return; }
        win.Show();
        win.WindowState = WindowState.Normal;
        win.Activate();
    }

    protected override void OnExit(ExitEventArgs e)
    {
        Scheduler.Stop();
        Tray?.Dispose();
        try { _mutex?.ReleaseMutex(); } catch { }
        _mutex?.Dispose();
        _showEvent?.Dispose();
        Log.Info("=== PowerTimer 退出 ===");
        base.OnExit(e);
    }
}
