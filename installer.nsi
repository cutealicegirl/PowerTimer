; 定时电源 PowerTimer v1.0.0 —— 原版最小安装封装
; 仅打包原版程序文件与内置 Python 3.13 + pywebview 运行时，不引入任何重构组件。

Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"

!define APPVER "1.0.0"
!define APPNAME "PowerTimer"
!define APPNAME_ZH "定时电源"
!define APPDESC "定时电源 PowerTimer - 定时关机/重启/注销/睡眠/锁屏"
!define GITHUB_URL "https://github.com/cutealicegirl/PowerTimer"

Name "${APPNAME_ZH} ${APPNAME}"
BrandingText "${APPNAME} ${APPVER}"
OutFile "C:\Users\13051\WorkBuddy\2026-12-24-07-00-44\.workbuddy\restore\output\PowerTimer-Setup-${APPVER}.exe"
InstallDir "$LOCALAPPDATA\Programs\PowerTimer"
InstallDirRegKey HKCU "Software\PowerTimer" "InstallDir"
RequestExecutionLevel user

VIProductVersion "${APPVER}.0"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "ProductVersion" "${APPVER}"
VIAddVersionKey "FileVersion" "${APPVER}"
VIAddVersionKey "FileDescription" "${APPDESC}"
VIAddVersionKey "LegalCopyright" "${APPNAME}"

SetCompressor /SOLID lzma

!define MUI_ABORTWARNING
!define MUI_ICON "C:\Users\13051\AppData\Local\Programs\PowerTimer\assets\icon.ico"
!define MUI_UNICON "C:\Users\13051\AppData\Local\Programs\PowerTimer\assets\icon.ico"
!define MUI_WELCOMEPAGE_TITLE "欢迎使用 ${APPNAME_ZH} ${APPNAME}"
!define MUI_WELCOMEPAGE_TEXT "本程序用于按计划执行关机、重启、注销、睡眠与锁屏。$\r$\n$\r$\n版本：${APPVER}$\r$\n项目地址：${GITHUB_URL}"
!define MUI_FINISHPAGE_TITLE "${APPNAME_ZH} ${APPNAME} ${APPVER} 安装完成"
!define MUI_FINISHPAGE_TEXT "可从桌面快捷方式或开始菜单启动。$\r$\n项目地址：${GITHUB_URL}"
!define MUI_FINISHPAGE_RUN "$INSTDIR\runtime\pythonw.exe"
!define MUI_FINISHPAGE_RUN_PARAMETERS '$\"$INSTDIR\app.py$\"'
!define MUI_FINISHPAGE_LINK "访问 GitHub 项目页"
!define MUI_FINISHPAGE_LINK_LOCATION "${GITHUB_URL}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"

Section "Install" sec_main
  SetOutPath "$INSTDIR"
  File "C:\Users\13051\AppData\Local\Programs\PowerTimer\app.py"
  File "C:\Users\13051\AppData\Local\Programs\PowerTimer\ui.html"
  File "C:\Users\13051\AppData\Local\Programs\PowerTimer\build_icon.py"
  File "C:\Users\13051\AppData\Local\Programs\PowerTimer\wallpaper.jpg"
  IfFileExists "$INSTDIR\config.json" skip_cfg
  File /oname=config.json "C:\Users\13051\AppData\Local\Programs\PowerTimer\config.json"
  skip_cfg:
  SetOutPath "$INSTDIR\assets"
  File "C:\Users\13051\AppData\Local\Programs\PowerTimer\assets\icon.ico"
  SetOutPath "$INSTDIR\runtime"
  File /r "C:\Users\13051\AppData\Local\Programs\PowerTimer\runtime\*.*"

  SetOutPath "$INSTDIR"
  WriteRegStr HKCU "Software\PowerTimer" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\PowerTimer" "DisplayName" "${APPNAME_ZH} ${APPNAME}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\PowerTimer" "DisplayVersion" "${APPVER}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\PowerTimer" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\PowerTimer" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\PowerTimer" "NoRepair" 1
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateShortCut "$DESKTOP\${APPNAME_ZH}.lnk" "$INSTDIR\runtime\pythonw.exe" '"$INSTDIR\app.py"' "$INSTDIR\assets\icon.ico" 0 SW_SHOWNORMAL "" "${APPDESC}"
  CreateShortCut "$SMPROGRAMS\${APPNAME}.lnk" "$INSTDIR\runtime\pythonw.exe" '"$INSTDIR\app.py"' "$INSTDIR\assets\icon.ico" 0 SW_SHOWNORMAL "" "${APPDESC}"
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\${APPNAME_ZH}.lnk"
  Delete "$SMPROGRAMS\${APPNAME}.lnk"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\assets"
  Delete "$INSTDIR\app.py"
  Delete "$INSTDIR\ui.html"
  Delete "$INSTDIR\build_icon.py"
  Delete "$INSTDIR\config.json"
  Delete "$INSTDIR\PowerTimer.log"
  Delete "$INSTDIR\wallpaper.jpg"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\PowerTimer"
  DeleteRegKey HKCU "Software\PowerTimer"
SectionEnd
