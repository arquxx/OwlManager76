#ifndef MyAppVersion
  #define MyAppVersion "4.0.2"
#endif
#ifndef MyAsmVersion
  #define MyAsmVersion "4.0.2.0"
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
UsePreviousAppDir=yes
DirExistsWarning=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#MyOutDir}
OutputBaseFilename=OwlManager76-{#MyAppVersion}-windows-installer
SetupIconFile={#MyIconPath}
UninstallDisplayIcon={app}\OwlManager76.exe
Compression=lzma2/normal
SolidCompression=no
WizardStyle=modern
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll
RestartApplications=no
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

function InitializeSetup(): Boolean;
var
  TmpDir: string;
  ProbeFile: string;
begin
  Result := True;
  TmpDir := ExpandConstant('{tmp}');
  if (TmpDir = '') or (not DirExists(TmpDir)) then
  begin
    if not WizardSilent() then
      MsgBox(
        'Windows reported an unavailable temporary folder (' + TmpDir + ').' + #13#10 + #13#10 +
        'Fixes:' + #13#10 +
        '1. Check free space on C: and ensure %TEMP% exists and is writable.' + #13#10 +
        '2. Temporarily allow the installer in Windows Security / Controlled Folder Access.' + #13#10 +
        '3. Or download the Portable ZIP (OwlManager76-windows-x64.zip) from https://f76.online/ — it needs no installer or %TEMP% extraction.',
        mbError, MB_OK
      );
    Result := False;
    Exit;
  end;
  ProbeFile := AddBackslash(TmpDir) + 'owlmanager76_setup_probe.tmp';
  if not SaveStringToFile(ProbeFile, 'ok', False) then
  begin
    if not WizardSilent() then
      MsgBox(
        'Cannot write to Windows temporary folder: ' + TmpDir + #13#10 + #13#10 +
        'Ensure your %TEMP% directory is writable and not blocked by antivirus, or use the Portable ZIP from https://f76.online/.',
        mbError, MB_OK
      );
    Result := False;
    Exit;
  end;
  DeleteFile(ProbeFile);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and IsPortableMode() then
  begin
    SaveStringToFile(ExpandConstant('{app}\.portable'), 'portable=1' + #13#10, False);
  end;
end;
