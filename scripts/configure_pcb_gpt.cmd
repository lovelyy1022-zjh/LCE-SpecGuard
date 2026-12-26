@echo off
setlocal
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -STA -File "%~dp0configure_pcb_gpt.ps1"
if errorlevel 1 (
    echo Configuration tool could not run. No execution policy was changed.
    pause
    exit /b 1
)
endlocal
