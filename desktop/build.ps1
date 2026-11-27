# Construit Patapps LaserCut pour Windows : interface + paquet autonome + installateur.
# Usage (depuis la racine du dépôt) :  powershell -ExecutionPolicy Bypass -File desktop\build.ps1 [-Version 1.0.0]
# Prérequis : Python 3.12, Node 20, et Inno Setup 6 pour l'installateur (sinon seul le paquet est construit).
param([string]$Version = "1.0.0")
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

Write-Host "== Interface (npm)"
Push-Location frontend
npm ci
npm run build
Pop-Location

Write-Host "== Dépendances Python"
python -m pip install --upgrade pip
python -m pip install ./backend pyinstaller pywebview

Write-Host "== Paquet autonome (PyInstaller)"
python -m PyInstaller desktop/lasercut.spec --noconfirm --workpath build/pyinstaller --distpath out

$iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($iscc) {
    Write-Host "== Installateur (Inno Setup)"
    & $iscc "/DAppVersion=$Version" desktop\installer.iss
    Write-Host "Installateur : out\installer\PatappsLaserCut-Setup-$Version.exe"
} else {
    Write-Host "Inno Setup absent : paquet seul dans out\PatappsLaserCut (lancer PatappsLaserCut.exe)."
}
