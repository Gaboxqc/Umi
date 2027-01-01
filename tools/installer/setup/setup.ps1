# Umi's first start on a new PC. The app runs this by itself, hidden, when setup\done.txt is missing or old, and shows
# how it goes in its own window (frontend/src-tauri/src/setup.rs, frontend/src/Setup.tsx). It checks the PC, asks two
# questions, then downloads what the installer doesn't carry: Python, the libraries, llama.cpp, her models and an
# example face. Everything goes inside the install folder. Stopping it is safe: it goes on where it stopped.
#
# By hand, in a console:
#   powershell -ExecutionPolicy Bypass -File setup\setup.ps1 [-Name Ana] [-Face yes|no] [-Size 12|8] [-Unattended] [-NoStart]
#
# -Window: started by the app. Nothing is asked here: it tells the window what happens, one "@umi {json}" line each
# (window.py does the same from Python), and the answers come in UMI_SETUP_NAME and UMI_SETUP_FACE.
#
# ASCII only: Windows PowerShell 5.1 reads a file with no BOM in the PC's own code page.
param([string]$Name = "", [ValidateSet("", "yes", "no")][string]$Face = "", [ValidateSet("", "12", "8")][string]$Size = "",
      [switch]$Unattended, [switch]$NoStart, [switch]$Window)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$SetupDir = $PSScriptRoot
$UmiHome = Split-Path $SetupDir -Parent
$Downloads = Join-Path $UmiHome "downloads"
$Venv = Join-Path $UmiHome "backend\.venv"
$Python = Join-Path $Venv "Scripts\python.exe"
$NeedDiskGB = 30
$FullVramMB = 11500      # her models use about 10.6 GB with Windows and a few apps (docs/DECISIONS.md, S8)
$SmallVramMB = 7900      # the 8 GB version: a smaller brain, same voice (backend\presets\8gb.yaml)
$MinCuda = 13            # the llama.cpp build is a CUDA 13 one

if ($Window) {
  [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
  $env:UMI_SETUP_WINDOW = "1"       # for the Python steps
  $env:PYTHONUNBUFFERED = "1"
  if (-not $Name) { $Name = "$env:UMI_SETUP_NAME" }
  if (-not $Face -and $env:UMI_SETUP_FACE -in "yes", "no") { $Face = $env:UMI_SETUP_FACE }
} else {
  $env:UMI_SETUP_WINDOW = ""
  try { $Host.UI.RawUI.WindowTitle = "Umi setup" } catch { }
}
$Again = if ($Window) { "try again" } else { "open Umi again" }

function Say($text, $color = "Gray") { Write-Host $text -ForegroundColor $color }
# One event for the window: Tell "step" @{ n = 3 }
function Tell($kind, $fields = @{}) {
  if ($Window) { [Console]::Out.WriteLine("@umi " + (@{ t = $kind } + $fields | ConvertTo-Json -Compress)) }
}
function Warn($text) { Say "  $text" "Yellow"; Tell "note" @{ text = $text } }
function Step($n, $text) { Write-Host ""; Write-Host "== $n of 6: $text" -ForegroundColor Magenta; Tell "step" @{ n = $n } }
function Stop-Setup($text) {
  if ($Window) { Say $text; Tell "stop" @{ text = $text }; exit 1 }
  Write-Host ""
  Write-Host $text -ForegroundColor Yellow
  if (-not $Unattended) { Read-Host "Press Enter to close this window" | Out-Null }
  exit 1
}
function Ask-Yes($question) {
  if ($Unattended) { return $false }
  return ((Read-Host "$question (y/n)") -match "^\s*(y|yes|s|si)\s*$")
}
# Runs a program and stops the setup when it fails.
function Run($what, $file, [string[]]$arguments) {
  $ErrorActionPreference = "Continue"     # a warning on its error output isn't a failure: the code below says it
  & $file @arguments
  if ($LASTEXITCODE -ne 0) { throw "$what failed (code $LASTEXITCODE)" }
}
function Test-Hash($path, $sha) {
  return (Test-Path -LiteralPath $path) -and ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -eq $sha)
}
# curl, going on from a partial file. Returns its exit code. With the window, its size is told while it grows:
# $before and $total are bytes, for several files shown as one download.
function Invoke-Curl($path, $url, $what, $before, $total) {
  if (-not $Window) {
    & curl.exe -L --fail --retry 5 --retry-delay 5 -C - -o $path $url | Out-Host
    return $LASTEXITCODE
  }
  $curl = Start-Process curl.exe -NoNewWindow -PassThru -ArgumentList "-sS -L --fail --retry 5 --retry-delay 5 -C - -o `"$path`" $url"
  $null = $curl.Handle                    # without it Windows PowerShell loses the exit code
  do {
    $over = $curl.WaitForExit(500)
    $file = Get-Item -LiteralPath $path -ErrorAction SilentlyContinue
    $size = if ($file) { $file.Length } else { 0 }
    if ($total) { Tell "bytes" @{ done = $before + $size; total = $total; what = $what } }
  } until ($over)
  return $curl.ExitCode
}
# Downloads to downloads\, going on from a partial file, and checks its SHA-256.
function Get-Pinned($item, $what, $before = 0, $total = $item.bytes) {
  $path = Join-Path $Downloads $item.name
  if (Test-Hash $path $item.sha256) { return $path }
  Say "  $($item.name)"
  foreach ($try in 1..2) {
    $code = Invoke-Curl $path $item.url $what $before $total
    if (Test-Hash $path $item.sha256) { return $path }
    # A complete but different file can't be continued: start it again once.
    if ($code -eq 0 -or $try -eq 2) { Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue }
  }
  throw "$($item.name) didn't download. Check the internet"
}

$mutex = New-Object System.Threading.Mutex($false, "Local\UmiSetup")
$mine = $false
try { $mine = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $mine = $true }
if (-not $mine) { Stop-Setup "Umi's setup is already running in another window." }

try {
  $env:PYTHONUTF8 = "1"
  $env:PYTHONNOUSERSITE = "1"
  $env:PIP_DISABLE_PIP_VERSION_CHECK = "1"
  $env:PIP_CACHE_DIR = Join-Path $Downloads "pip"     # so an interrupted install doesn't download it all again
  Remove-Item Env:PYTHONHOME, Env:PYTHONPATH -ErrorAction SilentlyContinue
  $pins = Get-Content -LiteralPath (Join-Path $SetupDir "downloads.json") -Raw | ConvertFrom-Json

  Tell "hello" @{ update = (Test-Path -LiteralPath (Join-Path $SetupDir "done.txt")) }
  Say "Hi! This gets Umi ready on this PC. It happens once." "White"
  Say "It downloads 12 to 15 GB, so it can take from 20 minutes to a few hours, depending on your internet."
  Say "You can close this window and open Umi later: it goes on from where it stopped."

  Step 1 "checking this PC"
  if (-not [Environment]::Is64BitOperatingSystem) { Stop-Setup "Umi needs 64-bit Windows." }
  try {
    New-Item -ItemType Directory -Force $Downloads | Out-Null
    [IO.File]::WriteAllText((Join-Path $Downloads "write-test"), "ok")
    Remove-Item -LiteralPath (Join-Path $Downloads "write-test")
  } catch {
    Stop-Setup "Umi can't write in $UmiHome. Uninstall her and install her again in a folder of your own (the suggested one works)."
  }
  if ($UmiHome.Length -gt 70) { Stop-Setup "The folder name is too long for Windows: $UmiHome. Uninstall Umi and install her somewhere shorter, for example D:\Umi." }
  $smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
  if (-not $smi) { Stop-Setup "No NVIDIA graphics card (or driver) found. Umi runs on an NVIDIA card with 8 GB of memory or more. If you have one, install its driver from https://www.nvidia.com/drivers and $Again." }
  $card = (& nvidia-smi.exe --query-gpu=name,memory.total,driver_version --format=csv,noheader,nounits | Select-Object -First 1) -split "\s*,\s*"
  $vram = [int]$card[1]
  $header = (& nvidia-smi.exe) -join "`n"
  Say "  Card: $($card[0]), $vram MB, driver $($card[2])"
  if ($header -match "CUDA[^:|]*:\s*(\d+)\.(\d+)" -and [int]$Matches[1] -lt $MinCuda) {
    Stop-Setup "Your NVIDIA driver is too old for her. Update it from https://www.nvidia.com/drivers, restart the PC and $Again."
  }
  if ($vram -lt $SmallVramMB) { Stop-Setup "This card has $vram MB of memory. Umi needs at least 8 GB, so she can't run here. Please tell whoever sent her to you." }
  $version = if ($Size) { $Size } elseif ($vram -ge $FullVramMB) { "12" } else { "8" }     # -Size 8: try the small one here
  if ($version -eq "8") {
    Warn "This card gets the 8 GB Umi: the same voice, with a smaller brain."
    Warn "She needs almost the whole card, so close your browser and other apps while you talk to her."
  }
  $drive = New-Object System.IO.DriveInfo ([IO.Path]::GetPathRoot($UmiHome))
  $free = [math]::Round($drive.AvailableFreeSpace / 1GB, 1)
  $already = Test-Path -LiteralPath $Python
  Say "  Free space on $($drive.Name): $free GB"
  if ($free -lt $NeedDiskGB -and -not $already) { Stop-Setup "She needs $NeedDiskGB GB free on $($drive.Name). Free some space and $Again, or uninstall her and install her on another drive." }
  $ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
  Say "  Memory: $ram GB"
  if ($ram -lt 15) { Warn "She was made on a PC with 16 GB of memory: with less she may be slow." }
  Tell "pc" @{ card = $card[0]; version = $version; free = $free; drive = $drive.Name; ram = $ram }

  Step 2 "two questions"
  $answers = Join-Path $SetupDir "answers.json"
  if (Test-Path -LiteralPath $answers) {
    $saved = Get-Content -LiteralPath $answers -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not $Name) { $Name = $saved.name }
    if (-not $Face) { $Face = $saved.face }
  }
  # The window asks both at once, then runs this again with the answers.
  if ($Window -and (-not $Name -or -not $Face)) { Tell "ask" @{ name = "$Name" }; exit 0 }
  if (-not $Name -and -not $Unattended) { $Name = Read-Host "Your name (Umi will call you that)" }
  if (-not $Name) { $Name = "friend" }
  if (-not $Face) {
    Say ""
    Say "Umi's own face is still being drawn. Until then she can wear Mao, a free example character by Live2D Inc."
    Say "Mao is downloaded from Live2D's own page, under these terms:"
    Say "  https://www.live2d.com/eula/live2d-free-material-license-agreement_en.html"
    Say "Without Mao, Umi works the same but shows an emoji as her face."
    $Face = if (Ask-Yes "Do you accept Live2D's terms and want Mao?") { "yes" } else { "no" }
  }
  @{ name = $Name; face = $Face } | ConvertTo-Json | Set-Content -LiteralPath $answers -Encoding UTF8
  Say "Thanks, $Name. You can leave it alone from here."

  Step 3 "Python and Windows libraries"
  $vc = Get-Item -LiteralPath "$env:SystemRoot\System32\msvcp140.dll" -ErrorAction SilentlyContinue
  $vcOk = $vc -and ([version]("{0}.{1}" -f $vc.VersionInfo.FileMajorPart, $vc.VersionInfo.FileMinorPart) -ge [version]"14.38")
  if (-not $vcOk) {
    Say "  Microsoft Visual C++ runtime: Windows will ask for permission to install it"
    Tell "busy" @{ text = "Windows asks for permission to install a Microsoft library: click Yes. If you don't see the question, look for a shield icon on the taskbar" }
    $vcExe = Join-Path $Downloads "vc_redist.x64.exe"
    Remove-Item -LiteralPath $vcExe -Force -ErrorAction SilentlyContinue
    if ((Invoke-Curl $vcExe "https://aka.ms/vs/17/release/vc_redist.x64.exe") -ne 0) { throw "The Visual C++ runtime didn't download. Check the internet" }
    $signed = Get-AuthenticodeSignature -LiteralPath $vcExe
    if ($signed.Status -ne "Valid" -or $signed.SignerCertificate.Subject -notmatch "O=Microsoft Corporation") {
      Remove-Item -LiteralPath $vcExe -Force
      throw "The Visual C++ file isn't signed by Microsoft"
    }
    $p = Start-Process -FilePath $vcExe -ArgumentList "/install", "/passive", "/norestart" -Verb RunAs -Wait -PassThru
    if ($p.ExitCode -notin 0, 1638, 3010) { throw "The Visual C++ runtime didn't install (code $($p.ExitCode))" }
  }
  $basePython = Join-Path $UmiHome "python\tools\python.exe"
  if (-not (Test-Path -LiteralPath $basePython)) {
    $nupkg = Get-Pinned $pins.python "Python"
    Tell "busy" @{ text = "Unpacking Python" }
    $zip = Join-Path $Downloads "python.zip"
    Copy-Item -LiteralPath $nupkg -Destination $zip -Force
    $part = Join-Path $UmiHome "python.part"
    if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Recurse -Force }
    Expand-Archive -LiteralPath $zip -DestinationPath $part
    Remove-Item -LiteralPath $zip -Force
    if (Test-Path -LiteralPath (Join-Path $UmiHome "python")) { Remove-Item -LiteralPath (Join-Path $UmiHome "python") -Recurse -Force }
    Rename-Item -LiteralPath $part -NewName "python"
  }
  if (-not (Test-Path -LiteralPath $Python)) { Run "Making her Python folder" $basePython @("-m", "venv", $Venv) }
  Say "  ready"

  Step 4 "her libraries (about 4 GB)"
  $lock = Join-Path $UmiHome "backend\requirements-lock.txt"
  $lockHash = (Get-FileHash -LiteralPath $lock -Algorithm SHA256).Hash
  $lockDone = Join-Path $Venv "umi-lock.txt"
  if (-not ((Test-Path -LiteralPath $lockDone) -and ((Get-Content -LiteralPath $lockDone -Raw).Trim() -eq $lockHash))) {
    # The three big ones first, with curl: they are nine tenths of the bytes, and pip can't go on from half a file.
    # An update doesn't get them again: pip writes RECORD when a library is completely installed.
    $before = 0
    $wheels = @(foreach ($item in $pins.wheels) {
      $library, $libraryVersion = ($item.name -split "-")[0, 1]
      if (-not (Test-Path -LiteralPath (Join-Path $Venv "Lib\site-packages\$library-$libraryVersion.dist-info\RECORD"))) {
        Get-Pinned $item $library $before $pins.libraries.bytes
      }
      $before += $item.bytes
    })
    Run "Installing her libraries" $Python (@((Join-Path $SetupDir "install_libraries.py")) + $wheels)
    Set-Content -LiteralPath $lockDone -Value $lockHash -Encoding ASCII
  }
  Say "  ready"

  Step 5 "her brain, voice, hearing and memory (7 to 11 GB)"
  $llama = Join-Path $UmiHome "tools\llama.cpp"
  $llamaDone = Join-Path $llama "umi-build.txt"
  if (-not ((Test-Path -LiteralPath $llamaDone) -and ((Get-Content -LiteralPath $llamaDone -Raw).Trim() -eq $pins.llama_cpp.build))) {
    New-Item -ItemType Directory -Force $llama | Out-Null
    $all = ($pins.llama_cpp.files | Measure-Object -Property bytes -Sum).Sum
    $before = 0
    $zips = foreach ($item in $pins.llama_cpp.files) {
      Get-Pinned $item "the program that runs her brain" $before $all
      $before += $item.bytes
    }
    Tell "busy" @{ text = "Unpacking the program that runs her brain" }
    foreach ($zip in $zips) { Expand-Archive -LiteralPath $zip -DestinationPath $llama -Force }
    if (-not (Test-Path -LiteralPath (Join-Path $llama "llama-server.exe"))) { throw "llama-server.exe isn't in the llama.cpp download" }
    Set-Content -LiteralPath $llamaDone -Value $pins.llama_cpp.build -Encoding ASCII
  }
  $env:UMI_USER_NAME = $Name          # through the environment: a name with quotes can't break the command line
  $getModels = @((Join-Path $SetupDir "get_models.py"), "--card", $version)
  if ($Face -ne "yes") { $getModels += "--no-face" }
  Run "Downloading her models" $Python $getModels

  Step 6 "checking that it all works"
  Tell "busy" @{ text = "Trying her voice, hearing and brain on your card" }
  Run "The graphics card check" $Python @("-c", "import torch; assert torch.cuda.is_available(), 'the card is not usable'; print('  graphics card:', torch.cuda.get_device_name(0), '-', float((torch.ones(8, device='cuda') * 2).sum()))")
  Run "The voice check" $Python @("-c", "import faster_whisper, faster_qwen3_tts, onnx_asr; print('  voice and hearing: ok')")
  $out = cmd.exe /c "`"$llama\llama-server.exe`" --version 2>&1"
  if ($LASTEXITCODE -ne 0) { throw "llama-server doesn't start (code $LASTEXITCODE): $out" }
  Say "  brain: ok"
  Remove-Item -LiteralPath $Downloads -Recurse -Force -ErrorAction SilentlyContinue
  Copy-Item -LiteralPath (Join-Path $SetupDir "version.txt") -Destination (Join-Path $SetupDir "done.txt") -Force

  Tell "done"
  Write-Host ""
  Say "Done! Umi is starting. She needs 1 to 4 minutes to wake up each time: longest on a hard disk, fastest on an SSD." "Green"
  if (-not $NoStart) { Start-Process -FilePath (Join-Path $UmiHome "umi.exe") -WorkingDirectory $UmiHome }
  if (-not $Unattended -and -not $Window) { Start-Sleep -Seconds 8 }
} catch {
  if ($Window) { Stop-Setup "$($_.Exception.Message)." }
  Stop-Setup "Something went wrong: $($_.Exception.Message)`nOpen Umi again to go on from here. If it stops at the same place, send a photo of this window."
}
