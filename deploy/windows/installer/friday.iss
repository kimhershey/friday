; FRIDAY 설치 파일의 스크립트 (Inno Setup 6.3 이상)
;
; 런타임 패키지(`python -m deploy.package`가 모은 폴더)를 설치 파일 하나로 묶습니다.
; 직접 부르지 않고 빌드 도구(deploy/package/installer.py)가 값을 넘겨 ISCC로 컴파일합니다.
;   /DAppVersion=0.1.0  /DFileVersion=0.1.0.0  /DSourceDir=<런타임 패키지>  /DOutputDir=<둘 곳>  /DIconFile=<아이콘>
;
; - 관리자 권한 없이 지금 사용자의 계정에 설치합니다(기본: %LOCALAPPDATA%\Programs\Friday).
; - 설정, DB, 모델 같은 데이터는 프로그램 폴더가 아니라 %LOCALAPPDATA%\Friday에 생깁니다(실행 파일이 정합니다).
;   그래서 새 판을 덮어 설치해도 데이터는 그대로 남습니다.
; - 이 파일은 UTF-8(BOM 있음)로 저장합니다.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef FileVersion
  #define FileVersion "0.0.0.0"
#endif
#ifndef SourceDir
  #error "The runtime package folder must be given with /DSourceDir=..."
#endif
#ifndef OutputDir
  #define OutputDir "."
#endif

#define AppName "FRIDAY"
#define AppExe "Friday.exe"
#define AppUrl "https://github.com/kimhershey/friday"
; 실행 파일(Launcher.cs)이 잡는 뮤텍스의 이름과 같아야 합니다. 프라이데이가 떠 있으면 설치와 제거를 멈춥니다.
#define AppMutexName "FridayAssistantLauncher"
; 작업 스케줄러에 등록하는 로그온 작업의 이름(shared/system/task_scheduler.py의 FRIDAY_TASK_NAME).
#define LogonTaskName "FRIDAY"

[Setup]
AppId={{919504F8-32C2-4D62-80FD-34828B94561F}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
AppMutex={#AppMutexName}
DefaultDirName={localappdata}\Programs\Friday
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
LicenseFile={#SourceDir}\licenses\FRIDAY-LICENSE.txt
OutputDir={#OutputDir}
OutputBaseFilename=FridaySetup-{#AppVersion}
#ifdef IconFile
SetupIconFile={#IconFile}
#endif
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
VersionInfoVersion={#FileVersion}
VersionInfoProductName={#AppName}
VersionInfoProductTextVersion={#AppVersion}
VersionInfoDescription={#AppName} Setup
WizardStyle=modern
ShowLanguageDialog=auto
Compression=lzma2/max
SolidCompression=no
LZMAUseSeparateProcess=yes
SetupLogging=yes

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
korean.DesktopIcon=바탕 화면에 바로 가기 만들기
english.DesktopIcon=Create a desktop shortcut
korean.LaunchNow=프라이데이 실행
english.LaunchNow=Launch FRIDAY
korean.RemoveDataQuestion=프라이데이의 데이터(설정, 대화 기록, 가져온 모델 파일)도 지우시겠습니까?%n%n위치: %1%n%n"아니요"를 고르면 그대로 남아, 다시 설치하면 이어서 쓸 수 있습니다.
english.RemoveDataQuestion=Do you also want to delete FRIDAY's data (settings, conversations and imported model files)?%n%nLocation: %1%n%nChoose "No" to keep it, so that a later installation can pick up where you left off.

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"; Flags: unchecked

[InstallDelete]
; 앞선 판의 파일이 새 판과 섞이지 않게, 프로그램 폴더의 내용은 지우고 새로 둡니다. 데이터는 다른 폴더에 있습니다.
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\licenses"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchNow}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 돌면서 생긴 파일(__pycache__ 등)까지 프로그램 폴더를 비웁니다. 데이터 폴더는 여기서 지우지 않습니다.
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\licenses"

[Code]
// 데이터 폴더의 기본 자리. 실행 파일(Launcher.cs)이 정하는 자리와 같아야 합니다.
function DefaultDataDir(): String;
begin
  Result := ExpandConstant('{localappdata}\Friday');
end;

// 지금 쓰는 데이터 폴더. 환경변수 FRIDAY_DATA_DIR로 옮겨 두었으면 그곳입니다.
function DataDir(): String;
begin
  Result := GetEnv('FRIDAY_DATA_DIR');
  if Result = '' then
    Result := DefaultDataDir();
end;

// 내장 DB(PostgreSQL)가 떠 있으면 내립니다. 프라이데이가 비정상으로 끝나 DB만 남았을 때를 위한 것입니다.
procedure StopDatabase();
var
  PgCtl, ClusterDir: String;
  ResultCode: Integer;
begin
  PgCtl := ExpandConstant('{app}\runtime\pgsql\bin\pg_ctl.exe');
  ClusterDir := DataDir() + '\var\pgdata';
  if not FileExists(PgCtl) then
    exit;
  if not FileExists(ClusterDir + '\postmaster.pid') then
    exit;
  Exec(PgCtl, 'stop -D "' + ClusterDir + '" -m fast -w -t 30', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

// 로그온할 때 프라이데이를 띄우는 작업을 지웁니다. 이 설치의 실행 파일을 가리킬 때만 지웁니다
// (소스에서 따로 설치한 프라이데이가 같은 이름의 작업을 쓰고 있을 수 있습니다).
procedure RemoveLogonTask();
var
  Launcher, Command: String;
  ResultCode: Integer;
begin
  Launcher := ExpandConstant('{app}\{#AppExe}');
  StringChangeEx(Launcher, '''', '''''', True);
  Command :=
    '$task = Get-ScheduledTask -TaskName ''{#LogonTaskName}'' -ErrorAction SilentlyContinue; ' +
    'if ($task -and ($task.Actions[0].Execute.Trim([char]34) -ieq ''' + Launcher + ''')) ' +
    '{ Unregister-ScheduledTask -TaskName ''{#LogonTaskName}'' -Confirm:$false }';
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "' + Command + '"',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

// 덮어 설치하기 전에, 남아 있는 내장 DB를 내려 파일을 바꿀 수 있게 합니다.
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopDatabase();
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  // 파일을 지우기 전에: 내장 DB를 내리고 로그온 작업을 지웁니다.
  if CurUninstallStep = usUninstall then
  begin
    StopDatabase();
    RemoveLogonTask();
  end;

  // 파일을 지운 뒤에: 데이터도 지울지 묻습니다. 조용히 지울 때와 데이터 폴더를 옮겨 둔 때에는 묻지 않고 남깁니다.
  if CurUninstallStep = usPostUninstall then
  begin
    Data := DefaultDataDir();
    if UninstallSilent() then
      exit;
    if GetEnv('FRIDAY_DATA_DIR') <> '' then
      exit;
    if not DirExists(Data) then
      exit;
    if MsgBox(FmtMessage(CustomMessage('RemoveDataQuestion'), [Data]), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(Data, True, True, True);
  end;
end;
