; Inno Setup script for the KiTherm app on Windows (built by packaging/build.py,
; which passes AppVersion, AppDir = the built KiTherm folder, OutputDir and
; OutputName). Installs for the current user only: no administrator rights.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{D9DA560B-CF6D-4FEF-99E0-925E570041A3}
AppName=KiTherm
AppVersion={#AppVersion}
AppVerName=KiTherm {#AppVersion}
AppPublisher=KiTherm
AppPublisherURL=https://github.com/samerps/KiTherm
AppSupportURL=https://samerps.github.io/KiTherm/
AppUpdatesURL=https://github.com/samerps/KiTherm/releases
DefaultDirName={autopf}\KiTherm
DefaultGroupName=KiTherm
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename={#OutputName}
SetupIconFile=..\icons\kitherm.ico
UninstallDisplayIcon={app}\kitherm.ico
UninstallDisplayName=KiTherm
LicenseFile=..\..\LICENSE
Compression=lzma2/ultra64
SolidCompression=yes
LZMANumBlockThreads=4
WizardStyle=modern
CloseApplications=yes

[InstallDelete]
; a new version brings its own Python: drop the old one first
Type: filesandordirs; Name: "{app}\python"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\KiTherm"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I -X ""pycache_prefix={localappdata}\KiTherm\cache\pycache"" ""{app}\boot.py"""; WorkingDir: "{userdocs}"; IconFilename: "{app}\kitherm.ico"; Comment: "Thermal simulation of KiCad boards"
Name: "{autodesktop}\KiTherm"; Filename: "{app}\python\pythonw.exe"; Parameters: "-I -X ""pycache_prefix={localappdata}\KiTherm\cache\pycache"" ""{app}\boot.py"""; WorkingDir: "{userdocs}"; IconFilename: "{app}\kitherm.ico"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-I -X ""pycache_prefix={localappdata}\KiTherm\cache\pycache"" ""{app}\boot.py"""; Description: "Start KiTherm"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
