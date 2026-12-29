; Instalador de Windows: un solo .exe. Encuentra el juego, deja el acceso en el escritorio y abre el launcher,
; que baja el parche. No pide permisos de administrador (solo si el juego está en Archivos de programa).
;   makensis -DORIGEN=<carpeta con todo> -DSALIDA=<archivo.exe> instalador.nsi
Unicode true
SetCompressor /SOLID lzma
!include nsDialogs.nsh
!include LogicLib.nsh
!define NOMBRE "FIFA 14 Históricos"
!define ACCESO "FIFA 14 Historicos.lnk"
!define REG "Software\Microsoft\Windows\CurrentVersion\Uninstall\fifa14-historicos"
Name "${NOMBRE}"
OutFile "${SALIDA}"
InstallDir "$LOCALAPPDATA\fifa14-historicos"
RequestExecutionLevel user
ManifestDPIAware true
ShowInstDetails nevershow
AutoCloseWindow true
Caption "${NOMBRE}"
BrandingText " "
UninstallCaption "Desinstalar ${NOMBRE}"
MiscButtonText "Atrás" "Siguiente" "Cancelar" "Cerrar"
InstallButtonText "Instalar"
LoadLanguageFile "${NSISDIR}\Contrib\Language files\SpanishInternational.nlf"
Page custom PaginaInicio
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles
!define MOTOR '"$INSTDIR\bin\python\python.exe" -X utf8 "$INSTDIR\bin\motor.py"'

Function .onInit
  InitPluginsDir
  System::Call 'kernel32::CreateMutexW(p 0, i 1, w "fifa14-historicos-instalador") p .r1 ?e'
  Pop $0
  ${If} $0 = 183
    Abort
  ${EndIf}
FunctionEnd

Function PaginaInicio
  nsDialogs::Create 1018
  Pop $0
  CreateFont $1 "$(^Font)" 14 700
  ${NSD_CreateLabel} 0 0 100% 16u "${NOMBRE}"
  Pop $0
  SendMessage $0 ${WM_SETFONT} $1 1
  ${NSD_CreateLabel} 0 26u 100% 20u "Instala el parche en tu FIFA 14 y después lo mantiene actualizado."
  Pop $0
  ${NSD_CreateLabel} 0 52u 100% 20u "La primera vez baja el parche entero (varios GB). Cerrá FIFA 14 si lo tenés abierto."
  Pop $0
  nsDialogs::Show
FunctionEnd

Section "Instalar"
  SetOutPath "$INSTDIR\bin"
  SetOverwrite try
  DetailPrint "Copiando..."
  File /r "${ORIGEN}\*.*"
  SetOutPath "$INSTDIR"
  System::Call 'kernel32::SetEnvironmentVariableW(w "FIFA14H_BASE", w "$INSTDIR")'

  ${IfNot} ${FileExists} "$INSTDIR\config\restic-clave"
    nsExec::Exec '${MOTOR} llaves'
    Pop $0
    ${If} $0 == 5
      MessageBox MB_ICONSTOP "Este instalador se armó sin servidor de descargas: todavía no puede bajar el parche."
      SetErrorLevel 1
      Quit
    ${ElseIf} $0 != 0
      MessageBox MB_ICONSTOP "El instalador está incompleto. Bajalo de nuevo."
      SetErrorLevel 1
      Quit
    ${EndIf}
  ${EndIf}

  DetailPrint "Buscando FIFA 14 en la PC (puede tardar un minuto)..."
  nsExec::Exec '${MOTOR} buscar-juego'
  Pop $0
  ${While} $0 != 0
    ${If} $0 == 4
      MessageBox MB_ICONSTOP "Windows no deja escribir en la carpeta del FIFA 14. Volvé a abrir el instalador y, cuando pregunte si permitís los cambios, tocá Sí."
      Quit
    ${ElseIf} $0 == 3
      StrCpy $1 "Encontré un FIFA 14, pero no es la versión 1.4. ¿Lo tenés en otra carpeta?"
    ${ElseIf} $0 == 5
      StrCpy $1 "Hay más de un FIFA 14 en esta PC. ¿Querés elegir en cuál va el parche? Es el archivo fifa14-3dm.exe, en la carpeta Game."
    ${Else}
      StrCpy $1 "No encontré el FIFA 14. ¿Querés buscarlo vos? Es el archivo fifa14-3dm.exe, en la carpeta Game."
    ${EndIf}
    MessageBox MB_YESNO|MB_ICONQUESTION "$1" IDYES +3
    SetErrorLevel 1
    Quit
    nsDialogs::SelectFileDialog open "" "fifa14-3dm.exe|fifa14-3dm.exe"
    Pop $2
    ${If} $2 == ""
      StrCpy $0 2
    ${Else}
      nsExec::Exec '${MOTOR} buscar-juego "$2"'
      Pop $0
    ${EndIf}
  ${EndWhile}

  SetOutPath "$INSTDIR\bin"
  CreateShortcut "$DESKTOP\${ACCESO}" "$INSTDIR\bin\fifa14-launcher.exe" "" "$INSTDIR\bin\fifa14.ico"
  CreateShortcut "$SMPROGRAMS\${ACCESO}" "$INSTDIR\bin\fifa14-launcher.exe" "" "$INSTDIR\bin\fifa14.ico"
  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  WriteRegStr HKCU "${REG}" "DisplayName" "${NOMBRE}"
  WriteRegStr HKCU "${REG}" "UninstallString" '"$INSTDIR\Desinstalar.exe"'
  WriteRegStr HKCU "${REG}" "DisplayIcon" "$INSTDIR\bin\fifa14.ico"
  WriteRegDWORD HKCU "${REG}" "NoModify" 1
  WriteRegDWORD HKCU "${REG}" "NoRepair" 1
  ${IfNot} ${Silent}
    Exec '"$INSTDIR\bin\fifa14-launcher.exe"'
  ${EndIf}
SectionEnd

Section "Uninstall"
  System::Call 'kernel32::SetEnvironmentVariableW(w "FIFA14H_BASE", w "$INSTDIR")'
  DetailPrint "Sacando el parche del juego..."
  nsExec::Exec '${MOTOR} desinstalar'
  Pop $0
  ${If} $0 == 6
    MessageBox MB_YESNO|MB_ICONQUESTION "No encuentro el FIFA 14. Si está en otro disco, tocá No, conectalo y probá de nuevo. ¿Lo borraste y querés quitar igual el launcher?" IDYES +2
    Quit
    StrCpy $0 0
  ${EndIf}
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "No se pudo sacar el parche. Cerrá FIFA 14 y probá de nuevo."
    Quit
  ${EndIf}
  Delete "$DESKTOP\${ACCESO}"
  Delete "$SMPROGRAMS\${ACCESO}"
  DeleteRegKey HKCU "${REG}"
  SetOutPath "$TEMP"
  RMDir /r "$INSTDIR\bin"
  RMDir /r "$INSTDIR\config"
  RMDir /r "$INSTDIR\espejo"
  RMDir /r "$INSTDIR\cache"
  Delete "$INSTDIR\instalada"
  Delete "$INSTDIR\.cerrojo"
  Delete "$INSTDIR\*.log*"
  Delete "$INSTDIR\Desinstalar.exe"
  RMDir "$INSTDIR"
SectionEnd
