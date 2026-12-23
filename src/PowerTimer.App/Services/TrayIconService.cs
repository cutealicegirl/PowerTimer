using System.Drawing;
using System.Windows.Forms;
using PowerTimer.Models;

namespace PowerTimer.Services;

/// <summary>托盘图标与右键菜单：图标按 DPI 预加载缓存，状态变化只在缓存色板间切换，不反复创建 GDI 句柄。</summary>
public sealed class TrayIconService : IDisposable
{
    private readonly NotifyIcon _icon;
    private readonly ContextMenuStrip _menu;
    private readonly ToolStripMenuItem _header;
    private readonly ToolStripMenuItem _open;
    private readonly ToolStripMenuItem _abort;
    private readonly ToolStripMenuItem _exit;
    private readonly Icon _green, _blue, _amber, _red, _gray;
    private readonly Action _showWindow, _exitApp;
    private readonly AppConfig _cfg;
    private string? _lastKey;

    public TrayIconService(AppConfig cfg, Action showWindow, Action exitApp)
    {
        _cfg = cfg;
        _showWindow = showWindow;
        _exitApp = exitApp;
        _green = Load("tray-green.ico");
        _blue = Load("tray-blue.ico");
        _amber = Load("tray-amber.ico");
        _red = Load("tray-red.ico");
        _gray = Load("tray-gray.ico");

        _icon = new NotifyIcon
        {
            Text = L.Get("app.brand") + " · " + L.Get("app.taglineMain"),
            Icon = _blue,
            Visible = true
        };
        _icon.DoubleClick += (_, _) => _showWindow();

        _menu = new ContextMenuStrip
        {
            Font = new Font("Microsoft YaHei UI", 9F),
            Padding = new Padding(4, 5, 4, 5),
            MaximumSize = new Size(190, 0), // 收窄弹框，防止长文案撑宽菜单
            AutoClose = true
        };
        _header = new ToolStripMenuItem { Enabled = false, Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Bold) };
        _menu.Items.Add(_header);
        _open = Add(L.Get("tray.open"), _showWindow);
        _abort = Add(L.Get("tray.abort"), () => Scheduler.AbortShutdown());
        _menu.Items.Add(new ToolStripSeparator { Margin = new Padding(4, 5, 4, 5) });
        _exit = Add(L.Get("tray.exit"), _exitApp);
        _icon.ContextMenuStrip = _menu;
        _menu.Opening += (_, _) => Refresh();
        L.Changed += () => { Refresh(); UpdateTip(); };
        Scheduler.Changed += Refresh;
        Refresh();
    }

    private ToolStripMenuItem Add(string text, Action onClick)
    {
        var item = new ToolStripMenuItem(text);
        item.Click += (_, _) => { try { onClick(); } catch { } };
        _menu.Items.Add(item);
        return item;
    }

    private void Refresh()
    {
        try
        {
            var (next, _) = Scheduler.NextTask();
            var tip = next == null ? L.Get("tray.idle") : L.Fmt("tray.active", ("count", _cfg.Tasks.Count));
            var icon = !_cfg.Enabled ? _gray : _cfg.Tasks.Count == 0 ? _blue : _amber;
            var key = tip + "|" + (_cfg.Enabled ? "1" : "0") + "|" + _cfg.Tasks.Count;
            if (key == _lastKey) return;
            _lastKey = key;
            _icon.Icon = icon;
            _header.Text = L.Get("app.brand") + " v" + App.Version;
            _open.Text = L.Get("tray.open");
            _abort.Text = L.Get("tray.abort");
            _exit.Text = L.Get("tray.exit");
            _icon.Text = tip;
        }
        catch { }
    }

    private void UpdateTip()
    {
        try
        {
            _icon.Text = _cfg.Tasks.Count == 0
                ? L.Get("tray.idle")
                : L.Fmt("tray.active", ("count", _cfg.Tasks.Count));
        }
        catch { }
    }

    public void Notify(string title, string text)
    {
        try { _icon.ShowBalloonTip(2500, title, text, ToolTipIcon.Info); } catch { }
    }

    private static Icon Load(string name)
    {
        try
        {
            var uri = new Uri("pack://application:,,,/Assets/" + name, UriKind.Absolute);
            using var stream = System.Windows.Application.GetResourceStream(uri)?.Stream;
            if (stream != null) return new Icon(stream);
        }
        catch { }
        return SystemIcons.Application;
    }

    public void Dispose()
    {
        try { _icon.Visible = false; _icon.Dispose(); } catch { }
        try { _menu.Dispose(); } catch { }
    }
}
