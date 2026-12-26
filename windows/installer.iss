; Watchwick installer (Inno Setup 6). Built by windows\build.py:
;   ISCC /DVersion=x.y.z /DSource=<dist\Watchwick> /DOutput=<dist> windows\installer.iss
;
; Installs for the current user only (no administrator rights): the app goes to
; %LOCALAPPDATA%\Programs\Watchwick, with a Start menu entry. Optional: connect the agents
; it finds (runs setup.js install, which replaces hooks from any other Watchwick copy),
; start at sign-in, a desktop icon. Uninstalling removes the hooks it added and the
; sign-in entry; your activity data in %USERPROFILE%\.claude\pulse stays.

#ifndef Version
  #define Version "0.0.0"
#endif
#ifndef Source
  #define Source "..\dist\Watchwick"
#endif
#ifndef Output
  #define Output "..\dist"
#endif

[Setup]
AppId={{7C4E1F3A-52B8-4D0E-9A61-3B2F8E5D9C47}
AppName=Watchwick
AppVersion={#Version}
AppVerName=Watchwick {#Version}
AppPublisher=Nidhin
DefaultDirName={localappdata}\Programs\Watchwick
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#Output}
OutputBaseFilename=Watchwick-Setup-{#Version}
SetupIconFile=watchwick.ico
UninstallDisplayIcon={app}\Watchwick.exe
UninstallDisplayName=Watchwick
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "claude"; Description: "Claude Code"; GroupDescription: "Connect these agents:"; Check: HasFolder('.claude')
Name: "codex"; Description: "Codex"; GroupDescription: "Connect these agents:"; Check: HasCodex
Name: "gemini"; Description: "Gemini CLI"; GroupDescription: "Connect these agents:"; Check: HasFolder('.gemini')
Name: "autostart"; Description: "Start Watchwick when I sign in"; GroupDescription: "Options:"
Name: "desktopicon"; Description: "Desktop icon"; GroupDescription: "Options:"; Flags: unchecked

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Watchwick"; Filename: "{app}\Watchwick.exe"; Comment: "What your coding agents are doing"
Name: "{autodesktop}\Watchwick"; Filename: "{app}\Watchwick.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Watchwick"; ValueData: """{app}\Watchwick.exe"""; Tasks: autostart
; The tray menu can turn "Start with Windows" on later: remove the entry on uninstall either way.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Watchwick"; Flags: uninsdeletevalue

[Run]
Filename: "{cmd}"; Parameters: "/c node ""{app}\setup.js"" install claude"; StatusMsg: "Connecting Claude Code…"; Tasks: claude; Flags: runhidden; Check: HasNode
Filename: "{cmd}"; Parameters: "/c node ""{app}\setup.js"" install codex"; StatusMsg: "Connecting Codex…"; Tasks: codex; Flags: runhidden; Check: HasNode
Filename: "{cmd}"; Parameters: "/c node ""{app}\setup.js"" install gemini"; StatusMsg: "Connecting Gemini CLI…"; Tasks: gemini; Flags: runhidden; Check: HasNode
Filename: "{app}\Watchwick.exe"; Description: "Start Watchwick now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM Watchwick.exe"; Flags: runhidden; RunOnceId: "StopApp"
Filename: "{cmd}"; Parameters: "/c node ""{app}\setup.js"" uninstall claude"; Flags: runhidden; RunOnceId: "UnhookClaude"
Filename: "{cmd}"; Parameters: "/c node ""{app}\setup.js"" uninstall codex"; Flags: runhidden; RunOnceId: "UnhookCodex"
Filename: "{cmd}"; Parameters: "/c node ""{app}\setup.js"" uninstall gemini"; Flags: runhidden; RunOnceId: "UnhookGemini"

[Code]
function HasFolder(Name: String): Boolean;
begin
  Result := DirExists(ExpandConstant('{%USERPROFILE}\') + Name);
end;

function HasCodex: Boolean;
begin
  Result := HasFolder('.codex') or (GetEnv('CODEX_HOME') <> '');
end;

function HasNode: Boolean;
var
  Code: Integer;
begin
  Result := Exec(ExpandConstant('{cmd}'), '/c where node', '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpSelectTasks) and not HasNode and
     (WizardIsTaskSelected('claude') or WizardIsTaskSelected('codex') or WizardIsTaskSelected('gemini')) then
    MsgBox('Node.js was not found. Watchwick''s agent hooks, dashboard and phone features need it.' + #13#10 +
           'Install Node.js from nodejs.org, then run this setup again to connect your agents.' + #13#10#13#10 +
           'The widget will still install.', mbInformation, MB_OK);
end;
