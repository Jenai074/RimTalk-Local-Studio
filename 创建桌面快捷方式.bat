@echo off
setlocal EnableExtensions
title Create RimTalk Desktop Shortcut
cd /d "%~dp0"

set "PY_EXE=%~dp0runtime\strata-cuda13\control\0.1.90\python\python.exe"
if not exist "%PY_EXE%" (
    echo [ERROR] Embedded Python not found.
    pause
    exit /b 1
)

"%PY_EXE%" -c "import pathlib, subprocess; root=pathlib.Path('.').resolve(); target=root/'\u542f\u52a8RimTalk\u672c\u5730\u52a9\u624b.bat'; icon=root/'ui'/'app-icon.ico'; ps=f'''$ws=New-Object -ComObject WScript.Shell; $desk=[Environment]::GetFolderPath('Desktop'); $lnk=$ws.CreateShortcut((Join-Path $desk 'RimTalk \u672c\u5730 AI \u52a9\u624b.lnk')); $lnk.TargetPath='{target}'; $lnk.WorkingDirectory='{root}'; $lnk.IconLocation='{icon},0'; $lnk.WindowStyle=7; $lnk.Description='RimTalk Local AI Studio'; $lnk.Save()'''; subprocess.run(['powershell','-NoProfile','-ExecutionPolicy','Bypass','-Command',ps], check=True); print('OK: Desktop shortcut created!')"
echo.
pause
