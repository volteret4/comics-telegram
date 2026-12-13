@echo off
rem Inicia la sesion de Telegram con tu cuenta (una sola vez). Con la web parada.
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
.venv\Scripts\python envio\tg_login.py
pause
