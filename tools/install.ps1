# Muse Gadget for Windows — installer (run by "Install Muse Gadget.bat").
# GUI-first: no commands for the user to type. Installs per-user app files,
# creates the state dir with a tight ACL, builds BleHelper if the .NET SDK
# is present (otherwise expects a prebuilt BleHelper.exe in the package),
# and puts a desktop shortcut on the desktop.
$ErrorActionPreference = "Stop"
$src = Split-Path -Parent $PSScriptRoot
$dest = Join-Path $env:LOCALAPPDATA "MuseGadgetWin"
Write-Host "Installing Muse Gadget for Windows to $dest ..."
New-Item -ItemType Directory -Force -Path $dest | Out-Null
Copy-Item -Recurse -Force (Join-Path $src "src\*") $dest
Copy-Item -Force (Join-Path $src "Muse Gadget for Windows.bat") $dest -ErrorAction SilentlyContinue

# Python + cryptography (the only pip dependency of the core)
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Host "Python was not found. Install Python 3.11+ from python.org (tick 'Add to PATH'), then run this installer again."
    Read-Host "Press Enter to close"; exit 1
}
python -m pip install --quiet --disable-pip-version-check cryptography
if ($LASTEXITCODE -ne 0) { Write-Host "pip install cryptography failed."; Read-Host "Press Enter to close"; exit 1 }

# BleHelper: build if dotnet SDK exists, else require the prebuilt exe.
$helperSrc = Join-Path $src "src\BleHelper"
$helperOut = Join-Path $dest "BleHelper"
if (Test-Path (Join-Path $helperSrc "BleHelper.exe")) {
    New-Item -ItemType Directory -Force -Path $helperOut | Out-Null
    Copy-Item -Force (Join-Path $helperSrc "BleHelper.exe") $helperOut
} elseif (Get-Command dotnet -ErrorAction SilentlyContinue) {
    dotnet publish $helperSrc -c Release -o $helperOut --nologo -v q
    if ($LASTEXITCODE -ne 0) { Write-Host "Building BleHelper failed."; Read-Host "Press Enter to close"; exit 1 }
} else {
    Write-Host "BleHelper.exe is missing and the .NET SDK is not installed, so Bluetooth cannot be set up yet."
    Write-Host "The rest is installed; Bluetooth pairing will report this until BleHelper is built (see README)."
}

# State dir (ProgramData) with ACL: Administrators + SYSTEM only, like
# /var/lib/musegadget being root-only on Linux.
$state = Join-Path $env:ProgramData "MuseGadgetWin"
New-Item -ItemType Directory -Force -Path $state | Out-Null
icacls $state /inheritance:r /grant:r "Administrators:(OI)(CI)F" "SYSTEM:(OI)(CI)F" | Out-Null

# Desktop shortcut (GUI entry point)
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "Muse Gadget for Windows.lnk"))
$lnk.TargetPath = Join-Path $dest "Muse Gadget for Windows.bat"
$lnk.WorkingDirectory = $dest
$lnk.Save()
Write-Host "Done. Use the 'Muse Gadget for Windows' shortcut on the desktop."
Read-Host "Press Enter to close"
