# PowerTimer（定时电源）

> 主副宣传语：到点自动执行电源计划 / 无需安装额外服务
> English: Power actions right on schedule / No extra service required
> 日本語：決めた時刻に電源操作を自動実行 / 追加サービス不要

**当前版本：v2.0.0**（安装包资产名 `PowerTimer-Setup-2.0.0.exe`，14,240,610 字节，sha256 `b40ccbc4dd43fab848ce2267a6f835d03efc2d60be1a57adff33336891ca4d99`。）  
**下载地址**：https://github.com/cutealicegirl/PowerTimer/releases/download/v2.0.0/PowerTimer-Setup-2.0.0.exe

## 免责声明（常驻）

本软件仅用于个人电脑，不可用于生产环境、公用电脑或高安全场景；定时任务只按计划触发系统电源操作，不验证使用者的身份，不能替代密码、PIN 或 2FA；执行前请保存工作，倒计时期间可取消；本程序不会替换系统默认锁屏壁纸。

For personal computers only; do not use in production, shared, or high-security environments. Scheduled actions only trigger system power operations and do not verify the identity of the person at the keyboard; they cannot replace a password, PIN, or 2FA. Save your work beforehand; the countdown can be cancelled. This app never replaces the system lock screen wallpaper.

個人用 PC 専用です。業務環境・共有 PC・高セキュリティ用途では使用しないでください。予定操作は電源動作を呼び出すだけで、操作者の本人確認は行わず、パスワード・PIN・2FA の代わりにはなりません。実行前に作業を保存してください。カウントダウン中は取り消せます。システムのロック画面壁紙は変更しません。

## 功能简介

- 支持关机、重启、注销、睡眠、锁屏五种电源动作，提供快速倒计时与按时刻重复两类计划。
- 关机与重启通过系统级倒计时触发，期间可取消；不会强制结束未挂起的应用，也不会无感执行。
- 浅色设计系统，6 项核心导航，中英日三语实时切换，托盘提示与菜单同步刷新。
- 主区域图片背景按 48×48 采样亮度分布自适应深浅文字与遮罩，绝不改动系统桌面或锁屏壁纸。
- 关闭窗口仅缩到托盘继续值守；窗口隐藏或最小化时自动降频以节省资源。

## 目录结构

```
app.py                 启动入口：单实例、窗口、托盘与事件分发
src/version.py         版本单一真源、宣传语与三语免责声明
src/config.py          共享配置、原子写入、数据目录 ACL 与 SettingsSignature
src/localization.py    Zh / En / Ja 三语字典与 L.Changed
src/theme.py           48×48 亮度分布决策（Mean / LightRatio / ContrastRisk）
src/win32api.py        电源动作、托盘图标 DPI 缓存、单实例 Mutex、自启项
src/scheduler.py       静态调度服务、事件驱动、滞回与执行前二次复核
src/api.py             JS 桥，全链路 try/catch 静默降级
ui.html / ui/app.css / ui/app.js   浅色界面与三语 Uid 绑定
installer/PowerTimer.nsi           NSIS 安装/维护/卸载三模式脚本
scripts/build.cmd / build-installer.cmd / verify.py   构建与校验
```

数据目录为 `%ProgramData%\PowerTimer`，由 `icacls` 授权 LocalSystem、Administrators、当前用户与活动控制台会话用户 SID；首次启动会从旧版程序目录迁移 `config.json` 与壁纸文件。配置与壁纸均以 `.tmp` 落盘再 `os.replace` 覆盖，避免关机打断造成半截文件。日志只追加不截断，技术细节只写日志，界面仅给出用户可读的一句话反馈。

## 开发说明

- 本轮 2.0.0 按 BtUnlock 非功能要素规范对「定时电源」做了整体重构，保留原有 Python + pywebview + Win32 ctypes 技术栈与桌面快捷方式入口，同时把过去堆在 `app.py` 中的调度、配置、Win32 调用与 JS 桥拆成 `src/` 下互不依赖 UI 的共享层，入口只负责单实例、窗口与托盘生命周期，这样即使在没有界面的上下文里也能完成编译与逻辑校验，而历史版本里一处配置写坏就会连带整个窗口启动失败的问题也被隔离在可单独验证的模块中。
- 品牌与措辞方面，所有语言与安装向导统一使用 PowerTimer 作为应用名，「定时电源」仅作为中文界面的官方中文名，免责声明以同一份文案来源常驻 README、安装欢迎页与界面风险区，宣传语维持主副两行并在中英日三语同步，锁屏动作只调用系统 LockWorkStation，不模拟按键、不无感登录、不替换系统锁屏壁纸，且界面文案全部面向用户视角，不再出现内部字段、技术图例或无意义灰体备注。
- 视觉方面改用 #F7F9FC 浅灰底、白色卡片、#E9EDF3 细边框、12px 卡片圆角与 8px 控件圆角，功能绿定为 #10B981，左侧主导航 14.5 SemiBold 明显大于页面正文，下拉框 27px、滑动开关与小圆角徽标保持紧凑，核心导航收拢为当前状态、快速倒计时、定时计划、运行与自启、外观与语言、使用说明六项，语言与背景偏好集中在「外观与语言」；托盘图标按 DPI 预加载缓存 HICON，刷新只改文字不反复创建 GDI 句柄。
- 语义配色按功能维度分色且全部通过主题变量绑定，同区不同功能分色，日志按 ERROR/WARN/DEBUG 分级着色；图片背景模式去除分区底色与边框，由前端 48×48 采样亮度分布（Mean、LightRatio、ContrastRisk），后端按 `Mean*0.72 + LightRatio*0.28` 统一决策深浅文字方案，深色图叠加 32%–62% 自适应暗层与近黑高不透明柔光，浅色图用轻度白层与白色柔光，下拉浮层保持不透明，并在动态列表生成后同步补光，杜绝了旧版「深色字配深色照片」整页不可读的情况。
- 多语言由 `Localization.cs` 等价的 `src/localization.py` 维护 Zh/En/Ja 三套键集合完全一致的字典（本轮 210 键），静态文本通过 Uid + L.Get 绑定、动态文本通过 L.Fmt 格式化，切换语言即触发 L.Changed 并同步刷新界面与托盘；当前状态页采用不可轮换的固定槽位，顶部即时展示刷新时间，列出待完成设置清单并提供一键跳转，计划类型结合类别、时刻与时长稳定推断并始终给出最可能的用途猜测。
- 安装与维护体验按首次安装直接安装、已安装才显示维护方式页拆分为修复安装（推荐，保留配置与计划并固定覆盖原目录）、卸载后重装与仅卸载三条独立流程，仅卸载立即移交独立卸载器向导且不出现安装页与安装文案，PRE 兜底 Abort，运行前提检查只在真正安装前执行，彻底卸载会清除自启项、快捷方式、数据目录与程序文件并刷新 Shell 图标缓存。
- 健壮性方面采用快速轮询加滞回去抖与执行前二次复核，避免时钟抖动或重叠轮询造成的重复触发；单实例使用按数据目录哈希隔离的全局 Mutex 并处理 WAIT_ABANDONED，重复启动执行 Show + Normal + Activate 保证任务栏按钮正常；配置写入先落 `.tmp` 再 `os.replace`，全链路 try/catch 静默降级，设置、日志、图标或权限失败都不会导致崩溃。
- 版本单一真源同步在 `src/version.py`、`app.py`、`ui.html` 侧栏徽标、`installer/PowerTimer.nsi`、`README.md` 与 `scripts/build.cmd` 六处，启动期与构建期双重断言；后续同版本迭代覆盖同版本 Release 资产并保留历史版本，提交信息使用英文 conventional 格式（如 `style: refine status slots (2.0.0)`），打包后执行完整编译、NSIS 输出、文件大小与 sha256 核对，下载链接固定为 `https://github.com/cutealicegirl/PowerTimer/releases/download/vX.Y.Z/PowerTimer-Setup-X.Y.Z.exe`。
- 本轮完成首次真实打包与发布：为 NSIS 脚本补上 UTF-8 BOM、`$%PROGRAMDATA%` 环境变量写法、完成页运行参数的 `$\"` 转义与快捷方式热键占位，排除 `src/__pycache__` 与 `.pyc` 后由 NSIS 3.13 编译出 `PowerTimer-Setup-2.0.0.exe` 并核对体积与 sha256；安装结束页写入 GitHub 项目地址，发布流程通过 `CredReadW` 读取本机 `git:https://github.com` 凭据走 REST API 提交 blobs/trees/commits、PATCH ref 与上传 Release 资产，全程不弹账户选择或交互式登录，并在上传后逐字节比对本地与远端 sha256，避免以往手工打包时安装包版本滞后于源码或资产上传不完整的问题。

## 构建与校验

```bat
scripts\build.cmd
scripts\build-installer.cmd
scripts\verify.py
```

`verify.py` 会检查 Python 编译、六处版本一致性、三语键集合一致、界面 Uid 是否都有对应词条，并输出主要产物大小与 sha256。安装包由 NSIS 3 编译，脚本需保存为 UTF-8 BOM 以确保中文向导文案被正确识别；`scripts/publish.py` 负责在凭据可用时通过 REST API 提交源码与 Release 资产。

## 验证边界

已由 NSIS 3.13 实际编译出 `PowerTimer-Setup-2.0.0.exe`（14,240,610 字节，sha256 `b40ccbc4dd43fab848ce2267a6f835d03efc2d60be1a57adff33336891ca4d99`），并完成 Python 编译、六处版本贯穿、三语 210 键一致、Uid 覆盖、核心调度与主题决策自测以及浅色与壁纸界面静态预览检查；由于当前环境限制，尚未实测首次安装/修复/卸载后重装/仅卸载向导的实际点击流程，也未在真机触发关机、重启、注销、睡眠或锁屏电源动作，这部分以实际运行效果为准。
