"""Biblioteca de cómics en carpetas, sin Komga (CARPETAS en el .env).

Responde a las mismas peticiones que la API de Komga que usa la web (api(ruta, **params) da los mismos campos),
así el resto del programa no distingue una de otra.

- Biblioteca: cada carpeta de CARPETAS ("Nombre=/ruta;Otra=/otra/ruta", o solo "/ruta": se llama como la carpeta).
- Serie: cada carpeta con cómics directamente dentro, a cualquier profundidad. Un archivo suelto en la raíz de una
  biblioteca, o en su carpeta de tomos sueltos (CARPETA_SUELTOS, p. ej. «Sueltos»), es una serie de un solo tomo
  (como los one-shots de Komga y su «directorio de one-shots»).
- Datos de la serie, por orden: .ficha.json (los escribe esta web: sinopsis corregida, autores y datos de
  «Recibir»), series.json (formato Mylar, el que lee Komga), el ComicInfo.xml de dentro del primer .cbz y lo que
  saben las apps lectoras importadas (lectoras.py: Moon+ Reader, ReadEra).
  En una serie de un tomo suelto, la ficha es .<nombre del archivo>.ficha.json, a su lado.
- Portada: cover.jpg / cover.png / folder.jpg (o <nombre del archivo>.jpg en un tomo suelto); si no hay, la
  que guardó Moon+ Reader (lectoras.py) y si no, la primera página del primer archivo. CBZ y EPUB se abren con Python; CBR, CB7 y demás con 7z, bsdtar o unrar
  (el primero que haya); PDF con pdftoppm.
- Huella de cada archivo (fileHash, para reenganchar marcas si se mueve): tamaño y los primeros y últimos 64 KB.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import requests

EXT = {".cbz", ".cbr", ".cb7", ".cbt", ".pdf", ".epub", ".zip", ".rar", ".7z"}
IMAGEN = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
PORTADAS = ("cover.jpg", "cover.jpeg", "cover.png", "cover.webp", "folder.jpg", "folder.png", "poster.jpg")
ESTADO_MYLAR = {"ENDED": "Ended", "ONGOING": "Continuing", "ABANDONED": "Cancelled", "HIATUS": "Hiatus"}
ESTADO_DE_MYLAR = {"ended": "ENDED", "continuing": "ONGOING", "cancelled": "ABANDONED", "hiatus": "HIATUS"}


def _id(*partes):
    return hashlib.sha1("\0".join(partes).encode()).hexdigest()[:16]


def orden_natural(s):
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"(\d+)", s.lower()) if x]


def norma(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", s))


def tam(n):
    for u in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or u == "GiB":
            return f"{n:.1f} {u}" if u != "B" else f"{n} B"
        n /= 1024


def buscar_herramientas():
    """7z (también 7za, 7zz de Mac y el 7-Zip de Windows aunque no esté en el PATH), bsdtar (en Mac, su tar),
    unrar y pdftoppm. En la app de Android, ninguno: lanzar procesos desde la app no es fiable."""
    h = {x: shutil.which(x) for x in ("7z", "7za", "7zz", "bsdtar", "unrar", "pdftoppm")}
    if os.environ.get("COMICS_ANDROID") == "1":
        return dict.fromkeys(h)
    if os.name == "nt" and not (h["7z"] or h["7za"]):
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            p = Path(base or "") / "7-Zip" / "7z.exe"
            if base and p.is_file():
                h["7z"] = str(p)
                break
    if not h["bsdtar"] and shutil.which("tar"):
        try:
            v = subprocess.run([shutil.which("tar"), "--version"], capture_output=True, text=True, timeout=10).stdout
            if "bsdtar" in v:
                h["bsdtar"] = shutil.which("tar")
        except (OSError, subprocess.SubprocessError):
            pass
    return h


def no_encontrado(que):
    r = requests.Response()
    r.status_code = 404
    return requests.HTTPError(f"404: {que} no está en las carpetas", response=r)


class Carpetas:
    def __init__(self, definicion, cache, huellas=None, lectoras=None, sueltos=""):
        """definicion: valor de CARPETAS; cache: carpeta para miniaturas; huellas: tabla (almacen.Tabla) opcional
        donde guardar las huellas de los archivos entre arranques."""
        self.libs = []
        for parte in (x.strip() for x in definicion.split(";")):
            if not parte:
                continue
            nombre, sep, ruta = parte.partition("=")
            if not sep:
                nombre, ruta = "", parte
            ruta = Path(os.path.expanduser(ruta.strip())).resolve()
            nombre = nombre.strip() or ruta.name
            self.libs.append({"id": "l" + _id(nombre)[:10], "name": nombre, "root": str(ruta)})
        self.cache = Path(cache) / "carpetas"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.huellas = huellas
        self.lectoras = lectoras        # lectoras.Lectoras, o None
        self.sueltos = (sueltos or "").strip().strip("/\\")     # subcarpeta de tomos sueltos («Sueltos»), o ""
        self._indice, self._hora = None, 0
        self._cerrojo = threading.Lock()
        self.herramientas = buscar_herramientas()

    # ---------------------------------------------------------------- índice de series y libros
    def olvidar(self):
        self._hora = 0

    def indice(self):
        """{series: {id: serie}, libros: {id: libro}}, con caché de 60 s (olvidar() lo rehace)."""
        with self._cerrojo:
            if self._indice is None or time.time() - self._hora > 60:
                self._indice, self._hora = self._escanear(), time.time()
            return self._indice

    def _escanear(self):
        series, libros = {}, {}
        for lib in self.libs:
            raiz = Path(lib["root"])
            if not raiz.is_dir():
                continue
            for carpeta, dirs, archivos in os.walk(raiz):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                comics = sorted((a for a in archivos if Path(a).suffix.lower() in EXT and not a.startswith(".")),
                                key=orden_natural)
                if not comics:
                    continue
                c = Path(carpeta)
                unico = c == raiz or (self.sueltos and c == raiz / self.sueltos)
                grupos = [[a] for a in comics] if unico else [comics]     # tomos sueltos: uno por serie
                for grupo in grupos:
                    clave = str((c / grupo[0]) if unico else c)
                    sid = "s" + _id(lib["id"], clave)
                    s = {"id": sid, "libraryId": lib["id"], "url": clave, "carpeta": str(c), "oneshot": unico,
                         "nombre": Path(grupo[0]).stem if unico else c.name, "libros": []}
                    for a in grupo:
                        p = c / a
                        try:
                            st = p.stat()
                        except OSError:
                            continue
                        bid = "b" + _id(lib["id"], str(p))
                        libros[bid] = {"id": bid, "seriesId": sid, "libraryId": lib["id"], "url": str(p),
                                       "name": p.stem, "sizeBytes": st.st_size, "size": tam(st.st_size),
                                       "mtime": st.st_mtime_ns}
                        s["libros"].append(bid)
                    if s["libros"]:
                        series[sid] = s
        return {"series": series, "libros": libros}

    # ---------------------------------------------------------------- datos de una serie
    def _ruta_ficha(self, s):
        if s["oneshot"]:
            p = Path(s["url"])
            return p.with_name(f".{p.stem}.ficha.json")
        return Path(s["carpeta"]) / ".ficha.json"

    def _leer_json(self, p):
        try:
            return json.loads(Path(p).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def ficha(self, s):
        return self._leer_json(self._ruta_ficha(s))

    def _guardar_ficha(self, s, d):
        p = self._ruta_ficha(s)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)

    def _mylar(self, s):
        if s["oneshot"]:
            return {}
        return (self._leer_json(Path(s["carpeta"]) / "series.json").get("metadata") or {})

    def _comicinfo(self, ruta):
        """Campos del ComicInfo.xml de un .cbz (vacío si no es zip o no lo lleva)."""
        try:
            with zipfile.ZipFile(ruta) as z:
                nombre = next((n for n in z.namelist() if n.lower().endswith("comicinfo.xml")), None)
                if not nombre:
                    return {}
                raiz = ET.fromstring(z.read(nombre))
        except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError):
            return {}
        return {e.tag: (e.text or "").strip() for e in raiz if (e.text or "").strip()}

    def _autores_ci(self, ci):
        out = []
        for campo, rol in (("Writer", "writer"), ("Penciller", "penciller"), ("Inker", "inker"), ("Colorist", "colorist")):
            out += [{"name": n.strip(), "role": rol} for n in ci.get(campo, "").split(",") if n.strip()]
        return out

    def _fecha_ci(self, ci):
        y = ci.get("Year", "")
        if not re.fullmatch(r"\d{4}", y):
            return None
        m, d = ci.get("Month", ""), ci.get("Day", "")
        return f"{y}-{int(m):02d}-{int(d) if d.isdigit() else 1:02d}" if m.isdigit() else f"{y}-01-01"

    def _de_lectoras(self, s, idx):
        if not self.lectoras:
            return {}
        bs = [idx["libros"][b] for b in s["libros"]]
        return self.lectoras.datos_de([b["url"] for b in bs], [b["name"] for b in bs], s["nombre"],
                                      "" if s["oneshot"] else Path(s["carpeta"]).name)

    def _serie_komga(self, s, idx):
        f, my, le = self.ficha(s), self._mylar(s), self._de_lectoras(s, idx)
        ci = {}
        primero = idx["libros"][s["libros"][0]]
        if Path(primero["url"]).suffix.lower() in (".cbz", ".zip"):
            ci = self._comicinfo(primero["url"])
        autores = self._autores_ci(ci) or [{"name": n, "role": "writer"} for n in le.get("autores") or []] + \
            [{"name": n, "role": "penciller"} for n in le.get("dibujo") or []]
        for campo, rol in (("dibujo", "penciller"), ("guion", "writer")):     # la ficha manda sobre el ComicInfo.xml
            if f.get(campo):
                autores = [{"name": n, "role": rol} for n in f[campo]] + [a for a in autores if a["role"] != rol]
        titulo = f.get("titulo") or s["nombre"]
        fecha = f.get("fecha") or (f"{my['year']}-01-01" if str(my.get("year") or "").isdigit() else None) or \
            self._fecha_ci(ci)
        if fecha and re.fullmatch(r"\d{4}", fecha):
            fecha += "-01-01"
        elif fecha and re.fullmatch(r"\d{4}-\d{2}", fecha):
            fecha += "-01"
        resumen = f.get("sinopsis") or my.get("description_text") or my.get("description_formatted") or ci.get("Summary") \
            or le.get("sinopsis") or ""
        estado = f.get("estado") or ESTADO_DE_MYLAR.get(str(my.get("status") or "").lower()) or le.get("estado")
        generos = f.get("generos") or [g.strip() for g in ci.get("Genre", "").split(",") if g.strip()] or le.get("generos") or []
        etiquetas = list(f.get("etiquetas") or []) + (["Favorito"] if le.get("favorito") else []) + \
            (["Leído"] if le.get("todo_leido") or (le.get("leidos") and le["leidos"] >= len(s["libros"])) else []) + \
            [c for c in le.get("colecciones") or [] if c not in (f.get("etiquetas") or [])]
        return {"id": s["id"], "libraryId": s["libraryId"], "url": s["url"], "name": s["nombre"],
                "booksCount": len(s["libros"]), "oneshot": s["oneshot"],
                "metadata": {"title": titulo, "titleSort": titulo, "summary": resumen,
                             "summaryLock": bool(f.get("sinopsis_bloqueada")),
                             "genres": [g.lower() for g in generos], "tags": [t.lower() for t in etiquetas],
                             "ageRating": f.get("edad"), "publisher": f.get("editorial") or my.get("publisher") or ci.get("Publisher") or "",
                             "totalBookCount": f.get("total") or my.get("total_issues"), "status": estado,
                             "links": f.get("enlaces") or []},
                "booksMetadata": {"authors": autores, "releaseDate": fecha, "summary": resumen}}

    def _libro_komga(self, b, con_ci=False):
        ci = self._comicinfo(b["url"]) if con_ci and Path(b["url"]).suffix.lower() in (".cbz", ".zip") else {}
        return {"id": b["id"], "seriesId": b["seriesId"], "libraryId": b["libraryId"], "url": b["url"],
                "name": b["name"], "sizeBytes": b["sizeBytes"], "size": b["size"], "fileHash": self.huella(b),
                "metadata": {"title": ci.get("Title") or b["name"], "number": ci.get("Number") or "",
                             "authors": self._autores_ci(ci), "releaseDate": self._fecha_ci(ci),
                             "summary": ci.get("Summary") or ""}}

    # ---------------------------------------------------------------- huellas
    def huella(self, b):
        clave = b["url"]
        if self.huellas is not None:
            h = self.huellas.get(clave)
            if h and h.get("bytes") == b["sizeBytes"] and h.get("mtime") == b["mtime"]:
                return h["hash"]
        try:
            with open(b["url"], "rb") as f:
                sha = hashlib.sha1(str(b["sizeBytes"]).encode())
                sha.update(f.read(65536))
                if b["sizeBytes"] > 131072:
                    f.seek(-65536, os.SEEK_END)
                    sha.update(f.read(65536))
        except OSError:
            return None
        h = sha.hexdigest()[:32]
        if self.huellas is not None:
            self.huellas.put(clave, {"bytes": b["sizeBytes"], "mtime": b["mtime"], "hash": h})
        return h

    # ---------------------------------------------------------------- la «API»
    def api(self, ruta, **params):
        idx = self.indice()
        partes = ruta.strip("/").split("/")
        if partes == ["libraries"]:
            return [dict(l) for l in self.libs]
        if partes == ["series"]:
            q = norma(params.get("search") or "")
            todas = [self._serie_komga(s, idx) for s in idx["series"].values()
                     if not q or q in norma(s["nombre"]) or q in norma(self.ficha(s).get("titulo") or "")]
            todas.sort(key=lambda s: orden_natural(s["metadata"]["titleSort"]))
            return {"content": todas, "totalElements": len(todas)}
        if partes == ["books"]:
            return {"content": [self._libro_komga(b) for b in idx["libros"].values()]}
        if len(partes) >= 2 and partes[0] == "series":
            s = idx["series"].get(partes[1])
            if not s:
                raise no_encontrado("esa serie")
            if len(partes) == 2:
                return self._serie_komga(s, idx)
            if partes[2] == "books":
                return {"content": [self._libro_komga(idx["libros"][b], con_ci=True) for b in s["libros"]]}
        if len(partes) == 2 and partes[0] == "books":
            b = idx["libros"].get(partes[1])
            if not b:
                raise no_encontrado("ese libro")
            return self._libro_komga(b, con_ci=True)
        raise no_encontrado(ruta)

    def bibliotecas(self):
        return [{"id": l["id"], "nombre": l["name"], "carpeta": l["root"]} for l in self.libs if Path(l["root"]).is_dir()]

    def ruta_libro(self, bid):
        b = self.indice()["libros"].get(bid)
        if not b:
            raise no_encontrado("ese libro")
        return Path(b["url"])

    # ---------------------------------------------------------------- imágenes
    def _primera_imagen(self, ruta):
        """Bytes de la primera página (imagen) de un archivo de cómic, o None."""
        ruta = Path(ruta)
        ext = ruta.suffix.lower()
        if ext == ".pdf":
            if not self.herramientas["pdftoppm"]:
                return None
            r = subprocess.run([self.herramientas["pdftoppm"], "-jpeg", "-singlefile", "-f", "1", "-l", "1",
                                "-scale-to", "2000", str(ruta)], capture_output=True, timeout=120)
            return r.stdout or None
        if zipfile.is_zipfile(ruta):
            with zipfile.ZipFile(ruta) as z:
                nombres = [n for n in z.namelist() if Path(n).suffix.lower() in IMAGEN and "__macosx" not in n.lower()]
                if ext == ".epub":
                    portada = [n for n in nombres if "cover" in n.lower()]
                    nombres = portada or nombres
                if not nombres:
                    return None
                return z.read(sorted(nombres, key=orden_natural)[0])
        return self._primera_imagen_externa(ruta)

    def _primera_imagen_externa(self, ruta):
        """CBR, CB7… con la herramienta que haya: lista los archivos y saca la primera imagen."""
        h = self.herramientas
        siete = h["7z"] or h["7za"] or h["7zz"]
        try:
            if siete:
                r = subprocess.run([siete, "l", "-ba", "-slt", str(ruta)], capture_output=True, text=True, timeout=120)
                nombres = [l[7:] for l in r.stdout.splitlines() if l.startswith("Path = ")]
                sacar = lambda n: [siete, "e", "-so", str(ruta), n]
            elif h["bsdtar"]:
                r = subprocess.run([h["bsdtar"], "-tf", str(ruta)], capture_output=True, text=True, timeout=120)
                nombres = r.stdout.splitlines()
                sacar = lambda n: [h["bsdtar"], "-xOf", str(ruta), n]
            elif h["unrar"]:
                r = subprocess.run([h["unrar"], "lb", str(ruta)], capture_output=True, text=True, timeout=120)
                nombres = r.stdout.splitlines()
                sacar = lambda n: [h["unrar"], "p", "-inul", str(ruta), n]
            else:
                return None
            nombres = [n for n in nombres if Path(n).suffix.lower() in IMAGEN and "__macosx" not in n.lower()]
            if not nombres:
                return None
            r = subprocess.run(sacar(sorted(nombres, key=orden_natural)[0]), capture_output=True, timeout=120)
            return r.stdout or None
        except (OSError, subprocess.SubprocessError):
            return None

    def _cache(self, clave, hacer):
        p = self.cache / (hashlib.sha1(clave.encode()).hexdigest() + ".img")
        if p.exists():
            return p.read_bytes() or None
        datos = hacer()
        p.write_bytes(datos or b"")          # vacío = no hay imagen (no se vuelve a intentar)
        return datos

    def pagina1(self, bid):
        b = self.indice()["libros"].get(bid)
        if not b:
            raise no_encontrado("ese libro")
        return self._cache(f"p1|{b['url']}|{b['mtime']}", lambda: self._primera_imagen(b["url"]))

    def portada_serie(self, sid):
        s = self.indice()["series"].get(sid)
        if not s:
            raise no_encontrado("esa serie")
        c = Path(s["carpeta"])
        candidatas = [Path(s["url"]).with_suffix(e) for e in (".jpg", ".jpeg", ".png")] if s["oneshot"] \
            else [c / n for n in PORTADAS]
        for p in candidatas:
            if p.is_file():
                return p.read_bytes()
        de_lectora = self._de_lectoras(s, self.indice()).get("portada")    # la que guardó Moon+ Reader
        if de_lectora:
            try:
                return Path(de_lectora).read_bytes()
            except OSError:
                pass
        return self.pagina1(s["libros"][0])

    # ---------------------------------------------------------------- escribir datos
    def poner_sinopsis(self, sid, texto):
        s = self.indice()["series"].get(sid)
        if not s:
            raise no_encontrado("esa serie")
        f = self.ficha(s)
        f.update(sinopsis=texto, sinopsis_bloqueada=True)
        self._guardar_ficha(s, f)
        self._poner_mylar(s, {"description_text": texto})

    def poner_portada(self, sid, jpeg):
        """cover.jpg de la carpeta (en un tomo suelto, <nombre del archivo>.jpg a su lado)."""
        s = self.indice()["series"].get(sid)
        if not s:
            raise no_encontrado("esa serie")
        p = Path(s["url"]).with_suffix(".jpg") if s["oneshot"] else Path(s["carpeta"]) / "cover.jpg"
        p.write_bytes(jpeg)

    def poner_datos(self, sid, d):
        """Datos elegidos a mano (Buscar datos y portada): mandan sobre lo que hubiera."""
        s = self.indice()["series"].get(sid)
        if not s:
            raise no_encontrado("esa serie")
        f = self.ficha(s)
        for k in ("guion", "dibujo", "editorial", "sinopsis"):
            if d.get(k):
                f[k] = d[k]
        if d.get("sinopsis"):
            f["sinopsis_bloqueada"] = True
        if str(d.get("anyo") or "").isdigit():
            f["fecha"] = f"{d['anyo']}-01-01"
        self._guardar_ficha(s, f)
        self._poner_mylar(s, {"publisher": d.get("editorial"), "year": int(d["anyo"]) if str(d.get("anyo") or "").isdigit() else None,
                              "description_text": d.get("sinopsis") or None})

    def poner_campos(self, sid, campos):
        """Lo corregido a mano (titulo, guion, dibujo, editorial, fecha; solo los que vengan) a la ficha y a series.json."""
        s = self.indice()["series"].get(sid)
        if not s:
            raise no_encontrado("esa serie")
        f = self.ficha(s)
        f.update(campos)
        self._guardar_ficha(s, f)
        fecha = campos.get("fecha") or ""
        self._poner_mylar(s, {"name": campos.get("titulo"), "publisher": campos.get("editorial"),
                              "year": int(fecha[:4]) if fecha else None}, pisar=("name", "publisher", "year"))

    def _poner_mylar(self, s, campos, pisar=("description_text",)):
        """series.json (Mylar, el que lee Komga) de la carpeta: solo rellena lo que falte, salvo lo de `pisar`."""
        if s["oneshot"]:
            return
        p = Path(s["carpeta"]) / "series.json"
        d = self._leer_json(p) or {"version": "1.0.2", "metadata": {"type": "comicSeries", "name": s["nombre"]}}
        m = d.setdefault("metadata", {})
        for k, v in campos.items():
            if v not in (None, "", []) and (k in pisar or m.get(k) in (None, "", [])):
                m[k] = v
        p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")

    def aplicar(self, destino, info):
        """Lo que «Recibir» sabe de una descarga (datos, autores, sinopsis, fecha) a la ficha de su carpeta.
        Solo rellena lo vacío."""
        self.olvidar()
        s = next((s for s in self.indice()["series"].values()       # destino: la carpeta, o el archivo de un tomo suelto
                  if Path(s["url"]) == Path(destino)), None)
        if not s:
            return "la carpeta aún no tiene archivos"
        d, f = info.get("datos") or {}, self.ficha(s)
        nuevos = {"guion": info.get("guion"), "dibujo": info.get("dibujo"), "fecha": info.get("fecha"),
                  "sinopsis": info.get("sinopsis"), "generos": d.get("generos"), "editorial": d.get("editorial"),
                  "edad": d.get("edad_komga"), "enlaces": d.get("enlaces"),
                  "estado": {"terminada": "ENDED", "en curso": "ONGOING", "abandonada": "ABANDONED"}.get(d.get("estado")),
                  "etiquetas": [x for x in (d.get("tipo"), d.get("formato"), (d.get("edad") or "").capitalize())
                                if x and x not in ("Otro", "Serie")]}
        total = d.get("tomos") if d.get("unidad") == "capítulos" else d.get("numeros") or d.get("tomos")
        if total and d.get("formato") != "Antología" and total >= len(s["libros"]):
            nuevos["total"] = total
        puestos = [k for k, v in nuevos.items() if v not in (None, "", []) and f.get(k) in (None, "", [])]
        for k in puestos:
            f[k] = nuevos[k]
        if puestos:
            self._guardar_ficha(s, f)
        fecha = f.get("fecha") or ""
        self._poner_mylar(s, {"publisher": f.get("editorial"), "year": int(fecha[:4]) if fecha[:4].isdigit() else None,
                              "status": ESTADO_MYLAR.get(f.get("estado") or ""), "total_issues": f.get("total"),
                              "description_text": f.get("sinopsis") if not self._mylar(s).get("description_text") else None})
        return f"ficha de la carpeta: {len(puestos)} datos nuevos"
