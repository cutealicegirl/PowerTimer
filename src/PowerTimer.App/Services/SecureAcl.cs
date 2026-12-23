using System.Diagnostics;
using System.Text.RegularExpressions;

namespace PowerTimer.Services;

/// <summary>
/// 数据目录 ACL：同时授权 LocalSystem、Administrators、当前用户与活动控制台会话用户 SID。
/// 之所以不只给当前用户：历史版本曾因 SYSTEM 收紧权限后客户端失去读写，导致配置保存失败。
/// </summary>
public static class SecureAcl
{
    public static void ProtectDirectory(string dir, Logger log)
    {
        try
        {
            Directory.CreateDirectory(dir);
            var cmd = "icacls \"" + dir + "\" /grant \"*S-1-5-18:(OI)(CI)F\" /grant \"*S-1-5-32-544:(OI)(CI)F\" /T /C";
            Run(cmd);
            // 当前用户 SID 从 whoami /user 获取，不依赖交互式登录名。
            var sid = CurrentUserSid();
            if (!string.IsNullOrEmpty(sid))
                Run("icacls \"" + dir + "\" /grant \"*" + sid + ":(OI)(CI)F\" /T /C");
            // 活动控制台会话用户：枚举 query user 的 SID 并逐一授权，保证服务与桌面两端都能写。
            try
            {
                var q = Process.Start(new ProcessStartInfo("query", "user")
                {
                    RedirectStandardOutput = true, UseShellExecute = false, CreateNoWindow = true
                });
                if (q != null)
                {
                    var text = q.StandardOutput.ReadToEnd();
                    q.WaitForExit(3000);
                    foreach (Match m in Regex.Matches(text, @"S-1-5-21-\d+-\d+-\d+-\d+"))
                        Run("icacls \"" + dir + "\" /grant \"*" + m.Value + ":(OI)(CI)F\" /T /C");
                }
            }
            catch { }
        }
        catch (Exception ex) { log.Warn("数据目录权限设置失败：" + ex.Message); }
    }

    private static string? CurrentUserSid()
    {
        try
        {
            var p = Process.Start(new ProcessStartInfo("whoami", "/user /fo csv /nh")
            {
                RedirectStandardOutput = true, UseShellExecute = false, CreateNoWindow = true
            });
            if (p == null) return null;
            var text = p.StandardOutput.ReadToEnd();
            p.WaitForExit(3000);
            var m = Regex.Match(text, @"S-1-5-21-\d+-\d+-\d+-\d+");
            return m.Success ? m.Value : null;
        }
        catch { return null; }
    }

    private static void Run(string arguments)
    {
        try
        {
            Process.Start(new ProcessStartInfo("cmd.exe", "/c " + arguments)
            {
                UseShellExecute = false, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden
            })?.WaitForExit(8000);
        }
        catch { }
    }
}
