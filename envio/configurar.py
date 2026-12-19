"""Asistente de configuración en la web (/configurar): lo mismo que asistente.py, pero en el navegador.

Pregunta lo necesario, inicia la sesión de Telegram (el código se escribe en la página), guarda la configuración
en la carpeta de datos (config.env, solo legible por ti), pone el arranque automático y reinicia la web.

Seguridad: escribe credenciales, así que
- solo se puede usar desde este ordenador (Host localhost / 127.0.0.1), salvo con usuario y contraseña en la web;
- los POST llevan la cabecera X-Comics y, si el navegador manda Origin, tiene que ser la propia web: otra página
  abierta en el navegador no puede usarlo;
- las claves guardadas no se devuelven: en la página salen vacías y vacías se quedan como estaban. La única
  excepción es «Exportar» (POST, con las mismas protecciones), que da el config.env entero para llevarlo a otro
  aparato; «Importar» lo escribe de vuelta (sin la sesión de Telegram: hay que volver a entrar).
"""
import asyncio
import os
import re
import string
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests
from flask import abort, jsonify, request, send_from_directory

import arranque
import config

SECRETOS = {"TG_API_HASH", "KOMGA_API_KEY", "ENVIO_CLAVE", "GEMINI_API_KEY", "VIGILANTE_BOT_TOKEN", "COMICVINE_API_KEY",
            "GOOGLE_BOOKS_API_KEY"}
LOCALES = {"localhost", "127.0.0.1", "::1"}
# Donde empieza el explorador de carpetas (en Android, la memoria del móvil: /storage/emulated/0)
CASA = Path(os.environ.get("COMICS_CASA") or Path.home())


def explicar_error(e):
    n = type(e).__name__
    if n == "RuntimeError":
        return str(e)
    return {
        "PhoneNumberInvalidError": "Ese teléfono no es válido. Ponlo con el prefijo del país, por ejemplo +34600111222.",
        "PhoneCodeInvalidError": "El código no es correcto. Revísalo en la app de Telegram.",
        "PhoneCodeExpiredError": "El código ha caducado. Pide otro.",
        "PasswordHashInvalidError": "La contraseña no es correcta.",
        "ApiIdInvalidError": "El api_id o el api_hash no son correctos. Vuelve al paso de los códigos de Telegram.",
        "FloodWaitError": f"Telegram pide esperar un rato antes de volver a intentarlo ({getattr(e, 'seconds', '?')} s).",
        "ConnectionError": "No se puede conectar con Telegram. ¿Hay internet?",
    }.get(n, f"{n}: {e}")


class Entrada:
    """Inicio de sesión en Telegram con una sesión aparte (telegram_nueva): la de la web puede estar abierta."""

    def __init__(self):
        self.bucle = asyncio.new_event_loop()
        threading.Thread(target=self.bucle.run_forever, daemon=True, name="tg-entrada").start()
        self.cliente = None
        self.telefono = None
        self.cuenta = None            # nombre, cuando ya ha entrado

    def correr(self, coro, timeout=120):
        return asyncio.run_coroutine_threadsafe(coro, self.bucle).result(timeout)

    async def _cerrar(self):
        if self.cliente:
            await self.cliente.disconnect()
            self.cliente.session.close()
            self.cliente = None

    async def _conectar(self, api_id, api_hash):
        from telethon import TelegramClient
        await self._cerrar()
        self.cuenta = None
        self.cliente = TelegramClient(str(config.SESION_NUEVA), int(api_id), api_hash)
        await self.cliente.connect()

    async def _codigo(self, api_id, api_hash, telefono):
        await self._conectar(api_id, api_hash)
        self.telefono = telefono
        await self.cliente.send_code_request(telefono)

    async def _entrar(self, codigo=None, clave=None):
        from telethon.errors import SessionPasswordNeededError
        if not self.cliente:
            raise RuntimeError("Pide primero el código.")
        if clave:
            await self.cliente.sign_in(password=clave)
        else:
            try:
                await self.cliente.sign_in(self.telefono, codigo)
            except SessionPasswordNeededError:
                return "clave"
        yo = await self.cliente.get_me()
        self.cuenta = yo.first_name or yo.username or "tu cuenta"
        return self.cuenta

    def codigo(self, *a):
        return self.correr(self._codigo(*a))

    def entrar(self, **kw):
        return self.correr(self._entrar(**kw))

    def soltar(self):
        """Cierra la sesión nueva y, si se entró, la deja lista para el siguiente arranque."""
        listo = bool(self.cuenta)
        self.correr(self._cerrar(), 30)
        p = config.SESION_NUEVA.with_suffix(".session")
        if listo and p.exists():
            os.replace(p, config.SESION_LISTA)
        self.cuenta = None
        return listo


async def _cuenta_guardada(api_id, api_hash):
    """Con la web en modo configuración nadie tiene abierta la sesión: se mira si sirve."""
    from telethon import TelegramClient
    if not config.SESION.with_suffix(".session").exists():
        return None
    c = TelegramClient(str(config.SESION), int(api_id), api_hash)
    try:
        await c.connect()
        if await c.is_user_authorized():
            yo = await c.get_me()
            return yo.first_name or yo.username or "tu cuenta"
        return None
    finally:
        await c.disconnect()
        c.session.close()


def montar(app, *, modo_config, tg, reiniciar, parar, con_clave):
    """Añade /configurar y /api/configurar/*. tg() da el cliente de Telegram de la web (None en modo
    configuración); reiniciar() y parar() hacen eso con la web; con_clave dice si la web pide contraseña."""
    estaticos = Path(__file__).resolve().parent / "static"
    entrada = Entrada()

    @app.before_request
    def proteger():
        p = request.path
        if not (p == "/configurar" or p.startswith("/api/configurar")):
            return None
        host = (urlsplit("//" + (request.host or "")).hostname or "").lower()
        if host not in LOCALES and not con_clave:
            abort(403, "La configuración solo se puede cambiar desde el propio ordenador (http://localhost).")
        if request.method != "GET":
            if request.headers.get("X-Comics") != "1":
                abort(403)
            origen = request.headers.get("Origin")
            if origen and urlsplit(origen).netloc != request.host:
                abort(403)
        return None

    def datos(campo, por_defecto=""):
        return (request.get_json(silent=True) or {}).get(campo, por_defecto)

    def guardado():
        return config.valores()

    def cuenta_web():
        """Con quién ha entrado la web (fuera del modo configuración)."""
        t = tg()
        if modo_config or not (t and t.cliente and t.estado()["conectado"]):
            return None
        try:
            yo = t.ejecutar(t.cliente.get_me(), 30)
            return yo.first_name or yo.username or "tu cuenta"
        except Exception:       # noqa: BLE001
            return None

    def secreto(clave, valor):
        """Lo escrito o, si se deja vacío, lo guardado."""
        return (valor or "").strip() or guardado().get(clave, "")

    @app.get("/configurar")
    def pagina():
        return send_from_directory(estaticos, "configurar.html")

    @app.get("/api/configurar")
    def ver():
        v = guardado()
        try:
            ar = arranque.estado()
        except Exception:           # noqa: BLE001
            ar = {"arranque": False, "acceso": False, "puede_acceso": arranque.sistema() != "mac"}
        return jsonify({
            "primera_vez": modo_config, "sistema": arranque.sistema(), "casa": str(CASA),
            "valores": {k: ("" if k in SECRETOS else x) for k, x in v.items()},
            "tiene": {k: bool(v.get(k)) for k in SECRETOS},
            "cuenta": entrada.cuenta or cuenta_web(), "datos": str(config.DATOS), "datos_defecto": str(config.POR_DEFECTO),
            "arranque": ar, "separador": os.sep,
        })

    @app.get("/api/configurar/carpetas")
    def carpetas():
        """Explorador de carpetas para la página (el navegador no puede dar rutas de este ordenador)."""
        ruta = request.args.get("ruta", "").strip()
        if not ruta:
            if os.name == "nt":
                unidades = [f"{u}:\\" for u in string.ascii_uppercase if os.path.isdir(f"{u}:\\")]
                return jsonify({"ruta": "", "padre": None, "carpetas": [str(Path.home())] + unidades})
            ruta = str(CASA)
        p = Path(os.path.expanduser(ruta))
        if not p.is_dir():
            return jsonify({"error": "Esa carpeta no existe."}), 400
        try:
            hijas = sorted((str(h) for h in p.iterdir() if h.is_dir() and not h.name.startswith((".", "$"))),
                           key=str.casefold)
        except PermissionError as e:
            if config.ANDROID:
                return jsonify({"error": "Android no deja leer esa carpeta: da a la app «acceso a todos los archivos» "
                                         "(se pregunta al abrirla; o Ajustes de Android › Apps › Cómics Telegram)."}), 400
            return jsonify({"error": f"No se puede abrir: {e.strerror or e}"}), 400
        except OSError as e:
            return jsonify({"error": f"No se puede abrir: {e.strerror or e}"}), 400
        padre = str(p.parent) if p.parent != p else ("" if os.name == "nt" else None)
        return jsonify({"ruta": str(p), "padre": padre, "carpetas": hijas})

    @app.post("/api/configurar/komga")
    def probar_komga():
        url = (datos("url") or "").strip().rstrip("/")
        key = secreto("KOMGA_API_KEY", datos("key"))
        try:
            r = requests.get(url + "/api/v1/libraries", headers={"X-API-Key": key}, timeout=15)
        except requests.RequestException as e:
            return jsonify({"error": f"No se puede llegar a Komga en esa dirección ({type(e).__name__}). "
                                     "¿Está encendido? ¿Está bien la dirección?"})
        if r.status_code == 401:
            return jsonify({"error": "Komga dice que la clave de API no vale. Crea otra y pégala."})
        if r.status_code >= 400:
            return jsonify({"error": f"Komga respondió con un error ({r.status_code})."})
        return jsonify({"bibliotecas": [{"nombre": l["name"], "raiz": l["root"].rstrip("/\\") or l["root"],
                                         "aqui": Path(l["root"]).is_dir()} for l in r.json()]})

    @app.post("/api/configurar/bot")
    def probar_bot():
        t = secreto("VIGILANTE_BOT_TOKEN", datos("token"))
        if not t:
            return jsonify({"nota": "No hay token: los avisos irán a tus «Mensajes guardados»."})
        try:
            r = requests.get(f"https://api.telegram.org/bot{t}/getMe", timeout=15).json()
        except Exception as e:      # noqa: BLE001
            return jsonify({"error": f"No se ha podido comprobar ({type(e).__name__})."})
        if not r.get("ok"):
            return jsonify({"error": "Ese token no vale. Cópialo entero de @BotFather."})
        return jsonify({"bot": r["result"]["username"]})

    def codigos():
        i = str(datos("api_id") or "").strip()
        h = secreto("TG_API_HASH", datos("api_hash")).lower()
        if not re.fullmatch(r"\d{3,12}", i):
            raise ValueError("El api_id son solo números (por ejemplo 1234567).")
        if not re.fullmatch(r"[0-9a-f]{32}", h):
            raise ValueError("El api_hash tiene 32 caracteres, letras de la a a la f y números.")
        return i, h

    @app.post("/api/configurar/codigos")
    def ver_codigos():
        """Comprueba api_id y api_hash y dice si ya hay una cuenta con la que se ha entrado."""
        try:
            i, h = codigos()
        except ValueError as e:
            return jsonify({"error": str(e)})
        if entrada.cuenta:
            return jsonify({"cuenta": entrada.cuenta, "nueva": True})
        if not modo_config:
            return jsonify({"cuenta": cuenta_web()})
        try:
            return jsonify({"cuenta": entrada.correr(_cuenta_guardada(i, h), 60)})
        except Exception as e:      # noqa: BLE001
            return jsonify({"error": "No se ha podido conectar: " + explicar_error(e)})

    @app.post("/api/configurar/telegram/codigo")
    def pedir_codigo():
        try:
            i, h = codigos()
        except ValueError as e:
            return jsonify({"error": str(e)})
        tel = re.sub(r"[\s().-]", "", datos("telefono") or "")
        if not re.fullmatch(r"\+\d{7,15}", tel):
            return jsonify({"error": "Pon el teléfono con + y el prefijo del país, por ejemplo +34600111222."})
        try:
            entrada.codigo(i, h, tel)
        except Exception as e:      # noqa: BLE001
            return jsonify({"error": explicar_error(e)})
        return jsonify({"ok": True})

    @app.post("/api/configurar/telegram/entrar")
    def entrar():
        try:
            r = entrada.entrar(codigo=str(datos("codigo") or "").strip() or None, clave=datos("clave") or None)
        except Exception as e:      # noqa: BLE001
            return jsonify({"error": explicar_error(e)})
        return jsonify({"clave": True} if r == "clave" else {"cuenta": r})

    @app.post("/api/configurar/guardar")
    def guardar():
        d = request.get_json(silent=True) or {}
        modos = {"enviar": "enviar", "recibir": "recibir"}.get(d.get("modos"), "enviar,recibir")
        try:
            i, h = codigos()
        except ValueError as e:
            return jsonify({"error": str(e)})
        val = {"MODOS": modos, "TG_API_ID": i, "TG_API_HASH": h}
        if d.get("biblio") == "carpetas":
            libs = [(re.sub(r"[=;]", " ", n).strip() or "Cómics", r.strip()) for n, r in d.get("carpetas") or []]
            if not libs:
                return jsonify({"error": "Añade al menos una carpeta con tus cómics."})
            for _, r in libs:
                if not Path(r).is_dir():
                    return jsonify({"error": f"La carpeta {r} no existe."})
            val.update(CARPETAS=";".join(f"{n}={r}" for n, r in libs), KOMGA_API_KEY="", KOMGA_RUTAS="")
        else:
            key = secreto("KOMGA_API_KEY", d.get("komga_key"))
            if not key:
                return jsonify({"error": "Falta la clave de API de Komga."})
            val.update(CARPETAS="", KOMGA_URL=(d.get("komga_url") or "").strip().rstrip("/"), KOMGA_API_KEY=key,
                       KOMGA_RUTAS=";".join(f"{k}={v}" for k, v in (d.get("rutas") or {}).items() if v.strip()))
        # funcionamiento: siempre en marcha, sincronizar cada X horas (y pararse) o solo cuando se abre
        modo = d.get("funcionamiento") if d.get("funcionamiento") in ("siempre", "cada", "manual") else "siempre"
        if modo == "cada" and "recibir" not in modos:
            modo = "manual"
        try:
            horas = min(168.0, max(0.25, float(str(d.get("cada_horas") or 6).replace(",", "."))))
            minutos = min(1440, max(0, int(d.get("cada_min") if d.get("cada_min") not in (None, "") else 60)))
        except ValueError:
            return jsonify({"error": "Cada cuánto: pon un número."})
        val.update(FUNCIONAMIENTO=modo, SINCRONIZAR_CADA=f"{horas:g}", RECIBIR_CADA=str(minutos))
        d["arranque"] = modo != "manual"
        # tomos sueltos: una subcarpeta de cada biblioteca (como el directorio de one-shots de Komga)
        val.update(CARPETA_SUELTOS=re.sub(r"[;=\\/]|\.\.", " ", d.get("sueltos") or "").strip())
        # carpetas de descarga (Recibir): adónde se puede bajar además de las bibliotecas; no son biblioteca
        if "recibir" in modos and isinstance(d.get("descargas"), list):
            desc = [(re.sub(r"[=;]", " ", str(n)).strip() or Path(str(r)).name or "Descargas", str(r).strip())
                    for n, r in d["descargas"] if str(r).strip()]
            for _, r in desc:
                if not Path(r).is_dir():
                    return jsonify({"error": f"La carpeta de descarga {r} no existe."})
            val.update(CARPETAS_DESCARGA=";".join(f"{n}={r}" for n, r in desc))
        val.update(GEMINI_API_KEY=secreto("GEMINI_API_KEY", d.get("gemini")),
                   GOOGLE_BOOKS_API_KEY=secreto("GOOGLE_BOOKS_API_KEY", d.get("google_books")))
        if "recibir" in modos:
            val.update(VIGILANTE_BOT_TOKEN=secreto("VIGILANTE_BOT_TOKEN", d.get("bot")))
        if d.get("acceso") == "red":
            usuario, clave = (d.get("usuario") or "").strip(), secreto("ENVIO_CLAVE", d.get("contrasena"))
            if not (usuario and clave):
                return jsonify({"error": "Para usarla desde otros aparatos, pon un usuario y una contraseña."})
            val.update(ENVIO_HOST="0.0.0.0", ENVIO_USUARIO=usuario, ENVIO_CLAVE=clave)
        else:
            val.update(ENVIO_HOST="127.0.0.1")
        sesion = config.SESION.with_suffix(".session").exists() or entrada.cuenta
        if not sesion:
            return jsonify({"error": "Falta entrar en tu cuenta de Telegram (paso «Entrar en Telegram»)."})

        nueva = Path(os.path.expanduser((d.get("datos") or "").strip() or str(config.DATOS)))
        if not nueva.is_absolute():
            return jsonify({"error": "La carpeta de datos tiene que ser una ruta completa."})
        mudar = nueva.resolve() != config.DATOS.resolve()
        if mudar:
            a, b = nueva.resolve(), config.DATOS.resolve()
            if b in a.parents or (a in b.parents and a != config.POR_DEFECTO.resolve()):
                return jsonify({"error": "La carpeta de datos nueva no puede estar dentro de la de ahora (ni al revés)."})
            try:
                nueva.mkdir(parents=True, exist_ok=True)
                (nueva / ".prueba").write_text("ok")
                (nueva / ".prueba").unlink()
            except OSError as e:
                return jsonify({"error": f"No se puede escribir en {nueva}: {e.strerror or e}"})

        try:
            config.guardar(val)
        except OSError as e:
            return jsonify({"error": f"No se ha podido guardar la configuración: {e}"})
        avisos = []
        try:
            arranque.arranque(bool(d.get("arranque")))
        except Exception as e:      # noqa: BLE001
            avisos.append(f"No se ha podido {'poner' if d.get('arranque') else 'quitar'} el arranque automático ({e}).")
        try:
            arranque.sincronizar(round(horas * 60) if modo == "cada" else 0)
            if modo == "cada":
                arranque.lanzar_programador()
        except Exception as e:      # noqa: BLE001
            avisos.append(f"No se ha podido programar la sincronización ({e}).")
        try:
            arranque.acceso(bool(d.get("acceso_directo")))
        except Exception as e:      # noqa: BLE001
            avisos.append(f"No se ha podido crear el acceso directo ({e}).")
        entrada.soltar()
        if mudar:
            config.mudar_a(nueva)
        reiniciar()
        return jsonify({"ok": True, "avisos": avisos})

    @app.get("/api/configurar/lectoras/buscar")
    def lectoras_buscar():
        import lectoras
        return jsonify({"copias": [{k: c[k] for k in ("ruta", "app", "fecha")} for c in lectoras.buscar_copias(CASA)][:20]})

    @app.post("/api/configurar/lectoras")
    def lectoras_importar():
        """Una copia de Moon+ Reader, ReadEra o Mihon (y familia): subida (datos, en base64) o ya en el disco (ruta)."""
        import base64
        import lectoras
        try:
            nombre = datos("ruta") or datos("nombre") or ""
            if datos("ruta"):
                p = Path(datos("ruta"))
                if not lectoras.es_copia(p.name):
                    return jsonify({"error": "Eso no es una copia de ninguna app lectora conocida (Moon+, ReadEra, Mihon, Kotatsu, Librera, Perfect Viewer)."})
                crudo = p.read_bytes()
            else:
                crudo = base64.b64decode(datos("datos") or "")
            leido = lectoras.leer(crudo)
        except (OSError, ValueError) as e:
            return jsonify({"error": str(e)})
        app = lectoras.app_de(Path(nombre).name) if leido["app"] == "Mihon" and nombre else None
        lectoras.Lectoras(config.DATOS / "lectoras.json").guardar(leido, app=app)
        return jsonify({"app": app or leido["app"], "libros": len(leido["libros"]),
                        "carpetas": [{"ruta": c, "existe": Path(c).is_dir()} for c in leido["carpetas"]]})

    @app.post("/api/configurar/exportar")
    def exportar():
        v = guardado()
        texto = (f"# Configuración de Cómics ⇄ Telegram, exportada el {time.strftime('%Y-%m-%d %H:%M')}.\n"
                 "# Tiene tus claves: no la compartas. Se carga en Ajustes › Importar.\n"
                 + "".join(f"{k}={x}\n" for k, x in sorted(v.items())))
        return jsonify({"nombre": f"comics-telegram-{time.strftime('%Y%m%d')}.env", "texto": texto})

    @app.post("/api/configurar/importar")
    def importar():
        nuevos = {}
        for linea in str(datos("texto") or "").splitlines():
            linea = linea.strip()
            m = re.match(r"^([A-Z_][A-Z0-9_]*)=(.*)$", linea)
            if m:
                nuevos[m.group(1)] = m.group(2).strip().strip("'\"")
        if not (nuevos.get("TG_API_ID") or nuevos.get("CARPETAS") or nuevos.get("KOMGA_URL")):
            return jsonify({"error": "Ese archivo no parece una configuración exportada de Cómics Telegram."})
        try:
            config.guardar(nuevos)
        except OSError as e:
            return jsonify({"error": f"No se ha podido guardar la configuración: {e}"})
        if modo_config:         # primera vez: el asistente sigue (falta entrar en Telegram) y al guardar se reinicia
            return jsonify({"ok": True, "n": len(nuevos)})
        reiniciar()
        return jsonify({"ok": True, "n": len(nuevos), "reinicio": True})

    @app.post("/api/configurar/parar")
    def parar_web():
        parar()
        return jsonify({"ok": True})

    return entrada
