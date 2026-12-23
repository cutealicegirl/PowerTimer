; PowerTimer NSIS 安装 / 维护 / 卸载脚本
; 品牌在所有语言与向导页面统一为 PowerTimer；「定时电源」仅用于中文界面的官方中文名。
; 版本同步第 4 处：APPVER / VIProductVersion / OutFile 必须与 src/version.py 一致。
; 之所以不安装 SYSTEM 服务、计划任务或 COM 组件：本工具是 per-user 托盘程序，
; 依赖 HKCU Run 自启与用户态 Win32 API，无需 SYSTEM 权限，也避免出现服务与客户端权限错位。

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "nsDialogs.nsh"
!include "FileFunc.nsh"

!define APPNAME "PowerTimer"
!define APPNAME_ZH "定时电源"
!define APPVER "2.0.0"
!define VIProductVersion "2.0.0.0"
!define OUTDIR "output"
!define REGKEY "Software\PowerTimer"
!define DATAKEY "$%PROGRAMDATA%\PowerTimer"
; 结束页展示的项目地址，与 README 中固定的 Release 下载链接保持一致。
!define GITHUB_URL "https://github.com/cutealicegirl/PowerTimer"

Name "${APPNAME}"
OutFile "${OUTDIR}\PowerTimer-Setup-2.0.0.exe"
InstallDir "$LOCALAPPDATA\Programs\PowerTimer"
InstallDirRegKey HKCU "${REGKEY}" "InstallDir"
RequestExecutionLevel user
ShowInstDetails show
ShowUninstDetails show
SetCompressor /SOLID lzma

VIProductVersion "${VIProductVersion}"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "FileDescription" "${APPNAME} Setup"
VIAddVersionKey "FileVersion" "${APPVER}"
VIAddVersionKey "ProductVersion" "${APPVER}"
VIAddVersionKey "LegalCopyright" "${APPNAME}"

Var /GLOBAL Mode            ; 0=首次安装 1=修复安装 2=卸载后重装 3=仅卸载
Var /GLOBAL IsInstalled
Var /GLOBAL MaintDialog
Var /GLOBAL MaintRepair
Var /GLOBAL MaintReinstall
Var /GLOBAL MaintUninstall
Var /GLOBAL UninstallerTmp

; ---------------- 界面配置（各流程标题与文案严格隔离） ----------------
!define MUI_ABORTWARNING
!define MUI_ABORTWARNING_TEXT "确定要中止 ${APPNAME} 的操作吗？未完成的更改不会生效。"
!define MUI_WELCOMEPAGE_TITLE "欢迎安装 ${APPNAME}"
!define MUI_WELCOMEPAGE_TEXT "（官方中文名：${APPNAME_ZH}）$\r$\n$\r$\n免责声明：仅用于个人电脑，不可用于生产环境、公用电脑或高安全场景；定时任务只按计划触发系统电源操作，不验证使用者的身份，不能替代密码、PIN 或 2FA；执行前请保存工作，倒计时期间可取消；本程序不会替换系统默认锁屏壁纸。$\r$\n$\r$\n版本 v${APPVER}"
!define MUI_FINISHPAGE_TITLE "${APPNAME} 安装完成"
!define MUI_FINISHPAGE_TEXT "版本 v${APPVER}。$\r$\n已创建桌面快捷方式，可通过托盘图标或桌面图标打开 ${APPNAME}。$\r$\n$\r$\n免责声明：仅用于个人电脑，不可用于生产环境、公用电脑或高安全场景，不能替代密码、PIN 或 2FA。"
!define MUI_FINISHPAGE_RUN "$INSTDIR\runtime\pythonw.exe"
!define MUI_FINISHPAGE_RUN_PARAMETERS '$\"$INSTDIR\app.py$\"'
!define MUI_FINISHPAGE_RUN_TEXT "打开程序"
!define MUI_FINISHPAGE_SHOWREADME ""
!if "${GITHUB_URL}" != ""
  !define MUI_FINISHPAGE_LINK "GitHub 项目地址：${GITHUB_URL}"
  !define MUI_FINISHPAGE_LINK_LOCATION "${GITHUB_URL}"
!endif
!define MUI_UNCONFIRMPAGE_TEXT_TOP "即将卸载 ${APPNAME}。此操作会清除程序文件、开机自启、快捷方式与本地配置及计划，且不会安装任何组件。"
!define MUI_UNFINISHPAGE_TITLE "${APPNAME} 卸载完成"
!define MUI_UNFINISHPAGE_TEXT "已清除 ${APPNAME} 的程序文件、自启项、快捷方式与数据目录。$\r$\n$\r$\n免责声明：仅用于个人电脑，不可用于生产环境、公用电脑或高安全场景，不能替代密码、PIN 或 2FA。"

; 目录页只在「卸载后重装」出现；修复安装固定覆盖原目录，禁止另选目录造成双份安装。
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipDirUnlessReinstall
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH

!insertmacro MUI_LANGUAGE "SimpChinese"

; ---------------- 初始化与维护方式页 ----------------
Function .onInit
  StrCpy $Mode 0
  StrCpy $IsInstalled 0
  ReadRegStr $0 HKCU "${REGKEY}" "InstallDir"
  ${If} $0 != ""
    StrCpy $INSTDIR $0
  ${EndIf}
  IfFileExists "$INSTDIR\app.py" 0 not_installed
    StrCpy $IsInstalled 1
    Call ShowMaintenance
    ${If} $Mode == 3
      ; 「仅卸载」立即移交独立卸载器向导，HideWindow 后 Quit，绝不显示安装页。
      GetTempFileName $UninstallerTmp
      WriteUninstaller $UninstallerTmp
      HideWindow
      ExecWait '"$UninstallerTmp"'
      Delete $UninstallerTmp
      Quit
    ${EndIf}
  not_installed:
  ${If} $Mode == 0
    ; 首次安装直接安装，不显示「首次安装」提示。
  ${EndIf}
FunctionEnd

Function ShowMaintenance
  nsDialogs::Create 1018
  Pop $MaintDialog
  ${If} $MaintDialog == error
    Abort
  ${EndIf}
  ${NSD_CreateLabel} 0 0 100% 24u "维护方式（${APPNAME} v${APPVER}）"
  ${NSD_CreateRadioButton} 0 34u 100% 16u "修复安装（推荐，保留配置与计划，固定覆盖原目录）"
  Pop $MaintRepair
  ${NSD_CreateRadioButton} 0 58u 100% 16u "卸载后重装（清空配置与计划，可重新选择目录）"
  Pop $MaintReinstall
  ${NSD_CreateRadioButton} 0 82u 100% 16u "仅卸载"
  Pop $MaintUninstall
  ${NSD_CreateLabel} 0 108u 100% 56u "免责声明：仅用于个人电脑，不可用于生产环境、公用电脑或高安全场景；定时任务不验证使用者身份，不能替代密码、PIN 或 2FA。"
  ${NSD_Check} $MaintRepair
  nsDialogs::Show
  ${NSD_GetState} $MaintRepair $0
  ${NSD_GetState} $MaintReinstall $1
  ${NSD_GetState} $MaintUninstall $2
  ${If} $2 == ${BST_CHECKED}
    StrCpy $Mode 3
  ${ElseIf} $1 == ${BST_CHECKED}
    StrCpy $Mode 2
  ${Else}
    StrCpy $Mode 1
  ${EndIf}
FunctionEnd

Function SkipDirUnlessReinstall
  ${If} $Mode != 2
    Abort
  ${EndIf}
FunctionEnd

; 运行前提检查只在真正安装前执行，绝不阻挡卸载。
Function .onInstSuccess
  WriteRegStr HKCU "${REGKEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${REGKEY}" "Version" "${APPVER}"
FunctionEnd

Section "Install" SEC_MAIN
  ${If} $Mode == 2
    ; 卸载后重装：清空数据目录与旧程序文件。
    RMDir /r "$INSTDIR\runtime"
    Delete "$INSTDIR\app.py"
    RMDir /r "${DATAKEY}"
  ${EndIf}
  ${If} $IsInstalled == 1
  ${AndIf} $Mode != 2
    ; 修复安装：保留 %ProgramData%\PowerTimer 中的配置与计划。
  ${Else}
    ; 真正安装前检查内置 Python 运行时是否完整；PRE 兜底 Abort。
    IfFileExists "$INSTDIR\runtime\pythonw.exe" 0 runtime_missing
    Goto runtime_ok
    runtime_missing:
      MessageBox MB_ABORTRETRYIGNORE|MB_ICONSTOP "安装前提未满足：未找到内置 Python 运行时。$\r$\n请重新获取完整安装包后重试。" /SD IDABORT IDIGNORE runtime_ok IDRETRY runtime_missing
      Abort
    runtime_ok:
  ${EndIf}

  SetOutPath "$INSTDIR"
  File "..\app.py"
  File "..\ui.html"
  File "..\README.md"
  File /r /x "__pycache__" /x "*.pyc" "..\src"
  File /r "..\ui"
  File /r "..\assets"
  File /r "..\runtime"

  ; 显式指定图标并刷新 Shell 缓存，避免快捷方式显示默认空白图标。
  CreateShortCut "$DESKTOP\${APPNAME_ZH}.lnk" "$INSTDIR\runtime\pythonw.exe" '"$INSTDIR\app.py"' "$INSTDIR\assets\icon.ico" 0 SW_SHOWNORMAL "" "启动 ${APPNAME}"
  CreateShortCut "$SMPROGRAMS\${APPNAME}.lnk" "$INSTDIR\runtime\pythonw.exe" '"$INSTDIR\app.py"' "$INSTDIR\assets\icon.ico" 0 SW_SHOWNORMAL "" "启动 ${APPNAME}"
  WriteUninstaller "$INSTDIR\PowerTimer-Uninstall.exe"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, i 0, i 0)'
SectionEnd

Section "Uninstall" SEC_UNINSTALL
  ; 仅卸载流程不显示任何安装页与安装文案，直接清理全部痕迹。
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "${APPNAME}"
  DeleteRegKey HKCU "${REGKEY}"
  Delete "$DESKTOP\${APPNAME_ZH}.lnk"
  Delete "$SMPROGRAMS\${APPNAME}.lnk"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\src"
  RMDir /r "$INSTDIR\ui"
  RMDir /r "$INSTDIR\assets"
  RMDir /r "${DATAKEY}"
  Delete "$INSTDIR\app.py"
  Delete "$INSTDIR\ui.html"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\PowerTimer-Uninstall.exe"
  RMDir "$INSTDIR"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, i 0, i 0)'
SectionEnd
