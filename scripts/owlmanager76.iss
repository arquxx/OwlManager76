#ifndef MyAppVersion
  #define MyAppVersion "10.1.1"
#endif
#ifndef MyAppVersionName
  #define MyAppVersionName "1.1.1 Beta"
#endif
#ifndef MyAsmVersion
  #define MyAsmVersion "10.1.1.0"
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
AppVerName=OwlManager76 v{#MyAppVersionName}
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
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"

[CustomMessages]
english.ShortcutsGroup=Shortcuts:
polish.ShortcutsGroup=Skróty:
english.DesktopShortcut=Create a &Desktop shortcut
polish.DesktopShortcut=Utwórz skrót na &pulpicie
english.OptionsGroup=Options:
polish.OptionsGroup=Opcje:
english.PortableMode=Portable mode (store config and backups inside install folder, no registry entries)
polish.PortableMode=Tryb przenośny (konfiguracja i kopie zapasowe w folderze instalacji, bez wpisów w rejestrze)
english.LaunchApp=Launch OwlManager76
polish.LaunchApp=Uruchom OwlManager76
english.TempMissing=Windows reported an unavailable temporary folder (%1).%n%nFixes:%n1. Check free space on C: and ensure the TEMP folder exists and is writable.%n2. Temporarily allow the installer in Windows Security / Controlled Folder Access.%n3. Or download the Portable ZIP (OwlManager76-windows-x64.zip) from https://f76.online/ — it needs no installer and does not use TEMP.
polish.TempMissing=System Windows zgłosił niedostępny folder tymczasowy (%1).%n%nCo możesz zrobić:%n1. Sprawdź wolne miejsce na dysku C: oraz czy folder TEMP istnieje i można w nim zapisywać.%n2. Zezwól tymczasowo na instalator w Zabezpieczeniach Windows (Kontrolowany dostęp do folderów).%n3. Albo pobierz wersję przenośną ZIP (OwlManager76-windows-x64.zip) ze strony https://f76.online/pl/. Nie wymaga instalatora ani folderu TEMP.
english.TempReadOnly=Cannot write to Windows temporary folder: %1%n%nEnsure your TEMP folder is writable and not blocked by antivirus, or use the Portable ZIP from https://f76.online/.
polish.TempReadOnly=Nie można zapisywać w folderze tymczasowym Windows: %1%n%nSprawdź, czy w folderze TEMP można zapisywać i czy nie blokuje go antywirus, albo użyj wersji przenośnej ZIP ze strony https://f76.online/pl/.

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopShortcut}"; GroupDescription: "{cm:ShortcutsGroup}"
Name: "portablemode"; Description: "{cm:PortableMode}"; GroupDescription: "{cm:OptionsGroup}"; Flags: unchecked

[Files]
Source: "{#MySourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\OwlManager76"; Filename: "{app}\OwlManager76.exe"; WorkingDir: "{app}"; Check: not IsPortableMode
Name: "{autodesktop}\OwlManager76"; Filename: "{app}\OwlManager76.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\OwlManager76.exe"; Description: "{cm:LaunchApp}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\OwlManager76.exe"; Parameters: "--sound-keeper-quit --forget"; Flags: skipifdoesntexist; RunOnceId: "StopSoundKeeper"

[Code]
// The sound keeper runs from the same .exe, so it has to close before the files are replaced.
// Its settings file shows that the installed version knows the command.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Exe: string;
  Code: Integer;
begin
  Result := '';
  Exe := ExpandConstant('{app}\OwlManager76.exe');
  if FileExists(Exe) and
    (FileExists(ExpandConstant('{userappdata}\OwlManager76\sound_keeper.json')) or
     FileExists(ExpandConstant('{app}\data\config\sound_keeper.json'))) then
    Exec(Exe, '--sound-keeper-quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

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
      MsgBox(FmtMessage(CustomMessage('TempMissing'), [TmpDir]), mbError, MB_OK);
    Result := False;
    Exit;
  end;
  ProbeFile := AddBackslash(TmpDir) + 'owlmanager76_setup_probe.tmp';
  if not SaveStringToFile(ProbeFile, 'ok', False) then
  begin
    if not WizardSilent() then
      MsgBox(FmtMessage(CustomMessage('TempReadOnly'), [TmpDir]), mbError, MB_OK);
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
