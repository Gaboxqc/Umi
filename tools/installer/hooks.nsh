; Extra steps for Tauri's NSIS installer (tauri.installer.conf.json, installerHooks).

; Before files are replaced or removed: stop umi-run, the core and llama-server of this install (setup\stop.ps1).
!macro UMI_STOP
  ${If} ${FileExists} "$INSTDIR\setup\stop.ps1"
    Push $0
    nsExec::Exec '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\setup\stop.ps1"'
    Pop $0
    Pop $0
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro UMI_STOP
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro UMI_STOP
!macroend

; Her downloads and her memory are made after the install, so the uninstaller doesn't know them. An update never
; removes them, and a silent uninstall keeps them. Only folders Umi made are removed, by name.
!macro NSIS_HOOK_POSTUNINSTALL
  ${If} $UpdateMode <> 1
    ${If} $DeleteAppDataCheckboxState <> 1
      MessageBox MB_YESNO|MB_ICONQUESTION "Also delete Umi's downloads (up to 17 GB) and her memory of you? This can't be undone." /SD IDNO IDNO umi_keep
    ${EndIf}
    RMDir /r "$INSTDIR\models"
    RMDir /r "$INSTDIR\python"
    RMDir /r "$INSTDIR\python.part"
    RMDir /r "$INSTDIR\downloads"
    RMDir /r "$INSTDIR\tools\llama.cpp"
    RMDir "$INSTDIR\tools"
    RMDir /r "$INSTDIR\avatar\placeholder"
    RMDir "$INSTDIR\avatar"
    RMDir /r "$INSTDIR\data"
    RMDir /r "$INSTDIR\backend"
    RMDir /r "$INSTDIR\setup"
    RMDir "$INSTDIR"
    umi_keep:
  ${EndIf}
!macroend
