#!/usr/bin/env python3
"""Abre la web de Cómics ⇄ Telegram: si no está en marcha, la pone en marcha en segundo plano (sin ventana) y
abre el navegador. La primera vez la web empieza por el asistente de configuración (/configurar).

    abrir.py            pone la web en marcha si hace falta y la abre en el navegador
    abrir.py --fondo    solo la pone en marcha (es lo que se ejecuta al encender el ordenador)
    abrir.py --ajustes  la abre en el asistente de configuración

Lo que la web escribe va a web.log, en la carpeta de datos. Para pararla: /configurar › «Parar la web».
"""
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "envio"))
import config  # noqa: E402

config.cargar()
PUERTO = int(os.environ.get("ENVIO_PUERTO") or "8796")
URL = f"http://localhost:{PUERTO}/"


def en_marcha():
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PUERTO}/api/hola", timeout=3)
        return True
    except urllib.error.HTTPError:          # responde (aunque pida contraseña): está en marcha
        return True
    except OSError:
        return False


def poner_en_marcha():
    if config.LOG.exists() and config.LOG.stat().st_size > 5_000_000:
        os.replace(config.LOG, config.LOG.with_suffix(".log.1"))
    log = open(config.LOG, "ab")
    entorno = {**config.ENTORNO_ORIGINAL, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
    kw = {"creationflags": 0x00000008 | 0x00000200 | 0x08000000} if config.WIN else {"start_new_session": True}
    subprocess.Popen([str(config.python_sin_ventana()), str(config.AQUI / "app.py")], cwd=str(config.AQUI),
                     stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=entorno, **kw)
    for _ in range(120):
        time.sleep(0.5)
        if en_marcha():
            return True
    return False


def main():
    fondo = "--fondo" in sys.argv
    if not en_marcha() and not poner_en_marcha():
        if not fondo:            # que se vea qué ha pasado
            webbrowser.open(config.LOG.resolve().as_uri())
        sys.exit(1)
    if not fondo:
        webbrowser.open(URL + ("configurar" if "--ajustes" in sys.argv else ""))


if __name__ == "__main__":
    main()
