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
- Kotatsu (.bk.zip): zip con favourites, categories e history en JSON. Como Mihon: se empareja por título.
- Perfect Viewer (perfectviewer.db, en /PerfectViewer o en su /PerfectViewer/backup): SQLite con cada archivo, su
  carpeta, la miniatura de su portada (sirve para los .cbr) y la página leída.
- Librera (*librera-backup.zip): zip con profile.Librera/…/app-Recent.json y app-Progress.json (lo leído).
- KOReader: no hace falta copia. Junto a cada libro deja <libro>.sdr/metadata.<ext>.lua con título, autores,
  sinopsis, etiquetas, porcentaje leído y estado; se lee al vuelo (koreader()).

Lo leído se guarda en la carpeta de datos (lectoras.json, por app; las portadas, en lectoras_portadas/) y se usa
en dos sitios:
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


# ---------------------------------------------------------------- Kotatsu
def _kotatsu(z):
    def cargar(n):
        k = next((x for x in z.namelist() if x.rsplit("/", 1)[-1] in (n, n + ".json")), None)
        try:
            return json.loads(z.read(k)) if k else []
        except ValueError:
            return []
    cats = {c.get("category_id", c.get("id")): c.get("title") or c.get("name") for c in cargar("categories")}
    por_id = {}
    for f in cargar("favourites"):
        m = f.get("manga") or {}
        x = por_id.setdefault(m.get("id") or f.get("manga_id"), {"m": m, "cats": [], "fav": True, "leido": None})
        if cats.get(f.get("category_id")):
            x["cats"].append(cats[f["category_id"]])
    for h in cargar("history"):
        m = h.get("manga") or {}
        x = por_id.setdefault(m.get("id") or h.get("manga_id"), {"m": m, "cats": [], "fav": False, "leido": None})
        x["leido"] = h.get("percent")
    libros = []
    for x in por_id.values():
        m = x["m"]
        if not m.get("title"):
            continue
        libros.append({"titulo": m["title"], "autor": m.get("author") or "", "dibujo": "", "sinopsis": m.get("description") or "",
                       "generos": [t.get("title") for t in m.get("tags") or [] if isinstance(t, dict) and t.get("title")],
                       "estado": {"ONGOING": "ONGOING", "FINISHED": "ENDED", "ABANDONED": "ABANDONED", "PAUSED": "HIATUS"}
                       .get(str(m.get("state") or "").upper()), "miniatura": m.get("large_cover_url") or m.get("cover_url") or "",
                       "fuente": m.get("source") or "", "url": m.get("public_url") or m.get("url") or "",
                       "favorito": x["fav"], "por_titulo": True, "categorias": x["cats"]})
    return {"app": "Kotatsu", "libros": libros, "carpetas": []}


# ---------------------------------------------------------------- Perfect Viewer
def _perfect(datos):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "pv.db"
        p.write_bytes(datos)
        c = sqlite3.connect(p)
        try:
            filas = c.execute("select book_path, book_author, isdirectory, book_cover from bookfolder").fetchall()
            try:
                hist = c.execute("select relative_path, read_page, total_page from bookhistory2").fetchall()
            except sqlite3.Error:
                hist = []
        except sqlite3.Error:
            raise ValueError("no es la base de datos de Perfect Viewer (perfectviewer.db)")
        finally:
            c.close()
    libros, carpetas = [], set()
    for ruta, autor, es_dir, portada in filas:
        if not ruta:
            continue
        ruta = _ruta(ruta)
        if es_dir:
            if not ruta.endswith(".sdr"):
                carpetas.add(str(Path(ruta).parent))
            continue
        if Path(ruta).suffix.lower() not in EXT:
            continue
        l = {"ruta": ruta, "titulo": Path(ruta).stem, "autor": (autor or "").strip(), "sinopsis": "", "generos": [],
             "portada": "", "favorito": False}
        if portada and portada[:3] == b"\xff\xd8\xff":
            l["_jpeg"] = bytes(portada)               # guardar() la escribe en lectoras_portadas/
        libros.append(l)
    for rel, pag, total in hist:                  # rutas relativas a una carpeta que no dice: por el final
        l = next((x for x in libros if x["ruta"].endswith(rel or "\0")), None)
        if l and total and pag:                   # página 0: sin abrir
            l["progreso"] = round(100 * (pag + 1) / total, 1)
            l["leido"] = pag + 1 >= total
    return {"app": "Perfect Viewer", "libros": libros, "carpetas": sorted(carpetas)}


# ---------------------------------------------------------------- Librera
def _librera(z):
    def cargar(fin):
        k = next((x for x in z.namelist() if x.endswith(fin)), None)
        try:
            return json.loads(z.read(k)) if k else None
        except ValueError:
            return None
    casa = os.environ.get("COMICS_CASA") or "/storage/emulated/0"
    rutas = {}
    for r in cargar("app-Recent.json") or []:
        p = re.sub(r"^internal-storage:", casa, r.get("path") or "")
        if p:
            rutas[Path(p).name] = p
    favoritos = set()
    for k in [x for x in z.namelist() if re.search(r"app-(Favorite|Starred)\w*\.json$", x)]:
        for r in json.loads(z.read(k)) or []:
            p = r.get("path") if isinstance(r, dict) else None
            if p:
                favoritos.add(Path(p).name)
    libros = []
    for nombre, x in (cargar("app-Progress.json") or {}).items():
        p = (x or {}).get("p") or 0
        libros.append({"nombre": Path(nombre).stem, "ruta": rutas.get(nombre), "leido": p >= 0.99,
                       "progreso": round(100 * p, 1), "favorito": nombre in favoritos, "colecciones": []})
    for nombre, ruta in rutas.items():
        if not any(l["ruta"] == ruta for l in libros):
            libros.append({"nombre": Path(nombre).stem, "ruta": ruta, "leido": False, "favorito": nombre in favoritos,
                           "colecciones": []})
    carpetas = sorted({str(Path(l["ruta"]).parent.parent) for l in libros if l.get("ruta")
                       and Path(l["ruta"]).suffix.lower() in COMIC})
    return {"app": "Librera", "libros": libros, "carpetas": carpetas}


# ---------------------------------------------------------------- KOReader (al vuelo, sin copia)
def _lua_cadena(texto, clave):
    """El valor de ["clave"] = "…" en un .lua de KOReader (cadenas con \\ al final de línea = salto de línea)."""
    m = re.search(r'\["' + re.escape(clave) + r'"\]\s*=\s*"', texto)
    if not m:
        return ""
    out, i = [], m.end()
    while i < len(texto):
        c = texto[i]
        if c == "\\" and i + 1 < len(texto):
            n = texto[i + 1]
            out.append({"n": "\n", "t": "\t", "\n": "\n"}.get(n, n))
            i += 2
            continue
        if c == '"':
            break
        out.append(c)
        i += 1
    return "".join(out).strip()


_ko_cache = {}


def koreader(ruta):
    """Lo que KOReader sabe de un libro, de <libro>.sdr/metadata.<ext>.lua (a su lado), o None."""
    p = Path(ruta)
    lua = p.with_suffix(".sdr") / f"metadata{p.suffix.lower()}.lua"
    try:
        m = lua.stat().st_mtime
    except OSError:
        return None
    if _ko_cache.get(str(lua), (None,))[0] == m:
        return _ko_cache[str(lua)][1]
    try:
        t = lua.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    pct = re.search(r'\["percent_finished"\]\s*=\s*([\d.]+)', t)
    estado = _lua_cadena(t, "status")
    d = {"titulo": _lua_cadena(t, "title"), "autores": [a for a in _lua_cadena(t, "authors").splitlines() if a.strip()],
         "sinopsis": re.sub(r"<[^>]+>", "", _lua_cadena(t, "description")),
         "generos": [k for k in _lua_cadena(t, "keywords").splitlines() if k.strip()],
         "progreso": round(100 * float(pct.group(1)), 1) if pct else None,
         "leido": estado == "complete" or bool(pct and float(pct.group(1)) >= 0.99)}
    _ko_cache[str(lua)] = (m, d)
    return d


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


NO_ES = "no es una copia de Moon+ Reader (.mrstd), ReadEra (.bak), Mihon (.tachibk), Kotatsu (.bk.zip), " \
        "Librera (librera-backup.zip) ni la base de Perfect Viewer (perfectviewer.db)"


def leer(datos):
    """{app, libros, carpetas} de una copia de Moon+ (.mrstd), ReadEra (.bak), Mihon y familia (.tachibk), Kotatsu
    (.bk.zip), Librera (librera-backup.zip) o la base de Perfect Viewer (perfectviewer.db)."""
    if datos[:16] == b"SQLite format 3\x00":
        return _perfect(datos)
    if datos[:2] == b"\x1f\x8b":                     # gzip: Mihon, Kahon, TachiyomiSY…
        try:
            return _mihon(datos)
        except (OSError, ValueError, IndexError, EOFError):
            raise ValueError("la copia de Mihon no se puede leer")
    try:
        z = zipfile.ZipFile(io.BytesIO(datos))
    except zipfile.BadZipFile:
        raise ValueError(NO_ES)
    with z:
        nombres = z.namelist()
        if any(n.endswith("_names.list") for n in nombres):
            return _moon(z)
        if any(re.fullmatch(r"docs_\d+\.json", n) for n in nombres) or "meta.json" in nombres:
            return _readera(z)
        if any("profile.Librera" in n for n in nombres):
            return _librera(z)
        if any(n.rsplit("/", 1)[-1] in ("favourites", "favourites.json", "history", "history.json") for n in nombres):
            return _kotatsu(z)
    raise ValueError(NO_ES)


def es_copia(nombre):
    n = nombre.lower()
    return n.endswith((".mrstd", ".tachibk", ".proto.gz", ".bk.zip", "librera-backup.zip")) or n == "perfectviewer.db" \
        or (n.startswith("readera") and n.endswith(".bak")) or (n.startswith("kotatsu") and n.endswith(".zip"))


def app_de(nombre):
    n = nombre.lower()
    return "Moon+ Reader" if n.endswith(".mrstd") else "ReadEra" if n.endswith(".bak") else \
        "Perfect Viewer" if n.endswith(".db") else "Librera" if "librera" in n else \
        "Kotatsu" if n.endswith(".zip") else "Kahon" if "kahon" in n else "Mihon"


def buscar_copias(raiz, max_dirs=20000):
    """Copias de las lectoras en el almacenamiento (Moon+ *.mrstd, ReadEra*.bak, Mihon *.tachibk), la más nueva primero."""
    out, n = [], 0
    for carpeta, dirs, archivos in os.walk(raiz):
        n += 1
        if n > max_dirs:
            break
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "Android" and not d.endswith(".sdr")]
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
        jpegs = [l for l in leido["libros"] if l.get("_jpeg")]    # miniaturas que trae la copia (Perfect Viewer)
        if jpegs:
            self.carpeta_portadas().mkdir(parents=True, exist_ok=True)
            for l in jpegs:
                q = self._miniatura(app + ":" + l["ruta"])
                q.write_bytes(l.pop("_jpeg"))
                l["portada"] = str(q)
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
        leidos = set()                                   # por archivo: dos apps que lo marcan cuentan una vez
        for app, x in self.todo().items():
            for l in x.get("libros") or []:
                if "capitulos" in l or l.get("por_titulo"):     # Mihon y familia, Kotatsu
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
                if l.get("ruta") in rutas and "sinopsis" in l:     # Moon+, Perfect Viewer
                    if l.get("leido"):
                        leidos.add(Path(l["ruta"]).stem.casefold())
                    if l.get("autor") and l["autor"] not in out["autores"]:
                        out["autores"].append(l["autor"])
                    out["sinopsis"] = out["sinopsis"] or l.get("sinopsis") or ""
                    out["generos"] += [g for g in l.get("generos") or [] if g not in out["generos"]]
                    if not out["portada"] and l.get("portada") and Path(l["portada"]).is_file():
                        out["portada"] = l["portada"]
                    out["favorito"] |= bool(l.get("favorito"))
                elif l.get("ruta") in rutas or (l.get("nombre") and l["nombre"].casefold() in nombres):   # ReadEra, Librera
                    if l.get("leido"):
                        leidos.add((l.get("nombre") or Path(l["ruta"]).stem).casefold())
                    out["favorito"] |= bool(l.get("favorito"))
                    out["colecciones"] += [c for c in l.get("colecciones") or [] if c not in out["colecciones"]]
        for r in sorted(rutas):                          # KOReader: junto a cada archivo, sin importar nada
            k = koreader(r)
            if not k:
                continue
            out["autores"] += [a for a in k["autores"] if a not in out["autores"]]
            out["sinopsis"] = out["sinopsis"] or k["sinopsis"]
            out["generos"] += [g for g in k["generos"] if g not in out["generos"]]
            if k["leido"]:
                leidos.add(Path(r).stem.casefold())
        out["leidos"] = len(leidos)
        return out
