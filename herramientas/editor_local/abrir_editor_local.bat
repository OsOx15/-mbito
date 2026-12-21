@echo off
setlocal
title Editor local de Ambito
rem Toma la carpeta donde esta este archivo, en cualquier compu y cualquier carpeta.
cd /d "%~dp0"

where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo.
  echo Falta FFmpeg en esta compu. Instalalo una sola vez desde la Terminal con:
  echo     winget install Gyan.FFmpeg
  echo y despues volve a abrir este archivo.
  echo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Primera vez: preparando el editor ^(tarda un par de minutos, solo esta vez^)...
  where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
  if not exist ".venv\Scripts\python.exe" (
    echo.
    echo Falta Python en esta compu. Instalalo desde https://www.python.org/downloads/
    echo ^(tilda "Add python.exe to PATH"^) y volve a abrir este archivo.
    echo.
    pause
    exit /b 1
  )
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements_local.txt
  if errorlevel 1 (
    echo No se pudieron instalar los paquetes. Revisa la conexion a internet y volve a intentar.
    pause
    exit /b 1
  )
)

powershell -NoProfile -Command "try { (Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:8501/_stcore/health) | Out-Null; exit 0 } catch { exit 1 }"
if not errorlevel 1 (
  start "" "http://127.0.0.1:8501/recorte"
  exit /b 0
)
echo Abriendo el editor en el navegador. Deja esta ventana abierta mientras lo uses.
start "" /b cmd /c "timeout /t 4 >nul & start "" http://127.0.0.1:8501/recorte"
".venv\Scripts\python.exe" -m streamlit run editor_local.py --server.port 8501 --server.address 127.0.0.1 --server.headless true --browser.gatherUsageStats false --theme.base light
