@echo off
setlocal EnableExtensions
title Build RimTalk Portable Zip
cd /d "%~dp0"

set "PY_EXE=%~dp0runtime\strata-cuda13\control\0.1.90\python\python.exe"
if not exist "%PY_EXE%" (
    echo [ERROR] Embedded Python not found in runtime\strata-cuda13\control\0.1.90\python\python.exe
    pause
    exit /b 1
)

echo [Build] Creating portable zip for sharing (excluding .git, logs, config.json, edge-profile, local models)...
"%PY_EXE%" -c "import pathlib, zipfile; root=pathlib.Path('.').resolve(); out=root.parent/'RimTalk-Local-Studio-Portable-v0.1.2.zip'; skip={'.git','logs','edge-profile','__pycache__'}; zf=zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=1,strict_timestamps=False); [zf.write(p, p.relative_to(root)) for p in root.rglob('*') if p.is_file() and not any(part in skip for part in p.relative_to(root).parts) and p.name!='config.json' and p.suffix.lower() not in ('.gguf','.part','.log','.docx')]; zf.close(); print('DONE:', out, round(out.stat().st_size/(1024*1024),1), 'MB')"
echo.
pause
