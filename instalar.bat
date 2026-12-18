@echo off
rem Instala comics-telegram en esta carpeta: entorno de Python (.venv), lo que necesita y envio\.env (vacio)
chcp 65001 >nul
cd /d "%~dp0"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" 2>nul
if errorlevel 1 (
  echo Falta Python 3.10 o mas nuevo. Instalalo desde https://www.python.org/downloads/ marcando "Add python.exe to PATH".
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe %PY% -m venv .venv
.venv\Scripts\python -m pip install -q --upgrade pip
.venv\Scripts\python -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo Reintento sin cryptg, que solo acelera las descargas...
  findstr /v cryptg requirements.txt > req.txt
  .venv\Scripts\python -m pip install -q -r req.txt
  del req.txt
)
if not exist envio\.env copy envio\.env.ejemplo envio\.env >nul
echo.
echo Instalado. Para configurarlo: doble clic en configurar.bat (se hace en el navegador),
echo o rellena envio\.env a mano siguiendo el tutorial.
pause
