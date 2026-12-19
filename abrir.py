#!/usr/bin/env python3
"""Abre la web de Cómics ⇄ Telegram: si no está en marcha, la pone en marcha en segundo plano (sin ventana) y
abre el navegador. La primera vez la web empieza por el asistente de configuración (/configurar).

    abrir.py            pone la web en marcha si hace falta y la abre en el navegador
    abrir.py --fondo    solo la pone en marcha (es lo que se ejecuta al encender el ordenador). Con
                        FUNCIONAMIENTO=cada se queda de programador: cada SINCRONIZAR_CADA horas la pone en
                        marcha para sincronizar (lee los canales, baja lo del vigilante y se para sola)
    abrir.py --ajustes  la abre en el asistente de configuración

Lo que la web escribe va a web.log, en la carpeta de datos. Para pararla: /configurar › «Parar la web».
"""
import os
import socket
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


def poner_en_marcha(sincronizar=False):
    if config.LOG.exists() and config.LOG.stat().st_size > 5_000_000:
        os.replace(config.LOG, config.LOG.with_suffix(".log.1"))
    log = open(config.LOG, "ab")
    entorno = {**config.ENTORNO_ORIGINAL, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
    entorno.pop("COMICS_SINCRONIZA", None)
    if sincronizar:
        entorno["COMICS_SINCRONIZA"] = "1"
    kw = {"creationflags": 0x00000008 | 0x00000200 | 0x08000000} if config.WIN else {"start_new_session": True}
    subprocess.Popen([str(config.python_sin_ventana()), str(config.AQUI / "app.py")], cwd=str(config.AQUI),
                     stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=entorno, **kw)
    for _ in range(120):
        time.sleep(0.5)
        if en_marcha():
            return True
    return False


def programador():
    """FUNCIONAMIENTO=cada: cada SINCRONIZAR_CADA horas, la web en marcha para sincronizar (se para sola al acabar).
    Uno solo: el puerto ENVIO_PUERTO+1 de 127.0.0.1 hace de cerrojo. Relee la configuración en cada vuelta y se va
    si ya no es este modo."""
    cerrojo = socket.socket()
    try:
        cerrojo.bind(("127.0.0.1", PUERTO + 1))
    except OSError:
        return                       # ya hay un programador
    while True:
        v = config.valores()
        if v.get("FUNCIONAMIENTO") != "cada":
            return
        if not en_marcha():
            poner_en_marcha(sincronizar=True)
        try:
            horas = max(0.25, float(v.get("SINCRONIZAR_CADA") or 6))
        except ValueError:
            horas = 6
        time.sleep(horas * 3600)


def main():
    fondo = "--fondo" in sys.argv
    if fondo and config.valores().get("FUNCIONAMIENTO") == "cada":
        programador()
        return
    if not en_marcha() and not poner_en_marcha():
        if not fondo:            # que se vea qué ha pasado
            webbrowser.open(config.LOG.resolve().as_uri())
        sys.exit(1)
    if not fondo:
        webbrowser.open(URL + ("configurar" if "--ajustes" in sys.argv else ""))


if __name__ == "__main__":
    main()
