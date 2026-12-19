"""Recibir: catálogo de los cómics que llegan a canales y grupos de Telegram, con descarga a Komga.

Usa la misma sesión de Telegram que el envío (no puede haber dos procesos con la misma sesión).
Las fuentes (canales, grupos y temas) se eligen en la web. Cada cierto tiempo, o al pulsar «Actualizar»,
lee los mensajes nuevos y guarda solo las fotos y los archivos de cómic. Agrupa los mensajes en fichas:
una foto con pie abre una ficha y los archivos que vienen detrás, hasta la siguiente foto, son suyos.
Una foto cuyo pie es solo «Volumen N» separa volúmenes dentro de la ficha, como hace el envío.
Del pie se sacan título, guion, dibujo, fecha y sinopsis (✏️Escritor: / 🎨Dibujante: / 📚Título: / 📅Fecha…).

Las descargas van a <biblioteca de Komga>/<RECIBIR_CARPETA>/<serie>/ y después se pide a Komga que
escanee la biblioteca. comics_sync.py no toca esas carpetas (están solo en la máquina de Komga).

Fichas de datos (../scripts/metadatos.py: AniList, ComicVine, Wikipedia y Gemini): un hilo las busca poco a
poco para lo que tiene archivos, lo más nuevo primero (RECIBIR_DATOS_PAUSA segundos entre una y otra, 10;
como mucho RECIBIR_DATOS_DIA al día, 100); al abrir una ficha sin datos pasa la primera. Dan los filtros de
género, edad, tipo, guion y dibujo, y al descargar van a la serie de Komga (géneros, edad, autores...).

Vigilante («Vigilante…» en la web): series que se vigilan por su título (o parte). Cuando una lectura trae
archivos nuevos de una ficha que casa, avisa y, si se pide, la descarga sola a una biblioteca y carpeta fijas
(así todos los números caen en la misma). Solo cuenta lo que llega después de la primera lectura de cada canal.
Los avisos los manda un bot (VIGILANTE_BOT_TOKEN, de @BotFather; a ti, o a VIGILANTE_CHAT si se pone: hay que
abrir el bot y pulsar Iniciar una vez); sin bot van a tus «Mensajes guardados» con tu cuenta.

Un tomo suelto (un solo archivo, marcado así al bajarlo) va a <biblioteca>/<CARPETA_SUELTOS>/, con su portada al
lado (<archivo>.jpg), como los one-shots de Komga.

Además de las bibliotecas, se puede bajar a las carpetas de descarga (CARPETAS_DESCARGA, «Nombre=/ruta;Otra=/ruta2»),
que no son biblioteca (no se envían ni se escanean): <carpeta>/<serie>/; o, al descargar, a «otra carpeta» cualquiera.

Variables: RECIBIR_CARPETA (Telegram), CARPETA_SUELTOS (vacía: no hay), CARPETAS_DESCARGA, RECIBIR_INICIO (mensajes que se leen la primera vez de cada fuente,
2000), RECIBIR_CADA (minutos entre lecturas automáticas, 60; 0 = solo a mano).
Datos en ~/.local/state/comics_envio/comics.db (la misma base que el envío): fuentes, mensajes, descargas y
fichas de datos. La base se puede reducir desde la web («Canales…» › Base de datos): borra los mensajes más
antiguos y las fichas de datos que ya no use ningún mensaje (los registros de descargas se quedan).
"""
import concurrent.futures
import json
import os
import queue
import re
import threading
import time
import traceback
import unicodedata
import uuid
from pathlib import Path

import pendientes
from flask import Response, abort, jsonify, request, send_file

EXT = {".cbz", ".cbr", ".cb7", ".cbt", ".pdf", ".epub", ".zip", ".rar", ".7z"}
SOLO_VOLUMEN = re.compile(r"^\W*vol(?:umen|ume)?\.?\s*0*(\d+)\W*$", re.I)
CARPETA = os.environ.get("RECIBIR_CARPETA", "Telegram")
SUELTOS = os.environ.get("CARPETA_SUELTOS", "").strip().strip("/\\")   # un tomo suelto va a <biblioteca>/<SUELTOS>/
# carpetas de descarga que no son biblioteca: «Nombre=/ruta;Otra=/ruta2»
CARPETAS_DESCARGA = [(n.strip(), r.strip()) for n, _, r in (x.partition("=") for x in
                     os.environ.get("CARPETAS_DESCARGA", "").split(";")) if n.strip() and r.strip()]
INICIO = int(os.environ.get("RECIBIR_INICIO") or "2000")
CADA = int(os.environ.get("RECIBIR_CADA") or "60")
DATOS_PAUSA = int(os.environ.get("RECIBIR_DATOS_PAUSA") or "10")
DATOS_DIA = int(os.environ.get("RECIBIR_DATOS_DIA") or "100")
BOT_TOKEN = os.environ.get("VIGILANTE_BOT_TOKEN", "").strip()
BOT_CHAT = os.environ.get("VIGILANTE_CHAT", "").strip()
SEP_AUTORES = re.compile(r"\s*(?:,|;|&|/|\by\b|\band\b)\s*")

CLAVES = {
    "titulo": ("título", "titulo", "title", "serie", "nombre", "obra"),
    "guion": ("escritor", "escritores", "guion", "guión", "guionista", "guionistas", "autor", "autores", "autora",
              "writer", "writers", "author", "historia"),
    "dibujo": ("dibujante", "dibujantes", "dibujo", "artista", "artistas", "arte", "artist", "ilustrador",
               "ilustración", "ilustracion", "lápices", "lapices"),
    "fecha": ("fecha", "fecha de lanzamiento", "fecha de publicación", "fecha de publicacion", "lanzamiento",
              "publicación", "publicacion", "año", "ano", "year", "publicado"),
    "sinopsis": ("sinopsis", "argumento", "resumen", "reseña", "resena", "descripción", "descripcion", "synopsis"),
}
ROTULO = {k: set(v) for k, v in CLAVES.items()}


def montar(app, *, tg, bd, estado, cache, bibliotecas, escanear, series_komga, aplicar_komga=None, sincronizado=None):
    """Añade /recibir y /api/r/* a la app. tg() da el cliente de Telegram; bibliotecas() la lista de
    {id, nombre, carpeta} de Komga que están en este disco; escanear(id) pide un escaneo; series_komga()
    los títulos de las series que ya hay en Komga. Con sincronizado (arrancada para sincronizar), lee todo nada
    más empezar, espera a que acaben las descargas (las del vigilante también) y lo llama.
    Devuelve ocupado(): si está leyendo o bajando algo."""
    R = Path(estado) / "recibir"          # aquí estaban los .json de antes
    FOTOS = Path(cache) / "recibir"
    FOTOS.mkdir(parents=True, exist_ok=True)
    AJUSTES = bd.tabla("ajustes")                    # "fuentes": [{chat, tema, nombre}]
    LECTURAS = bd.tabla("lecturas", cache=True)      # fuente -> {"ultimo": id, "leido": fecha}
    DESCARGAS = bd.tabla("descargas", cache=True)    # "fuente/archivo" -> {"ruta", "fecha"}
    DATOS = bd.tabla("datos", cache=True)            # clave del título -> ficha de datos (metadatos.py)
    MENSAJES = bd.mensajes()                         # por fuente
    AVISOS = bd.tabla("avisos")                      # "fecha·n" -> {fecha, vigia, ficha, titulo, fuente, n, accion, error}
    import sys
    scripts = Path(__file__).resolve().parent.parent / "scripts"
    if scripts.is_dir():        # en la app de Android, metadatos.py va junto a los demás (y esa ruta rompe Chaquopy)
        sys.path.insert(0, str(scripts))
    import metadatos
    datos_estado = {"hoy": "", "n": 0, "fallos": 0, "error": "", "buscando": ""}
    prisa = []            # fichas que alguien ha abierto: van primero
    cerrojo, lectura = threading.Lock(), threading.Lock()
    lect = {"estado": "parado", "fase": "", "fin": None}
    trabajos, cola = {}, queue.Queue()
    pend = pendientes.Pendientes(Path(estado) / "descargas_pendientes.json", ("en cola", "descargando"))
    _fichas = {}          # clave -> (versión de los mensajes, fichas)

    # ---------------------------------------------------------------- datos
    def migrar_json():
        """Pasa a la base los .json de antes (una vez) y los borra."""
        def cargar(p):
            try:
                return json.loads(p.read_text())
            except (OSError, ValueError):
                return None

        if not R.is_dir():
            return
        d = cargar(R / "fuentes.json")
        if d is not None:
            AJUSTES.put("fuentes", d)
        for nombre, tabla in (("descargas.json", DESCARGAS), ("datos.json", DATOS)):
            d = cargar(R / nombre)
            if d:
                tabla.poner_varias(d)
        for p in R.glob("mensajes_*.json"):
            d = cargar(p)
            if d is None:
                continue
            c = p.stem[len("mensajes_"):]
            MENSAJES.meter(c, d.get("mensajes", []))
            LECTURAS.put(c, {"ultimo": d.get("ultimo", 0), "leido": d.get("leido")})
        for p in list(R.glob("*.json")) + list(R.glob("*.tmp")):
            p.unlink()
        try:
            R.rmdir()
        except OSError:
            pass
        bd.vaciar_wal()

    def clave(f):
        return f"{f['chat']}" + (f"t{f['tema']}" if f.get("tema") else "")

    def fuentes():
        return [dict(f) for f in AJUSTES.get("fuentes", [])]

    def descargas():
        return DESCARGAS.todo()

    # ---------------------------------------------------------------- Telegram
    def cli():
        t = tg()
        if not t or not t.cliente or t.error:
            raise RuntimeError("Telegram no está conectado: " + (t.error if t and t.error else "conectando…"))
        return t

    def resumir(m):
        if m.photo:
            return {"id": m.id, "fecha": m.date.strftime("%Y-%m-%d %H:%M"), "tipo": "foto", "texto": m.message or "",
                    "album": m.grouped_id}
        if m.document and m.file:
            nombre = m.file.name or ""
            if Path(nombre).suffix.lower() not in EXT:
                return None
            return {"id": m.id, "fecha": m.date.strftime("%Y-%m-%d %H:%M"), "tipo": "doc", "texto": m.message or "",
                    "nombre": nombre, "bytes": m.file.size or 0, "album": m.grouped_id}
        return None

    async def _leer_fuente(t, f, desde):
        ent = await t.cliente.get_entity(f["chat"])
        kw = {"min_id": desde} if desde else {"limit": INICIO}
        tema = f.get("tema")
        if tema and tema != 1:
            kw["reply_to"] = tema
        out = []
        async for m in t.cliente.iter_messages(ent, **kw):
            if tema == 1 and m.reply_to and getattr(m.reply_to, "forum_topic", False):
                continue          # en el General solo lo que no es de otro tema
            e = resumir(m)
            if e:
                out.append(e)
        return out

    def leer_fuentes(solo=None):
        if not lectura.acquire(blocking=False):
            return False
        try:
            t = cli()
            lect.update(estado="leyendo", fase="")
            for f in fuentes():
                c = clave(f)
                if solo and c != solo:
                    continue
                lect["fase"] = f["nombre"]
                ultimo = LECTURAS.get(c, {}).get("ultimo", 0)
                nuevos = t.ejecutar(_leer_fuente(t, f, ultimo), 1800)
                MENSAJES.meter(c, nuevos)
                LECTURAS.put(c, {"ultimo": max([ultimo] + [m["id"] for m in nuevos]),
                                 "leido": time.strftime("%Y-%m-%d %H:%M")})
                docs = {m["id"] for m in nuevos if m["tipo"] == "doc"}
                if ultimo and docs:           # la primera lectura de un canal es historial: no se vigila
                    try:
                        vigilar_nuevos(c, f, docs)
                    except Exception:
                        traceback.print_exc()
            lect.update(estado="ok", fase="", fin=time.strftime("%Y-%m-%d %H:%M"))
        except Exception as e:
            lect.update(estado="error", fase=f"{type(e).__name__}: {e}")
            traceback.print_exc()
        finally:
            lectura.release()
        return True

    def en_segundo_plano(solo=None):
        threading.Thread(target=leer_fuentes, args=(solo,), daemon=True, name="recibir-leer").start()

    def ocupado():
        return lect["estado"] == "leyendo" or any(t["estado"] in ("en cola", "descargando") for t in list(trabajos.values()))

    def sincronizar():
        time.sleep(3)
        leer_fuentes()
        time.sleep(5)
        while ocupado():
            time.sleep(10)
        print("Sincronización terminada", flush=True)
        sincronizado()

    def periodico():
        time.sleep(60)
        while CADA > 0:
            leer_fuentes()
            time.sleep(CADA * 60)

    # ---------------------------------------------------------------- fichas
    def limpia(linea):
        linea = re.sub(r"[*_`~]+", "", linea)                       # negritas y cursivas de Markdown
        return re.sub(r"^[^\w¿¡«\"'(\[]+", "", linea).strip()       # emojis y viñetas del principio

    def datos(texto):
        d = {"titulo": "", "guion": "", "dibujo": "", "fecha": "", "otros": []}
        resto = []
        for linea in texto.splitlines():
            s = limpia(linea)
            k, sep, v = s.partition(":")
            k = k.strip().lower()
            campo = next((c for c, r in ROTULO.items() if k in r), None) if sep and len(k) < 30 else None
            if campo == "sinopsis":
                resto.append(v.strip())
            elif campo:
                if not d[campo]:
                    d[campo] = v.strip()
            elif sep and 0 < len(k) < 25 and v.strip() and len(v) < 120 and sum(1 for x in resto if x) <= 1:
                d["otros"].append([s.partition(":")[0].strip(), v.strip()])     # Editorial: …, Idioma: …
            else:
                resto.append(linea.strip())
        while resto and not resto[0]:
            resto.pop(0)
        if not d["titulo"] and resto and len(limpia(resto[0])) <= 60:
            d["titulo"] = limpia(resto.pop(0))
        d["sinopsis"] = "\n".join(resto).strip()
        return d

    def titulo_de_archivo(nombre):
        s = Path(nombre).stem
        s = re.sub(r"[\[(][^\])]*[\])]", " ", s)
        s = re.sub(r"[._]+", " ", s)
        s = re.sub(r"\s*(#|n[º°o]\.?|vol(umen|ume)?\.?|tomo)?\s*\d+\s*$", "", s, flags=re.I)
        return re.sub(r"\s+", " ", s).strip(" -") or Path(nombre).stem

    def agrupar(c, mensajes):
        fichas, cur = [], None

        def nueva(m, foto, texto):
            nonlocal cur
            cur = {"id": f"{c}~{m['id']}", "fuente": c, "cuando": m["fecha"], "foto": foto, "texto": texto, "items": []}
            fichas.append(cur)

        for m in mensajes:
            texto = m["texto"].strip()
            n_arch = sum(1 for x in cur["items"] if "archivo" in x) if cur else 0
            if m["tipo"] == "foto":
                v = SOLO_VOLUMEN.match(texto) if texto else None
                if v and cur:
                    cur["items"].append({"volumen": int(v.group(1)), "foto": m["id"]})
                elif texto:
                    nueva(m, m["id"], texto)
                elif cur is None or n_arch:
                    nueva(m, m["id"], "")
                elif not cur["foto"]:
                    cur["foto"] = m["id"]
            else:
                if texto and len(texto) >= 40 and (cur is None or n_arch):
                    nueva(m, None, texto)        # archivo con su propio pie: ficha sin foto
                elif cur is None:
                    nueva(m, None, "")
                cur["items"].append({"archivo": m["id"], "nombre": m["nombre"], "bytes": m["bytes"]})
        for f in fichas:
            d = datos(f["texto"])
            archivos = [x for x in f["items"] if "archivo" in x]
            if not d["titulo"] and archivos:
                d["titulo"] = titulo_de_archivo(archivos[0]["nombre"])
            f.update(d)
            f["n"] = len(archivos)
            f["bytes"] = sum(x["bytes"] for x in archivos)
        return fichas

    def fichas_de(c):
        v = (MENSAJES.version(c), MENSAJES.version(None))
        if c not in _fichas or _fichas[c][0] != v:
            _fichas[c] = (v, agrupar(c, MENSAJES.lista(c)))
        return _fichas[c][1]

    def norma(s):
        s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
        return " ".join(re.findall(r"[a-z0-9]+", s))

    def buscar_ficha(fid):
        c = fid.split("~", 1)[0]
        f = next((x for x in fichas_de(c) if x["id"] == fid), None)
        if not f:
            abort(404)
        return f

    def nombre_seguro(s, defecto="sin nombre"):
        s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", s or "")
        s = re.sub(r"\s+", " ", s).strip(" .")
        return s[:120] or defecto

    def enlace(c, mid):
        chat = c.split("t", 1)[0]
        return f"https://t.me/c/{chat[4:]}/{mid}" if chat.startswith("-100") else None

    # ---------------------------------------------------------------- fichas de datos
    def clave_datos(x):
        return norma(x["titulo"])

    def todos_datos():
        return DATOS.todo()

    def autores_pie(x, campo):
        return [a for a in SEP_AUTORES.split(x.get(campo) or "") if a.strip()]

    def resumen_datos(x, d):
        """Lo que usan los filtros: de la ficha de datos y, si falta, del pie."""
        d = d or {}
        return {"generos": d.get("generos") or [], "edad": d.get("edad") or "", "tipo": d.get("tipo") or "",
                "guion": d.get("guion") or autores_pie(x, "guion"), "dibujo": d.get("dibujo") or autores_pie(x, "dibujo")}

    def buscar_datos(x):
        archivos = [i["nombre"] for i in x["items"] if "archivo" in i]
        pistas = " ".join(autores_pie(x, "guion")[:2] + autores_pie(x, "dibujo")[:1])
        datos_estado["buscando"] = x["titulo"]
        try:
            d = metadatos.buscar(x["titulo"], pistas=pistas, texto=x["texto"], sinopsis=x.get("sinopsis") or "",
                                 archivos=archivos)
        finally:
            datos_estado["buscando"] = ""
        DATOS.put(clave_datos(x), d)
        aplicar_si_descargada(x, d)
        return d

    def siguiente_sin_datos():
        hechos = todos_datos()
        while prisa:
            fid = prisa.pop(0)
            c = fid.split("~", 1)[0]
            x = next((y for y in fichas_de(c) if y["id"] == fid), None)
            if x and x["titulo"] and clave_datos(x) not in hechos:
                return x
        candidatas = [x for f in fuentes() for x in fichas_de(clave(f)) if x["n"] and x["titulo"]]
        candidatas.sort(key=lambda x: x["cuando"], reverse=True)
        return next((x for x in candidatas if clave_datos(x) not in hechos), None)

    def trabajador_datos():
        time.sleep(30)
        while True:
            hoy = time.strftime("%Y-%m-%d")
            if datos_estado["hoy"] != hoy:
                datos_estado.update(hoy=hoy, n=0)
            # sin Gemini también: la ficha es la del mejor candidato de Open Library, AniList… (metadatos.py)
            x = None if datos_estado["n"] >= DATOS_DIA else siguiente_sin_datos()
            if not x:
                time.sleep(60)
                continue
            try:
                buscar_datos(x)
                datos_estado["n"] += 1
                datos_estado.update(fallos=0, error="")
            except Exception as e:
                datos_estado["fallos"] += 1
                datos_estado["error"] = f"{x['titulo']}: {e}"[:300]
                traceback.print_exc()
                if datos_estado["fallos"] >= 3:
                    time.sleep(1800)          # ¿cuota de Gemini? se para media hora
            time.sleep(DATOS_PAUSA)

    # ---------------------------------------------------------------- descargas
    def trabajador():
        while True:
            t = cola.get()
            if t.get("parar"):                   # parada mientras esperaba en la cola
                t["estado"], t["fase"] = "parado", "parada antes de empezar"
                pend.guardar(trabajos)
                continue
            if t.get("retomado"):                # de antes de cerrarse la web: que Telegram haya conectado
                pendientes.esperar(lambda: (lambda c: bool(c and c.cliente and c.listo.is_set() and not c.error))(tg()))
            t["estado"] = "descargando"
            pend.guardar(trabajos)
            try:
                descargar(t)
                t["estado"], t["fase"], t["progreso"] = "ok", "descargado", 1
            except Exception as e:
                if isinstance(e, concurrent.futures.CancelledError) and t.get("parar"):
                    t["estado"], t["fase"] = "parado", "parada por ti (lo ya bajado se queda; lo a medias, no)"
                else:
                    t["estado"], t["fase"] = "error", f"{type(e).__name__}: {e}"
                    traceback.print_exc()
            pend.guardar(trabajos)

    def descargar(t):
        cl = cli()
        f = next((x for x in fuentes() if clave(x) == t["fuente"]), None)
        if not f:
            raise RuntimeError("esa fuente ya no está en la lista")
        destino = Path(t["destino"])
        destino.mkdir(parents=True, exist_ok=True)
        final = None
        total = sum(a["bytes"] for a in t["archivos"]) or 1
        hecho = 0
        ent = cl.ejecutar(cl.cliente.get_entity(f["chat"]), 120)
        for i, a in enumerate(t["archivos"], 1):
            if t.get("parar"):
                raise concurrent.futures.CancelledError()
            t["fase"] = f"{i}/{len(t['archivos'])} {a['nombre']}"
            final = destino / nombre_seguro(Path(a["nombre"]).name, f"{a['archivo']}.cbz")
            if not (final.exists() and final.stat().st_size == a["bytes"]):
                m = cl.ejecutar(cl.cliente.get_messages(ent, ids=a["archivo"]), 120)
                if not m or not m.document:
                    raise RuntimeError(f"el mensaje de {a['nombre']} ya no existe")
                parte = final.with_name(final.name + ".part")
                base = hecho

                def avance(n, _total, base=base):
                    t["progreso"] = (base + n) / total

                try:
                    cl.ejecutar(cl.cliente.download_media(m, file=str(parte), progress_callback=avance), 6 * 3600,
                                trabajo=t)
                except concurrent.futures.CancelledError:
                    parte.unlink(missing_ok=True)
                    raise
                parte.replace(final)
            hecho += a["bytes"]
            t["progreso"] = hecho / total
            DESCARGAS.put(f"{t['fuente']}/{a['archivo']}", {"ruta": str(final), "fecha": time.strftime("%Y-%m-%d %H:%M")})
        portada = final.with_suffix(".jpg") if t.get("suelto") and final else destino / "cover.jpg"
        if not portada.exists() and (t.get("foto") or t.get("portada_url")):
            try:      # la foto del mensaje y, si no la hay, la de la ficha de datos (Open Library, AniList…)
                portada.write_bytes(foto_de(t["fuente"], t["foto"]).read_bytes() if t.get("foto")
                                    else bajar_imagen(t["portada_url"]))
            except Exception:
                traceback.print_exc()
        if t.get("libre"):      # carpeta de descarga u otra: no es biblioteca, no hay que escanear nada
            return
        t["fase"] = "actualizando la biblioteca"
        try:
            escanear(t["biblioteca"])
        except Exception as e:
            t["aviso"] = f"la biblioteca no se ha actualizado: {e}"
            return
        x = buscar_ficha_o_nada(t["ficha"])
        if aplicar_komga and x:
            threading.Thread(target=aplicar_en_komga, args=(t, final if t.get("suelto") and final else destino,
                                                            info_komga(x)), daemon=True).start()

    def fecha_pie(texto):
        """«2015», «03/2015», «12-03-2015», «2015-03», «marzo de 2015»… -> AAAA[-MM[-DD]]."""
        texto = texto or ""
        m = re.search(r"\b(\d{4})-(\d{1,2})(?:-(\d{1,2}))?\b", texto)
        if m:
            return "-".join(f"{int(g):02d}" if i else g for i, g in enumerate(m.groups()) if g)
        m = re.search(r"\b(?:(\d{1,2})[/.-])?(\d{1,2})[/.-](\d{4})\b", texto)
        if m:
            dia, mes, anyo = m.groups()
            return f"{anyo}-{int(mes):02d}" + (f"-{int(dia):02d}" if dia else "")
        m = re.search(r"\b(1[89]\d\d|20\d\d)\b", texto)
        return m.group(1) if m else ""

    def info_komga(x, d=None):
        d = d if d is not None else todos_datos().get(clave_datos(x))
        r = resumen_datos(x, d)
        anyo = (d or {}).get("anyo_inicio")
        return {"datos": d, "guion": r["guion"], "dibujo": r["dibujo"],
                "sinopsis": (d or {}).get("sinopsis") or x.get("sinopsis") or "",
                "fecha": fecha_pie(x.get("fecha")) or (str(anyo) if anyo else "")}

    def aplicar_en_komga(t, destino, info):
        try:
            r = aplicar_komga(str(destino), info)
            t["aviso"] = r or ""
        except Exception as e:
            t["aviso"] = f"datos a Komga: {e}"

    def aplicar_si_descargada(x, d):
        """La ficha de datos llega después de descargar: se la pone igualmente a las carpetas ya bajadas."""
        if not aplicar_komga:
            return
        hechas = descargas()
        carpetas = {str(Path(v["ruta"]).parent) for i in x["items"] if "archivo" in i
                    for v in [hechas.get(f"{x['fuente']}/{i['archivo']}")] if v and v.get("ruta")}
        for c in carpetas:
            threading.Thread(target=aplicar_en_komga, args=({}, c, info_komga(x, d)), daemon=True).start()

    def buscar_ficha_o_nada(fid):
        c = fid.split("~", 1)[0]
        return next((x for x in fichas_de(c) if x["id"] == fid), None)

    def foto_de(c, mid):
        p = FOTOS / f"{c}_{mid}.jpg"
        if not p.exists():
            cl = cli()
            f = next((x for x in fuentes() if clave(x) == c), None)
            if not f:
                abort(404)
            ent = cl.ejecutar(cl.cliente.get_entity(f["chat"]), 120)
            m = cl.ejecutar(cl.cliente.get_messages(ent, ids=mid), 120)
            if not m or not m.photo:
                abort(404)
            datos_foto = cl.ejecutar(cl.cliente.download_media(m, file=bytes), 300)
            p.write_bytes(datos_foto)
        return p

    # ---------------------------------------------------------------- vigilante
    def vigias():
        return [dict(v) for v in AJUSTES.get("vigilante", [])]

    def casa(v, x):
        """Todas las palabras del texto vigilado están en el título (del pie o de la ficha de datos) o en los archivos."""
        palabras = norma(v["texto"]).split()
        d = todos_datos().get(clave_datos(x)) or {}
        donde = " " + norma(" ".join([x["titulo"], d.get("titulo") or ""] +
                                     [i["nombre"] for i in x["items"] if "archivo" in i])) + " "
        return bool(palabras) and all(f" {p} " in donde for p in palabras)

    def vigilar_nuevos(c, f, docs):
        """Tras leer una fuente: las fichas con archivos nuevos que casen con lo vigilado, se avisan y se bajan."""
        vs = [v for v in vigias() if not v.get("fuente") or v["fuente"] == c]
        if not vs:
            return
        hechas = descargas()
        for x in fichas_de(c):
            nuevos = [i for i in x["items"] if "archivo" in i and i["archivo"] in docs
                      and f"{c}/{i['archivo']}" not in hechas]
            if not nuevos:
                continue
            v = next((v for v in vs if casa(v, x)), None)
            if not v:
                continue
            aviso = {"fecha": time.strftime("%Y-%m-%d %H:%M"), "vigia": v["texto"], "ficha": x["id"],
                     "titulo": x["titulo"], "fuente": f["nombre"], "n": len(nuevos),
                     "bytes": sum(i["bytes"] for i in nuevos), "accion": "avisar", "error": ""}
            if v.get("accion") == "descargar":
                try:
                    t = poner_descarga(x, v.get("biblioteca"), v.get("carpeta") or v["texto"], nuevos)
                    aviso.update(accion="descargar", destino=t["destino"])
                except Exception as e:
                    aviso["error"] = f"no se ha podido descargar: {e}"
            threading.Thread(target=avisar, args=(x, aviso), daemon=True, name="vigilante-aviso").start()

    def texto_aviso(x, a):
        mb = a["bytes"] / 2**20
        lineas = [f"👁 {a['titulo']}", f"{a['n']} archivo{'s' if a['n'] != 1 else ''} nuevo{'s' if a['n'] != 1 else ''}"
                  f" ({mb:.0f} MB) en {a['fuente']}"]
        if a.get("destino"):
            lineas.append(f"⬇ Descargando en {a['destino']}")
        if a.get("error"):
            lineas.append(f"⚠ {a['error']}")
        lineas.append(f"Vigilado: «{a['vigia']}»")
        e = enlace(x["fuente"], int(x["id"].split("~")[1]))
        if e:
            lineas.append(e)
        return "\n".join(lineas)

    def bot(metodo, datos=None, archivos=None):
        import requests
        r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{metodo}", data=datos, files=archivos, timeout=60)
        j = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if not j.get("ok"):
            d = j.get("description") or f"HTTP {r.status_code}"
            if "chat not found" in d or "initiate" in d or "blocked" in d:
                d += " (abre el bot en Telegram y pulsa Iniciar)"
            raise RuntimeError(f"bot: {d}")
        return j["result"]

    def mandar_aviso(texto, foto=None):
        """Por el bot si hay VIGILANTE_BOT_TOKEN; si no, a «Mensajes guardados» con tu cuenta."""
        cl = cli()
        if BOT_TOKEN:
            chat = BOT_CHAT or str(cl.ejecutar(cl.cliente.get_me(), 60).id)
            if foto:
                bot("sendPhoto", {"chat_id": chat, "caption": texto[:1024]}, {"photo": ("portada.jpg", foto.read_bytes())})
            else:
                bot("sendMessage", {"chat_id": chat, "text": texto, "disable_web_page_preview": "true"})
        elif foto:
            cl.ejecutar(cl.cliente.send_file("me", str(foto), caption=texto[:1024]), 120)
        else:
            cl.ejecutar(cl.cliente.send_message("me", texto, link_preview=False), 60)

    def avisar(x, a):
        try:
            foto = None
            if x.get("foto"):
                try:
                    foto = foto_de(x["fuente"], x["foto"])
                except Exception:
                    foto = None
            mandar_aviso(texto_aviso(x, a), foto)
        except Exception as e:
            a["error"] = (a["error"] + " · " if a["error"] else "") + f"aviso: {e}"
            traceback.print_exc()
        AVISOS.put(f"{a['fecha']}·{time.time():.3f}", a)
        viejos = sorted(k for k, _ in AVISOS.con_prefijo(""))[:-200]      # se quedan los 200 últimos
        for k in viejos:
            AVISOS.quitar(k)

    def bajar_imagen(url):
        return metadatos.bajar_imagen(url)

    def destinos():
        """Adónde se puede bajar: las bibliotecas (<biblioteca>/Telegram/<serie>) y las carpetas de descarga
        (<carpeta>/<serie>), que no son biblioteca: ni se escanean ni se les pone ficha."""
        out = [b | {"tipo": "biblioteca"} for b in bibliotecas()]
        return out + [{"id": "d:" + n, "nombre": n, "carpeta": r, "tipo": "descarga"} for n, r in CARPETAS_DESCARGA]

    def destino_de(biblioteca, ruta=None):
        if biblioteca == "otra":        # una carpeta cualquiera, elegida al descargar
            r = Path(os.path.expanduser(str(ruta or "").strip()))
            if not str(ruta or "").strip() or not r.is_absolute():
                raise RuntimeError("elige la carpeta (la ruta entera)")
            return {"id": "otra", "nombre": str(r), "carpeta": str(r), "tipo": "otra"}
        b = next((b for b in destinos() if b["id"] == biblioteca), None)
        if not b:
            raise RuntimeError("esa carpeta ya no está (o no está en este disco)")
        return b

    def poner_descarga(x, biblioteca, carpeta, archivos, suelto=False, ruta=None):
        b = destino_de(biblioteca, ruta)
        libre = b["tipo"] != "biblioteca"
        suelto = bool(suelto and SUELTOS and len(archivos) == 1)
        serie, raiz = nombre_seguro(carpeta or x["titulo"]), Path(b["carpeta"])
        if libre:          # <carpeta>/<serie>/ (un tomo suelto, a la carpeta tal cual)
            destino = raiz if suelto else raiz / serie
        else:              # <biblioteca>/Telegram/<serie>/ o <biblioteca>/<SUELTOS>/
            destino = raiz / SUELTOS if suelto else raiz / CARPETA / serie
        t = {"id": uuid.uuid4().hex[:8], "ficha": x["id"], "fuente": x["fuente"], "titulo": x["titulo"],
             "archivos": archivos, "foto": x["foto"], "destino": str(destino), "biblioteca": b["id"], "suelto": suelto,
             "libre": libre,
             "portada_url": (DATOS.get(clave_datos(x)) or {}).get("portada"),
             "estado": "en cola", "fase": "", "progreso": 0, "creado": time.time()}
        trabajos[t["id"]] = t
        cola.put(t)
        pend.guardar(trabajos)
        return t

    @app.get("/api/r/vigilante")
    def r_vigilante():
        return jsonify({"vigias": vigias(), "bot": bool(BOT_TOKEN),
                        "avisos": [a for _, a in reversed(AVISOS.con_prefijo(""))][:50]})

    @app.put("/api/r/vigilante")
    def r_vigilante_guardar():
        ids = {b["id"] for b in destinos()}
        out = []
        for v in request.get_json(force=True) or []:
            texto = re.sub(r"\s+", " ", str(v.get("texto") or "")).strip()[:120]
            if not norma(texto):
                continue
            accion = "descargar" if v.get("accion") == "descargar" else "avisar"
            if accion == "descargar" and v.get("biblioteca") not in ids:
                return jsonify({"error": f"«{texto}»: elige a qué carpeta se descarga"}), 400
            out.append({"texto": texto, "fuente": str(v.get("fuente") or ""), "accion": accion,
                        "biblioteca": v.get("biblioteca") if accion == "descargar" else None,
                        "carpeta": nombre_seguro(v.get("carpeta"), "") if v.get("carpeta") else "",
                        "creado": v.get("creado") or time.strftime("%Y-%m-%d %H:%M")})
        AJUSTES.put("vigilante", out)
        return jsonify({"vigias": out})

    @app.post("/api/r/vigilante/probar")
    def r_vigilante_probar():
        try:
            mandar_aviso("👁 Prueba del vigilante de cómics: los avisos llegarán aquí.")
        except Exception as e:
            return jsonify({"error": str(e)}), 502
        return jsonify({"ok": True, "por": "bot" if BOT_TOKEN else "Mensajes guardados"})

    @app.get("/api/r/vigilante/casan")
    def r_vigilante_casan():
        """Lo ya leído que casaría con un texto (para ver qué se vigila antes de guardarlo)."""
        v = {"texto": request.args.get("texto", "")}
        solo = request.args.get("fuente") or ""
        out = [{"id": x["id"], "titulo": x["titulo"], "cuando": x["cuando"], "n": x["n"]}
               for f in fuentes() if not solo or clave(f) == solo for x in fichas_de(clave(f))
               if x["n"] and casa(v, x)]
        out.sort(key=lambda x: x["cuando"], reverse=True)
        return jsonify(out[:30])

    # ---------------------------------------------------------------- web
    @app.get("/recibir")
    def recibir_pagina():
        return send_file(Path(__file__).resolve().parent / "static" / "recibir.html")

    @app.get("/api/r/estado")
    def r_estado():
        fs = fuentes()
        for f in fs:
            c = clave(f)
            f["clave"], f["leido"], f["mensajes"] = c, LECTURAS.get(c, {}).get("leido"), MENSAJES.cuantos(c)
        return jsonify({"fuentes": fs, "lectura": lect, "carpeta": CARPETA, "sueltos": SUELTOS, "cada": CADA,
                        "datos": datos_estado | {"limite": DATOS_DIA, "hechas": len(todos_datos()),
                                                 "gemini": bool(os.environ.get("GEMINI_API_KEY"))}})

    @app.get("/api/r/dialogos")
    def r_dialogos():
        t = cli()

        async def listar():
            from telethon.tl.functions.messages import GetForumTopicsRequest
            out = []
            async for d in t.cliente.iter_dialogs(limit=400):
                if not (d.is_group or d.is_channel):
                    continue
                e = {"chat": d.id, "nombre": d.name, "tipo": "canal" if d.is_channel and not d.is_group else "grupo",
                     "temas": []}
                if getattr(d.entity, "forum", False):
                    try:
                        r = await t.cliente(GetForumTopicsRequest(peer=d.entity, offset_date=None, offset_id=0,
                                                                  offset_topic=0, limit=100))
                        e["temas"] = [{"id": x.id, "titulo": x.title} for x in r.topics if hasattr(x, "title")]
                    except Exception:
                        pass
                out.append(e)
            return out

        return jsonify(t.ejecutar(listar(), 300))

    @app.put("/api/r/fuentes")
    def r_fuentes():
        nuevas = []
        for f in request.get_json(force=True) or []:
            nuevas.append({"chat": int(f["chat"]), "tema": int(f["tema"]) if f.get("tema") else None,
                           "nombre": str(f.get("nombre") or f["chat"])[:200]})
        AJUSTES.put("fuentes", nuevas)
        en_segundo_plano()
        return jsonify({"ok": True})

    @app.post("/api/r/actualizar")
    def r_actualizar():
        if lect["estado"] == "leyendo":
            return jsonify({"ok": True, "ya": True})
        en_segundo_plano(request.args.get("fuente"))
        return jsonify({"ok": True})

    @app.get("/api/r/fichas")
    def r_fichas():
        q, solo = norma(request.args.get("q", "")), request.args.get("fuente")
        hechas, ya, dd = descargas(), series_komga(), todos_datos()
        out = []
        for f in fuentes():
            c = clave(f)
            if solo and c != solo:
                continue
            for x in fichas_de(c):
                m = resumen_datos(x, dd.get(clave_datos(x)))
                if q and q not in norma(" ".join([x["titulo"]] + m["guion"] + m["dibujo"])):
                    continue
                arch = [i["archivo"] for i in x["items"] if "archivo" in i]
                n_hechos = sum(1 for a in arch if f"{c}/{a}" in hechas)
                out.append({"id": x["id"], "titulo": x["titulo"], "cuando": x["cuando"], "fuente": f["nombre"],
                            "fuente_clave": c, "foto": x["foto"],
                            "n": x["n"], "bytes": x["bytes"], "descargados": n_hechos,
                            "en_komga": norma(x["titulo"]) in ya, "m": m,
                            "con_datos": clave_datos(x) in dd,
                            "titulo_datos": (dd.get(clave_datos(x)) or {}).get("titulo") or ""})
        out.sort(key=lambda x: (x["cuando"], int(x["id"].split("~")[1])), reverse=True)
        return jsonify(out)

    @app.get("/api/r/fichas/<fid>")
    def r_ficha(fid):
        x = dict(buscar_ficha(fid))
        hechas = descargas()
        x["items"] = [dict(i, descargado=(hechas.get(f"{x['fuente']}/{i['archivo']}") or {}).get("ruta"))
                      if "archivo" in i else i for i in x["items"]]
        f = next((y for y in fuentes() if clave(y) == x["fuente"]), {})
        x["fuente_nombre"] = f.get("nombre", "")
        x["enlace"] = enlace(x["fuente"], int(fid.split("~")[1]))
        x["en_komga"] = norma(x["titulo"]) in series_komga()
        x["datos"] = todos_datos().get(clave_datos(x))
        x["carpeta"] = nombre_seguro((x["datos"] or {}).get("titulo") or x["titulo"])
        x["m"] = resumen_datos(x, x["datos"])
        if not x["datos"] and x["titulo"] and x["id"] not in prisa:
            prisa.insert(0, x["id"])
        return jsonify(x)

    @app.post("/api/r/fichas/<fid>/datos")
    def r_ficha_datos(fid):
        """Busca (o vuelve a buscar) la ficha de datos ahora mismo."""
        x = buscar_ficha(fid)
        try:
            d = buscar_datos(x)
        except Exception as e:
            return jsonify({"error": str(e)}), 502
        return jsonify(d)

    @app.get("/api/r/foto/<c>/<int:mid>")
    def r_foto(c, mid):
        return send_file(foto_de(c, mid), mimetype="image/jpeg", max_age=86400)

    @app.get("/api/r/bibliotecas")
    def r_bibliotecas():
        return jsonify([{"id": b["id"], "nombre": b["nombre"], "tipo": b["tipo"],
                         **({"carpeta": b["carpeta"]} if b["tipo"] == "descarga" else {})} for b in destinos()])

    @app.post("/api/r/descargar")
    def r_descargar():
        d = request.get_json(force=True)
        x = buscar_ficha(d["ficha"])
        try:
            b = destino_de(d.get("biblioteca"), d.get("ruta"))
        except RuntimeError as e:
            return jsonify({"error": str(e)}), 400
        quiero = {int(i) for i in d.get("archivos") or []}
        archivos = [i for i in x["items"] if "archivo" in i and i["archivo"] in quiero]
        if not archivos:
            return jsonify({"error": "no hay archivos marcados"}), 400
        t = poner_descarga(x, b["id"], d.get("carpeta") or x["titulo"], archivos, suelto=d.get("suelto"), ruta=d.get("ruta"))
        return jsonify({"id": t["id"], "destino": t["destino"]})

    @app.post("/api/r/trabajos/<tid>/parar")
    def r_parar(tid):
        t = trabajos.get(tid)
        if not t:
            return jsonify({"error": "esa descarga ya no está"}), 404
        if t["estado"] in ("en cola", "descargando"):
            t["parar"] = True
            t["fase"] = "parando…"
            fut = t.get("_tarea")
            if fut:
                fut.cancel()
            pend.guardar(trabajos)
        return jsonify({"ok": True})

    @app.get("/api/r/trabajos")
    def r_trabajos():
        vistos = sorted(trabajos.values(), key=lambda t: t["creado"], reverse=True)[:20]
        return jsonify([{k: t.get(k) for k in ("id", "ficha", "titulo", "estado", "fase", "progreso", "destino", "aviso")}
                        | {"n": len(t["archivos"])} for t in vistos])

    # ---------------------------------------------------------------- base de datos: tamaño y limpieza
    def huerfanas():
        """Dentro de la limpieza: fuera las fichas de datos que ya no usa ningún mensaje."""
        usadas = {clave_datos(x) for f in fuentes() for x in fichas_de(clave(f)) if x["titulo"]}
        DATOS.quitar_menos(usadas)

    def borrar_fotos_sueltas():
        quedan = MENSAJES.claves()
        for p in FOTOS.glob("*.jpg"):
            c, _, mid = p.stem.rpartition("_")
            if mid.isdigit() and (c, int(mid)) not in quedan:
                p.unlink(missing_ok=True)

    @app.get("/api/r/base")
    def r_base():
        return jsonify(bd.resumen() | {"limpiando": lect.get("limpiando", False)})

    @app.post("/api/r/base/limpiar")
    def r_limpiar():
        """{"mb": 500, "probar": true}: cuánto se borraría (o se borra) para dejar la base en esos MB."""
        p = request.get_json(force=True) or {}
        try:
            mb = float(p["mb"])
        except (KeyError, TypeError, ValueError):
            return jsonify({"error": "falta el tamaño en MB"}), 400
        probar = bool(p.get("probar", True))
        if not lectura.acquire(timeout=5):
            return jsonify({"error": "se están leyendo los canales: prueba en un rato"}), 409
        try:
            lect["limpiando"] = True
            r = bd.limpiar(mb, MENSAJES, huerfanas, probar=probar)
            if not probar:
                _fichas.clear()
                borrar_fotos_sueltas()
        finally:
            lect["limpiando"] = False
            lectura.release()
        return jsonify(r | bd.resumen())

    migrar_json()
    for t in pend.retomar():             # lo que quedó a medias al cerrarse la web
        print("Se retoma la descarga", t.get("titulo"), flush=True)
        trabajos[t["id"]] = t
        cola.put(t)
    threading.Thread(target=trabajador, daemon=True, name="recibir-descargas").start()
    threading.Thread(target=periodico, daemon=True, name="recibir-periodico").start()
    if sincronizado:
        threading.Thread(target=sincronizar, daemon=True, name="sincronizar").start()
    threading.Thread(target=trabajador_datos, daemon=True, name="recibir-datos").start()
    ocupado.trabajos = trabajos          # para el aviso de Android (lo que está bajando)
    return ocupado
