# -*- coding: utf-8 -*-
"""交付校验：dotnet 编译、6 处版本贯穿、三语键一致、Uid 覆盖、产物大小与 sha256。

之所以单独做校验脚本：历史上出现过界面徽标已更新但安装包仍指向旧版本，
以及新增词条只补了中文、英文与日文缺漏的情况；构建期断言可以把问题挡在发布前。
"""

import hashlib
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from src.localization import Zh, check_parity  # noqa: E402

errors = []


def check(cond, message):
    if cond:
        print("  OK  " + message)
    else:
        print("  FAIL " + message)
        errors.append(message)


def read(rel):
    with open(os.path.join(BASE, rel), "r", encoding="utf-8-sig") as fh:
        return fh.read()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def app_version():
    m = re.search(r'public const string Version = "([0-9.]+)"', read("src/PowerTimer.App/App.xaml.cs"))
    return m.group(1) if m else ""


def cs_dict_keys(source, name):
    m = re.search(r"Dictionary<string, string>\s+" + name + r"\s*=\s*new\(\)\s*\{(.*?)\n    \};",
                  source, re.S)
    return set(re.findall(r'\["([^"]+)"\]\s*=', m.group(1))) if m else set()


def main():
    ver = app_version()
    print("== 1. WPF 编译 ==")
    r = subprocess.run(["dotnet", "build", os.path.join(BASE, "src", "PowerTimer.App", "PowerTimer.App.csproj"),
                        "-c", "Release", "--nologo"], capture_output=True, text=True)
    check(r.returncode == 0 and "0 个错误" in r.stdout, "dotnet build 通过（0 错误）")
    if r.returncode != 0:
        print(r.stdout[-2000:])

    print("== 2. 版本单一真源同步 6 处 ==")
    app_cs = read("src/PowerTimer.App/App.xaml.cs")
    csproj = read("src/PowerTimer.App/PowerTimer.App.csproj")
    xaml = read("src/PowerTimer.App/Views/MainWindow.xaml")
    nsi = read("installer/PowerTimer.nsi")
    readme = read("README.md")
    build_cmd = read("scripts/build.cmd")
    check(bool(ver), "App.xaml.cs 解析出版本 " + ver)
    check('public const string Version = "%s"' % ver in app_cs, "App.xaml.cs App.Version")
    check("<Version>%s</Version>" % ver in csproj, "csproj <Version>")
    check("v%s" % ver in xaml, "MainWindow.xaml 侧栏 vX.Y.Z 徽标")
    check('!define APPVER "%s"' % ver in nsi, "installer.nsi APPVER")
    check('!define VIProductVersion "%s.0"' % ver in nsi, "installer.nsi VIProductVersion")
    check('PowerTimer-Setup-%s.exe' % ver in nsi, "installer.nsi OutFile")
    check("v%s" % ver in readme, "README.md 版本")
    check('set "PRODUCT_VER=%s"' % ver in build_cmd, "scripts/build.cmd PRODUCT_VER")

    print("== 3. 三语键一致与 Uid 覆盖 ==")
    diff = check_parity()
    check(not diff, "Zh/En/Ja 键集合完全一致（各 %d 键）" % len(Zh))
    cs_src = read("src/PowerTimer.App/Services/Localization.cs")
    cz, ce, cj = cs_dict_keys(cs_src, "Zh"), cs_dict_keys(cs_src, "En"), cs_dict_keys(cs_src, "Ja")
    check(cz == ce == cj == set(Zh.keys()), "C# 三语字典与单一真源完全一致（各 %d 键）" % len(cz))
    uids = set(re.findall(r'Uid="([^"]+)"', xaml))
    missing = sorted(u for u in uids if u not in Zh)
    check(not missing, "MainWindow.xaml 静态 Uid 全部有词条（%d 个）" % len(uids))
    check(bool(Zh.get("app.taglineMain")) and bool(Zh.get("app.taglineSub")), "主副宣传语同步")
    check(len(Zh.get("app.disclaimer", "")) > 40, "免责声明常驻真源")
    check("PowerTimer" in readme and "PowerTimer" in nsi, "品牌名在 README 与安装向导一致")

    print("== 4. 主题与架构约束 ==")
    theme = read("src/PowerTimer.App/Services/ThemeService.cs")
    check("Mean * 0.72 + m.LightRatio * 0.28" in theme, "48×48 亮度分布决策公式")
    check("DynamicResource" in xaml and "#F7F9FC" in read("src/PowerTimer.App/App.xaml"), "浅色设计系统")
    check("POWERTIMER_APP" in read("src/PowerTimer.App/Models/Config.cs"), "配置层条件编译隔离 WPF 类型")
    check("LockWorkStation" in read("src/PowerTimer.App/Services/PowerService.cs"), "锁屏不模拟按键")

    print("== 5. 产物大小与 sha256 ==")
    targets = [
        "src/PowerTimer.App/App.xaml.cs",
        "src/PowerTimer.App/Views/MainWindow.xaml",
        "src/PowerTimer.App/Views/MainWindow.xaml.cs",
        "src/PowerTimer.App/Services/Localization.cs",
        "installer/PowerTimer.nsi",
        "README.md",
        "scripts/build.cmd",
    ]
    for rel in targets:
        path = os.path.join(BASE, rel)
        if os.path.isfile(path):
            print("  %-56s %8d B  sha256=%s" % (rel, os.path.getsize(path), sha256(path)))
        else:
            errors.append("缺失产物: " + rel)
    setup = os.path.join(BASE, "installer", "output", "PowerTimer-Setup-%s.exe" % ver)
    if os.path.isfile(setup):
        print("  %-56s %8d B  sha256=%s" % (
            "installer/output/PowerTimer-Setup-%s.exe" % ver, os.path.getsize(setup), sha256(setup)))
    else:
        errors.append("缺失安装包: " + setup)

    print("")
    if errors:
        print("VERIFY FAILED: %d 项" % len(errors))
        for e in errors:
            print(" - " + e)
        return 1
    print("VERIFY PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
