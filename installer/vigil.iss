; Inno Setup 脚本：把 dist/Vigil.exe 包装成安装包
; 编译（构建脚本 build_desktop.bat 会自动调用，也可手动）：
;   ISCC.exe /DAPP_VERSION=1.0.0 installer\vigil.iss
; 产物：dist/VigilSetup-<版本>.exe
;
; 设计要点：
; - per-user 安装（无需管理员/UAC），程序装到 %LOCALAPPDATA%\Programs\Vigil
; - 用户数据在 %APPDATA%\vigil，安装/升级/卸载均不触碰
; - AppMutex 检测正在运行的应用，提示关闭后再继续
; - 缺 WebView2 运行时（界面渲染依赖）时自动下载安装微软官方引导器

#define AppName "日报助手"
#define AppNameEn "Vigil"
#define AppExe "Vigil.exe"
#define AppMutexName "VigilDesktopMutex"

#ifndef APP_VERSION
#define APP_VERSION "0.0.0"
#endif

[Setup]
AppId={{8E7B6F2A-4C3D-4E8A-9B5F-1A2C3D4E5F60}
AppName={#AppName} ({#AppNameEn})
AppVersion={#APP_VERSION}
AppVerName={#AppName} {#APP_VERSION}
AppPublisher={#AppNameEn}
; per-user 安装：{autopf} 解析为 %LOCALAPPDATA%\Programs，无需 UAC
PrivilegesRequired=lowest
DefaultDirName={autopf}\{#AppNameEn}
DisableProgramGroupPage=yes
AllowNoIcons=yes
OutputDir=..\dist
OutputBaseFilename=VigilSetup-{#APP_VERSION}
SetupIconFile=..\assets\vigil.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; 正在运行时（含隐藏到托盘）提示用户关闭
AppMutex={#AppMutexName}

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式(&D)"; \
    GroupDescription: "附加任务:"
Name: "autostart"; Description: "开机自动启动{#AppName}（后台监控/定时日报需要常驻）(&S)"; \
    GroupDescription: "附加任务:"; Flags: unchecked

[Files]
Source: "..\dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; 仅勾选"开机自动启动"任务时写入（卸载时自动删除）。
; 命令带 --tray：与应用内"开机自启"开关（vigil/autostart.py）写入的命令保持一致，
; 避免安装器覆盖后丢失"启动即隐藏到托盘"的行为。
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; \
    ValueType: string; ValueName: "{#AppNameEn}"; \
    ValueData: """{app}\{#AppExe}"" --tray"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
; 不带 skipifsilent：静默升级（/VERYSILENT）完成后自动把应用拉起来
Filename: "{app}\{#AppExe}"; Description: "启动{#AppName}"; \
    Flags: nowait postinstall

[UninstallDelete]
; 不删 %APPDATA%\vigil 用户数据（vigil.db / 设置 / 日报），升级重装后依然保留

[Code]
const
  WebView2SetupUrl = 'https://go.microsoft.com/fwlink/?linkid=2124701';
  // EdgeUpdate "Clients" 下 WebView2 Runtime 的固定 GUID
  WebView2Key = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function WebView2Installed: Boolean;
var
  Version: String;
begin
  // 机器级安装可能写在 HKLM 的 32/64 位两个视图，用户级安装在 HKCU
  Result :=
    RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\' + WebView2Key, 'pv', Version) or
    RegQueryStringValue(HKLM, WebView2Key, 'pv', Version) or
    RegQueryStringValue(HKCU, WebView2Key, 'pv', Version);
  if Result then
    Result := (Version <> '') and (Version <> '0.0.0.0');
end;

function OnDownloadProgress(const Url, FileName: String; const Progress, ProgressMax: Int64): Boolean;
begin
  Result := True;  // 返回 True 继续下载
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  SetupPath: String;
  ResultCode: Integer;
begin
  Result := '';
  if WebView2Installed then
    Exit;

  if MsgBox('未检测到 Microsoft Edge WebView2 运行时（界面渲染需要）。' + #13#10 +
            '是否现在下载并安装？（约 2 MB 引导器，需联网）',
            mbConfirmation, MB_YESNO) <> IDYES then
  begin
    Result := '缺少 WebView2 运行时，无法继续安装。';
    Exit;
  end;

  try
    SetupPath := ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe');
    DownloadTemporaryFile(WebView2SetupUrl, SetupPath, '', @OnDownloadProgress);
    Exec(SetupPath, '/silent /install', '', SW_SHOW, ewWaitUntilTerminated, ResultCode);
  except
    MsgBox('WebView2 引导器下载失败，请检查网络。', mbError, MB_OK);
  end;

  if not WebView2Installed then
    Result := 'WebView2 运行时未安装成功，请到微软官网手动安装后重试。';
end;
