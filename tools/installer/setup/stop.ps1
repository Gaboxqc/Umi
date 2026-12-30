# Run by the installer and the uninstaller (hooks.nsh): stops what runs from this install folder (umi-run, the core,
# llama-server), so its files can be replaced or removed. Nothing outside the folder is touched, nor the
# uninstaller itself.
$umiHome = (Split-Path $PSScriptRoot -Parent).TrimEnd("\") + "\"
Get-Process | Where-Object { $_.Name -notlike "uninstall*" -and $_.Path -and $_.Path.StartsWith($umiHome, [StringComparison]::OrdinalIgnoreCase) } |
  Stop-Process -Force -PassThru -ErrorAction SilentlyContinue | Wait-Process -Timeout 10 -ErrorAction SilentlyContinue
