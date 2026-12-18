"""Biblioteca de las apps lectoras de Android (Moon+ Reader y ReadEra), a partir de las copias que exportan.

Android no deja leer los datos de otra app, pero las dos exportan copias al almacenamiento compartido:
- Moon+ Reader (.mrstd): zip con su base de datos (mrbooks.db, tabla books): ruta de cada libro, título, autor,
  sinopsis, categoría, favorito y la portada que guarda en /sdcard/Books/.MoonReader (almacenamiento compartido).
- ReadEra (.bak): zip con docs_*.json (nombre de archivo, sha1, leído, favorito…), colls.json (colecciones) y
  prefs.xml (las carpetas que escanea).

Lo leído se guarda en la carpeta de datos (lectoras.json, por app) y se usa en dos sitios:
- el asistente propone sus carpetas como bibliotecas (carpetas());
- carpetas.py rellena con ello autor, sinopsis, géneros y portada de una serie cuando no hay nada mejor (datos_de()).
Nunca se escribe en las carpetas de cómics.
"""
import io
import json
import os
import re
import sqlite3
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

EXT = {".cbz", ".cbr", ".cb7", ".cbt", ".pdf", ".epub", ".zip", ".rar", ".7z", ".mobi", ".azw3", ".fb2", ".djvu"}
COMIC = {".cbz", ".cbr", ".cb7", ".cbt"}


def _ruta(p):
    """/sdcard/... de las lectoras -> la ruta de verdad en este aparato (en Android, /storage/emulated/0)."""
    casa = os.environ.get("COMICS_CASA")
    if p and casa and re.match(r"^/(sdcard|mnt/sdcard|storage/self/primary)(/|$)", p):
        return casa + re.sub(r"^/(sdcard|mnt/sdcard|storage/self/primary)", "", p)
    return p


# ---------------------------------------------------------------- Moon+ Reader
def _moon(z):
    nombres = z.read(next(n for n in z.namelist() if n.endswith("_names.list"))).decode("utf-8").splitlines()
    base = next(n for n in z.namelist() if n.endswith("_names.list")).rsplit("/", 1)[0]
    i = next((k for k, n in enumerate(nombres, 1) if n.endswith("/databases/mrbooks.db")), None)
    if not i:
        raise ValueError("la copia de Moon+ no trae su base de datos (mrbooks.db)")
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "mrbooks.db"
        p.write_bytes(z.read(f"{base}/{i}.tag"))
        c = sqlite3.connect(p)
        try:
            filas = c.execute("select book, filename, author, description, category, coverFile, thumbFile, favorite, rate "
                              "from books").fetchall()
            progreso = {}
            try:
                for f, usado, d_ in c.execute("select filename, usedTime, dates from statistics"):
                    m = re.findall(r"#([\d.]+)%", d_ or "")
                    progreso[f] = float(m[-1]) if m else None
            except sqlite3.Error:
                pass
        finally:
            c.close()
    libros = []
    for titulo, ruta, autor, sinopsis, categoria, portada, mini, favorito, nota in filas:
        if not ruta:
            continue
        cat = [x.strip() for x in (categoria or "").splitlines() if x.strip() and not re.fullmatch(r"\(\w+\)", x.strip())]
        libros.append({"ruta": _ruta(ruta), "titulo": titulo or Path(ruta).stem,
                       "autor": (autor or "").strip(), "sinopsis": (sinopsis or "").strip(), "generos": cat,
                       "portada": _ruta(portada or mini or ""), "favorito": bool(favorito and str(favorito) not in ("0", "")),
                       "nota": nota or None, "progreso": progreso.get(ruta)})
    carpetas = sorted({str(Path(l["ruta"]).parent.parent) for l in libros if Path(l["ruta"]).suffix.lower() in COMIC})
    return {"app": "Moon+ Reader", "libros": libros, "carpetas": carpetas}


# ---------------------------------------------------------------- ReadEra
def _readera(z):
    docs = []
    for n in z.namelist():
        if re.fullmatch(r"docs_\d+\.json", n):
            docs += json.loads(z.read(n))
    colls = json.loads(z.read("colls.json")) if "colls.json" in z.namelist() else []
    en = {}
    for c in colls:
        for u in c.get("docs") or []:
            en.setdefault(u, []).append((c.get("data") or {}).get("coll_title"))
    carpetas = []
    if "prefs.xml" in z.namelist():
        for e in ET.fromstring(z.read("prefs.xml")):
            if e.get("name") == "pref_scan_scopes_set" and e.text:
                carpetas = [_ruta(x.strip()) for x in e.text.strip("[]").split(",") if x.strip()]
    libros = []
    for d in docs:
        x = d.get("data") or {}
        if x.get("doc_delete_time"):
            continue
        libros.append({"nombre": x.get("doc_file_name_title") or "", "sha1": x.get("doc_sha1"), "md5": x.get("doc_md5"),
                       "bytes": x.get("doc_file_size"), "formato": x.get("doc_format"),
                       "leido": bool(x.get("doc_have_read_time")), "por_leer": bool(x.get("doc_to_read_time")),
                       "favorito": bool(x.get("doc_favorites_time")), "colecciones": [c for c in en.get(d.get("uri"), []) if c]})
    return {"app": "ReadEra", "libros": libros, "carpetas": carpetas}


def leer(datos):
    """{app, libros, carpetas} de una copia de Moon+ (.mrstd) o ReadEra (.bak)."""
    try:
        z = zipfile.ZipFile(io.BytesIO(datos))
    except zipfile.BadZipFile:
        raise ValueError("no es una copia de Moon+ Reader (.mrstd) ni de ReadEra (.bak)")
    with z:
        nombres = z.namelist()
        if any(n.endswith("_names.list") for n in nombres):
            return _moon(z)
        if any(re.fullmatch(r"docs_\d+\.json", n) for n in nombres) or "meta.json" in nombres:
            return _readera(z)
    raise ValueError("no es una copia de Moon+ Reader (.mrstd) ni de ReadEra (.bak)")


def buscar_copias(raiz, max_dirs=20000):
    """Copias de las lectoras en el almacenamiento (Moon+ *.mrstd, ReadEra*.bak), la más nueva primero."""
    out, n = [], 0
    for carpeta, dirs, archivos in os.walk(raiz):
        n += 1
        if n > max_dirs:
            break
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "Android"]
        if carpeta.count(os.sep) - str(raiz).count(os.sep) >= 6:
            dirs[:] = []
        for a in archivos:
            if a.lower().endswith(".mrstd") or (a.lower().startswith("readera") and a.lower().endswith(".bak")):
                p = Path(carpeta) / a
                try:
                    out.append({"ruta": str(p), "app": "Moon+ Reader" if a.lower().endswith(".mrstd") else "ReadEra",
                                "fecha": time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime)),
                                "mtime": p.stat().st_mtime})
                except OSError:
                    pass
    return sorted(out, key=lambda x: -x["mtime"])


# ---------------------------------------------------------------- lo guardado (carpeta de datos)
class Lectoras:
    def __init__(self, archivo):
        self.archivo = Path(archivo)
        self._datos, self._hora = None, 0

    def todo(self):
        try:
            m = self.archivo.stat().st_mtime
        except OSError:
            return {}
        if self._datos is None or m != self._hora:
            try:
                self._datos, self._hora = json.loads(self.archivo.read_text(encoding="utf-8")), m
            except (OSError, ValueError):
                self._datos = {}
        return self._datos

    def guardar(self, leido):
        d = dict(self.todo())
        d[leido["app"]] = leido | {"importado": time.strftime("%Y-%m-%d %H:%M")}
        tmp = self.archivo.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.archivo)
        self._datos = None

    def resumen(self):
        return [{"app": a, "libros": len(x.get("libros") or []), "carpetas": x.get("carpetas") or [],
                 "importado": x.get("importado")} for a, x in self.todo().items()]

    def datos_de(self, rutas, nombres):
        """Lo que saben las lectoras de una serie (sus archivos: rutas completas y nombres sin extensión)."""
        rutas, nombres = set(rutas), {n.casefold() for n in nombres}
        out = {"autores": [], "sinopsis": "", "generos": [], "portada": None, "leidos": 0, "favorito": False,
               "colecciones": []}
        for app, x in self.todo().items():
            for l in x.get("libros") or []:
                if l.get("ruta") in rutas:
                    if l.get("autor") and l["autor"] not in out["autores"]:
                        out["autores"].append(l["autor"])
                    out["sinopsis"] = out["sinopsis"] or l.get("sinopsis") or ""
                    out["generos"] += [g for g in l.get("generos") or [] if g not in out["generos"]]
                    if not out["portada"] and l.get("portada") and Path(l["portada"]).is_file():
                        out["portada"] = l["portada"]
                    out["favorito"] |= bool(l.get("favorito"))
                elif l.get("nombre") and l["nombre"].casefold() in nombres:
                    out["leidos"] += bool(l.get("leido"))
                    out["favorito"] |= bool(l.get("favorito"))
                    out["colecciones"] += [c for c in l.get("colecciones") or [] if c not in out["colecciones"]]
        return out
