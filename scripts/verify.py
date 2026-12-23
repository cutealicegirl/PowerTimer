# -*- coding: utf-8 -*-
"""交付校验：编译、6 处版本贯穿、三语键一致、Uid 覆盖、产物大小与 sha256。

之所以单独做校验脚本：历史上出现过界面徽标已更新但安装包仍指向旧版本，
以及新增词条只补了中文、英文与日文缺漏的情况；构建期断言可以把问题挡在发布前。
"""

import hashlib
import os
import py_compile
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from src.localization import DICTIONARIES, Zh, check_parity  # noqa: E402
from src.theme import decide  # noqa: E402
from src.version import APP_VERSION, DISCLAIMER, TAGLINES  # noqa: E402

errors = []


def check(cond, message):
    if cond:
        print("  OK  " + message)
    else:
        print("  FAIL " + message)
        errors.append(message)


def read(rel):
    with open(os.path.join(BASE, rel), "r", encoding="utf-8") as fh:
        return fh.read()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    print("== 1. Python 编译 ==")
    py_files = [os.path.join(BASE, "app.py")] + [
        os.path.join(BASE, "src", f) for f in sorted(os.listdir(os.path.join(BASE, "src")))
        if f.endswith(".py")
    ] + [os.path.join(BASE, "scripts", "verify.py")]
    for path in py_files:
        try:
            py_compile.compile(path, doraise=True)
        except Exception as exc:
            errors.append("编译失败 %s: %s" % (os.path.basename(path), exc))
    check(not errors, "全部 %d 个 Python 文件编译通过" % len(py_files))

    print("== 2. 版本单一真源同步 6 处 ==")
    version_py = read("src/version.py")
    app_py = read("app.py")
    ui_html = read("ui.html")
    nsi = read("installer/PowerTimer.nsi")
    readme = read("README.md")
    build_cmd = read("scripts/build.cmd")
    check('APP_VERSION = "%s"' % APP_VERSION in version_py, "src/version.py APP_VERSION")
    check('APP_VERSION = "%s"' % APP_VERSION in app_py, "app.py APP_VERSION")
    check('v%s' % APP_VERSION in ui_html, "ui.html 侧栏 vX.Y.Z 徽标")
    check('!define APPVER "%s"' % APP_VERSION in nsi, "installer.nsi APPVER")
    check('!define VIProductVersion "%s.0"' % APP_VERSION in nsi, "installer.nsi VIProductVersion")
    check('PowerTimer-Setup-%s.exe' % APP_VERSION in nsi, "installer.nsi OutFile")
    check('v%s' % APP_VERSION in readme, "README.md 版本")
    check('set "PRODUCT_VER=%s"' % APP_VERSION in build_cmd, "scripts/build.cmd PRODUCT_VER")

    print("== 3. 三语键一致与 Uid 覆盖 ==")
    diff = check_parity()
    check(not diff, "Zh/En/Ja 键集合完全一致（各 %d 键）" % len(Zh))
    uids = set(re.findall(r'data-uid="([^"]+)"', ui_html))
    missing = sorted(u for u in uids if u not in Zh)
    check(not missing, "ui.html 静态 Uid 全部有词条（%d 个）" % len(uids))
    js = read("ui/app.js")
    dyn_uids = set(re.findall(r"L\.Get\('([^']+)'\)|L\.Fmt\('([^']+)'", js))
    flat = {a or b for a, b in dyn_uids}
    check(all(k in Zh for k in flat), "ui/app.js 动态 Uid 全部有词条")
    check(all(len(TAGLINES[k]) == 2 for k in ("zh", "en", "ja")), "中英日主副宣传语同步")
    check(all(len(DISCLAIMER[k]) > 40 for k in ("zh", "en", "ja")), "中英日免责声明常驻真源")
    check("PowerTimer" in readme and "PowerTimer" in nsi, "品牌名在 README 与安装向导一致")

    print("== 4. 主题决策自测 ==")
    dark = decide(0.25, 0.20, 0.30)
    light = decide(0.88, 0.90, 0.20)
    check(dark["tone"] == "dark" and 0.32 <= dark["scrim"] <= 0.62, "深色图自适应暗层 32%–62%")
    check(light["tone"] == "light" and "0.98" in light["popupBg"], "浅色图白层与不透明浮层")

    print("== 5. 产物大小与 sha256 ==")
    targets = ["app.py", "ui.html", "ui/app.css", "ui/app.js", "README.md",
               "installer/PowerTimer.nsi", "scripts/build.cmd"]
    for rel in targets:
        path = os.path.join(BASE, rel)
        if os.path.isfile(path):
            print("  %-32s %8d B  sha256=%s" % (rel, os.path.getsize(path), sha256(path)))
        else:
            errors.append("缺失产物: " + rel)
    setup = os.path.join(BASE, "installer", "output", "PowerTimer-Setup-%s.exe" % APP_VERSION)
    if os.path.isfile(setup):
        print("  %-32s %8d B  sha256=%s" % (
            "PowerTimer-Setup.exe", os.path.getsize(setup), sha256(setup)))
    else:
        print("  NOTE 未生成 NSIS 安装包（当前环境无 makensis；见 README 验证边界）")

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
