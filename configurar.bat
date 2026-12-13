@echo off
rem Abre el asistente de configuracion (para cambiar la configuracion o volver a entrar en Telegram).
cd /d "%~dp0"
start "" .venv\Scripts\pythonw.exe asistente.py
