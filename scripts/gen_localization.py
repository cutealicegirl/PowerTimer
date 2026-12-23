# -*- coding: utf-8 -*-
"""从三语单一真源 src/localization.py 生成 WPF 版 C# 字典，避免两套文案漂移。"""

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from src.localization import Zh, En, Ja  # noqa: E402

OUT = os.path.join(BASE, "src", "PowerTimer.App", "Services", "Localization.cs")


def cs_literal(text):
    return '@"' + str(text).replace('"', '""') + '"'


def main():
    lines = [
        "using System.Globalization;",
        "using System.Text.RegularExpressions;",
        "",
        "namespace PowerTimer.Services;",
        "",
        "/// <summary>三语字典 Zh / En / Ja，键集合必须完全一致（由 scripts/gen_localization.py 生成）。",
        "/// 之所以用 Uid + L.Get / L.Fmt：切换语言时只需重新绑定 Uid 与刷新动态文本，",
        "/// 托盘提示同步更新，构建期还能发现漏译。品牌名在所有语言保持 PowerTimer。</summary>",
        "public static class L",
        "{",
        '    public static string Language { get; private set; } = "zh";',
        "    public static event Action? Changed;",
        "",
        "    public static void SetLanguage(string? lang)",
        "    {",
        '        var next = lang switch { "en" or "en-US" => "en", "ja" or "ja-JP" => "ja", _ => "zh" };',
        "        if (next == Language) return;",
        "        Language = next;",
        "        try",
        "        {",
        '            var culture = new CultureInfo(next == "zh" ? "zh-CN" : next == "ja" ? "ja-JP" : "en-US");',
        "            CultureInfo.CurrentCulture = culture;",
        "            CultureInfo.CurrentUICulture = culture;",
        "        }",
        "        catch { }",
        "        try { Changed?.Invoke(); } catch { }",
        "    }",
        "",
        "    public static string Get(string key)",
        "    {",
        '        var table = Language switch { "en" => En, "ja" => Ja, _ => Zh };',
        "        return table.TryGetValue(key, out var v) ? v : (Zh.TryGetValue(key, out var z) ? z : key);",
        "    }",
        "",
        "    /// <summary>兼容 {name} 命名占位符，避免翻译词条改写为位置参数时出错。</summary>",
        "    public static string Fmt(string key, params (string Name, object Value)[] args)",
        "    {",
        "        var tpl = Get(key);",
        "        try",
        "        {",
        '            return Regex.Replace(tpl, @"\\{([a-zA-Z0-9_]+)\\}", m =>',
        "            {",
        "                foreach (var a in args)",
        '                    if (a.Name == m.Groups[1].Value) return Convert.ToString(a.Value, CultureInfo.CurrentCulture) ?? "";',
        "                return m.Value;",
        "            });",
        "        }",
        "        catch { return tpl; }",
        "    }",
        "",
        "    public static string[] CheckParity()",
        "    {",
        "        var all = new HashSet<string>(Zh.Keys);",
        "        all.UnionWith(En.Keys); all.UnionWith(Ja.Keys);",
        "        return all.Where(k => !Zh.ContainsKey(k) || !En.ContainsKey(k) || !Ja.ContainsKey(k)).ToArray();",
        "    }",
        "",
    ]
    for name, table in (("Zh", Zh), ("En", En), ("Ja", Ja)):
        lines.append("    private static readonly Dictionary<string, string> %s = new()" % name)
        lines.append("    {")
        for k, v in table.items():
            lines.append("        [\"%s\"] = %s," % (k, cs_literal(v)))
        lines.append("    };")
        lines.append("")
    lines.append("}")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("GENERATED", OUT, "keys", len(Zh), len(En), len(Ja))


if __name__ == "__main__":
    main()
