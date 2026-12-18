@echo off
chcp 65001 >nul
setlocal EnableExtensions
title Instalador de Comics Telegram
rem Instala Comics <-> Telegram en %USERPROFILE%\comics-telegram: Python (si falta), el programa de GitHub
rem y lo que necesita. Despues pone la web en marcha y la abre en el navegador, donde sigue la configuracion.
rem No pide permisos de administrador ni toca nada fuera de tu carpeta de usuario.
rem Sirve tambien para actualizar (no toca tu configuracion).
set "DEST=%USERPROFILE%\comics-telegram"
set "ZIPURL=https://github.com/volteret4/comics-telegram/archive/refs/heads/main.zip"
echo.
echo   ==================================================
echo      Instalador de Comics ^<-^> Telegram
echo   ==================================================
echo.
echo   Se instala en: %DEST%
echo   Tarda unos minutos. No cierres esta ventana.
echo.

rem ---- 1. Python 3.10 o mas nuevo
set "PYEXE="
call :buscar_python
if not defined PYEXE (
  echo [1/4] Instalando Python, espera...
  winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
  call :buscar_python
)
if not defined PYEXE (
  echo.
  echo No he podido instalar Python solo. Se abre su pagina: descargalo, instalalo marcando
  echo la casilla "Add python.exe to PATH" y vuelve a abrir este instalador.
  start "" https://www.python.org/downloads/
  pause
  exit /b 1
)
echo [1/4] Python listo.

rem ---- 2. Descargar el programa
echo [2/4] Descargando el programa...
set "TMPD=%TEMP%\comics-telegram-instalador"
if exist "%TMPD%" rmdir /s /q "%TMPD%"
mkdir "%TMPD%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -UseBasicParsing '%ZIPURL%' -OutFile '%TMPD%\ct.zip'; Expand-Archive -Force '%TMPD%\ct.zip' '%TMPD%'"
if not exist "%TMPD%\comics-telegram-main\envio\app.py" (
  echo No se ha podido descargar. Mira tu conexion a internet y vuelve a probar.
  pause
  exit /b 1
)
robocopy "%TMPD%\comics-telegram-main" "%DEST%" /E /NFL /NDL /NJH /NJS /NP >nul
rmdir /s /q "%TMPD%"

rem ---- 3. Preparar
echo [3/4] Preparando, puede tardar un par de minutos...
if not exist "%DEST%\.venv\Scripts\python.exe" "%PYEXE%" -m venv "%DEST%\.venv"
"%DEST%\.venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check --upgrade pip
"%DEST%\.venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r "%DEST%\requirements.txt"
if errorlevel 1 (
  findstr /v cryptg "%DEST%\requirements.txt" > "%TEMP%\ct-req.txt"
  "%DEST%\.venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r "%TEMP%\ct-req.txt"
  del "%TEMP%\ct-req.txt"
)
"%DEST%\.venv\Scripts\python.exe" -c "import flask, telethon, PIL" 2>nul
if errorlevel 1 (
  echo Algo no se ha instalado bien. Vuelve a abrir el instalador; si se repite, avisa en
  echo github.com/volteret4/comics-telegram/issues
  pause
  exit /b 1
)

rem ---- 4. Poner la web en marcha (sin ventana) y abrirla en el navegador
echo [4/4] Abriendo la web en tu navegador...
start "" "%DEST%\.venv\Scripts\pythonw.exe" "%DEST%\abrir.py"
echo.
echo Listo: sigue en el navegador (http://localhost:8796). Esta ventana se cierra sola.
timeout /t 8 >nul
exit /b 0

:buscar_python
for %%c in ("py -3" "python") do (
  if not defined PYEXE (
    for /f "delims=" %%i in ('%%~c -c "import sys; print(sys.executable if sys.version_info >= (3, 10) else str())" 2^>nul') do set "PYEXE=%%i"
  )
)
if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
exit /b 0
