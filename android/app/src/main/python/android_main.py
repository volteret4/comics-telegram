"""Arranque de la web dentro de la app de Android (lo llama Servidor.java, en el proceso «:web»).

La web es la de siempre (envio/, que Chaquopy mete en la app tal cual); aquí solo se prepara lo que en el ordenador
da el sistema:
- HOME es la carpeta privada de la app: ahí quedan la carpeta de datos (~/.local/state/comics_envio) y la caché.
- COMICS_ANDROID=1: config.py, arranque.py, app.py y configurar.py hacen lo propio de Android (reiniciar, parar,
  arrancar al encender el móvil, explorador de carpetas desde la memoria del móvil, COMICS_CASA).
- Telethon cifra con cryptg o, si no está, con la libcrypto del sistema que encuentre; en Android no hay ninguna de las
  dos y usaría AES en Python puro (lentísimo con archivos de cientos de MB). Se le da la OpenSSL que trae el Python de
  la app.
- Lo que escribe la web va a web.log en la carpeta de datos (y a logcat).
"""
import ctypes
import ctypes.util
import os
import sys
import threading
import traceback
from pathlib import Path


class _Doble:
    """Escribe en el archivo y en la salida de antes (logcat)."""

    def __init__(self, archivo, antes):
        self.archivo, self.antes = archivo, antes
        self._cerrojo = threading.Lock()

    def write(self, s):
        with self._cerrojo:
            try:
                self.archivo.write(s)
                self.archivo.flush()
            except (OSError, ValueError):
                pass
        return self.antes.write(s) if self.antes else len(s)

    def flush(self):
        if self.antes:
            self.antes.flush()

    def __getattr__(self, nombre):
        return getattr(self.antes, nombre)


def _openssl(libs):
    """La libcrypto de OpenSSL que trae la app (Chaquopy la llama libcrypto_python.so o parecido)."""
    sitios = [Path(libs)] if libs else []
    sitios += [Path(p) for p in sys.path if p]
    for sitio in sitios:
        try:
            candidatos = sorted(sitio.glob("libcrypto*.so*"))
        except OSError:
            continue
        for c in candidatos:
            try:
                lib = ctypes.CDLL(str(c))
                lib.AES_ige_encrypt          # noqa: B018 — que tenga lo que usa Telethon
                return str(c)
            except (OSError, AttributeError):
                continue
    # el _ssl de Python ya la ha cargado: el enlazador la encuentra por su nombre
    import ssl          # noqa: F401
    for nombre in ("libcrypto_python.so", "libcrypto_chaquopy.so", "libcrypto.so.3", "libcrypto.so"):
        try:
            lib = ctypes.CDLL(nombre)
            lib.AES_ige_encrypt          # noqa: B018
            return nombre
        except (OSError, AttributeError):
            continue
    return None


def _cifrado(libs):
    ruta = _openssl(libs)
    if not ruta:
        print("AVISO: sin OpenSSL para Telethon; las descargas y envíos irán lentos", flush=True)
        return
    antes = ctypes.util.find_library
    ctypes.util.find_library = lambda nombre: ruta if nombre == "ssl" else antes(nombre)
    from telethon.crypto import libssl
    ctypes.util.find_library = antes
    print("Cifrado de Telethon:", "OpenSSL (" + ruta + ")" if libssl.decrypt_ige else "Python puro (lento)", flush=True)


def _despierto():
    """Mientras Telethon sube o baja archivos, el móvil no se duerme (Servidor.despierto: un wake lock parcial)."""
    from java import jclass
    from telethon import TelegramClient
    servidor = jclass("io.github.volteret4.comicstelegram.Servidor")
    cuenta = {"n": 0}
    cerrojo = threading.Lock()

    def cambiar(delta):
        with cerrojo:
            cuenta["n"] += delta
            servidor.despierto(cuenta["n"] > 0)

    def envolver(original):
        async def envuelta(*args, **kw):
            cambiar(1)
            try:
                return await original(*args, **kw)
            finally:
                cambiar(-1)
        return envuelta

    for nombre in ("send_file", "download_media"):
        setattr(TelegramClient, nombre, envolver(getattr(TelegramClient, nombre)))


def _datos_web(apk):
    """static/ y .env.ejemplo, junto a los módulos (allí los busca la web con __file__).

    Chaquopy carga el código desde el APK (assets/chaquopy/app.imy, otro zip) y no siempre deja en el disco los
    archivos de datos de módulos que no están en un paquete: se sacan de ahí en cada arranque (unos 200 KB).
    """
    import importlib.util
    import io
    import zipfile
    destino = Path(importlib.util.find_spec("config").origin).parent
    with zipfile.ZipFile(apk) as z:
        imy = zipfile.ZipFile(io.BytesIO(z.read("assets/chaquopy/app.imy")))
    for nombre in imy.namelist():
        if nombre.endswith("/") or not (nombre.startswith("static/") or nombre == ".env.ejemplo"):
            continue
        datos = imy.read(nombre)
        ruta = destino / nombre
        try:
            if ruta.read_bytes() == datos:
                continue
        except OSError:
            pass
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(datos)


def arrancar(casa, casa_comics, libs, temporal, apk):
    os.environ.update(HOME=casa, COMICS_ANDROID="1", COMICS_CASA=casa_comics, TMPDIR=temporal)
    marca = os.path.join(casa, ".local", "state", "comics_envio", "sincronizar_ahora")   # la dejó la alarma (Servidor.java)
    if os.path.exists(marca):
        os.remove(marca)
        os.environ["COMICS_SINCRONIZA"] = "1"
    _datos_web(apk)
    import config            # lee la configuración y hace la mudanza de la carpeta de datos, si toca
    config.DATOS.mkdir(parents=True, exist_ok=True)
    log = open(config.DATOS / "web.log", "a", encoding="utf-8", buffering=1)
    sys.stdout, sys.stderr = _Doble(log, sys.stdout), _Doble(log, sys.stderr)
    print("---- arranca la app de Android", flush=True)
    try:
        _cifrado(libs)
        _despierto()
    except Exception:           # noqa: BLE001
        traceback.print_exc()
    forzar = Path(casa) / "forzar_config"
    import app
    if forzar.exists():         # la vez anterior no arrancó por la configuración: solo el asistente
        forzar.unlink()
        app.MODO_CONFIG = True
    try:
        app.main()
    except SystemExit as e:
        # falta algo en la configuración (en el ordenador lo dice y termina): la app vuelve a arrancar la web solo
        # con el asistente (/configurar) y enseña el motivo (Principal, aviso_web.txt)
        print("La web no arranca:", e, flush=True)
        (Path(casa) / "aviso_web.txt").write_text(str(e), encoding="utf-8")
        forzar.write_text("1", encoding="utf-8")
