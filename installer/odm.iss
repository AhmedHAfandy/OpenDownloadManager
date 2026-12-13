; Inno Setup script (Inno Setup is open source). Build:  iscc /DAppVersion=0.1.0 installer\odm.iss
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
[Setup]
AppId={{6F1C2E7A-5B1D-4F3E-9C55-0D0D0E0D0001}
AppName=Open Download Manager
AppVersion={#AppVersion}
AppPublisher=Open Download Manager contributors
DefaultDirName={autopf}\Open Download Manager
DefaultGroupName=Open Download Manager
OutputDir=..\dist-installer
OutputBaseFilename=OpenDownloadManager-Setup
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
LicenseFile=..\LICENSE
UninstallDisplayIcon={app}\OpenDownloadManager.exe
WizardStyle=modern

[Files]
Source: "..\dist\OpenDownloadManager\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Open Download Manager"; Filename: "{app}\OpenDownloadManager.exe"
Name: "{autodesktop}\Open Download Manager"; Filename: "{app}\OpenDownloadManager.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Run]
Filename: "{app}\OpenDownloadManager.exe"; Description: "Launch Open Download Manager"; Flags: nowait postinstall skipifsilent
; Note: user data (%APPDATA%\OpenDownloadManager) and downloaded files are NOT removed on uninstall.
