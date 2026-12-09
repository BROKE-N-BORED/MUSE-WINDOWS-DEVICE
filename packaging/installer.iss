; Muse Gadget for Windows — Inno Setup script (built in GitHub Actions on
; windows-latest by .github/workflows/build-windows.yml).
;
; Design choices (see BUILD-LOG.md):
;  * Per-user install (PrivilegesRequired=lowest): no administrator prompt,
;    so setup is one wizard Fauve can finish alone. The app + state work
;    fine per-user: state lives in {commonappdata}\MuseGadgetWin, created
;    below with users-modify permission (the signed-in users of this laptop
;    can write it; that is the trade for no admin prompt, documented in
;    README.md).
;  * The bundle (..\build\bundle\MuseGadgetWin) is produced by the
;    workflow: MuseGadgetWin.exe (PyInstaller) + BleHelper\BleHelper.exe
;    (self-contained .NET publish, no runtime to install).
;  * Inno creates the uninstaller + Apps & Features entry automatically.

#define AppName "Muse Gadget for Windows"
#define AppVersion "0.2.0"
#define BundleDir "..\build\bundle\MuseGadgetWin"

[Setup]
AppId={{B7E6A5D2-3F41-4C9A-9E2D-5A1C8F0D6B34}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=BROKE-N-BORED (community project)
DefaultDirName={localappdata}\Programs\MuseGadgetWin
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\build\output
OutputBaseFilename=MuseGadgetSetup
SetupIconFile=muse-gadget.ico
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\MuseGadgetWin.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
InfoBeforeFile=warning.txt

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Put a shortcut on the desktop"; GroupDescription: "Shortcuts:"
Name: "autostart"; Description: "Start Muse Gadget automatically when I sign in to Windows"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Dirs]
; State folder (device identity + pairing). Kept on uninstall on purpose:
; removing the program should not silently erase a pairing.
Name: "{commonappdata}\MuseGadgetWin"; Permissions: users-modify

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\MuseGadgetWin.exe"; WorkingDir: "{app}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\MuseGadgetWin.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "MuseGadgetWin"; ValueData: """{app}\MuseGadgetWin.exe"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\MuseGadgetWin.exe"; Description: "Open Muse Gadget for Windows now"; Flags: nowait postinstall skipifsilent
