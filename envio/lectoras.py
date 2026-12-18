"""Biblioteca de las apps lectoras de Android (Moon+ Reader, ReadEra, Mihon y sus parientes), a partir de las
copias que exportan.

Android no deja leer los datos de otra app, pero las dos exportan copias al almacenamiento compartido:
- Moon+ Reader (.mrstd): zip con su base de datos (mrbooks.db, tabla books): ruta de cada libro, título, autor,
  sinopsis, categoría, favorito y la portada que guarda en /sdcard/Books/.MoonReader (almacenamiento compartido).
- ReadEra (.bak): zip con docs_*.json (nombre de archivo, sha1, leído, favorito…), colls.json (colecciones) y
  prefs.xml (las carpetas que escanea).
- Mihon, Kahon, TachiyomiSY, J2K, Komikku… (.tachibk o .proto.gz): protobuf con gzip. Cada serie: título, autor,
  dibujante, sinopsis, géneros, estado, miniatura, capítulos leídos y categorías. Se emparejan con las carpetas por
  título (o por el nombre de la carpeta, en la fuente «Local»). Las miniaturas que se pueden bajar sin contraseña
  se guardan en la carpeta de datos (lectoras_portadas/).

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
import unicodedata
from pathlib import Path

EXT = {".cbz", ".cbr", ".cb7", ".cbt", ".pdf", ".epub", ".zip", ".rar", ".7z", ".mobi", ".azw3", ".fb2", ".djvu"}
COMIC = {".cbz", ".cbr", ".cb7", ".cbt"}


def _norma(s):
    """Para comparar títulos: sin acentos, mayúsculas, signos ni lo que va entre paréntesis («Blacksad (2000)»)."""
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", s or "")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", s))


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


# ---------------------------------------------------------------- Mihon y familia (Tachiyomi)
def _varint(b, i):
    r = s = 0
    while True:
        x = b[i]
        i += 1
        r |= (x & 0x7f) << s
        s += 7
        if x < 0x80:
            return r, i


def _pb(b):
    """Campos de un mensaje protobuf: {número: [valores]} (los de longitud, como bytes)."""
    out, i = {}, 0
    while i < len(b):
        k, i = _varint(b, i)
        n, t = k >> 3, k & 7
        if t == 0:
            v, i = _varint(b, i)
        elif t == 1:
            v, i = b[i:i + 8], i + 8
        elif t == 5:
            v, i = b[i:i + 4], i + 4
        elif t == 2:
            l, i = _varint(b, i)
            v, i = b[i:i + l], i + l
        else:
            raise ValueError("protobuf no válido")
        out.setdefault(n, []).append(v)
    return out


def _txt(m, n):
    v = m.get(n)
    return v[0].decode("utf-8", "replace").strip() if v else ""


MIHON_ESTADO = {1: "ONGOING", 2: "ENDED", 4: "ENDED", 5: "ABANDONED", 6: "HIATUS"}


def _mihon(datos):
    import gzip
    b = _pb(gzip.decompress(datos))
    categorias = {}
    for c in b.get(2, []):
        c = _pb(c)
        categorias[c.get(2, [0])[0]] = _txt(c, 1)
    fuentes = {}
    for f in b.get(101, []):
        f = _pb(f)
        fuentes[f.get(2, [0])[0]] = _txt(f, 1)
    libros = []
    for m in b.get(1, []):
        m = _pb(m)
        caps = [_pb(c) for c in m.get(16, [])]
        fuente = m.get(1, [None])[0]
        libros.append({"titulo": _txt(m, 3), "autor": _txt(m, 5), "dibujo": _txt(m, 4), "sinopsis": _txt(m, 6),
                       "generos": [g.decode("utf-8", "replace").strip() for g in m.get(7, []) if g.strip()],
                       "estado": MIHON_ESTADO.get(m.get(8, [0])[0]), "miniatura": _txt(m, 9),
                       "local": fuente == 0, "url": _txt(m, 2), "fuente": fuentes.get(fuente) or ("Local" if fuente == 0 else ""),
                       "favorito": bool(m.get(100, [1])[0]), "capitulos": len(caps),
                       "leidos": sum(1 for c in caps if c.get(4, [0])[0]),
                       "categorias": [categorias[c] for c in m.get(17, []) if categorias.get(c)]})
    return {"app": "Mihon", "libros": libros, "carpetas": []}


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
    """{app, libros, carpetas} de una copia de Moon+ (.mrstd), ReadEra (.bak) o Mihon y familia (.tachibk)."""
    if datos[:2] == b"\x1f\x8b":                     # gzip: Mihon, Kahon, TachiyomiSY…
        try:
            return _mihon(datos)
        except (OSError, ValueError, IndexError, EOFError):
            raise ValueError("la copia de Mihon no se puede leer")
    try:
        z = zipfile.ZipFile(io.BytesIO(datos))
    except zipfile.BadZipFile:
        raise ValueError("no es una copia de Moon+ Reader (.mrstd), ReadEra (.bak) ni Mihon (.tachibk)")
    with z:
        nombres = z.namelist()
        if any(n.endswith("_names.list") for n in nombres):
            return _moon(z)
        if any(re.fullmatch(r"docs_\d+\.json", n) for n in nombres) or "meta.json" in nombres:
            return _readera(z)
    raise ValueError("no es una copia de Moon+ Reader (.mrstd), ReadEra (.bak) ni Mihon (.tachibk)")


def es_copia(nombre):
    n = nombre.lower()
    return n.endswith((".mrstd", ".tachibk", ".proto.gz")) or (n.startswith("readera") and n.endswith(".bak"))


def app_de(nombre):
    n = nombre.lower()
    return "Moon+ Reader" if n.endswith(".mrstd") else "ReadEra" if n.endswith(".bak") else \
        "Kahon" if "kahon" in n else "Mihon"


def buscar_copias(raiz, max_dirs=20000):
    """Copias de las lectoras en el almacenamiento (Moon+ *.mrstd, ReadEra*.bak, Mihon *.tachibk), la más nueva primero."""
    out, n = [], 0
    for carpeta, dirs, archivos in os.walk(raiz):
        n += 1
        if n > max_dirs:
            break
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "Android"]
        if carpeta.count(os.sep) - str(raiz).count(os.sep) >= 6:
            dirs[:] = []
        for a in archivos:
            if es_copia(a):
                p = Path(carpeta) / a
                try:
                    out.append({"ruta": str(p), "app": app_de(a),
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

    def guardar(self, leido, app=None):
        """app: con qué nombre se guarda (Mihon y Kahon usan el mismo formato)."""
        app = app or leido["app"]
        leido = dict(leido, app=app)
        d = dict(self.todo())
        d[app] = leido | {"importado": time.strftime("%Y-%m-%d %H:%M")}
        tmp = self.archivo.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.archivo)
        self._datos = None
        if any(l.get("miniatura") for l in leido["libros"]):
            import threading
            threading.Thread(target=self._miniaturas, args=(leido["libros"],), daemon=True, name="lectoras").start()

    def carpeta_portadas(self):
        return self.archivo.with_name("lectoras_portadas")

    def _miniatura(self, url):
        import hashlib
        return self.carpeta_portadas() / (hashlib.sha1(url.encode()).hexdigest()[:20] + ".jpg")

    def _miniaturas(self, libros):
        """Baja las miniaturas de Mihon que se pueden bajar sin contraseña (las de Komga, por ejemplo, no)."""
        import requests
        self.carpeta_portadas().mkdir(exist_ok=True)
        for l in libros[:500]:
            u = l.get("miniatura") or ""
            p = self._miniatura(u) if u.startswith("http") else None
            if not p or p.exists():
                continue
            try:
                r = requests.get(u, timeout=8, headers={"User-Agent": "Mozilla/5.0 (Android) comics-telegram"})
                if r.ok and r.headers.get("Content-Type", "").startswith("image/") and len(r.content) > 2000:
                    p.write_bytes(r.content)
            except requests.RequestException:
                pass

    def resumen(self):
        return [{"app": a, "libros": len(x.get("libros") or []), "carpetas": x.get("carpetas") or [],
                 "importado": x.get("importado")} for a, x in self.todo().items()]

    def datos_de(self, rutas, nombres, titulo="", carpeta=""):
        """Lo que saben las lectoras de una serie: sus archivos (rutas completas y nombres sin extensión), su título
        y el nombre de su carpeta (las series de Mihon se emparejan por título)."""
        rutas, nombres = set(rutas), {n.casefold() for n in nombres}
        claves = {_norma(titulo), _norma(carpeta)} - {""}
        out = {"autores": [], "dibujo": [], "sinopsis": "", "generos": [], "portada": None, "leidos": 0,
               "favorito": False, "colecciones": [], "estado": None, "todo_leido": False}
        for app, x in self.todo().items():
            for l in x.get("libros") or []:
                if "capitulos" in l:                       # Mihon y familia
                    if _norma(l.get("titulo")) not in claves:
                        continue
                    for k, campo in (("autor", "autores"), ("dibujo", "dibujo")):
                        for n in re.split(r",\s*", l.get(k) or ""):
                            if n.strip() and n.strip() not in out[campo]:
                                out[campo].append(n.strip())
                    out["sinopsis"] = out["sinopsis"] or l.get("sinopsis") or ""
                    out["generos"] += [g for g in l.get("generos") or [] if g not in out["generos"]]
                    out["estado"] = out["estado"] or l.get("estado")
                    out["favorito"] |= bool(l.get("favorito"))
                    out["colecciones"] += [c for c in l.get("categorias") or [] if c not in out["colecciones"]]
                    out["todo_leido"] |= bool(l.get("capitulos")) and l.get("leidos") == l.get("capitulos")
                    p = self._miniatura(l["miniatura"]) if (l.get("miniatura") or "").startswith("http") else None
                    if not out["portada"] and p and p.is_file():
                        out["portada"] = str(p)
                    continue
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
