@echo off
rem Abre la configuracion en el navegador (pone la web en marcha si hace falta).
rem El asistente con ventanas de antes sigue en asistente.py.
cd /d "%~dp0"
start "" .venv\Scripts\pythonw.exe abrir.py --ajustes
