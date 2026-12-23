# -*- coding: utf-8 -*-
"""版本单一真源。

所有对外展示的位置（入口标题、界面侧栏徽标、安装器、README、构建脚本）
都必须与 APP_VERSION 一致；scripts/verify.py 会逐处核对，避免发布后
出现「界面显示新版、安装包仍是旧版」的历史问题。
"""

APP_VERSION = "2.0.0"
APP_NAME = "PowerTimer"
APP_NAME_ZH = "定时电源"

# 宣传语主副两行，中英日同步；品牌名在任何语言都保持 PowerTimer。
TAGLINES = {
    "zh": ("到点自动执行电源计划", "无需安装额外服务"),
    "en": ("Power actions right on schedule", "No extra service required"),
    "ja": ("決めた時刻に電源操作を自動実行", "追加サービス不要"),
}

# 常驻免责声明：README、安装欢迎页与界面风险区共用同一份文案来源。
DISCLAIMER = {
    "zh": (
        "仅用于个人电脑，不可用于生产环境、公用电脑或高安全场景；"
        "定时任务只按计划触发系统电源操作，不验证使用者的身份，"
        "不能替代密码、PIN 或 2FA；执行前请保存工作，倒计时期间可取消；"
        "本程序不会替换系统默认锁屏壁纸。"
    ),
    "en": (
        "For personal computers only; do not use in production, shared, or "
        "high-security environments. Scheduled actions only trigger system power "
        "operations and do not verify the identity of the person at the keyboard; "
        "they cannot replace a password, PIN, or 2FA. Save your work beforehand; "
        "the countdown can be cancelled. This app never replaces the system lock screen wallpaper."
    ),
    "ja": (
        "個人用 PC 専用です。業務環境・共有 PC・高セキュリティ用途では使用しないでください。"
        "予定操作は電源動作を呼び出すだけで、操作者の本人確認は行わず、"
        "パスワード・PIN・2FA の代わりにはなりません。実行前に作業を保存してください。"
        "カウントダウン中は取り消せます。システムのロック画面壁紙は変更しません。"
    ),
}
