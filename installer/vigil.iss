; Inno Setup 脚本：把 PyInstaller 目录模式产物 dist/Daymark/ 打成安装包
; 编译（构建脚本 build_desktop.bat 会自动调用，也可手动）：
;   ISCC.exe /DAPP_VERSION=1.0.0 installer\vigil.iss
; 产物：dist/DaymarkSetup-<版本>.exe
;
; 设计要点：
; - per-user 安装（无需管理员/UAC），程序装到 %LOCALAPPDATA%\Programs\Daymark
;   （用户改过目录则向导默认填上次路径）
; - 目录模式分发（Daymark.exe + _internal/）：无运行时解压，启动快，
;   不会出现 onefile 的「Failed to load Python DLL」升级竞态报错
; - 用户数据在 %APPDATA%\vigil，安装/升级/卸载均不触碰
; - 应用正在运行时：静默升级（应用内自更新）最多等 30 秒让应用退出，超时
;   强杀后继续；交互安装（双击安装包）弹「自动关闭 / 取消」，选是即 taskkill
;   关掉正在运行的应用再继续（不用 AppMutex 指令——它在
;   /SUPPRESSMSGBOXES 下会默认 Cancel 静默放弃，导致升级无反应）
; - 缺 WebView2 运行时（界面渲染依赖）时自动下载安装微软官方引导器
; - 向导语言：简体中文为默认（Inno 自带 ChineseSimplified.isl），可切英文

#define AppName "日迹 Daymark"
#define AppNameEn "Daymark"
#define AppExe "Daymark.exe"
#define LegacyAppExe "Vigil.exe"
#define AppMutexName "DaymarkDesktopMutex"
#define LegacyAppMutexName "VigilDesktopMutex"
; 更换图标时递增：不同路径绕开 Explorer 对旧图标文件的缓存。
#define IconRevision "bird-1"

#ifndef APP_VERSION
#define APP_VERSION "0.0.0"
#endif

; 轻量包传 /DPACK_TAG=-lite（DaymarkSetup-lite-<版本>.exe），
; 精简包传 /DPACK_TAG=-slim（DaymarkSetup-slim-<版本>.exe）；
; 完整包不传，保持 DaymarkSetup-<版本>.exe（两个安装包可同时存在）。
#ifndef PACK_TAG
#define PACK_TAG ""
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
OutputBaseFilename=DaymarkSetup{#PACK_TAG}-{#APP_VERSION}
; 安装包自身图标 + 卸载项图标（与 exe / 快捷方式同源 assets\vigil.ico）
SetupIconFile=..\assets\vigil.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; 有文件被占用时弹 Inno 标准「关闭程序」对话框（随向导语言显示中文）
CloseApplications=yes

[Languages]
; 第一条 = 默认语言：简体中文。Inno 6 默认安装不带中文 .isl，翻译文件随仓库
; 自带（installer/ChineseSimplified.isl，取自 issrc 官方翻译），构建机可复现。
Name: "chs"; MessagesFile: "ChineseSimplified.isl"
Name: "eng"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式(&D)"; \
    GroupDescription: "附加任务:"
Name: "autostart"; Description: "开机自动启动{#AppName}并打开主窗口(&S)"; \
    GroupDescription: "附加任务:"; Flags: unchecked

[Files]
; 整个程序目录（Daymark.exe + _internal 运行库），递归打包
Source: "..\dist\Daymark\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\assets\vigil.ico"; DestDir: "{app}"; DestName: "daymark-icon-{#IconRevision}.ico"; Flags: ignoreversion

[InstallDelete]
; 品牌更名（原名「日报助手」）遗留的快捷方式：Inno 只删除安装日志里记录过的文件，
; AppName 变更后旧名快捷方式不会被清理，会残留一个指向已删除旧 exe 的死链接
Type: files; Name: "{autodesktop}\日报助手.lnk"
Type: files; Name: "{commondesktop}\日报助手.lnk"
Type: files; Name: "{autoprograms}\日报助手.lnk"
; 清理旧版可执行文件（Vigil.exe → Daymark.exe 改名升级后不留死文件）
Type: files; Name: "{app}\{#LegacyAppExe}"
; PyInstaller 运行库整目录先清再装：Inno 升级只覆盖新包里有的文件，旧版本
; 遗留的运行库子目录会留下来。2026-11-06 真实事故：Python 3.10 时代残留的
; _internal\backports\zstd 被 urllib3 2.8 的兜底 import 撞上（本包并不携带
; backports），AttributeError 打断 oss2/requests 整条 import 链，设置/同步
; 接口全部 500。整个 _internal 删掉再装，任何化石残留都活不下来。
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
; 带修订号的图标路径避免 Explorer 继续使用旧 EXE 路径的缓存。
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; \
    IconFilename: "{app}\daymark-icon-{#IconRevision}.ico"; IconIndex: 0; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; \
    IconFilename: "{app}\daymark-icon-{#IconRevision}.ico"; IconIndex: 0; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
; 仅勾选"开机自动启动"任务时写入（卸载时自动删除）。
; 不带 --tray：与应用内"开机自启"开关（vigil/autostart.py）一致，开机默认打开主窗口。
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; \
    ValueType: string; ValueName: "{#AppNameEn}"; \
    ValueData: """{app}\{#AppExe}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
; 应用内升级改为弹出安装向导，[Run] 段在向导点「完成」后自动拉起新版
Filename: "{app}\{#AppExe}"; Description: "启动{#AppName}"; \
    Flags: nowait postinstall

[UninstallDelete]
; 不删 %APPDATA%\vigil 用户数据（vigil.db / 设置 / 日报），升级重装后依然保留

[Code]
const
  WebView2SetupUrl = 'https://go.microsoft.com/fwlink/?linkid=2124701';
  // EdgeUpdate "Clients" 下 WebView2 Runtime 的固定 GUID
  WebView2Key = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

// ---- 等待应用退出（替代 AppMutex 指令）----
// 静默升级时应用自己会先退出（升级脚本负责等待/关闭），安装器在此最多等 30 秒；
// 交互安装则立即弹窗让用户退出后重试。
// 坑：AppMutex 指令在 /SUPPRESSMSGBOXES 下检测到占用会默认 Cancel 静默放弃，
// 表现为「点升级后无任何反应」，所以改用代码轮询。

procedure Sleep(MS: LongInt);
  external 'Sleep@kernel32.dll stdcall';

procedure SHChangeNotify(EventId: LongInt; Flags: LongWord; Item1, Item2: LongInt);
  external 'SHChangeNotify@shell32.dll stdcall';

procedure CurStepChanged(CurStep: TSetupStep);
var
  LegacyRun: String;
  NewRun: String;
begin
  if CurStep = ssPostInstall then
  begin
    // 旧版自启键值（Run\Vigil）迁移到 Run\Daymark，避免指向已删除的 Vigil.exe
    if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Vigil', LegacyRun) then
    begin
      if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', '{#AppNameEn}', NewRun) then
        RegWriteStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', '{#AppNameEn}', '"' + ExpandConstant('{app}\{#AppExe}') + '"');
      RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Vigil');
    end;
    // 快捷方式已创建；通知资源管理器重新读取图标关联。
    SHChangeNotify($08000000, 0, 0, 0);
  end;
end;

function OpenMutexW(DWAccess: LongInt; BInherit: LongBool; SName: String): LongInt;
  external 'OpenMutexW@kernel32.dll stdcall';

procedure CloseHandle(H: LongInt);
  external 'CloseHandle@kernel32.dll stdcall';

function MutexExists(const Name: String): Boolean;
var
  H: LongInt;
begin
  H := OpenMutexW($1F0001, False, Name);  // MUTEX_ALL_ACCESS
  if H <> 0 then
  begin
    CloseHandle(H);
    Result := True;
  end
  else
    Result := False;
end;

function AppIsRunning: Boolean;
begin
  Result := MutexExists('{#AppMutexName}') or MutexExists('{#LegacyAppMutexName}');
end;

procedure KillRunningApp;
var
  R: Integer;
begin
  Exec(ExpandConstant('{sys}\cmd.exe'),
       '/C taskkill /F /IM "{#AppExe}" /IM "{#LegacyAppExe}"', '', SW_HIDE,
       ewWaitUntilTerminated, R);
end;

function InitializeSetup(): Boolean;
var
  Waited: Integer;
begin
  Result := True;
  if WizardSilent() then
  begin
    // 静默升级：等正在运行的应用退出（应用收到升级指令后会自行退出），最多 30 秒
    Waited := 0;
    while AppIsRunning and (Waited < 30000) do
    begin
      Sleep(500);
      Waited := Waited + 500;
    end;
    if AppIsRunning then
    begin
      // 兜底：等待超时进程仍在（旧版本升级链路自身缺陷导致退不出去），
      // 强制结束后再继续，避免静默升级无声失败
      KillRunningApp;
      Sleep(1000);
      if AppIsRunning then
        Result := False;  // 强杀后仍占用：放弃安装（不弹窗）
    end;
    Exit;
  end;
  // 交互安装（双击安装包）：检测到运行中 → 问用户是否自动关闭后继续
  while AppIsRunning do
  begin
    case MsgBox('检测到 {#AppName} 正在运行，安装需要先关闭它。' #13#10 #13#10 +
                '是(Y)：自动关闭应用（含托盘）并继续安装' #13#10 +
                '否(N)：我已手动退出，重新检测' #13#10 +
                '取消：退出安装',
                mbConfirmation, MB_YESNOCANCEL) of
      IDYES:
      begin
        KillRunningApp;
        Sleep(1500);
        if AppIsRunning then
          MsgBox('自动关闭失败（可能没有权限）。请手动退出应用（含托盘）后再试。',
                 mbError, MB_OK);
        // 无论成功与否回到循环顶部重新检测：成功则退出循环继续安装
      end;
      IDNO:
        // 用户已手动退出：直接重新检测（不退出安装）
        Sleep(300);
      else
      begin
        Result := False;  // 取消
        Exit;
      end;
    end;
  end;
end;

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
