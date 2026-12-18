"""Ficha de una serie de cómic o de un libro: datos de AniList, ComicVine, Wikipedia, Google Books y Open Library,
cotejados y clasificados por Gemini (clave gratuita en https://aistudio.google.com/apikey). Sin clave de Gemini, la
ficha es la del candidato que mejor casa con el título (sin géneros ni edad).

Lo usan comics_meta.py (biblioteca) y la web de recibir (fichas de los canales de Telegram).
Gemini no busca en internet (las claves gratuitas no tienen búsqueda): recibe como pruebas la cabecera del
artículo de Wikipedia (con su ficha técnica), los candidatos de AniList y ComicVine, el pie del mensaje y los
nombres de archivo; elige qué candidato es la obra, completa autores y números y clasifica género y edad.
Lo que no salga de las pruebas solo lo pone si lo sabe con seguridad; si no, null.

    ficha = buscar("Los combates cotidianos", pistas="Larcenet", gemini_key=..., comicvine_key=...)
    lista = candidatos("Los combates cotidianos", pistas="Larcenet")   # para elegir a mano (con portada)

Variables: GEMINI_API_KEY (una o varias separadas por comas), GEMINI_MODELOS (en orden de preferencia), COMICVINE_API_KEY o COMICVINE_APIKEY,
GOOGLE_BOOKS_API_KEY (gratuita; sin ella Google Books casi nunca responde),
COMICS_META_UA (ComicVine rechaza el User-Agent genérico).
"""
import json
import os
import re
import time
import unicodedata

import requests

GENEROS = ["Acción", "Aventura", "Bélico", "Biográfico", "Autobiográfico", "Ciencia ficción", "Ciberpunk",
           "Costumbrista", "Crimen", "Drama", "Erótico", "Fantasía", "Histórico", "Humor", "Infantil", "Misterio",
           "Negro", "Político", "Postapocalíptico", "Psicológico", "Romance", "Sátira", "Sobrenatural",
           "Superhéroes", "Terror", "Thriller", "Western", "Deportes", "Distopía", "Mitología", "Space opera",
           "Steampunk", "Periodismo", "Divulgación", "Recopilación de tiras"]
EDADES = {"infantil": 7, "juvenil": 12, "adultos": 16, "+18": 18}      # edad -> ageRating de Komga
TIPOS = ["Manga", "Manhwa", "Manhua", "BD franco-belga", "Cómic español", "Cómic USA", "Cómic británico",
         "Fumetti", "Historieta argentina", "Cómic latinoamericano", "Otro"]
FORMATOS = ["Serie", "Novela gráfica", "Tomo único", "Miniserie", "Tira de prensa", "Revista", "Antología"]
ESTADOS = ["terminada", "en curso", "abandonada", "desconocido"]

ANILIST_GENEROS = {"Action": "Acción", "Adventure": "Aventura", "Comedy": "Humor", "Drama": "Drama",
                   "Ecchi": "Erótico", "Fantasy": "Fantasía", "Horror": "Terror", "Mystery": "Misterio",
                   "Psychological": "Psicológico", "Romance": "Romance", "Sci-Fi": "Ciencia ficción",
                   "Slice of Life": "Costumbrista", "Sports": "Deportes", "Supernatural": "Sobrenatural",
                   "Thriller": "Thriller", "Hentai": "Erótico", "Mecha": "Ciencia ficción"}
ANILIST_ESTADO = {"FINISHED": "terminada", "RELEASING": "en curso", "CANCELLED": "abandonada", "HIATUS": "en curso"}

S = requests.Session()
S.headers["User-Agent"] = os.environ.get("COMICS_META_UA",
                                         "comics-meta/1.0 (personal comic library script; python-requests)")
_ultimo = {}


def aviso(*a):
    import sys
    print("   …", *a, file=sys.stderr, flush=True)


def _get(url, params=None, pausa=1.0, intentos=4, **kw):
    """GET o POST (si va json=) con pausa por sitio y reintentos ante 429/5xx."""
    sitio = url.split("/")[2]
    for i in range(intentos):
        espera = _ultimo.get(sitio, 0) + pausa - time.time()
        if espera > 0:
            time.sleep(espera)
        _ultimo[sitio] = time.time()
        try:
            r = (S.post if "json" in kw else S.get)(url, params=params, timeout=60, **kw)
        except requests.RequestException:
            time.sleep(5 * (i + 1))
            continue
        if r.status_code == 200:
            try:
                return r.json()
            except ValueError:
                return None
        if r.status_code in (429, 500, 502, 503, 504):
            pausa_r = int(r.headers.get("Retry-After") or 0) or 10 * (i + 1)
            aviso(f"{sitio} {r.status_code}, espero {pausa_r}s")
            time.sleep(pausa_r)
            continue
        return None
    return None


def norma(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", s))


# ---------------------------------------------------------------- fuentes
def anilist(titulo):
    q = """query($s:String){Page(perPage:4){media(search:$s,type:MANGA){id siteUrl format countryOfOrigin isAdult
      genres volumes chapters status startDate{year} endDate{year} title{romaji english native} synonyms
      coverImage{extraLarge large} description(asHtml:false)
      staff(perPage:6){edges{role node{name{full}}}} tags{name rank}}}}"""
    d = _get("https://graphql.anilist.co", json={"query": q, "variables": {"s": titulo}}, pausa=1.5)
    out = []
    for m in ((d or {}).get("data") or {}).get("Page", {}).get("media", []):
        out.append({"id": m["id"], "url": m["siteUrl"], "titulos": [x for x in m["title"].values() if x] + m["synonyms"][:3],
                    "formato": m["format"], "pais": m["countryOfOrigin"], "adultos": m["isAdult"],
                    "generos": m["genres"], "etiquetas": [t["name"] for t in m["tags"] if t["rank"] >= 60][:8],
                    "tomos": m["volumes"], "capitulos": m["chapters"], "estado": m["status"],
                    "inicio": m["startDate"]["year"], "fin": m["endDate"]["year"],
                    "autores": [f'{e["node"]["name"]["full"]} ({e["role"]})' for e in m["staff"]["edges"]
                                if not re.search(r"assist|translat|letter|touch", e["role"], re.I)],
                    "portada": (m.get("coverImage") or {}).get("extraLarge") or (m.get("coverImage") or {}).get("large"),
                    "sinopsis": re.sub(r"<[^>]+>", "", m.get("description") or "")[:1500]})
    return out


def comicvine(titulo, clave):
    if not clave:
        return []
    d = _get("https://comicvine.gamespot.com/api/search/", {
        "api_key": clave, "format": "json", "resources": "volume", "query": titulo, "limit": 6,
        "field_list": "id,name,start_year,publisher,count_of_issues,site_detail_url,deck,image"}, pausa=1.5)
    return [{"id": v["id"], "nombre": v.get("name"), "inicio": v.get("start_year"),
             "editorial": (v.get("publisher") or {}).get("name"), "numeros": v.get("count_of_issues"),
             "url": v.get("site_detail_url"), "resumen": (v.get("deck") or "")[:200],
             "portada": (v.get("image") or {}).get("super_url") or (v.get("image") or {}).get("medium_url")}
            for v in (d or {}).get("results", [])]


def _google_books(q):
    """Una consulta, sin reintentos: sin clave el cupo es compartido y a menudo está agotado (429 todo el día)."""
    params = {"q": q, "maxResults": 8, "printType": "books"}
    clave = os.environ.get("GOOGLE_BOOKS_API_KEY")
    if clave:
        params["key"] = clave
    try:
        r = S.get("https://www.googleapis.com/books/v1/volumes", params=params, timeout=30)
    except requests.RequestException:
        return None
    if r.status_code != 200:
        aviso(f"Google Books {r.status_code}" + ("" if clave else " (sin GOOGLE_BOOKS_API_KEY: cupo compartido)"))
        return None
    return r.json()


def google_books(titulo, pistas=""):
    """Libros y cómics editados (muchos en español), con portada, autores, editorial, año y sinopsis.
    GOOGLE_BOOKS_API_KEY (gratuita, Google Cloud) opcional, pero sin ella casi nunca hay cupo."""
    d = _google_books(f"intitle:{titulo}" + (f" inauthor:{pistas.split()[0]}" if pistas.strip() else ""))
    if d is not None and not d.get("items") and pistas.strip():
        d = _google_books(f"intitle:{titulo}")
    out = []
    for v in (d or {}).get("items", []):
        i = v.get("volumeInfo") or {}
        img = (i.get("imageLinks") or {})
        portada = img.get("extraLarge") or img.get("large") or img.get("medium") or img.get("thumbnail")
        if portada:
            portada = portada.replace("http://", "https://").replace("&edge=curl", "")
        isbn = next((x["identifier"] for x in i.get("industryIdentifiers") or [] if x.get("type") == "ISBN_13"), None)
        out.append({"id": v.get("id"), "titulo": " ".join(x for x in (i.get("title"), i.get("subtitle")) if x),
                    "autores": i.get("authors") or [], "editorial": i.get("publisher"),
                    "anyo": int(i["publishedDate"][:4]) if (i.get("publishedDate") or "")[:4].isdigit() else None,
                    "sinopsis": re.sub(r"<[^>]+>", "", i.get("description") or "")[:1500], "portada": portada,
                    "paginas": i.get("pageCount"), "isbn": isbn, "idioma": i.get("language"),
                    "url": i.get("infoLink") or i.get("canonicalVolumeLink")})
    return out


def open_library(titulo, pistas=""):
    """Libros y álbumes ilustrados, con portada por ISBN. Sin clave (sin sinopsis en la búsqueda)."""
    params = {"title": titulo, "limit": 6,
              "fields": "key,title,author_name,first_publish_year,publisher,cover_i,isbn,number_of_pages_median"}
    if pistas.strip():
        params["author"] = pistas.split()[0]
    d = _get("https://openlibrary.org/search.json", params, pausa=1.0)
    if not (d or {}).get("docs") and "author" in params:
        params.pop("author")
        d = _get("https://openlibrary.org/search.json", params, pausa=1.0)
    return [{"id": x.get("key"), "titulo": x.get("title"), "autores": x.get("author_name") or [],
             "editorial": (x.get("publisher") or [None])[0], "anyo": x.get("first_publish_year"),
             "portada": f"https://covers.openlibrary.org/b/id/{x['cover_i']}-L.jpg" if x.get("cover_i") else None,
             "paginas": x.get("number_of_pages_median"), "isbn": (x.get("isbn") or [None])[0],
             "url": f"https://openlibrary.org{x['key']}" if x.get("key") else None}
            for x in (d or {}).get("docs", [])]


def bajar_imagen(url, maximo=15_000_000):
    """Bytes de una portada (JPEG), comprobando que es una imagen de verdad."""
    import io
    from PIL import Image
    if not re.match(r"https?://", url or ""):
        raise ValueError("dirección de imagen no válida")
    r = S.get(url, timeout=60, stream=True)
    r.raise_for_status()
    datos = r.raw.read(maximo + 1, decode_content=True)
    if len(datos) > maximo:
        raise ValueError("imagen demasiado grande")
    img = Image.open(io.BytesIO(datos))
    if img.width < 50 or img.height < 50:          # Open Library da un píxel si no tiene portada
        raise ValueError("esa fuente no tiene portada")
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=90)
    return out.getvalue()


def _parecido(a, b):
    """0..1: cuántas palabras del título buscado tiene el candidato."""
    wa, wb = set(norma(a).split()), set(norma(b).split())
    return len(wa & wb) / max(len(wa), 1) if wa else 0


def candidatos(titulo, pistas="", comicvine_key=None):
    """Lo que dicen todas las fuentes, a la vez y con el mismo formato, para elegir a mano (portada incluida):
    [{fuente, titulo, autores, editorial, anyo, sinopsis, portada, url}], los más parecidos al título primero."""
    from concurrent.futures import ThreadPoolExecutor
    comicvine_key = comicvine_key or os.environ.get("COMICVINE_API_KEY") or os.environ.get("COMICVINE_APIKEY")
    busqueda = re.sub(r"\s+", " ", titulo).strip()
    with ThreadPoolExecutor(4) as ex:
        f_gb, f_ol = ex.submit(google_books, busqueda, pistas), ex.submit(open_library, busqueda, pistas)
        f_al, f_cv = ex.submit(anilist, busqueda), ex.submit(comicvine, busqueda, comicvine_key)
        gb, ol, al, cv = (f.result() for f in (f_gb, f_ol, f_al, f_cv))
    out = [dict(x, fuente="Google Books") for x in gb]
    out += [dict(x, fuente="Open Library") for x in ol]
    out += [{"fuente": "AniList", "id": x["id"], "titulo": x["titulos"][0] if x["titulos"] else "",
             "autores": [re.sub(r" \(.*\)$", "", a) for a in x["autores"]], "editorial": None, "anyo": x["inicio"],
             "sinopsis": x.get("sinopsis") or "", "portada": x.get("portada"), "url": x["url"]} for x in al]
    out += [{"fuente": "ComicVine", "id": x["id"], "titulo": x["nombre"], "autores": [], "editorial": x["editorial"],
             "anyo": x["inicio"], "sinopsis": x["resumen"], "portada": x.get("portada"), "url": x["url"]} for x in cv]
    pista = set(norma(pistas).split())
    for x in out:
        x["parecido"] = round(_parecido(busqueda, x.get("titulo") or "")
                              + (0.3 if pista & set(norma(" ".join(x.get("autores") or [])).split()) else 0)
                              + (0.1 if x.get("portada") else 0) + (0.1 if x.get("sinopsis") else 0), 2)
    out.sort(key=lambda x: -x["parecido"])
    return out


def ficha_sin_gemini(titulo, pistas="", sinopsis=""):
    """La ficha del candidato que mejor casa (sin clasificar: géneros y edad vacíos, confianza baja)."""
    lista = candidatos(titulo, pistas)
    mejor = next((x for x in lista if _parecido(titulo, x.get("titulo") or "") >= 0.6), None)
    if not mejor:
        raise RuntimeError("ninguna fuente conoce ese título")
    return {"titulo": mejor.get("titulo") or titulo, "guion": mejor.get("autores") or [], "dibujo": [],
            "editorial": mejor.get("editorial"), "anyo_inicio": mejor.get("anyo"), "estado": "desconocido",
            "tipo": "Otro", "formato": "Serie", "generos": [], "edad": None,
            "sinopsis": sinopsis or mejor.get("sinopsis") or None, "portada": mejor.get("portada"),
            "confianza": "baja", "modelo": None, "fuentes": [mejor["fuente"].lower()],
            "enlaces": [{"label": mejor["fuente"], "url": mejor["url"]}] if mejor.get("url") else [],
            "buscado": time.strftime("%Y-%m-%d"), "edad_komga": None}


def wikipedia(url=None, titulo=None, lang="es"):
    """Cabecera del artículo en wikitexto (lleva la ficha técnica: guion, dibujo, números, género...)."""
    if url:
        m = re.match(r"https?://(\w+)\.wikipedia\.org/wiki/(.+)", url)
        if not m:
            return None
        lang, pagina = m.group(1), requests.utils.unquote(m.group(2))
    else:
        d = _get(f"https://{lang}.wikipedia.org/w/api.php", {"action": "query", "list": "search", "format": "json",
                                                             "srsearch": f"{titulo} historieta", "srlimit": 1})
        res = ((d or {}).get("query") or {}).get("search") or []
        if not res:
            return None
        pagina = res[0]["title"]
    d = _get(f"https://{lang}.wikipedia.org/w/api.php", {"action": "parse", "page": pagina, "prop": "wikitext",
                                                         "section": 0, "redirects": 1, "format": "json",
                                                         "formatversion": 2})
    texto = ((d or {}).get("parse") or {}).get("wikitext") or ""
    texto = re.sub(r"<ref[^>]*/>|<ref.*?</ref>", "", texto, flags=re.S)
    texto = re.sub(r"<!--.*?-->", "", texto, flags=re.S)
    if not texto:
        return None
    return {"url": f"https://{lang}.wikipedia.org/wiki/{pagina.replace(' ', '_')}", "titulo": pagina,
            "texto": texto[:5000]}


# ---------------------------------------------------------------- Gemini
ESQUEMA = {
    "type": "OBJECT",
    "properties": {
        "consulta": {"type": "STRING", "description": "copia exacta del código de consulta"},
        "titulo": {"type": "STRING"},
        "titulo_original": {"type": "STRING", "nullable": True},
        "guion": {"type": "ARRAY", "items": {"type": "STRING"}},
        "dibujo": {"type": "ARRAY", "items": {"type": "STRING"}},
        "editorial": {"type": "STRING", "nullable": True, "description": "editorial original"},
        "pais": {"type": "STRING", "nullable": True},
        "anyo_inicio": {"type": "INTEGER", "nullable": True},
        "anyo_fin": {"type": "INTEGER", "nullable": True},
        "estado": {"type": "STRING", "enum": ESTADOS},
        "numeros": {"type": "INTEGER", "nullable": True, "description": "total de entregas de la obra original"},
        "unidad": {"type": "STRING", "nullable": True, "enum": ["números", "álbumes", "tomos", "capítulos", "volúmenes"]},
        "tomos": {"type": "INTEGER", "nullable": True},
        "capitulos": {"type": "INTEGER", "nullable": True},
        "tipo": {"type": "STRING", "enum": TIPOS},
        "formato": {"type": "STRING", "enum": FORMATOS},
        "generos": {"type": "ARRAY", "items": {"type": "STRING", "enum": GENEROS}},
        "edad": {"type": "STRING", "enum": list(EDADES)},
        "sinopsis": {"type": "STRING", "nullable": True, "description": "2-4 frases en español, sin destripar"},
        "anilist": {"type": "INTEGER", "nullable": True, "description": "id del candidato de AniList que ES la obra"},
        "comicvine": {"type": "INTEGER", "nullable": True, "description": "id del candidato de ComicVine que ES la obra"},
        "wikipedia_vale": {"type": "BOOLEAN", "description": "el artículo de Wikipedia trata de esta obra"},
        "confianza": {"type": "STRING", "enum": ["alta", "media", "baja"]},
        "notas": {"type": "STRING", "nullable": True},
    },
    "required": ["consulta", "titulo", "guion", "dibujo", "estado", "tipo", "formato", "generos", "edad", "wikipedia_vale",
                 "confianza"],
}

INSTRUCCIONES = """Eres bibliotecario de cómics. Identifica la obra descrita en «Lo que sé» y rellena su ficha.
- También puede ser un libro ilustrado infantil (álbum ilustrado, cuento) o un libro de arte: entonces tipo
  «Otro» si no es cómic, y en «dibujo» el ilustrador.
- Copia en «consulta» el código de consulta tal cual.
- Usa las pruebas (Wikipedia, AniList, ComicVine). Los candidatos pueden ser otras obras con el mismo nombre:
  di cuál es la buena (su id) o null si ninguna lo es. Si el artículo de Wikipedia no es de esta obra, wikipedia_vale=false.
- Datos de hecho (autores, editorial, años, números, tomos, capítulos, estado): de las pruebas o de lo que sepas
  con seguridad; si dudas, null o lista vacía. No inventes. Nombres de autores en su forma habitual.
- numeros = total de entregas de la obra original completa (no lo que tenga el usuario), con su unidad.
- Géneros (1 a 4, de la lista), edad, tipo y formato: clasifícalos siempre, según el contenido.
  Edad: infantil (para niños), juvenil (adolescentes), adultos (violencia, temas duros, desnudos puntuales),
  +18 (sexo explícito o pornografía).
- sinopsis: en español, breve; puedes basarte en el pie del mensaje o en Wikipedia.
- Mira los nombres de archivo: si son obras distintas de un personaje o autor (p. ej. varias historias de
  Batman de distintos equipos), la ficha describe ESA colección y no la serie madre: autores de esas obras,
  numeros=null, formato Antología, y géneros y edad de esas obras. Los candidatos de la serie madre no valen.
- confianza: alta si las pruebas identifican la obra sin duda; baja si solo tienes el título."""


def _sin(lista, campos=("portada", "sinopsis")):
    """Candidatos para Gemini, sin lo que no le sirve para identificar la obra (y gasta)."""
    return [{k: v for k, v in x.items() if k not in campos} for x in lista]


_agotados = {}       # (clave, modelo) -> día en que se acabó su cupo diario


def gemini(prompt, claves, modelos=None, codigo=None):
    """Prueba los modelos por orden y, en cada uno, todas las claves (proyectos distintos = cupos distintos).
    Las gratuitas tienen ~20 peticiones al día por modelo: la que se agota se salta hasta el día siguiente.
    Devuelve (ficha, modelo)."""
    claves = [c.strip() for c in (claves if isinstance(claves, list) else claves.split(",")) if c.strip()]
    modelos = modelos or [m.strip() for m in os.environ.get(
        "GEMINI_MODELOS", "gemini-3.5-flash,gemini-3-flash-preview,gemini-3.5-flash-lite").split(",") if m.strip()]
    cuerpo = {"contents": [{"parts": [{"text": prompt}]}],
              "systemInstruction": {"parts": [{"text": INSTRUCCIONES}]},
              "generationConfig": {"responseMimeType": "application/json", "responseSchema": ESQUEMA,
                                   "temperature": 0.2}}
    hoy = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 8 * 3600))     # el cupo se renueva en California
    errores = []
    for modelo in modelos:
        for clave in claves:
            if _agotados.get((clave, modelo)) == hoy:
                continue
            for intento in range(3):
                try:
                    r = S.post(f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent",
                               params={"key": clave}, json=cuerpo, timeout=180)
                except requests.RequestException as e:
                    errores.append(f"{modelo}: {e}")
                    time.sleep(10)
                    continue
                if r.status_code == 200:
                    try:
                        f = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                    except (KeyError, IndexError, ValueError) as e:
                        errores.append(f"{modelo}: respuesta rara ({e})")
                        continue
                    if codigo and f.get("consulta") != codigo:
                        # Ha pasado: con varios clientes a la vez llegaron respuestas de otras consultas
                        aviso(f"Gemini {modelo}: la respuesta es de otra consulta ({f.get('titulo')}), repito")
                        errores.append(f"{modelo}: respuesta de otra consulta")
                        time.sleep(3)
                        continue
                    return f, modelo
                errores.append(f"{modelo} …{clave[-4:]}: {r.status_code}")
                if r.status_code == 429 and "PerDay" in r.text:
                    aviso(f"Gemini {modelo} …{clave[-4:]}: cupo diario agotado, paso a la siguiente")
                    _agotados[(clave, modelo)] = hoy
                    break
                if r.status_code == 429:
                    aviso(f"Gemini {modelo} …{clave[-4:]}: demasiadas por minuto, espero {30 * (intento + 1)}s")
                    time.sleep(30 * (intento + 1))
                    continue
                if r.status_code in (500, 502, 503, 504):
                    time.sleep(5)
                    break                 # saturado: probar con otra clave u otro modelo
                break
    raise RuntimeError("Gemini: " + ("; ".join(errores[-3:]) or "sin cupo hoy en ninguna clave ni modelo"))


# ---------------------------------------------------------------- todo junto
def buscar(titulo, *, pistas="", autores=None, sinopsis="", texto="", wikipedia_url=None, archivos=None,
           gemini_key=None, comicvine_key=None, sin_wikipedia=False):
    """Ficha de la serie. autores: {"guion": [...], "dibujo": [...]} conocidos; texto: pie del mensaje;
    archivos: nombres de archivo (se usan los primeros). Devuelve el dict de ESQUEMA más «fuentes», «enlaces»
    y «buscado» (fecha); sin gemini_key devuelve solo lo de AniList/ComicVine sin cotejar."""
    gemini_key = gemini_key or os.environ.get("GEMINI_API_KEY")
    comicvine_key = comicvine_key or os.environ.get("COMICVINE_API_KEY") or os.environ.get("COMICVINE_APIKEY")
    busqueda = re.sub(r"\s+", " ", titulo).strip()
    if not gemini_key:
        return ficha_sin_gemini(busqueda, pistas, sinopsis)
    al = anilist(busqueda)
    cv = comicvine(busqueda, comicvine_key)
    wp = None if sin_wikipedia else (wikipedia(url=wikipedia_url) if wikipedia_url else
                                     wikipedia(titulo=f"{busqueda} {pistas}".strip()))
    sabido = {"título": titulo, "pistas": pistas or None, "autores": autores or None,
              "sinopsis conocida": (sinopsis or "")[:1500] or None, "pie del mensaje": (texto or "")[:1500] or None,
              "archivos": (archivos or [])[:8] or None, "nº de archivos": len(archivos) if archivos else None}
    codigo = os.urandom(4).hex()
    prompt = (f"## Código de consulta\n{codigo}\n\n## Lo que sé\n" + json.dumps({k: v for k, v in sabido.items() if v}, ensure_ascii=False, indent=1) +
              "\n\n## Wikipedia\n" + (f"{wp['titulo']}\n{wp['texto']}" if wp else "(nada)") +
              "\n\n## Candidatos de AniList\n" + (json.dumps(_sin(al), ensure_ascii=False) if al else "(nada)") +
              "\n\n## Candidatos de ComicVine\n" + (json.dumps(_sin(cv), ensure_ascii=False) if cv else "(nada)"))
    f, modelo = gemini(prompt, gemini_key, codigo=codigo)
    f.pop("consulta", None)
    f["modelo"] = modelo
    f["generos"] = [g for g in f.get("generos") or [] if g in GENEROS][:4]
    enlaces, fuentes = [], ["gemini"]
    m = next((x for x in al if x["id"] == f.get("anilist")), None)
    if m:                                   # lo de AniList manda en lo que es suyo
        fuentes.append("anilist")
        enlaces.append({"label": "AniList", "url": m["url"]})
        f["tomos"] = m["tomos"] or f.get("tomos")
        f["capitulos"] = m["capitulos"] or f.get("capitulos")
        f["estado"] = ANILIST_ESTADO.get(m["estado"], f["estado"])
        if m["adultos"]:
            f["edad"] = "+18"
        for g in m["generos"]:
            g = ANILIST_GENEROS.get(g)
            if g and g not in f["generos"]:
                f["generos"].append(g)
    c = next((x for x in cv if x["id"] == f.get("comicvine")), None)
    if c:
        fuentes.append("comicvine")
        enlaces.append({"label": "ComicVine", "url": c["url"]})
        if c["numeros"] and (f.get("unidad") in (None, "números")):
            f["numeros"], f["unidad"] = c["numeros"], "números"
        f["editorial"] = f.get("editorial") or c["editorial"]
    if wp and f.get("wikipedia_vale"):
        fuentes.append("wikipedia")
        enlaces.append({"label": "Wikipedia", "url": wp["url"]})
    f["generos"] = f["generos"][:5]
    f["portada"] = (m or {}).get("portada") or (c or {}).get("portada")
    f["fuentes"], f["enlaces"], f["buscado"] = fuentes, enlaces, time.strftime("%Y-%m-%d")
    f["edad_komga"] = EDADES.get(f.get("edad"))
    return f


if __name__ == "__main__":
    import sys
    print(json.dumps(buscar(sys.argv[1], pistas=" ".join(sys.argv[2:])), ensure_ascii=False, indent=1))
