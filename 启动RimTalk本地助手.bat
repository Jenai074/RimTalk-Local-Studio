@echo off
chcp 65001 >nul
title RimTalk 本地 AI 助手
cd /d "%~dp0"

set "PY_EXE="

if exist "%~dp0runtime\python\python.exe" (
    set "PY_EXE=%~dp0runtime\python\python.exe"
) else if exist "%LOCALAPPDATA%\Strata\components\control\0.1.90\python\python.exe" (
    set "PY_EXE=%LOCALAPPDATA%\Strata\components\control\0.1.90\python\python.exe"
) else (
    for /f "delims=" %%I in ('where python 2^>nul') do (
        echo %%I | findstr /i "WindowsApps" >nul
        if errorlevel 1 (
            if not defined PY_EXE set "PY_EXE=%%I"
        )
    )
)

if not defined PY_EXE (
    echo [错误] 未检测到可用的 Python 运行环境！
    echo 请将绿色嵌入式 Python 放入 runtime\python\ 目录，或安装 Python 3.10+。
    pause
    exit /b 1
)

echo 正在启动 RimTalk 本地 AI 助手...
"%PY_EXE%" "%~dp0rimtalk_launcher.py" %*
if errorlevel 1 (
    echo.
    echo [提示] 启动器异常退出，请查看上方报错信息。
    pause
)
