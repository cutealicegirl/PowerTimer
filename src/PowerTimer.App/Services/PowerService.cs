using System.Runtime.InteropServices;
using Microsoft.Win32;

namespace PowerTimer.Services;

/// <summary>
/// 系统电源动作与国家/地区无关的用户态 Win32 调用。
/// 之所以关机/重启用 InitiateSystemShutdownEx 而不是直接强制结束进程：给出可取消的倒计时，
/// 让未保存工作有机会被保存；锁屏只调用 LockWorkStation，不模拟按键、不无感登录。
/// </summary>
public static class PowerService
{
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool InitiateSystemShutdownEx(
        string? lpMachineName, string? lpMessage, uint dwTimeout,
        bool bForceAppsClosed, bool bRebootAfterShutdown, uint dwReason);

    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool AbortSystemShutdown(string? lpMachineName);

    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool ExitWindowsEx(uint uFlags, uint dwReason);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetSystemPowerState(bool fSuspend, bool fForce);

    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool LockWorkStation();

    private const uint EWX_LOGOFF = 0x00000000;
    private const uint SHTDN_REASON_MAJOR_OTHER = 0x00000000;

    public static (bool Ok, string Message) Run(string action, int graceSeconds, string message)
    {
        try
        {
            return action switch
            {
                "shutdown" => Call(InitiateSystemShutdownEx(null, message, (uint)Math.Max(0, graceSeconds),
                    false, false, SHTDN_REASON_MAJOR_OTHER), "shutdown"),
                "restart" => Call(InitiateSystemShutdownEx(null, message, (uint)Math.Max(0, graceSeconds),
                    false, true, SHTDN_REASON_MAJOR_OTHER), "restart"),
                "logoff" => Call(ExitWindowsEx(EWX_LOGOFF, 0), "logoff"),
                "sleep" => Call(SetSystemPowerState(false, true), "sleep"),
                "lock" => Call(LockWorkStation(), "lock"),
                _ => (false, "unknown action")
            };
        }
        catch (Exception ex) { return (false, ex.Message); }
    }

    private static (bool, string) Call(bool ok, string action)
        => (ok, ok ? "" : action + ":" + Marshal.GetLastWin32Error());

    public static bool AbortShutdown()
    {
        try { return AbortSystemShutdown(null); }
        catch { return false; }
    }

    public static bool ReadAutostart()
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(
                @"Software\Microsoft\Windows\CurrentVersion\Run", false);
            return key?.GetValue("PowerTimer") is string s && s.Contains("PowerTimer.exe");
        }
        catch { return false; }
    }

    public static void SetAutostart(bool enabled)
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(
                @"Software\Microsoft\Windows\CurrentVersion\Run", true)
                ?? Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run");
            if (key == null) return;
            var exe = Environment.ProcessPath ?? "";
            if (enabled && !string.IsNullOrEmpty(exe))
                key.SetValue("PowerTimer", "\"" + exe + "\" --monitor");
            else
                key.DeleteValue("PowerTimer", false);
        }
        catch { }
    }
}
