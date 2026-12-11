; Builds dist\Happy-Setup.exe: installs Happy's code for this user only and adds a Start menu shortcut that sets it up on first open.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6C1F3A52-8E0B-4C7A-9D2E-5B7A1C4F8E31}
AppName=Happy
AppVersion={#AppVersion}
AppPublisher=thepropotato
AppPublisherURL=https://github.com/thepropotato/happy
AppSupportURL=https://github.com/thepropotato/happy/issues
AppUpdatesURL=https://github.com/thepropotato/happy/releases
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\Happy
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
; INNO SETUP 6.7 TURNED WINDOWS' REDIRECTIONGUARD ON FOR SETUP AND EVERYTHING IT STARTS, "OPEN HAPPY" INCLUDED, AND A PER-USER
; INSTALL CANNOT OPT ITS [Run] ENTRY OUT. UV REACHES ITS PYTHON THROUGH A JUNCTION IT MADE, WHICH THE GUARD THEN REFUSED WITH
; OS ERROR 448, SO EVERY FIRST SETUP FAILED. THE GUARD STOPS JUNCTIONS PLANTED IN SHARED FOLDERS; HAPPY ONLY WRITES TO THE USER'S OWN.
RedirectionGuard=no
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=Happy-Setup
SetupIconFile=happy.ico
UninstallDisplayIcon={app}\happy.ico
UninstallDisplayName=Happy
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Put Happy on the desktop"; Flags: unchecked

[Files]
Source: "..\..\dist\windows\app\*"; DestDir: "{app}\app"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "launch.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "happy.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\Happy"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\launch.ps1"""; IconFilename: "{app}\happy.ico"
Name: "{userdesktop}\Happy"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\launch.ps1"""; IconFilename: "{app}\happy.ico"; Tasks: desktopicon

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\launch.ps1"""; Description: "Open Happy"; Flags: postinstall nowait skipifsilent runhidden

; WHAT HAPPY MADE OUTSIDE ITS OWN FOLDER GOES WITH IT: STARTING AT LOGIN, AND THE happy COMMAND.
[UninstallDelete]
Type: files; Name: "{userstartup}\Happy.vbs"
Type: files; Name: "{%USERPROFILE}\.local\bin\happy.cmd"

[Code]
var
  RemoveData: Boolean;

function HappyHome(): String;
begin
  Result := ExpandConstant('{%USERPROFILE}\.happy');
end;

{ HAPPY RUNS FROM ITS PYTHON ENVIRONMENT IN .happy, AND ITS FILES CANNOT BE DELETED WHILE HE IS RUNNING. A PYTHON STARTED
  FROM A VENV RUNS AS A CHILD OF THE VENV'S LAUNCHER, SO IT IS FOUND BY ITS COMMAND LINE AS WELL AS ITS PATH. }
procedure StopHappy();
var
  Code: Integer;
  Home, Script: String;
begin
  Home := HappyHome();
  StringChangeEx(Home, '''', '''''', True);
  Script := '$h = ''' + Home + '\*''; Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like $h -or '
    + '($_.Name -like ''python*'' -and $_.CommandLine -like (''*'' + $h)) } | ForEach-Object { Stop-Process -Id $_.ProcessId '
    + '-Force -ErrorAction SilentlyContinue }';
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "' + Script + '"', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function SetupTestAsked(): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/RUNSETUPTEST') = 0 then
      Result := True;
end;

{ THE WINDOWS BUILD'S CHECK RUNS SETUP AS A CHILD OF THIS INSTALLER, AS "OPEN HAPPY" DOES, SO IT INHERITS WHAT THAT INHERITS:
  RUN FROM THE BUILD'S OWN SHELL INSTEAD, SETUP PASSED WHILE EVERY REAL FIRST SETUP FAILED. }
procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
  Home: String;
begin
  if (CurStep = ssPostInstall) and SetupTestAsked() then
  begin
    Home := HappyHome();
    ForceDirectories(Home);
    if not Exec(ExpandConstant('{cmd}'), '/d /c ""' + ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe') +
        '" -NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\launch.ps1') + '" -Work > "' + Home +
        '\setup-test.log" 2>&1"', '', SW_HIDE, ewWaitUntilTerminated, Code) then
      Code := -1;
    SaveStringToFile(Home + '\setup-test.exit', IntToStr(Code), False);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Home: String;
begin
  Home := HappyHome();
  if CurUninstallStep = usUninstall then
  begin
    { ASKED ONCE, BEFORE ANYTHING IS DELETED. A SILENT UNINSTALL KEEPS IT, SINCE NOBODY WAS ASKED. }
    RemoveData := (not UninstallSilent) and DirExists(Home) and (MsgBox(
      'Also delete your Happy data?' + #13#10#13#10 +
      'This is your settings, keys, history, what Happy remembers about you and your linked WhatsApp. ' +
      'Keep it if you might install Happy again.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES);
    StopHappy();
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    { THE PROGRAM ITSELF, ITS SPEECH MODELS AND CACHES: GIGABYTES THAT ARE NO USE WITHOUT HAPPY. }
    DelTree(Home + '\app', True, True, True);
    DelTree(Home + '\envs', True, True, True);
    DelTree(Home + '\models', True, True, True);
    DelTree(Home + '\search-chrome', True, True, True);
    DelTree(Home + '\places', True, True, True);
    DeleteFile(Home + '\happy.log');
    DeleteFile(Home + '\happy.out');
    DeleteFile(Home + '\happy.pid');
    DeleteFile(Home + '\install.log');
    DeleteFile(Home + '\setup-progress.log');
    DeleteFile(Home + '\mcp-servers.log');
    DeleteFile(Home + '\whatsapp-bridge.log');
    DeleteFile(Home + '\services.json');
    if RemoveData then
      DelTree(Home, True, True, True)
    else
      RemoveDir(Home);
  end;
end;
