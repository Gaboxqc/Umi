# Builds Umi's installer for other PCs: frontend\src-tauri\target\release\bundle\nsis\Umi_<version>_x64-setup.exe
# and latest.json next to it, which tells installed copies about this version.
#
#   powershell -ExecutionPolicy Bypass -File tools\installer\build.ps1 [-Refs voice\refs] [-Live2D frontend\public\live2d] [-Key <file>]
#
# -Key: the private key that signs updates (default ~\.umi\updater.key, its .pub next to it). Never in the repo. Without
# it no installed copy accepts another update, so keep a copy somewhere safe. It was made once, with:
#   cd frontend; npx tauri signer generate --ci -w $HOME\.umi\updater.key
#
# To publish: raise the version (tauri.conf.json, Cargo.toml, package.json), build, and make a GitHub release with the tag
# v<version> and both files. Installed copies only see the newest release that is NOT marked as a pre-release: publish as a
# pre-release to try it first, and untick that to send it to everyone.
#
# Needs what `npm run tauri build` needs (Node.js, Rust, the C++ build tools) and Python 3.12. -Refs and -Live2D let a
# clean checkout take the two gitignored folders (her voice clips, the Live2D runtime) from another one.
param([string]$Refs = "", [string]$Live2D = "", [string]$Key = "")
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
$conf = Get-Content (Join-Path $Repo "frontend\src-tauri\tauri.conf.json") -Raw | ConvertFrom-Json
if (-not $Key) { $Key = Join-Path $env:USERPROFILE ".umi\updater.key" }
if (-not (Test-Path $Key)) { throw "The key that signs updates is missing: $Key" }
if ((Get-Content "$Key.pub" -Raw).Trim() -ne $conf.plugins.updater.pubkey) {
  throw "$Key isn't the key in tauri.conf.json: installed copies would refuse every update signed with it"
}
py -3.12 (Join-Path $PSScriptRoot "stage.py") --refs $Refs
if ($LASTEXITCODE -ne 0) { throw "stage.py failed" }
Set-Location (Join-Path $Repo "frontend")
npm ci
if ($LASTEXITCODE -ne 0) { throw "npm ci failed" }
# The compiled program keeps source paths for its error messages: without this they name the PC's user folder.
$env:UMI_INSTALLER_BUILD = "1"
$env:CARGO_ENCODED_RUSTFLAGS = "--remap-path-prefix=$env:USERPROFILE\.cargo=cargo" + [char]0x1f + "--remap-path-prefix=$Repo=umi"
$env:TAURI_SIGNING_PRIVATE_KEY = (Get-Content $Key -Raw).Trim()
try { npx tauri build --ci --config ../tools/installer/tauri.installer.conf.json } finally { Remove-Item Env:TAURI_SIGNING_PRIVATE_KEY }
if ($LASTEXITCODE -ne 0) { throw "tauri build failed" }
$bytes = [IO.File]::ReadAllBytes((Join-Path $Repo "frontend\src-tauri\target\release\umi.exe"))
if ([Text.Encoding]::GetEncoding(28591).GetString($bytes) -match "[A-Za-z]:[\\/]+Users[\\/]") {
  throw "umi.exe still names a user folder: don't publish this build"
}
$setup = "Umi_$($conf.version)_x64-setup.exe"
$nsis = Join-Path $Repo "frontend\src-tauri\target\release\bundle\nsis"
$latest = [ordered]@{
  version = $conf.version
  pub_date = [DateTime]::UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ")
  platforms = @{ "windows-x86_64" = [ordered]@{
    signature = (Get-Content (Join-Path $nsis "$setup.sig") -Raw).Trim()
    url = "https://github.com/Gaboxqc/Umi/releases/download/v$($conf.version)/$setup"
  } }
}
# Not Set-Content: PowerShell 5.1 starts UTF-8 files with a mark that the updater can't read.
[IO.File]::WriteAllText((Join-Path $nsis "latest.json"), ($latest | ConvertTo-Json -Depth 4))
Get-ChildItem (Join-Path $Repo "frontend\src-tauri\target\release\bundle\nsis\*.exe") | ForEach-Object {
  "{0}  {1:N1} MB  SHA-256 {2}" -f $_.FullName, ($_.Length / 1MB), (Get-FileHash $_.FullName -Algorithm SHA256).Hash
}
