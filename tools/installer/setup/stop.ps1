# Run by the installer and the uninstaller (hooks.nsh): stops what runs from this install folder (umi-run, the core,
# llama-server), so its files can be replaced or removed. Nothing outside the folder is touched, nor the
# uninstaller itself. The installer is a 32-bit program and gets the 32-bit PowerShell, where Get-Process shows no path
# for 64-bit programs: the paths come from Win32_Process instead.
$umiHome = (Split-Path $PSScriptRoot -Parent).TrimEnd("\") + "\"
Get-CimInstance Win32_Process | Where-Object { $_.Name -notlike "uninstall*" -and $_.ExecutablePath -and $_.ExecutablePath.StartsWith($umiHome, [StringComparison]::OrdinalIgnoreCase) } |
  ForEach-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue } |
  Stop-Process -Force -PassThru -ErrorAction SilentlyContinue | Wait-Process -Timeout 10 -ErrorAction SilentlyContinue
