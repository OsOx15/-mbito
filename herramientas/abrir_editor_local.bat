@echo off
setlocal
title Editor local de Ambito
cd /d "%~dp0"
rem Toma la carpeta donde esta guardado este archivo, en cualquier compu (sin rutas fijas).
rem Abre Audiovisual > Recorte rapido en esta compu. Busca la app en la carpeta de este archivo o en Descargas\CLAUDIO.
set "PUERTO=8501"
set "APP="
if exist "%~dp0app.py" set "APP=%~dp0"
if not defined APP if exist "%~dp0..\app.py" for %%P in ("%~dp0..") do set "APP=%%~fP\"
if not defined APP for /d %%D in ("%USERPROFILE%\Downloads\CLAUDIO\*MBITO AP") do if exist "%%~fD\app.py" set "APP=%%~fD\"
if not defined APP for /d %%D in ("%USERPROFILE%\Desktop\CLAUDIO\*MBITO AP" "%USERPROFILE%\Documents\CLAUDIO\*MBITO AP") do if exist "%%~fD\app.py" set "APP=%%~fD\"
if not defined APP (
  echo.
  echo  No encuentro la app de Ambito en esta compu.
  echo  Guarda este archivo dentro de la carpeta de la app ^(la que tiene app.py^) y abrilo de nuevo.
  echo.
  pause
  exit /b 1
)
cd /d "%APP%"
if not exist "venv\Scripts\python.exe" (
  echo.
  echo  La app esta, pero falta prepararla en esta compu ^(no hay venv^).
  echo  Corre una vez herramientas\preparar_entorno.ps1 y volve a abrir este archivo.
  echo.
  pause
  exit /b 1
)
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://localhost:%PUERTO%/_stcore/health | Out-Null; exit 0 } catch { exit 1 }"
if not errorlevel 1 goto abrir
echo  Levantando el editor local...
start "Editor local de Ambito" /min "venv\Scripts\python.exe" -m streamlit run app.py --server.port %PUERTO% --server.headless true
set /a N=0
:esperar
timeout /t 2 /nobreak >nul
set /a N+=1
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://localhost:%PUERTO%/_stcore/health | Out-Null; exit 0 } catch { exit 1 }"
if not errorlevel 1 goto abrir
if %N% lss 30 goto esperar
echo  El editor tardo demasiado en arrancar. Revisa la ventana minimizada "Editor local de Ambito".
pause
exit /b 1
:abrir
start "" "http://localhost:%PUERTO%/recorte"
exit /b 0
