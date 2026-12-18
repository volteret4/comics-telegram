"""Dónde están los datos y la configuración, para la web, abrir.py, tg_login.py y el asistente.

- Carpeta de datos: ~/.local/state/comics_envio por defecto (en Windows, C:\\Users\\<tú>\\.local\\state\\comics_envio).
  Se puede cambiar desde /configurar: entonces en la de por defecto solo queda carpeta_datos.txt con la ruta nueva.
  COMICS_DATOS (variable de entorno) manda sobre todo.
- En ella: config.env (la configuración con las credenciales), la sesión de Telegram, la base de datos y web.log.
- envio/.env (lo de antes) se sigue leyendo; config.env manda sobre él. Las variables de entorno mandan sobre los dos.

Al importar este módulo se terminan las cosas que /configurar deja para el siguiente arranque, cuando nadie tiene
abiertos los archivos: mudarse de carpeta de datos y poner la sesión de Telegram nueva.
"""
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
POR_DEFECTO = Path(os.path.expanduser("~/.local/state/comics_envio"))
PUNTERO = POR_DEFECTO / "carpeta_datos.txt"      # ruta de la carpeta de datos, si no es la de por defecto
MUDANZA = POR_DEFECTO / "mudanza.json"           # {"de", "a"}: se muda al arrancar
ANTIGUO = AQUI / ".env"
EJEMPLO = AQUI / ".env.ejemplo"
ENTORNO_ORIGINAL = dict(os.environ)              # para reiniciar sin arrastrar lo leído de los archivos
WIN = os.name == "nt"
ANDROID = os.environ.get("COMICS_ANDROID") == "1"   # la app de Android (android/), con Chaquopy


def _esperar_padre():
    """En Windows, al reiniciar, el proceso nuevo espera a que el viejo suelte los archivos."""
    pid = os.environ.pop("COMICS_ESPERAR", "")
    ENTORNO_ORIGINAL.pop("COMICS_ESPERAR", None)
    if not (WIN and pid.isdigit()):
        return
    import ctypes
    h = ctypes.windll.kernel32.OpenProcess(0x00100000, False, int(pid))      # SYNCHRONIZE
    if h:
        ctypes.windll.kernel32.WaitForSingleObject(h, 20000)
        ctypes.windll.kernel32.CloseHandle(h)


def _mudarse():
    try:
        m = json.loads(MUDANZA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    de, a = Path(m["de"]), Path(m["a"])
    a.mkdir(parents=True, exist_ok=True)
    if de.is_dir() and de.resolve() != a.resolve():
        for cosa in de.iterdir():
            if cosa.name in (PUNTERO.name, MUDANZA.name) or (a / cosa.name).exists():
                continue
            shutil.move(str(cosa), str(a / cosa.name))
    POR_DEFECTO.mkdir(parents=True, exist_ok=True)
    if a.resolve() == POR_DEFECTO.resolve():
        PUNTERO.unlink(missing_ok=True)
    else:
        PUNTERO.write_text(str(a), encoding="utf-8")
    MUDANZA.unlink(missing_ok=True)


def _carpeta():
    if os.environ.get("COMICS_DATOS"):
        return Path(os.path.expanduser(os.environ["COMICS_DATOS"]))
    try:
        p = PUNTERO.read_text(encoding="utf-8").strip()
        if p:
            return Path(p)
    except OSError:
        pass
    return POR_DEFECTO


_esperar_padre()
_mudarse()
DATOS = _carpeta()
DATOS.mkdir(parents=True, exist_ok=True)
CONFIG = DATOS / "config.env"
SESION = DATOS / "telegram"                       # telegram.session
SESION_LISTA = DATOS / "telegram_lista.session"   # la que deja /configurar al entrar con otra cuenta
SESION_NUEVA = DATOS / "telegram_nueva"           # la que usa /configurar mientras entras
LOG = DATOS / "web.log"

# sesión de Telegram nueva: se pone aquí porque la vieja estaba abierta por la web
if SESION_LISTA.exists():
    os.replace(SESION_LISTA, SESION.with_suffix(".session"))
for _p in (SESION_NUEVA.with_suffix(".session"), SESION_NUEVA.with_suffix(".session-journal")):
    _p.unlink(missing_ok=True)


def leer(p):
    d = {}
    try:
        for linea in Path(p).read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                d[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return d


def valores():
    """La configuración guardada (sin las variables de entorno): config.env sobre envio/.env."""
    return {**leer(ANTIGUO), **leer(CONFIG)}


def cargar():
    for k, v in valores().items():
        os.environ.setdefault(k, v)


def configurado(v=None):
    v = valores() if v is None else v
    return bool(v.get("TG_API_ID") and v.get("TG_API_HASH") and (v.get("CARPETAS") or v.get("KOMGA_API_KEY")))


def guardar(nuevos):
    """Escribe config.env sobre la plantilla (.env.ejemplo, con sus comentarios): lo nuevo, si no lo que ya había
    (config.env o envio/.env), si no el ejemplo. Solo legible por ti."""
    antes = valores()
    plantilla = EJEMPLO.read_text(encoding="utf-8").splitlines() if EJEMPLO.exists() else []
    vistos, out = set(), []
    for linea in plantilla:
        m = re.match(r"^([A-Z_][A-Z0-9_]*)=(.*)$", linea)
        if m:
            k = m.group(1)
            vistos.add(k)
            out.append(f"{k}={nuevos.get(k, antes.get(k, m.group(2)))}")
        elif linea.startswith("# Copia este archivo"):
            out.append(f"# Configuración de Cómics ⇄ Telegram (se cambia en http://localhost:PUERTO/configurar). "
                       f"Escrita el {time.strftime('%Y-%m-%d %H:%M')}.\n# Tiene tus claves: no la compartas.")
        else:
            out.append(linea)
    for k, v in {**antes, **nuevos}.items():
        if k not in vistos:
            out.append(f"{k}={v}")
    tmp = CONFIG.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    os.replace(tmp, CONFIG)


def mudar_a(nueva):
    """Deja apuntado que en el siguiente arranque los datos pasan a `nueva`."""
    POR_DEFECTO.mkdir(parents=True, exist_ok=True)
    MUDANZA.write_text(json.dumps({"de": str(DATOS), "a": str(nueva)}), encoding="utf-8")


def python_sin_ventana():
    """El Python del programa; en Windows, pythonw.exe (no abre ventana negra)."""
    exe = Path(sys.executable)
    if WIN and exe.name.lower() == "python.exe" and (exe.parent / "pythonw.exe").exists():
        return exe.parent / "pythonw.exe"
    return exe
