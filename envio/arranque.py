"""Que la web arranque sola al entrar en el ordenador, y un acceso directo para abrirla.

Las dos cosas ejecutan abrir.py: si la web no está en marcha la pone en marcha en segundo plano (sin ventana),
y abre el navegador (salvo al arrancar el ordenador, con --fondo).

- Windows: acceso directo en la carpeta Inicio; el del escritorio, «Cómics Telegram».
- Linux: ~/.config/autostart/comics-telegram.desktop; el del menú de aplicaciones.
- Mac: ~/Library/LaunchAgents/com.github.volteret4.comics-telegram.plist; en Mac no se crea acceso directo
  (iniciar.command de la carpeta del programa).
- Android (la app): un archivo en la carpeta de datos de siempre que lee la app al encender el móvil; sin acceso
  directo (ya está el icono de la app).

Funcionamiento «sincronizar cada X horas» (FUNCIONAMIENTO=cada, SINCRONIZAR_CADA): la web no está siempre en marcha.
- Android: sincronizar_android (minutos) en la carpeta de datos de siempre; la app pone con él una alarma que
  arranca la web para sincronizar (Servidor.programar).
- Ordenador: lo que arranca al entrar es abrir.py --fondo, que en este modo se queda como programador: cada X
  horas pone la web en marcha para sincronizar (si no lo está ya). lanzar_programador() lo pone en marcha ahora.
"""
import os
import plistlib
import subprocess
import sys
from pathlib import Path

import config

WIN = os.name == "nt"
MAC = sys.platform == "darwin"
ABRIR = config.RAIZ / "abrir.py"
NOMBRE = "Cómics Telegram"


def sistema():
    if config.ANDROID:
        return "android"
    return "windows" if WIN else "mac" if MAC else "linux"


# ------------------------------------------------------------------ Windows
def _carpeta_win(cual):
    if cual == "inicio":
        return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    r = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                       capture_output=True, text=True, timeout=60, creationflags=0x08000000)
    return Path(r.stdout.strip() or Path.home() / "Desktop")


def _lnk(ruta, fondo):
    q = lambda s: str(s).replace("'", "''")      # noqa: E731 — comillas simples de PowerShell
    args = f'"{ABRIR}"' + (" --fondo" if fondo else "")
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('" + q(ruta) + "');"
          f"$s.TargetPath='{q(config.python_sin_ventana())}';$s.Arguments='{q(args)}';"
          f"$s.WorkingDirectory='{q(config.RAIZ)}';$s.Description='Abre la web de Cómics Telegram';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   check=True, capture_output=True, timeout=60, creationflags=0x08000000)


# ------------------------------------------------------------------ Linux
def _desktop(fondo):
    exe = f'"{sys.executable}" "{ABRIR}"' + (" --fondo" if fondo else "")
    return ("[Desktop Entry]\nType=Application\nName=" + NOMBRE + "\nComment=Abre la web de Cómics Telegram\n"
            f"Exec={exe}\nIcon=applications-graphics\nTerminal=false\nCategories=Network;Graphics;\n"
            + ("X-GNOME-Autostart-enabled=true\n" if fondo else ""))


# ------------------------------------------------------------------ rutas
def _ruta_arranque():
    if config.ANDROID:
        return config.POR_DEFECTO / "arranque_android"      # lo mira Arranque.java
    if WIN:
        return _carpeta_win("inicio") / f"{NOMBRE}.lnk"
    if MAC:
        return Path.home() / "Library" / "LaunchAgents" / "com.github.volteret4.comics-telegram.plist"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / "comics-telegram.desktop"


def _ruta_acceso():
    if config.ANDROID:
        return None
    if WIN:
        return _carpeta_win("escritorio") / f"{NOMBRE}.lnk"
    if MAC:
        return None
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "applications" / "comics-telegram.desktop"


def estado():
    a = _ruta_acceso()
    return {"arranque": _ruta_arranque().exists(), "acceso": bool(a and a.exists()), "puede_acceso": a is not None}


def sincronizar(minutos):
    """Android: cada cuántos minutos la arranca la alarma de la app para sincronizar (0: nunca)."""
    if not config.ANDROID:
        return
    p = config.POR_DEFECTO / "sincronizar_android"
    if minutos:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(str(int(minutos)), encoding="utf-8")
    else:
        p.unlink(missing_ok=True)


def lanzar_programador():
    """Ordenador, modo «cada X horas»: pone en marcha abrir.py --fondo (el programador), sin ventana. Si ya hay
    uno, el nuevo se va solo."""
    if config.ANDROID:
        return
    kw = {"creationflags": 0x00000008 | 0x00000200 | 0x08000000} if WIN else {"start_new_session": True}
    subprocess.Popen([str(config.python_sin_ventana()), str(ABRIR), "--fondo"], cwd=str(config.RAIZ),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     env={k: v for k, v in config.ENTORNO_ORIGINAL.items() if k != "COMICS_SINCRONIZA"}, **kw)


def arranque(si):
    p = _ruta_arranque()
    if not si:
        p.unlink(missing_ok=True)
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    if config.ANDROID:
        p.write_text("1", encoding="utf-8")
    elif WIN:
        _lnk(p, fondo=True)
    elif MAC:
        # no se carga ahora (la web ya está en marcha): launchd lo lee al entrar la próxima vez
        p.write_bytes(plistlib.dumps({"Label": "com.github.volteret4.comics-telegram",
                                      "ProgramArguments": [sys.executable, str(ABRIR), "--fondo"],
                                      "WorkingDirectory": str(config.RAIZ), "RunAtLoad": True,
                                      "AbandonProcessGroup": True}))
    else:
        p.write_text(_desktop(fondo=True), encoding="utf-8")


def acceso(si):
    p = _ruta_acceso()
    if p is None:
        return
    if not si:
        p.unlink(missing_ok=True)
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    if WIN:
        _lnk(p, fondo=False)
    else:
        p.write_text(_desktop(fondo=False), encoding="utf-8")
        p.chmod(0o755)
