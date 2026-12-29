; Windows installer for Live Recording Editor (Inno Setup 6.3 or newer).
; Built by build_installer.bat from the folder version in "dist\Live Recording Editor\".
; Running the setup of a newer version over an installed one updates it in place:
; same folder, settings and recordings untouched, files of the old version removed.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Live Recording Editor"
#define AppExe "Live Recording Editor.exe"
#define AppPublisher "CrossRoad LAB"
#define AppURL "https://github.com/CrossRoadLAB/live-recording-editor"

[Setup]
; Fixed id: never change it, it is how Windows recognises the installed app when updating.
AppId={{85B24559-9181-4838-BB2A-4D55EB17A101}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; when updating, the folder of the existing installation is reused without asking
UsePreviousAppDir=yes
DisableDirPage=auto
LicenseFile=..\LICENSE-GPL-3.0.txt
OutputDir=..\dist
OutputBaseFilename=Live-Recording-Editor-{#AppVersion}-Windows-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
; closes the running app before replacing its files (an update started from the app reopens it, see [Run])
CloseApplications=yes
RestartApplications=no
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"
Name: "portuguese"; MessagesFile: "compiler:Languages\Portuguese.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "lrep"; Description: "{cm:AssocFileExtension,{#AppName},.lrep}"

[InstallDelete]
; clean update: the program files of the previous version are removed before copying the new ones
; (settings live in the registry and recordings in the user's folders: they are not touched)
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.lrep"; ValueType: string; ValueName: ""; ValueData: "LiveRecordingEditor.Project"; Flags: uninsdeletevalue; Tasks: lrep
Root: HKA; Subkey: "Software\Classes\LiveRecordingEditor.Project"; ValueType: string; ValueName: ""; ValueData: "Live Recording Editor project"; Flags: uninsdeletekey; Tasks: lrep
Root: HKA; Subkey: "Software\Classes\LiveRecordingEditor.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExe},0"; Tasks: lrep
Root: HKA; Subkey: "Software\Classes\LiveRecordingEditor.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: lrep

[Run]
; normal install: "Launch" checkbox on the last page
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; update started from inside the app (silent setup): reopen the app when done
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: WizardSilent
