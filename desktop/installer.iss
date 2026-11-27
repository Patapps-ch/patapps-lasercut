; Installateur Windows de Patapps LaserCut (Inno Setup 6).
; Construire (après PyInstaller, dont la sortie est dans ..\out\PatappsLaserCut) :
;   ISCC.exe /DAppVersion=1.0.0 desktop\installer.iss
; Résultat : out\installer\PatappsLaserCut-Setup-<version>.exe (100 % hors ligne).

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppName "Patapps LaserCut"
#define AppExe "PatappsLaserCut.exe"

[Setup]
AppId={{6E3C1F0A-8B2D-4F6B-9A51-7C0D2E4B9F13}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Patapps
AppPublisherURL=https://github.com/Patapps-ch/patapps-lasercut
AppSupportURL=https://github.com/Patapps-ch/patapps-lasercut/issues
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Installation pour l'utilisateur courant, sans droits administrateur (au choix à l'installation).
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#AppExe}
OutputDir=..\out\installer
OutputBaseFilename=PatappsLaserCut-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Fermer proprement l'application si elle tourne pendant une mise à jour.
CloseApplications=yes

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\out\PatappsLaserCut\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

; Les données de l'utilisateur (presets, projets, historique) sont dans
; %LOCALAPPDATA%\Patapps LaserCut et sont CONSERVÉES à la désinstallation.
