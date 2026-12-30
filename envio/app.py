#!/usr/bin/env python3
"""Web para mandar cómics de Komga a un grupo de Telegram con tu propia cuenta (no un bot).

Corre en la máquina de Komga: los archivos se mandan desde el disco (KOMGA_RUTAS) y solo se
descargan de Komga si no están en una carpeta montada aquí. Lee series, libros, autores, fechas y sinopsis de Komga, y por cada
envío manda:
  1. Una foto (primera página del primer libro, o la portada de la serie) con el pie de siempre.
  2. Los archivos como documentos, sin pie, en paquetes de 10 como máximo.

Si los nombres de archivo llevan «Volumen N» (o «Vol. N», «Volume N») y hay más de un volumen, cada volumen
va precedido de la foto de su primer archivo con el pie «Volumen N». Los archivos sin pie, en paquetes de 10
como máximo y con una pausa entre paquete y paquete (ENVIO_PAUSA segundos, 20 por defecto).
Se pueden excluir libros (duplicados); la selección, el historial de envíos, las marcas y los destinos quedan en
la carpeta de datos (config.py; ~/.local/state/comics_envio por defecto), en comics.db (SQLite; almacen.py; cada cambio se guarda al momento), junto con la sesión de Telegram (telegram.session,
creada con tg_login.py). Los .json de antes se pasan a la base al arrancar y se borran.
Komga cambia los IDs de una serie y sus libros cuando su carpeta se mueve: marcas, selección e historial guardan
también el fileHash de los libros y, al arrancar o al cambiar la lista de series, pasan solos a la serie nueva.

El grupo o tema al que se envía se elige en la web; TG_CHAT y TG_TEMA solo dan el primero.
Sin configurar, la web solo enseña el asistente de configuración (/configurar, configurar.py), que guarda
config.env en la carpeta de datos y reinicia la web.
Variables (config.env en la carpeta de datos, o el .env junto a este archivo): KOMGA_API_KEY, KOMGA_URL, TG_API_ID, TG_API_HASH, TG_CHAT, TG_TEMA,
KOMGA_RUTAS, KOMGA_WEB (Komga visto desde el navegador; KOMGA_URL), ENVIO_PUERTO (8796), ENVIO_HOST (127.0.0.1; 0.0.0.0 = abierta a la red), ENVIO_USUARIO y ENVIO_CLAVE (basic auth).
Si escucha solo en 127.0.0.1 (ENVIO_HOST), detrás de un proxy con login (nginx + tinyauth, por ejemplo), no hace
falta basic auth. Si escucha hacia fuera sin ENVIO_USUARIO y ENVIO_CLAVE, no arranca.

MODOS=enviar, MODOS=recibir o los dos (por defecto): la parte que no se use no sale en la web.
En /recibir está lo contrario: catálogo de lo que llega a canales y grupos de Telegram y descarga a Komga
(recibir.py; usa esta misma sesión).
En /galeria, las portadas de las dos cosas en rejilla (series de Komga o fichas de Telegram), con los mismos
filtros, y un panel con los detalles al pulsar una.
"""
import asyncio
import base64
import concurrent.futures
import datetime
import hmac
import io
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path

import requests
import almacen
import pendientes
import config
from flask import Flask, Response, abort, jsonify, redirect, request, send_from_directory

AQUI = Path(__file__).resolve().parent
ESTADO = config.DATOS
CACHE = Path(os.path.expanduser("~/.cache/comics_envio"))
MAX_PIE = 1024          # límite de Telegram para el pie de una foto (sin Premium)
ALBUM = 10              # máximo de archivos por álbum
PAUSA = int(os.environ.get("ENVIO_PAUSA") or "20")   # segundos entre paquetes
VOLUMEN = re.compile(r"\bvol(?:umen|ume)?\b\.?\s*0*(\d+)", re.I)
TOMO = re.compile(r"(?<![^\W\d_])tomo[\s._-]*0*(\d+)", re.I)      # solo si la serie también tiene «Volumen N»


config.cargar()
MODO_CONFIG = not config.configurado(dict(os.environ))     # sin configurar: solo el asistente (/configurar)
KOMGA = os.environ.get("KOMGA_URL", "http://localhost:25600").rstrip("/")
KOMGA_KEY = os.environ.get("KOMGA_API_KEY", "")
KOMGA_WEB = (os.environ.get("KOMGA_WEB") or KOMGA).rstrip("/")   # Komga visto desde el navegador (enlaces de la galería)
# Sin Komga: bibliotecas en carpetas ("Nombre=/ruta;Otra=/ruta2"); si está puesto, no se usa Komga para nada
CARPETAS = os.environ.get("CARPETAS", "").strip()
SUELTOS = os.environ.get("CARPETA_SUELTOS", "").strip().strip("/\\")     # tomos sueltos: <biblioteca>/<SUELTOS>/
USUARIO = os.environ.get("ENVIO_USUARIO", "")
CLAVE = os.environ.get("ENVIO_CLAVE", "")
PUERTO = int(os.environ.get("ENVIO_PUERTO") or "8796")
# Partes de la web que se usan: enviar (Komga -> Telegram), recibir (Telegram -> Komga) o las dos
# FUNCIONAMIENTO: siempre (en marcha todo el tiempo), cada (se arranca cada SINCRONIZAR_CADA horas para sincronizar y
# se para sola al acabar o tras INACTIVA minutos sin usarla) o manual (en marcha desde que se abre hasta que se para)
FUNCIONAMIENTO = os.environ.get("FUNCIONAMIENTO", "siempre").strip() or "siempre"
SINCRONIZA = os.environ.pop("COMICS_SINCRONIZA", "") == "1"      # arrancada por el programador o la alarma
config.ENTORNO_ORIGINAL.pop("COMICS_SINCRONIZA", None)              # al reiniciar, ya no
INACTIVA = int(os.environ.get("COMICS_INACTIVA") or "10")      # minutos sin usarla para pararse (modo cada)
_uso = {"ultimo": time.time(), "desde": time.time()}
SINCRONIZADO = threading.Event()        # la lectura y las descargas de la sincronización han acabado
MODOS = {m.strip().lower() for m in os.environ.get("MODOS", "enviar,recibir").split(",") if m.strip()} or {"enviar", "recibir"}
HOST = os.environ.get("ENVIO_HOST") or "127.0.0.1"
SOLO_LOCAL = HOST in ("127.0.0.1", "localhost", "::1")
TG_API_ID = int(os.environ.get("TG_API_ID") or 0)
TG_API_HASH = os.environ.get("TG_API_HASH", "")
TG_CHAT = os.environ.get("TG_CHAT", "")
TG_TEMA = os.environ.get("TG_TEMA", "").strip()     # tema del grupo (id o nombre); vacío = General
SESION = str(config.SESION)
# Rutas de Komga -> disco, para mandar los archivos sin descargarlos: "/data=/srv/comics/Comics;/tebeos=..."
RUTAS = [tuple(x.split("=", 1)) for x in os.environ.get("KOMGA_RUTAS", "").split(";") if "=" in x]

ESTADO.mkdir(parents=True, exist_ok=True)
CACHE.mkdir(parents=True, exist_ok=True)
BD = almacen.Base(ESTADO / "comics.db")
AJUSTES = BD.tabla("ajustes")        # "destinos": {"actual": {chat, tema, nombre}, "lista": [...]} (se elige en la web)
LOTES = BD.tabla("lotes")            # serie -> {"titulo", "excluidos", "excluidos_h"}
ENVIADOS = BD.tabla("enviados")      # "serie/fecha·n" -> {"fecha", "serie", "titulo", "destino", "libros", "hashes"}
MARCAS = BD.tabla("marcas", cache=True)   # serie -> {"fecha", "como": "manual"|"envio", "huellas"}: dadas por enviadas
# Komga da IDs nuevos a una serie y a sus libros si su carpeta se mueve: por eso cada cosa guarda también el
# fileHash de los libros (huellas, hashes, excluidos_h), y reenganchar() la pasa a la serie nueva.

CAR = None
if CARPETAS and not MODO_CONFIG:
    import carpetas
    import lectoras
    CAR = carpetas.Carpetas(CARPETAS, CACHE, BD.tabla("huellas_disco"), lectoras=lectoras.Lectoras(ESTADO / "lectoras.json"),
                              sueltos=SUELTOS)

app = Flask(__name__, static_folder=None)
http = requests.Session()
http.headers["X-API-Key"] = KOMGA_KEY
_cerrojo = threading.Lock()


# ------------------------------------------------------------------ Komga
def komga(ruta, **params):
    if CAR:
        return CAR.api(ruta, **params)
    r = http.get(f"{KOMGA}/api/v1/{ruta}", params=params, timeout=60)
    r.raise_for_status()
    d = r.json()
    if isinstance(d, dict) and "content" in d:      # lo que ya no está en disco sigue en la papelera de Komga
        d["content"] = [x for x in d["content"] if not x.get("deleted")]
    return d


_bibliotecas = {}


def biblioteca(lid):
    if lid not in _bibliotecas:
        _bibliotecas.update({b["id"]: b["name"] for b in komga("libraries")})
    return _bibliotecas.get(lid, "?")


EDAD_KOMGA = {7: "infantil", 12: "juvenil", 16: "adultos", 18: "+18"}


def resumen_serie(s):
    m, bm = s["metadata"], s.get("booksMetadata") or {}
    edad = m.get("ageRating")
    edad = EDAD_KOMGA.get(edad) or ("+18" if edad and edad >= 18 else "adultos" if edad and edad >= 16 else
                                    "juvenil" if edad and edad >= 12 else "infantil" if edad is not None else "")
    return {"id": s["id"], "titulo": titulo_bonito(m["title"]), "biblioteca": biblioteca(s["libraryId"]),
            "ruta": s["url"], "libros": s["booksCount"],
            "m": {"biblioteca": biblioteca(s["libraryId"]),
                  "generos": [g[:1].upper() + g[1:] for g in m.get("genres") or []], "edad": edad,   # Komga los guarda en minúscula
                  "etiquetas": [t[:1].upper() + t[1:] for t in m.get("tags") or []],
                  "guion": autores(bm.get("authors"), "writer"),
                  "dibujo": autores(bm.get("authors"), "penciller", "artist") or autores(bm.get("authors"), "inker"),
                  "editorial": m.get("publisher") or "", "total": m.get("totalBookCount"),
                  "estado": {"ENDED": "terminada", "ONGOING": "en curso", "ABANDONED": "abandonada",
                             "HIATUS": "en pausa"}.get(m.get("status"), "")}}


def titulo_bonito(t):
    """Los títulos que Komga saca del nombre del archivo (La_Oca_Loca…, la-rebelion-de-las-palabras) se
    enseñan legibles. Solo en la web: en Komga no cambia nada."""
    t = t or ""
    if "_" not in t and not ("-" in t and " " not in t.strip()):
        return t
    if " " not in t.strip().replace("_", " "):
        t = t.replace("-", " ")
    t = re.sub(r"\s+", " ", t.replace("_", " ")).strip()
    return t[:1].upper() + t[1:] if t == t.lower() else t


def autores(lista, *roles):
    vistos = []
    for a in lista or []:
        if a["role"] in roles and a["name"] not in vistos:
            vistos.append(a["name"])
    return vistos


def orden_natural(nombre):
    """Orden de lectura por nombre de archivo, como komga-aplanar.sh: «Saga 2» antes que «Saga 10»."""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", nombre.lower()) if x]


def libro(b):
    m = b["metadata"]
    return {"id": b["id"], "nombre": Path(b["url"]).name, "titulo": m["title"], "numero": m["number"],
            "bytes": b.get("sizeBytes") or 0, "tam": b.get("size", ""),
            "guion": autores(m.get("authors"), "writer"),
            "dibujo": autores(m.get("authors"), "penciller", "artist") or autores(m.get("authors"), "inker"),
            "fecha": m.get("releaseDate"), "sinopsis": m.get("summary") or "", "volumen": volumen(b["url"])}


def volumen(url):
    """Número de «Volumen N» en el nombre del archivo (o en la carpeta del tomo, si está aplanado)."""
    m = VOLUMEN.search(Path(url).name)
    return int(m.group(1)) if m else None


# ------------------------------------------------------------------ datos propios (comics.db)
def migrar_json():
    """Pasa a la base los .json de antes (una vez) y los borra."""
    def cargar(p):
        try:
            return json.loads(p.read_text())
        except (OSError, ValueError):
            return None

    for nombre, tabla in (("lotes.json", LOTES), ("marcas.json", MARCAS)):
        p = ESTADO / nombre
        d = cargar(p)
        if d is not None:
            tabla.poner_varias(d)
            p.unlink()
    p = ESTADO / "destinos.json"
    d = cargar(p)
    if d is not None:
        AJUSTES.put("destinos", d)
        p.unlink()
    p = ESTADO / "enviados.jsonl"
    if p.exists():
        lineas = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
        ENVIADOS.poner_varias({f"{e.get('serie')}/{e.get('fecha')}·{i}": e for i, e in enumerate(lineas)})
        p.unlink()


def leer_lotes():
    return LOTES.todo()


def leer_enviados(serie=None):
    filas = ENVIADOS.con_prefijo(serie + "/") if serie else sorted(ENVIADOS.todo().items())
    return [e for _, e in filas]


def leer_marcas():
    return MARCAS.todo()


def libros_de(sid):
    try:
        return komga(f"series/{sid}/books", unpaged="true")["content"]
    except Exception:
        traceback.print_exc()
        return []


def huellas(libros):
    return sorted({b["fileHash"] for b in libros if b.get("fileHash")})


def marcar(sid, enviada, como="manual"):
    h = huellas(libros_de(sid)) if enviada else []
    with _cerrojo:
        if enviada:
            MARCAS.put(sid, {"fecha": time.strftime("%Y-%m-%d %H:%M"), "como": como, "huellas": h})
        else:
            MARCAS.quitar(sid)
    return MARCAS.get(sid)


def leer_destinos():
    return AJUSTES.get("destinos", {})


def guardar_destinos(d):
    AJUSTES.put("destinos", d)


def apuntar_destino(d):
    """d pasa a ser el destino actual y queda el primero de la lista de usados."""
    with _cerrojo:
        todo = leer_destinos()
        mismo = lambda x: x["chat"] == d["chat"] and (x.get("tema") or None) == (d.get("tema") or None)
        todo["lista"] = [d] + [x for x in todo.get("lista", []) if not mismo(x)]
        todo["actual"] = d
        guardar_destinos(todo)


def apuntar_envio(e):
    h = {b["id"]: b.get("fileHash") for b in libros_de(e["serie"])}
    e = e | {"hashes": [h.get(i) for i in e["libros"]]}
    with _cerrojo:
        ENVIADOS.put(f"{e['serie']}/{e['fecha']}·{time.time():.3f}", e)


def guardar_lote(sid, v):
    h = {b["id"]: b.get("fileHash") for b in libros_de(sid)}
    v = v | {"excluidos_h": [h[i] for i in v["excluidos"] if h.get(i)]}
    LOTES.put(sid, v)
    return v


_enganche = {"ids": None, "cerrojo": threading.Lock()}


def reenganchar(ids):
    """ids: las series que tiene Komga ahora. Pasa marcas, selecciones e historial de envíos con IDs que ya
    no existen a la serie (y los libros) que tienen esos mismos archivos, y añade las huellas a lo que aún no
    las tenga. Solo hace algo si la lista de series ha cambiado desde la última vez."""
    ids = frozenset(ids)
    with _enganche["cerrojo"]:
        if ids == _enganche["ids"]:
            return
        # sin los de series borradas: tienen el mismo hash que los que se movieron a otra carpeta
        todos = [b for b in komga("books", unpaged="true")["content"] if b["seriesId"] in ids]
        por_hash = {b["fileHash"]: b for b in todos if b.get("fileHash")}
        por_id = {b["id"]: b for b in todos}
        de_serie = {}
        for b in todos:
            de_serie.setdefault(b["seriesId"], []).append(b)

        def destino(hs):
            cuenta = {}
            for x in hs:
                if x in por_hash:
                    sid = por_hash[x]["seriesId"]
                    cuenta[sid] = cuenta.get(sid, 0) + 1
            return max(cuenta, key=cuenta.get) if cuenta else None

        with _cerrojo:
            for sid, v in list(MARCAS.todo().items()):
                if sid in ids:
                    if not v.get("huellas") and de_serie.get(sid):
                        MARCAS.put(sid, v | {"huellas": huellas(de_serie[sid])})
                    continue
                n = destino(v.get("huellas") or [])
                if n:
                    if n not in MARCAS:
                        MARCAS.put(n, v | {"huellas": huellas(de_serie[n])})
                    MARCAS.quitar(sid)
                    print(f"marca: {sid} -> {n}", flush=True)
            for sid, v in list(LOTES.todo().items()):
                h = v.get("excluidos_h")
                if h is None:
                    h = [por_id[i]["fileHash"] for i in v.get("excluidos", []) if por_id.get(i, {}).get("fileHash")]
                n = sid if sid in ids else destino(h + huellas(de_serie.get(sid, [])))
                if not n:
                    continue
                v = v | {"excluidos": [por_hash[x]["id"] for x in h if x in por_hash] or v.get("excluidos", []),
                         "excluidos_h": h}
                if n != sid:
                    LOTES.quitar(sid)
                    print(f"selección: {sid} -> {n}", flush=True)
                if n == sid or n not in LOTES:
                    LOTES.put(n, v)
            for k, e in ENVIADOS.todo().items():
                hs = e.get("hashes") or [por_id.get(i, {}).get("fileHash") for i in e.get("libros", [])]
                libros = [por_hash[x]["id"] if x in por_hash else i for i, x in zip(e.get("libros", []), hs)]
                n = e["serie"] if e["serie"] in ids else destino(hs)
                nuevo = e | {"hashes": hs, "libros": libros, "serie": n or e["serie"]}
                if nuevo == e:
                    continue
                k2 = f"{nuevo['serie']}/{k.split('/', 1)[1]}"
                if k2 != k:
                    ENVIADOS.quitar(k)
                    print(f"envío: {k} -> {k2}", flush=True)
                ENVIADOS.put(k2, nuevo)
        _enganche["ids"] = ids


def reenganchar_ahora():
    try:
        reenganchar(s["id"] for s in komga("series", unpaged="true")["content"])
    except requests.RequestException as e:
        print(f"Komga no responde ({KOMGA}): {e}", flush=True)
    except OSError as e:
        print(f"carpetas: {e}", flush=True)
    except Exception:
        traceback.print_exc()


# ------------------------------------------------------------------ Telegram (hilo con su propio bucle)
class Telegram:
    def __init__(self):
        self.bucle = asyncio.new_event_loop()
        self.cliente = None
        self.chat = None
        self.tema = None          # (id, título) del tema del grupo, o None para el General
        self.error = None
        self.listo = threading.Event()
        threading.Thread(target=self._correr, daemon=True, name="telegram").start()
        self.listo.wait(30)

    def _correr(self):
        asyncio.set_event_loop(self.bucle)
        self.bucle.run_until_complete(self._conectar())
        self.listo.set()
        self.bucle.run_forever()

    async def _conectar(self):
        try:
            from telethon import TelegramClient
            if not (TG_API_ID and TG_API_HASH):
                raise RuntimeError("faltan TG_API_ID y TG_API_HASH: abre /configurar")
            if self.cliente:
                # al reconectar: fuera el cliente de antes, que si no sigue escribiendo en telegram.session
                # (SQLite) a la vez que el nuevo y salta «database is locked»
                viejo, self.cliente = self.cliente, None
                try:
                    await viejo.disconnect()
                except Exception:       # noqa: BLE001
                    pass
                viejo.session.close()
            self.cliente = TelegramClient(SESION, TG_API_ID, TG_API_HASH)
            await self.cliente.connect()
            if not await self.cliente.is_user_authorized():
                raise RuntimeError("no has entrado en tu cuenta de Telegram: abre /configurar")
            await self.cliente.get_dialogs()          # llena la caché de entidades para usar el id del grupo
            actual = leer_destinos().get("actual")
            if actual:                                # el elegido en la web manda sobre el .env
                await self._usar(actual["chat"], actual.get("tema"))
            elif TG_CHAT:
                self.chat = await self.cliente.get_entity(int(TG_CHAT) if re.fullmatch(r"-?\d+", TG_CHAT) else TG_CHAT)
                self.tema = await self._buscar_tema() if TG_TEMA else None
                apuntar_destino(self.destino())
            # sin destino la sesión vale igual (Recibir); Enviar pide elegir grupo en la web
            self.error = None
        except Exception as e:
            self.error = str(e)

    async def _buscar_tema(self):
        from telethon.tl.functions.messages import GetForumTopicsRequest
        r = await self.cliente(GetForumTopicsRequest(peer=self.chat, offset_date=None, offset_id=0, offset_topic=0, limit=100))
        temas = {t.id: t.title for t in r.topics if hasattr(t, "title")}
        for tid, titulo in temas.items():
            if TG_TEMA == str(tid) or TG_TEMA.casefold() == titulo.casefold():
                return tid, titulo
        raise RuntimeError(f"no hay un tema «{TG_TEMA}» en el grupo; hay: " + ", ".join(f"{t} ({i})" for i, t in temas.items()))

    async def _usar(self, chat, tema):
        from telethon.tl.functions.messages import GetForumTopicsRequest
        ent = await self.cliente.get_entity(int(chat))
        t = None
        if tema:
            r = await self.cliente(GetForumTopicsRequest(peer=ent, offset_date=None, offset_id=0, offset_topic=0, limit=100))
            temas = {x.id: x.title for x in r.topics if hasattr(x, "title")}
            if int(tema) not in temas:
                raise RuntimeError(f"el tema {tema} ya no está en «{getattr(ent, 'title', chat)}»")
            t = (int(tema), temas[int(tema)])
        self.chat, self.tema = ent, t

    def usar(self, chat, tema):
        """Cambia el destino de los envíos nuevos (los que ya están en cola siguen yendo a donde iban)."""
        self.ejecutar(self._usar(chat, tema), 120)
        self.error = None
        d = self.destino()
        apuntar_destino(d)
        return d

    def destino(self):
        from telethon.utils import get_peer_id
        nombre = getattr(self.chat, "title", None) or getattr(self.chat, "first_name", "")
        return {"chat": get_peer_id(self.chat), "tema": self.tema[0] if self.tema else None,
                "nombre": nombre + (f" › {self.tema[1]}" if self.tema else "")}

    @property
    def responder(self):
        """reply_to para publicar en el tema (el General, id 1, no lo necesita)."""
        return self.tema[0] if self.tema and self.tema[0] != 1 else None

    def ejecutar(self, coro, timeout=None, trabajo=None):
        """Con trabajo, la tarea queda en él para poder pararla desde la web (parar_trabajo)."""
        fut = asyncio.run_coroutine_threadsafe(coro, self.bucle)
        if trabajo is None:
            return fut.result(timeout)
        trabajo["_tarea"] = fut
        if trabajo.get("parar"):
            fut.cancel()
        try:
            return fut.result(timeout)
        finally:
            trabajo.pop("_tarea", None)

    def reconectar(self):
        self.ejecutar(self._conectar(), 120)

    def estado(self):
        """ok: se puede enviar (conectado y con destino); conectado: la sesión funciona (basta para Recibir)."""
        conectado = bool(self.cliente and self.listo.is_set() and not self.error)
        if not conectado or not self.chat:
            return {"ok": False, "conectado": conectado,
                    "error": self.error or ("falta elegir a qué grupo se envía" if conectado else "conectando…")}
        d = self.destino()
        return {"ok": True, "conectado": True, "chat": d["nombre"], "destino": d}


tg = None


# ------------------------------------------------------------------ envíos (uno detrás de otro)
trabajos = {}            # id -> estado visible en la web
cola = queue.Queue()
PENDIENTES = pendientes.Pendientes(ESTADO / "envios_pendientes.json", ("en cola", "enviando"))


class Parado(Exception):
    """Envío o descarga parado desde la web."""


def parar_trabajo(t):
    """Marca el trabajo y corta lo que esté subiendo o bajando en ese momento."""
    t["parar"] = True
    t["fase_antes"], t["fase"] = t.get("fase"), "parando…"
    fut = t.get("_tarea")
    if fut:
        fut.cancel()


def comprobar(t):
    if t.get("parar"):
        raise Parado()


def en_disco(url_komga):
    """Ruta del archivo en este equipo si Komga lo tiene en una carpeta montada aquí (KOMGA_RUTAS)."""
    for dentro, fuera in RUTAS:
        if url_komga.startswith(dentro.rstrip("/") + "/"):
            p = Path(fuera) / url_komga[len(dentro.rstrip("/")) + 1:]
            if p.is_file():
                return p
    return None


def descargar(url, destino, al_avanzar=None):
    with http.get(url, stream=True, timeout=(15, 300)) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length") or 0)
        hecho = 0
        tmp = destino.with_name(destino.name + ".part")
        with open(tmp, "wb") as f:
            for trozo in r.iter_content(1 << 20):
                f.write(trozo)
                hecho += len(trozo)
                if al_avanzar:
                    al_avanzar(hecho, total)
        tmp.replace(destino)


def foto(url):
    """JPEG a tamaño de Telegram."""
    r = http.get(url, timeout=120)
    r.raise_for_status()
    return foto_de(r.content)


def foto_de(datos):
    if not datos:
        raise RuntimeError("no se ha podido sacar la imagen (¿falta 7z, unrar o pdftoppm?)")
    from PIL import Image
    img = Image.open(io.BytesIO(datos)).convert("RGB")
    img.thumbnail((2560, 2560))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    out.name = "portada.jpg"
    out.seek(0)
    return out


def primera_pagina(libro_id):
    if CAR:
        return foto_de(CAR.pagina1(libro_id))
    return foto(f"{KOMGA}/api/v1/books/{libro_id}/pages/1?convert=jpeg")


def portada_serie(sid):
    if CAR:
        return foto_de(CAR.portada_serie(sid))
    return foto(f"{KOMGA}/api/v1/series/{sid}/thumbnail")


def ya_mandado(t):
    """Cuenta un mensaje del envío: True si ya se mandó antes de que la web se cerrara (se retoma sin repetirlo)."""
    t["_n"] = t.get("_n", 0) + 1
    return t["_n"] <= t.get("mandados", 0)


def mandar(t, archivo, pie=None, **kw):
    """Al destino que tenía la web cuando el envío se puso en cola. Lo apunta (t["mandados"]) para retomarlo."""
    comprobar(t)
    try:
        r = tg.ejecutar(tg.cliente.send_file(t["chat"], archivo, caption=pie or None, reply_to=t["responder"], **kw),
                        3600, trabajo=t)
    except concurrent.futures.CancelledError:
        if t.get("parar"):
            raise Parado() from None
        raise
    t["mandados"] = t["_n"]
    PENDIENTES.guardar(trabajos)
    return r


def preparar(b, carpeta, al_avanzar):
    """Ruta del archivo: la del disco si está aquí; si no, se descarga de Komga."""
    if CAR:
        return CAR.ruta_libro(b["id"])
    local = en_disco(komga(f"books/{b['id']}")["url"])   # la ruta la da Komga, no la web
    if local:
        return local
    destino = carpeta / b["nombre"]
    descargar(f"{KOMGA}/api/v1/books/{b['id']}/file", destino, al_avanzar)
    return destino


def enviar(t):
    carpeta = CACHE / t["id"]
    carpeta.mkdir(parents=True, exist_ok=True)
    total = sum(len(g["libros"]) for g in t["grupos"])
    hechos = 0
    t["_n"] = 0
    try:
        if t["con_foto"] and not ya_mandado(t):
            t["fase"] = "foto de la serie con el pie"
            img = portada_serie(t["serie"]) if t["foto"] == "serie" \
                else primera_pagina(t["grupos"][0]["libros"][0]["id"])
            mandar(t, img, t["pie"])
        primero = True
        for g in t["grupos"]:
            if g.get("titulo") and not ya_mandado(t):
                t["fase"] = f"foto de «{g['titulo']}»"
                mandar(t, primera_pagina(g["libros"][0]["id"]), g["titulo"])
            for i in range(0, len(g["libros"]), ALBUM):
                if ya_mandado(t):          # este álbum ya salió antes de cerrarse la web
                    hechos += len(g["libros"][i:i + ALBUM])
                    continue
                if not primero and PAUSA:
                    t["fase"] = f"pausa de {PAUSA} s"
                    fin = time.time() + PAUSA
                    while time.time() < fin and not t.get("parar"):
                        time.sleep(0.5)
                primero = False
                paquete = g["libros"][i:i + ALBUM]
                rutas = []
                for b in paquete:
                    comprobar(t)
                    t["fase"] = f"preparando {hechos + len(rutas) + 1}/{total}: {b['nombre']}"
                    rutas.append(str(preparar(b, carpeta, None)))

                def subida(hecho, tot, base=hechos, n=len(rutas)):
                    # un archivo suelto avisa en bytes; un álbum, en archivos: se pasa todo a archivos
                    h = hecho / tot * n if tot else 0
                    t["progreso"] = (base + h) / total
                    if not t.get("parar"):
                        t["fase"] = f"subiendo {min(total, base + int(h) + 1)}/{total}"

                mandar(t, rutas[0] if len(rutas) == 1 else rutas, force_document=True, progress_callback=subida)
                hechos += len(rutas)
                for r in rutas:
                    if Path(r).parent == carpeta:          # solo las descargas; los del disco no se tocan
                        Path(r).unlink(missing_ok=True)
        t["progreso"], t["fase"], t["estado"] = 1, "enviado", "ok"
        apuntar_envio({"fecha": time.strftime("%Y-%m-%d %H:%M"), "serie": t["serie"], "titulo": t["titulo"],
                       "destino": t["destino"],
                       "libros": [b["id"] for g in t["grupos"] for b in g["libros"]]})
        marcar(t["serie"], True, "envio")
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)


def trabajador():
    while True:
        t = cola.get()
        if t.get("parar"):                       # parado mientras esperaba en la cola
            t["estado"], t["fase"] = "parado", "parado antes de empezar"
            PENDIENTES.guardar(trabajos)
            continue
        if t.get("retomado"):                    # de antes de cerrarse la web: que Telegram haya conectado
            pendientes.esperar(lambda: tg.estado()["conectado"])
        t["estado"], t["inicio"] = "enviando", time.time()
        PENDIENTES.guardar(trabajos)
        try:
            enviar(t)
        except Parado:
            t["estado"], t["fase"] = "parado", "parado por ti" + (f" (iba por: {t['fase_antes']})" if t.get("fase_antes") else "")
        except Exception as e:
            t["estado"], t["fase"] = "error", f"{type(e).__name__}: {e}"
            traceback.print_exc()
        t["fin"] = time.time()
        PENDIENTES.guardar(trabajos)


# ------------------------------------------------------------------ web
@app.get("/api/hola")
def hola():
    """Para abrir.py: dice que la web está en marcha (sin contraseña, no enseña nada)."""
    return jsonify({"app": "comics-telegram"})


@app.before_request
def apuntar_uso():
    if request.path != "/api/hola":        # /api/hola es el latido de la app de Android, no alguien usándola
        _uso["ultimo"] = time.time()


@app.before_request
def autenticar():
    if request.path == "/api/hola":
        return None
    if not (USUARIO and CLAVE):        # solo pasa con SOLO_LOCAL: el login es de tinyauth
        return None
    cab = request.headers.get("Authorization", "")
    if cab.startswith("Basic "):
        try:
            u, _, c = base64.b64decode(cab[6:]).decode().partition(":")
            if hmac.compare_digest(u, USUARIO) and hmac.compare_digest(c, CLAVE):
                return None
        except ValueError:
            pass
    return Response("Acceso restringido", 401, {"WWW-Authenticate": 'Basic realm="comics"'})


@app.errorhandler(requests.HTTPError)
def error_komga(e):
    return jsonify({"error": f"Komga: {e}"}), 502


@app.get("/")
def portada():
    if "enviar" not in MODOS:
        return redirect("/recibir")
    return send_from_directory(AQUI / "static", "index.html")


@app.before_request
def sin_configurar():
    if not MODO_CONFIG or request.path.startswith(("/configurar", "/api/configurar", "/static/", "/api/hola")):
        return None
    if request.path.startswith("/api/"):
        return jsonify({"error": "falta configurar la app: abre /configurar"}), 503
    return redirect("/configurar")


@app.before_request
def solo_modos():
    if request.path == "/recibir" and "recibir" not in MODOS:
        return redirect("/")


@app.get("/galeria")
def galeria():
    return send_from_directory(AQUI / "static", "galeria.html")


@app.get("/cola")
def pagina_cola():
    return send_from_directory(AQUI / "static", "cola.html")


@app.get("/static/<path:f>")
def estaticos(f):
    return send_from_directory(AQUI / "static", f)


@app.get("/api/estado")
def estado():
    return jsonify({"telegram": tg.estado(), "max_pie": MAX_PIE, "pausa": PAUSA, "album": ALBUM,
                    "komga": "" if CAR else KOMGA_WEB, "biblioteca": "carpetas" if CAR else "komga",
                    "modos": sorted(MODOS)})


@app.post("/api/reconectar")
def reconectar():
    tg.reconectar()
    return jsonify(tg.estado())


@app.get("/api/series")
def series():
    q = request.args.get("q", "").strip()
    params = {"unpaged": "true", "sort": "metadata.titleSort,asc"}
    if q:
        params["search"] = q
    lista = komga("series", **params)["content"]
    if not q:
        try:
            reenganchar(s["id"] for s in lista)
        except Exception:
            traceback.print_exc()
    marcas = leer_marcas()
    return jsonify([resumen_serie(s) | {"enviada": (marcas.get(s["id"]) or {}).get("fecha")} for s in lista])


@app.get("/api/series/<sid>")
def serie(sid):
    s = komga(f"series/{sid}")
    crudos = komga(f"series/{sid}/books", unpaged="true")["content"]
    libros = sorted((libro(b) for b in crudos),
                    key=lambda b: orden_natural(b["nombre"]))     # el número de Komga a veces está mal (Saga 1-3)
    if any(b["volumen"] is not None for b in libros):       # «Volumen 1»… «Volumen 5», «Tomo 6»: la misma cuenta
        for b in libros:
            if b["volumen"] is None and (t := TOMO.search(b["nombre"])):
                b["volumen"] = int(t.group(1))
    bm = s.get("booksMetadata") or {}
    # Un one-shot guarda la sinopsis en su libro; una serie sin la suya enseña la de sus libros.
    m = crudos[0]["metadata"] if s.get("oneshot") and crudos else s["metadata"]
    if not CAR:      # Komga tarda en rehacer el resumen de la serie tras un cambio: se saca de sus libros
        ms = [b["metadata"] for b in crudos]
        bm = {**bm, "authors": [a for x in ms for a in x.get("authors") or []],
              "releaseDate": min((x["releaseDate"] for x in ms if x.get("releaseDate")), default=None)}
        s = {**s, "booksMetadata": bm}
    return jsonify({**resumen_serie(s), "sinopsis": m.get("summary") or bm.get("summary") or "",
                    "sinopsis_bloqueada": m.get("summaryLock", False),
                    "guion": autores(bm.get("authors"), "writer"),
                    "dibujo": autores(bm.get("authors"), "penciller", "artist") or autores(bm.get("authors"), "inker"),
                    "fecha": bm.get("releaseDate"), "libros_lista": libros,
                    "config": LOTES.get(sid, {}), "enviados": leer_enviados(sid),
                    "marca": leer_marcas().get(sid)})


@app.put("/api/series/<sid>/marca")
def cambiar_marca(sid):
    return jsonify({"marca": marcar(sid, bool(request.get_json(force=True).get("enviada")))})


@app.put("/api/series/<sid>/config")
def guardar_config(sid):
    p = request.get_json(force=True)
    v = {"titulo": p.get("titulo", ""), "excluidos": list(p.get("excluidos", []))}
    return jsonify(guardar_lote(sid, v))


@app.post("/api/series/<sid>/sinopsis")
def guardar_sinopsis(sid):
    """Corrige la sinopsis en Komga y la bloquea para que un escaneo no la vuelva a cambiar."""
    texto = request.get_json(force=True).get("texto", "").strip()
    if CAR:
        CAR.poner_sinopsis(sid, texto)
        return jsonify({"ok": True})
    ruta = f"series/{sid}"
    if komga(ruta).get("oneshot"):        # la de un one-shot va en su libro, que es la que enseña Komga
        ruta = "books/" + komga(f"series/{sid}/books", unpaged="true")["content"][0]["id"]
    r = http.patch(f"{KOMGA}/api/v1/{ruta}/metadata", json={"summary": texto, "summaryLock": True}, timeout=30)
    r.raise_for_status()
    return jsonify({"ok": True})


def fecha_iso(t):
    """«1987», «1987-03», «1987-03-15» o «15/03/1987» -> «1987-03-15» (lo que falte, 01); None si está vacía."""
    t = (t or "").strip()
    if not t:
        return None
    m = re.fullmatch(r"(\d{4})(?:[-/](\d{1,2})(?:[-/](\d{1,2}))?)?", t)
    partes = m.groups() if m else None
    if not m:
        m = re.fullmatch(r"(?:(\d{1,2})[-/])?(\d{1,2})[-/](\d{4})", t)
        partes = m.groups()[::-1] if m else None
    try:
        return datetime.date(*(int(x or 1) for x in partes)).isoformat()
    except (TypeError, ValueError):
        raise ValueError(f"fecha no válida: «{t}» (vale 1987, 1987-03 o 1987-03-15)") from None


def repartir_autores(libros, roles, nuevos):
    """Autores nuevos de cada libro (id -> lista completa) al cambiar en la serie los de `roles` por `nuevos`.
    Si todos los libros llevan los mismos, se ponen los nuevos tal cual. Si cada uno lleva los suyos, solo se
    toca la diferencia: el que se quita desaparece de donde estaba y ahí entra el que lo sustituye (o en
    todos, si no se quita ninguno). Los demás roles (color, rotulación…) no se tocan."""
    de = {b["id"]: autores(b["metadata"].get("authors"), *roles) for b in libros}
    distintos = {tuple(sorted(v)) for v in de.values() if v}
    antes = {n for v in de.values() for n in v}
    quitados, puestos = antes - set(nuevos), [n for n in nuevos if n not in antes]
    out = {}
    for b in libros:
        suyos = de[b["id"]]
        if len(distintos) <= 1:
            quedan = nuevos
        else:
            quedan = [n for n in suyos if n not in quitados]
            if not suyos or not quitados or quitados & set(suyos):
                quedan = quedan + puestos
        if quedan == suyos:
            continue
        actuales = b["metadata"].get("authors") or []
        lista = [a for a in actuales if a["role"] not in roles]
        for n in quedan:
            lista += [a for a in actuales if a["role"] in roles and a["name"] == n] or [{"name": n, "role": roles[0]}]
        out[b["id"]] = [{"name": a["name"], "role": a["role"]} for a in lista]
    return out


def datos_a_komga(sid, c):
    """Título y editorial van a la serie; autores y fecha, a los libros (es donde los guarda Komga). Todo queda
    bloqueado para que un escaneo no lo pise."""
    s = komga(f"series/{sid}")
    libros = sorted(komga(f"series/{sid}/books", unpaged="true")["content"],
                    key=lambda b: orden_natural(Path(b["url"]).name))
    de_serie, de_libro = {}, {b["id"]: {} for b in libros}
    if "titulo" in c:
        de_serie.update(title=c["titulo"], titleLock=True)
        if not s["metadata"].get("titleSortLock"):
            de_serie["titleSort"] = c["titulo"]
        if s.get("oneshot") and libros:
            de_libro[libros[0]["id"]].update(title=c["titulo"], titleLock=True)
    if "editorial" in c:
        de_serie.update(publisher=c["editorial"], publisherLock=True)
    for campo, roles in (("guion", ("writer",)), ("dibujo", ("penciller", "artist"))):
        if campo in c:
            for bid, lista in repartir_autores(libros, roles, c[campo]).items():
                de_libro[bid].update(authors=lista, authorsLock=True)
                next(b for b in libros if b["id"] == bid)["metadata"]["authors"] = lista   # para el campo siguiente
    aviso = ""
    if "fecha" in c and libros:
        # La de la serie es la más antigua de sus libros: se cambia en ese libro, o en el primero si no hay ninguna
        con = [b for b in libros if b["metadata"].get("releaseDate")]
        b = min(con, key=lambda b: b["metadata"]["releaseDate"]) if con else libros[0]
        de_libro[b["id"]].update(releaseDate=c["fecha"], releaseDateLock=True)
        otras = [x["metadata"]["releaseDate"] for x in con if x is not b]
        if otras and (not c["fecha"] or min(otras) < c["fecha"]):
            aviso = f"La fecha se ha cambiado en «{Path(b['url']).name}», pero otro libro lleva {min(otras)}, que es más antigua."
    for ruta, d in [(f"series/{sid}", de_serie)] + [(f"books/{k}", v) for k, v in de_libro.items()]:
        if d:
            http.patch(f"{KOMGA}/api/v1/{ruta}/metadata", json=d, timeout=30).raise_for_status()
    return aviso


@app.post("/api/series/<sid>/campos")
def guardar_campos(sid):
    """Corrige título, guion, dibujo, editorial y fecha en Komga (o en la carpeta). Solo toca los campos que vengan."""
    p = request.get_json(force=True)
    c = {k: str(p[k] or "").strip() for k in ("titulo", "editorial") if k in p}
    c |= {k: list(dict.fromkeys(n.strip() for n in p[k] or [] if n.strip())) for k in ("guion", "dibujo") if k in p}
    if "titulo" in c and not c["titulo"]:
        return jsonify({"error": "el título no puede quedar vacío"}), 400
    try:
        if "fecha" in p:
            c["fecha"] = fecha_iso(p["fecha"])
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if CAR:
        CAR.poner_campos(sid, c)
        return jsonify({"ok": True, "aviso": ""})
    try:
        aviso = datos_a_komga(sid, c)
    except requests.RequestException as e:
        return jsonify({"error": f"Komga: {e}"}), 502
    return jsonify({"ok": True, "aviso": aviso})


def _metadatos():
    """scripts/metadatos.py (en la app de Android va junto a los demás módulos)."""
    scripts = AQUI.parent / "scripts"
    if scripts.is_dir() and str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    import metadatos
    return metadatos


@app.get("/api/series/<sid>/candidatos")
def candidatos_serie(sid):
    """Datos y portadas de Open Library, Google Books, AniList y ComicVine, para elegir a mano."""
    q = (request.args.get("q") or "").strip() or komga(f"series/{sid}")["metadata"]["title"]
    try:
        return jsonify({"q": q, "candidatos": _metadatos().candidatos(q, request.args.get("pistas", ""))[:24],
                        "google_books": bool(os.environ.get("GOOGLE_BOOKS_API_KEY"))})
    except Exception as e:      # noqa: BLE001
        return jsonify({"error": f"no se ha podido buscar: {e}"}), 502


@app.post("/api/series/<sid>/datos")
def poner_datos(sid):
    """Lo elegido de un candidato: portada (URL) y datos {guion, dibujo, editorial, anyo, sinopsis}."""
    d = request.get_json(force=True) or {}
    hecho = []
    if d.get("portada"):
        try:
            jpeg = _metadatos().bajar_imagen(d["portada"])
        except Exception as e:      # noqa: BLE001
            return jsonify({"error": f"no se ha podido bajar la portada: {e}"}), 400
        if CAR:
            CAR.poner_portada(sid, jpeg)
        else:
            http.post(f"{KOMGA}/api/v1/series/{sid}/thumbnails", params={"selected": "true"},
                      files={"file": ("portada.jpg", jpeg, "image/jpeg")}, timeout=60).raise_for_status()
        hecho.append("portada")
    datos = {k: v for k, v in (d.get("datos") or {}).items() if v not in (None, "", [])}
    if datos:
        if CAR:
            CAR.poner_datos(sid, datos)
        else:
            m = {"summary": datos.get("sinopsis"), "summaryLock": True if datos.get("sinopsis") else None,
                 "publisher": datos.get("editorial")}
            m = {k: v for k, v in m.items() if v is not None}
            if m:
                http.patch(f"{KOMGA}/api/v1/series/{sid}/metadata", json=m, timeout=30).raise_for_status()
            autores_l = [{"name": n, "role": "writer"} for n in datos.get("guion") or []] + \
                        [{"name": n, "role": "penciller"} for n in datos.get("dibujo") or []]
            libros = sorted(komga(f"series/{sid}/books", unpaged="true")["content"], key=lambda b: orden_natural(Path(b["url"]).name))
            for i, b in enumerate(libros):
                cb = {"authors": autores_l} if autores_l else {}
                if i == 0 and str(datos.get("anyo") or "").isdigit():
                    cb["releaseDate"] = f"{datos['anyo']}-01-01"
                if cb:
                    http.patch(f"{KOMGA}/api/v1/books/{b['id']}/metadata", json=cb, timeout=30).raise_for_status()
        hecho.append("datos")
    return jsonify({"ok": True, "hecho": hecho})


@app.get("/api/portada/<tipo>/<kid>")
def miniatura(tipo, kid):
    if CAR:
        datos = CAR.portada_serie(kid) if tipo == "serie" else CAR.pagina1(kid)
        if not datos:
            abort(404)
        from PIL import Image
        img = Image.open(io.BytesIO(datos)).convert("RGB")
        img.thumbnail((600, 900))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=85)
        return Response(out.getvalue(), 200, {"Content-Type": "image/jpeg", "Cache-Control": "max-age=3600"})
    ruta = f"series/{kid}/thumbnail" if tipo == "serie" else f"books/{kid}/thumbnail"
    r = http.get(f"{KOMGA}/api/v1/{ruta}", timeout=60)
    return Response(r.content, r.status_code, {"Content-Type": r.headers.get("Content-Type", "image/jpeg"),
                                               "Cache-Control": "max-age=86400"})


@app.post("/api/enviar")
def nuevo_envio():
    p = request.get_json(force=True)
    if not tg.estado()["ok"]:
        return jsonify({"error": "Telegram no está listo: " + tg.estado()["error"]}), 409
    pie = (p.get("pie") or "").strip()
    if len(pie) > MAX_PIE:
        return jsonify({"error": f"el pie tiene {len(pie)} caracteres; Telegram admite {MAX_PIE}"}), 400
    grupos = [{"titulo": (g.get("titulo") or "").strip()[:200],
               "libros": [{"id": b["id"], "nombre": b["nombre"]} for b in g.get("libros", [])]}
              for g in p.get("grupos", []) if g.get("libros")]
    if not grupos:
        return jsonify({"error": "no hay libros"}), 400
    t = {"id": uuid.uuid4().hex[:10], "serie": p["serie"], "titulo": p.get("titulo", ""), "pie": pie,
         "foto": p.get("foto", "serie"), "con_foto": p.get("con_foto", True), "grupos": grupos,
         "chat": tg.chat, "responder": tg.responder, "destino": tg.destino()["nombre"],
         "estado": "en cola", "fase": "esperando", "progreso": 0, "creado": time.time()}
    trabajos[t["id"]] = t
    cola.put(t)
    PENDIENTES.guardar(trabajos)
    return jsonify({"id": t["id"]})


@app.post("/api/trabajos/<tid>/parar")
def parar_envio(tid):
    t = trabajos.get(tid)
    if not t:
        return jsonify({"error": "ese envío ya no está"}), 404
    if t["estado"] in ("en cola", "enviando"):
        parar_trabajo(t)
        PENDIENTES.guardar(trabajos)
    return jsonify({"ok": True})


@app.get("/api/destinos")
def ver_destinos():
    d = leer_destinos()
    return jsonify({"actual": tg.destino() if tg.chat else d.get("actual"), "lista": d.get("lista", [])})


@app.put("/api/destinos/actual")
def cambiar_destino():
    p = request.get_json(force=True) or {}
    try:
        actual = tg.usar(int(p["chat"]), int(p["tema"]) if p.get("tema") else None)
    except Exception as e:
        return jsonify({"error": f"no se puede enviar ahí: {e}"}), 400
    return jsonify({"actual": actual, "lista": leer_destinos().get("lista", [])})


@app.delete("/api/destinos")
def quitar_destino():
    """Quita uno de la lista de usados (no el actual)."""
    chat, tema = int(request.args["chat"]), int(request.args.get("tema") or 0) or None
    with _cerrojo:
        todo = leer_destinos()
        todo["lista"] = [x for x in todo.get("lista", []) if not (x["chat"] == chat and (x.get("tema") or None) == tema)]
        guardar_destinos(todo)
    return jsonify({"lista": todo["lista"]})


@app.get("/api/trabajos")
def ver_trabajos():
    vistos = sorted(trabajos.values(), key=lambda t: t["creado"], reverse=True)[:20]
    return jsonify([{k: t[k] for k in ("id", "serie", "titulo", "estado", "fase", "progreso", "destino")}
                    | {"n": sum(len(g["libros"]) for g in t["grupos"]), "volumenes": sum(1 for g in t["grupos"] if g["titulo"])}
                    for t in vistos])


# ------------------------------------------------------------------ recibir (otra página, misma sesión)
def bibliotecas_locales():
    """Bibliotecas de Komga cuya carpeta está en este disco (KOMGA_RUTAS), o las de CARPETAS."""
    if CAR:
        return CAR.bibliotecas()
    out = []
    for b in komga("libraries"):
        for dentro, fuera in RUTAS:
            if b["root"].rstrip("/") == dentro.rstrip("/") and Path(fuera).is_dir():
                out.append({"id": b["id"], "nombre": b["name"], "carpeta": fuera})
    return out


def escanear_biblioteca(lid):
    if CAR:
        CAR.olvidar()
        _titulos["hora"] = 0
        return
    http.post(f"{KOMGA}/api/v1/libraries/{lid}/scan", timeout=60).raise_for_status()


_titulos = {"hora": 0, "titulos": set()}


def titulos_komga():
    """Títulos de las series de Komga, normalizados, para avisar de lo que ya está (caché de 10 minutos)."""
    import unicodedata
    if time.time() - _titulos["hora"] > 600:
        def norma(s):
            s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
            return " ".join(re.findall(r"[a-z0-9]+", s))
        try:
            _titulos["titulos"] = {norma(s["metadata"]["title"]) for s in komga("series", unpaged="true")["content"]}
            _titulos["hora"] = time.time()
        except Exception:
            traceback.print_exc()
    return _titulos["titulos"]


def aplicar_en_komga(destino, info):
    """Espera a que Komga tenga la serie de esa carpeta y le pone la ficha de datos: solo rellena lo vacío y
    no toca campos bloqueados. info = {"datos", "guion", "dibujo", "sinopsis"}. Sin Komga, a la ficha de la carpeta."""
    if CAR:
        return CAR.aplicar(destino, info)
    ruta = None
    for dentro, fuera in RUTAS:
        fuera = fuera.rstrip("/")
        if destino.startswith(fuera + "/"):
            ruta = dentro.rstrip("/") + destino[len(fuera):]
    if not ruta:
        return "no sé dónde ve Komga esa carpeta"
    s = None
    for _ in range(40):
        time.sleep(15)
        s = next((x for x in komga("series", search=Path(destino).stem, unpaged="true")["content"]
                  if x["url"].rstrip("/") == ruta and x["booksCount"]), None)
        if s:
            break
    if not s:
        return "Komga aún no tiene la serie: no le he puesto los datos"
    m, d, c = s["metadata"], info.get("datos") or {}, {}
    if d.get("generos") and not m.get("genresLock") and not m.get("genres"):
        c["genres"] = d["generos"]
    tags = [x for x in (d.get("tipo"), d.get("formato"), (d.get("edad") or "").capitalize()) if x and x not in ("Otro", "Serie")]
    if tags and not m.get("tagsLock") and not m.get("tags"):
        c["tags"] = tags
    if d.get("edad_komga") is not None and not m.get("ageRatingLock") and m.get("ageRating") is None:
        c["ageRating"] = d["edad_komga"]
    st = {"terminada": "ENDED", "en curso": "ONGOING", "abandonada": "ABANDONED"}.get(d.get("estado"))
    if st and not m.get("statusLock") and m.get("status") != st:
        c["status"] = st
    total = d.get("tomos") if d.get("unidad") == "capítulos" else d.get("numeros") or d.get("tomos")
    if total and d.get("formato") != "Antología" and total >= s["booksCount"] and not m.get("totalBookCountLock"):
        c["totalBookCount"] = total
    if d.get("enlaces") and not m.get("linksLock") and not m.get("links"):
        c["links"] = d["enlaces"]
    if d.get("editorial") and not m.get("publisherLock") and not m.get("publisher"):
        c["publisher"] = d["editorial"]
    if info.get("sinopsis") and not m.get("summaryLock") and not m.get("summary"):
        c["summary"] = info["sinopsis"]
    if c:
        http.patch(f"{KOMGA}/api/v1/series/{s['id']}/metadata", json=c, timeout=60).raise_for_status()
    autores_l = [{"name": n, "role": "writer"} for n in info.get("guion") or []] + \
                [{"name": n, "role": "penciller"} for n in info.get("dibujo") or []]
    fecha = info.get("fecha") or ""
    fecha = fecha + "-01" * (2 - fecha.count("-")) if fecha else ""
    n_libros = 0
    libros = sorted(komga(f"series/{s['id']}/books", unpaged="true")["content"],
                    key=lambda b: orden_natural(Path(b["url"]).name))
    for i, b in enumerate(libros):
        bm, cb = b["metadata"], {}
        if autores_l and not bm.get("authors") and not bm.get("authorsLock"):
            cb["authors"] = autores_l
        # como comics_creditos.py: con varios libros la fecha original solo va en el primero
        if fecha and i == 0 and not bm.get("releaseDate") and not bm.get("releaseDateLock"):
            cb["releaseDate"] = fecha
        if cb:
            http.patch(f"{KOMGA}/api/v1/books/{b['id']}/metadata", json=cb, timeout=60).raise_for_status()
            n_libros += 1
    return f"Komga: {len(c)} datos de la serie y {n_libros} libros con autores o fecha"


def reiniciar(espera=1.0):
    """Vuelve a arrancar la web (para leer la configuración nueva), después de contestar a la petición."""
    def hacer():
        time.sleep(espera)
        if config.ANDROID:              # la app vuelve a arrancar el servicio (proceso :web) al verlo caído
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(0)
        args = [sys.executable, str(AQUI / "app.py")] + sys.argv[1:]
        entorno = dict(config.ENTORNO_ORIGINAL)       # sin lo leído de los archivos: que se lea lo nuevo
        if os.name == "nt":                            # Windows no tiene exec: otro proceso, que espera a este
            entorno["COMICS_ESPERAR"] = str(os.getpid())
            subprocess.Popen(args, cwd=str(AQUI), env=entorno, stdin=subprocess.DEVNULL,
                             stdout=sys.stdout if sys.stdout else subprocess.DEVNULL,
                             stderr=sys.stderr if sys.stderr else subprocess.DEVNULL,
                             creationflags=0x00000200 | 0x08000000)
            os._exit(0)
        sys.stdout.flush()
        sys.stderr.flush()
        os.closerange(3, 65536)        # werkzeug deja heredable el socket de la web: que no pase al proceso nuevo
        os.execve(sys.executable, args, entorno)
    threading.Thread(target=hacer, daemon=True).start()


def parar(espera=1.0):
    def hacer():
        time.sleep(espera)
        if config.ANDROID:              # que la app no la vuelva a arrancar: para el servicio y cierra la ventana
            from java import jclass
            jclass("io.github.volteret4.comicstelegram.Servidor").parar()
        os._exit(0)
    threading.Thread(target=hacer, daemon=True).start()


def pararse_sola(ocupado_r):
    """FUNCIONAMIENTO=cada: se para cuando no queda nada que hacer (sincronizada, si se arrancó para eso; sin
    envíos ni descargas) y nadie la ha usado en INACTIVA minutos."""
    while True:
        time.sleep(30)
        if SINCRONIZA and not SINCRONIZADO.is_set():
            continue
        if ocupado_r() or any(t["estado"] in ("en cola", "enviando") for t in list(trabajos.values())):
            _uso["ultimo"] = max(_uso["ultimo"], time.time() - 60)   # al acabar, un poco de margen
            continue
        if time.time() - _uso["ultimo"] > INACTIVA * 60:
            print(f"Sin nada que hacer ni nadie usándola en {INACTIVA} minutos: se para hasta la próxima sincronización",
                  flush=True)
            parar(0)
            return


def aviso_android(ocupado_r):
    """En Android, el aviso fijo dice lo que se está subiendo o bajando, con su progreso (Servidor.trabajando):
    así se ve que la web sigue viva con la app cerrada y Android la deja en primer plano."""
    from java import jclass
    servidor = jclass("io.github.volteret4.comicstelegram.Servidor")
    antes = None
    while True:
        time.sleep(2)
        try:
            vivos = [("Enviando", t) for t in list(trabajos.values()) if t["estado"] in ("en cola", "enviando")]
            vivos += [("Bajando", t) for t in list(getattr(ocupado_r, "trabajos", {}).values())
                      if t["estado"] in ("en cola", "descargando")]
            activo = next(((q, t) for q, t in vivos if t["estado"] != "en cola"), None)
            if not vivos:
                ahora = (None, None, -1, 0)
            elif activo:
                q, t = activo
                ahora = (f"{q} «{t.get('titulo') or '…'}»", t.get("fase") or "", int((t.get("progreso") or 0) * 100),
                         len(vivos) - 1)
            else:
                ahora = (f"{len(vivos)} en cola", "esperando", -1, len(vivos))
            if ahora != antes:
                servidor.trabajando(*ahora)
                antes = ahora
        except Exception:           # noqa: BLE001 — el aviso no puede tirar la web
            traceback.print_exc()
            time.sleep(30)


@app.get("/api/funcionamiento")
def ver_funcionamiento():
    return jsonify({"modo": FUNCIONAMIENTO, "desde": time.strftime("%Y-%m-%d %H:%M", time.localtime(_uso["desde"])),
                    "sincronizando": SINCRONIZA and not SINCRONIZADO.is_set(), "inactiva": INACTIVA})


def esperar_puerto():
    """Al reiniciar, el proceso de antes puede tardar un poco en soltar el puerto."""
    for _ in range(40):
        s = socket.socket(socket.AF_INET6 if ":" in HOST else socket.AF_INET)
        try:
            if os.name != "nt":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((HOST, PUERTO))
            return
        except OSError:
            time.sleep(0.5)
        finally:
            s.close()


def main():
    global tg
    if not (USUARIO and CLAVE) and not SOLO_LOCAL:
        sys.exit("Faltan ENVIO_USUARIO y ENVIO_CLAVE en la configuración (o ENVIO_HOST=127.0.0.1 detrás de tinyauth)")
    import configurar
    configurar.montar(app, modo_config=MODO_CONFIG, tg=lambda: tg, reiniciar=reiniciar, parar=parar,
                      con_clave=bool(USUARIO and CLAVE))
    if MODO_CONFIG:
        print(f"Sin configurar: abre http://localhost:{PUERTO}/configurar", flush=True)
        esperar_puerto()
        app.run(host=HOST, port=PUERTO, threaded=True)
        return
    if not KOMGA_KEY and not CAR:
        sys.exit("Falta KOMGA_API_KEY en la configuración (o CARPETAS, para usar carpetas sin Komga): abre /configurar")
    if CAR:
        print("Sin Komga: bibliotecas en", ", ".join(f"{l['name']}={l['root']}" for l in CAR.libs),
              "· herramientas:", ", ".join(h for h, r in CAR.herramientas.items() if r) or "ninguna", flush=True)
    migrar_json()
    tg = Telegram()
    print("Telegram:", tg.estado(), flush=True)
    for t in PENDIENTES.retomar():             # lo que quedó a medias al cerrarse la web
        print("Se retoma el envío", t.get("titulo"), flush=True)
        trabajos[t["id"]] = t
        cola.put(t)
    threading.Thread(target=trabajador, daemon=True, name="envios").start()
    threading.Thread(target=reenganchar_ahora, daemon=True, name="reenganchar").start()
    import recibir
    ocupado_r = recibir.montar(app, tg=lambda: tg, bd=BD, estado=ESTADO, cache=CACHE, bibliotecas=bibliotecas_locales,
                               escanear=escanear_biblioteca, series_komga=titulos_komga, aplicar_komga=aplicar_en_komga,
                               sincronizado=SINCRONIZADO.set if SINCRONIZA else None)
    if config.ANDROID:
        threading.Thread(target=aviso_android, args=(ocupado_r,), daemon=True, name="aviso").start()
    if FUNCIONAMIENTO == "cada":
        threading.Thread(target=pararse_sola, args=(ocupado_r,), daemon=True, name="pararse").start()
    esperar_puerto()
    app.run(host=HOST, port=PUERTO, threaded=True)


if __name__ == "__main__":
    main()
