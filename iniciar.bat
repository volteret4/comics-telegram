@echo off
rem Arranca la web y la abre en el navegador. Para pararla, cierra esta ventana.
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
set PUERTO=8796
for /f "tokens=2 delims==" %%a in ('findstr /b "ENVIO_PUERTO=" envio\.env') do set PUERTO=%%a
echo Web en http://localhost:%PUERTO% (cierra esta ventana para pararla)
start "" cmd /c "timeout /t 4 >nul & start http://localhost:%PUERTO%"
.venv\Scripts\python envio\app.py
pause
