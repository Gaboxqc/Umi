# Builds Umi's installer for other PCs: frontend\src-tauri\target\release\bundle\nsis\Umi_<version>_x64-setup.exe
#
#   powershell -ExecutionPolicy Bypass -File tools\installer\build.ps1 [-Refs voice\refs] [-Live2D frontend\public\live2d]
#
# Needs what `npm run tauri build` needs (Node.js, Rust, the C++ build tools) and Python 3.12. -Refs and -Live2D let a
# clean checkout take the two gitignored folders (her voice clips, the Live2D runtime) from another one.
param([string]$Refs = "", [string]$Live2D = "")
$ErrorActionPreference = "Stop"
$Repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
Set-Location $Repo
if (-not $Refs) { $Refs = Join-Path $Repo "voice\refs" }
$Public = Join-Path $Repo "frontend\public\live2d"
if ($Live2D) {
  New-Item -ItemType Directory -Force $Public | Out-Null
  Copy-Item -Path (Join-Path $Live2D "*.min.js") -Destination $Public -Force
}
foreach ($name in "live2dcubismcore.min.js", "pixi-legacy.min.js", "cubism4.min.js") {
  if (-not (Test-Path (Join-Path $Public $name))) { throw "$name is missing in $Public (tools\stage_d\setup_avatar.py)" }
}
py -3.12 (Join-Path $PSScriptRoot "stage.py") --refs $Refs
if ($LASTEXITCODE -ne 0) { throw "stage.py failed" }
Set-Location (Join-Path $Repo "frontend")
npm ci
if ($LASTEXITCODE -ne 0) { throw "npm ci failed" }
# The compiled program keeps source paths for its error messages: without this they name the PC's user folder.
$env:UMI_INSTALLER_BUILD = "1"
$env:CARGO_ENCODED_RUSTFLAGS = "--remap-path-prefix=$env:USERPROFILE\.cargo=cargo" + [char]0x1f + "--remap-path-prefix=$Repo=umi"
npx tauri build --config ../tools/installer/tauri.installer.conf.json
if ($LASTEXITCODE -ne 0) { throw "tauri build failed" }
$bytes = [IO.File]::ReadAllBytes((Join-Path $Repo "frontend\src-tauri\target\release\umi.exe"))
if ([Text.Encoding]::GetEncoding(28591).GetString($bytes) -match "[A-Za-z]:[\\/]+Users[\\/]") {
  throw "umi.exe still names a user folder: don't publish this build"
}
Get-ChildItem (Join-Path $Repo "frontend\src-tauri\target\release\bundle\nsis\*.exe") | ForEach-Object {
  "{0}  {1:N1} MB  SHA-256 {2}" -f $_.FullName, ($_.Length / 1MB), (Get-FileHash $_.FullName -Algorithm SHA256).Hash
}
