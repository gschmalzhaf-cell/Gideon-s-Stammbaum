; Inno Setup 6 Installationsskript für Gideon's Stammbaum (Windows)
#ifndef MyAppVersion
  #define MyAppVersion "1.6.0"
#endif

#define MyAppName "Gideon's Stammbaum"
#define MyAppExeName "GideonsStammbaum.exe"
#define MyAppPublisher "Gideon's Stammbaum"
#define MyAppURL "https://github.com/gschmalzhaf-cell/Gideon-s-Stammbaum"

[Setup]
AppId={{8D4F6A2E-5C3B-4A19-9E71-3F8C2B1A4E90}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={autopf}\Gideons Stammbaum
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=..\dist\installer
OutputBaseFilename=Gideons-Stammbaum-Setup-{#MyAppVersion}
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "associate"; Description: "Stammbaum-Dateien (.stammbaum.enc / .stammbaum.zip) mit {#MyAppName} verknüpfen"; GroupDescription: "Dateiverknüpfungen:"

[Files]
Source: "..\dist\GideonsStammbaum\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; Dateiverknüpfung für .stammbaum.enc und .stammbaum.zip
Root: HKA; Subkey: "Software\Classes\.stammbaum.enc"; ValueType: string; ValueName: ""; ValueData: "GideonsStammbaum.File"; Flags: uninsdeletevalue; Tasks: associate
Root: HKA; Subkey: "Software\Classes\.stammbaum.zip"; ValueType: string; ValueName: ""; ValueData: "GideonsStammbaum.File"; Flags: uninsdeletevalue; Tasks: associate
Root: HKA; Subkey: "Software\Classes\GideonsStammbaum.File"; ValueType: string; ValueName: ""; ValueData: "Gideon's Stammbaum Datei"; Flags: uninsdeletekey; Tasks: associate
Root: HKA; Subkey: "Software\Classes\GideonsStammbaum.File\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"; Tasks: associate
Root: HKA; Subkey: "Software\Classes\GideonsStammbaum.File\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associate

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
