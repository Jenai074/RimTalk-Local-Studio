@echo off
setlocal EnableExtensions
title RimTalk Local Studio
cd /d "%~dp0"

set "PY_EXE="

if exist "%~dp0runtime\strata-cuda13\control" (
    for /f "delims=" %%D in ('dir /b /ad /o-n "%~dp0runtime\strata-cuda13\control" 2^>nul') do (
        if not defined PY_EXE (
            if exist "%~dp0runtime\strata-cuda13\control\%%D\python\python.exe" (
                set "PY_EXE=%~dp0runtime\strata-cuda13\control\%%D\python\python.exe"
            )
        )
    )
)

if not defined PY_EXE (
    if exist "%~dp0runtime\python\python.exe" (
        set "PY_EXE=%~dp0runtime\python\python.exe"
    )
)

if not defined PY_EXE (
    if exist "%LOCALAPPDATA%\Strata\components\control" (
        for /f "delims=" %%D in ('dir /b /ad /o-n "%LOCALAPPDATA%\Strata\components\control" 2^>nul') do (
            if not defined PY_EXE (
                if exist "%LOCALAPPDATA%\Strata\components\control\%%D\python\python.exe" (
                    set "PY_EXE=%LOCALAPPDATA%\Strata\components\control\%%D\python\python.exe"
                )
            )
        )
    )
)

if not defined PY_EXE (
    for /f "delims=" %%I in ('where python 2^>nul') do (
        echo %%I | findstr /i "WindowsApps" >nul
        if errorlevel 1 (
            if not defined PY_EXE set "PY_EXE=%%I"
        )
    )
)

if not defined PY_EXE (
    echo [ERROR] Python runtime not found.
    pause
    exit /b 1
)

echo [RimTalk Local Studio] Embedded Python: %PY_EXE%
"%PY_EXE%" "%~dp0rimtalk_launcher.py" %*
if errorlevel 1 (
    echo.
    echo [ERROR] Launcher exited unexpectedly.
    pause
)
