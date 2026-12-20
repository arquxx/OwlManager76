#ifndef MyAppVersion
  #define MyAppVersion "3.1.0"
#endif
#ifndef MyAsmVersion
  #define MyAsmVersion "3.1.0.0"
#endif
#ifndef MySourceDir
  #error MySourceDir must be defined via /DMySourceDir=...
#endif
#ifndef MyOutDir
  #error MyOutDir must be defined via /DMyOutDir=...
#endif
#ifndef MyIconPath
  #error MyIconPath must be defined via /DMyIconPath=...
#endif

[Setup]
AppId={{7E8B6A42-9D1C-4F55-B6E2-8C2F76031000}}
AppName=OwlManager76
AppVersion={#MyAppVersion}
AppVerName=OwlManager76 v{#MyAppVersion}
AppPublisher=F76.ONLINE
AppPublisherURL=https://f76.online/
AppSupportURL=https://f76.online/#faq
AppUpdatesURL=https://f76.online/#download
DefaultDirName={localappdata}\OwlManager76
DefaultGroupName=OwlManager76
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#MyOutDir}
OutputBaseFilename=OwlManager76-{#MyAppVersion}-windows-installer
SetupIconFile={#MyIconPath}
UninstallDisplayIcon={app}\OwlManager76.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
Uninstallable=not IsPortableMode
CreateUninstallRegKey=not IsPortableMode
VersionInfoVersion={#MyAsmVersion}
VersionInfoProductName=OwlManager76
VersionInfoDescription=OwlManager76 Fallout 76 Mod Manager and INI Studio Setup

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "portablemode"; Description: "Portable mode (store config and backups inside install folder, no registry entries)"; GroupDescription: "Options:"; Flags: unchecked

[Files]
Source: "{#MySourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\OwlManager76"; Filename: "{app}\OwlManager76.exe"; WorkingDir: "{app}"; Check: not IsPortableMode
Name: "{autodesktop}\OwlManager76"; Filename: "{app}\OwlManager76.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\OwlManager76.exe"; Description: "Launch OwlManager76"; Flags: nowait postinstall skipifsilent

[Code]
function HasCliFlag(const Flag: string): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
  begin
    if CompareText(ParamStr(I), Flag) = 0 then
    begin
      Result := True;
      Exit;
    end;
  end;
end;

function IsPortableMode(): Boolean;
begin
  if HasCliFlag('/PORTABLE') then
    Result := True
  else if WizardForm <> nil then
    Result := WizardIsTaskSelected('portablemode')
  else
    Result := False;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and IsPortableMode() then
  begin
    SaveStringToFile(ExpandConstant('{app}\.portable'), 'portable=1' + #13#10, False);
  end;
end;
