; KirraNAS Agent Inno Setup — upgrade keeps config in ProgramData.
; Concept, idea and project management — Rasel Mahmud. MIT (c) Rasel Mahmud.
#define MyAppName "KirraNAS Agent"
#define MyAppVersion "0.1.1"
[Setup]
AppId={{8F4B2C1A-KIRRA-NAS-AGENT-0001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\KirraNASAgent
DefaultGroupName=KirraNAS Agent
OutputDir=dist
OutputBaseFilename=KirraNASAgent-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
[Tasks]
Name: "startup"; Description: "Start KirraNAS Agent at logon (tray)"; Flags: checkedonce
[Files]
Source: "dist\KirraNASAgent.exe"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{group}\KirraNAS Agent"; Filename: "{app}\KirraNASAgent.exe"
Name: "{commonstartup}\KirraNAS Agent"; Filename: "{app}\KirraNASAgent.exe"; Tasks: startup
[Run]
Filename: "{app}\KirraNASAgent.exe"; Description: "Launch KirraNAS Agent"; Flags: nowait postinstall skipifsilent
[UninstallDelete]
; Config kept by default; delete %ProgramData%\KirraNASAgent manually for full removal.
Type: filesandordirs; Name: "{app}"
