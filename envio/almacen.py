"""Estado de la web en SQLite (antes, ficheros .json). Mismo módulo en cómics y en películas.

- Tabla: diccionario clave -> valor (JSON), con caché en memoria opcional para las que se leen enteras a menudo.
- Mensajes: los mensajes leídos de Telegram, por fuente (chat o tema), que es lo que más crece.
- limpiar(): deja la base en un tamaño dado borrando los mensajes más antiguos y, con lo que se le pase en
  `huerfanas`, lo que ya no use ningún mensaje (fichas de datos, de TMDB...). Con probar=True no borra nada:
  hace la limpieza dentro de una transacción, cuenta y la deshace.

Una sola conexión para todo el proceso, con cerrojo: las webs tienen poco tráfico y así no hay bloqueos entre hilos.
"""
import json
import sqlite3
import threading
import time
from pathlib import Path

FILA = 24          # lo que SQLite gasta de más por fila (cabecera, índice de la clave primaria...), aproximado


class Base:
    def __init__(self, ruta):
        self.ruta = Path(ruta)
        self.con = sqlite3.connect(self.ruta, check_same_thread=False, isolation_level=None, timeout=30)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA synchronous=NORMAL")
        self.cerrojo = threading.RLock()
        self.tablas = []

    def sql(self, q, args=()):
        with self.cerrojo:
            return self.con.execute(q, args).fetchall()

    def lote(self, q, filas):
        """Muchas filas en una sola transacción."""
        with self.cerrojo:
            self.con.execute("BEGIN")
            try:
                self.con.executemany(q, filas)
                self.con.execute("COMMIT")
            except BaseException:
                self.con.execute("ROLLBACK")
                raise

    def vaciar_wal(self):
        """Pasa el diario (-wal) a la base y lo deja en cero (tras escribir mucho de golpe, como al migrar)."""
        self.sql("PRAGMA wal_checkpoint(TRUNCATE)")

    def tabla(self, nombre, cache=False):
        t = Tabla(self, nombre, cache)
        self.tablas.append(t)
        return t

    def mensajes(self):
        t = Mensajes(self)
        self.tablas.append(t)
        return t

    # ---------------------------------------------------------------- tamaño y limpieza
    def bytes_usados(self):
        """Lo que ocupan los datos (sin las páginas libres, que el VACUUM devuelve al disco)."""
        (pc,), (fl,), (ps,) = (self.sql(f"PRAGMA {p}")[0] for p in ("page_count", "freelist_count", "page_size"))
        return (pc - fl) * ps

    def bytes_fichero(self):
        return sum(p.stat().st_size for p in (self.ruta, self.ruta.with_name(self.ruta.name + "-wal")) if p.exists())

    def _carga(self):
        return sum(t.carga() for t in self.tablas)

    def resumen(self):
        return {"mb": round(self.bytes_fichero() / 2**20, 2), "mb_datos": round(self.bytes_usados() / 2**20, 2),
                "filas": {t.nombre: len(t) for t in self.tablas}}

    def limpiar(self, mb, mensajes, huerfanas=None, probar=True):
        """Borra los mensajes más antiguos (y lo que deje huérfano `huerfanas()`) hasta que los datos ocupen
        unos `mb` MB. Con probar=True solo cuenta. Da {antes, despues, mb_antes, mb_despues, hasta}.
        La fecha de corte se busca a tientas (búsqueda binaria): cada corte se prueba de verdad, huérfanas
        incluidas, y se deshace, porque lo que liberan las fichas que se quedan sin mensaje no se sabe antes."""
        objetivo = mb * 2**20
        with self.cerrojo:
            antes = {t.nombre: len(t) for t in self.tablas}
            usados = self.bytes_usados()
            carga = self._carga() or 1
            factor = usados / carga                      # bytes del fichero por byte de datos
            meta = objetivo / factor if factor else objetivo
            hasta = None
            self.con.execute("BEGIN")
            try:
                if carga > meta:
                    fechas = [f for (f,) in self.con.execute("SELECT DISTINCT fecha FROM mensajes ORDER BY fecha")]

                    def cortar(i):
                        mensajes.borrar_hasta(fechas[i])
                        if huerfanas:
                            huerfanas()

                    def probar_corte(i):
                        self.con.execute("SAVEPOINT tanteo")
                        try:
                            cortar(i)
                            return self._carga()
                        finally:
                            self.con.execute("ROLLBACK TO tanteo")
                            self.con.execute("RELEASE tanteo")
                            for t in self.tablas:
                                t.olvidar()

                    bajo, alto = 0, len(fechas) - 1          # el corte más temprano que basta
                    if fechas and probar_corte(alto) > meta:
                        bajo = alto                          # ni borrando todos: se borran todos
                    while bajo < alto:
                        medio = (bajo + alto) // 2
                        if probar_corte(medio) <= meta:
                            alto = medio
                        else:
                            bajo = medio + 1
                    if fechas:
                        hasta = fechas[bajo]
                        cortar(bajo)
                        carga = self._carga()
                despues = {t.nombre: len(t) for t in self.tablas}
                self.con.execute("ROLLBACK" if probar else "COMMIT")
            except BaseException:
                self.con.execute("ROLLBACK")
                raise
            finally:
                for t in self.tablas:
                    t.olvidar()
            if not probar:
                self.con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                self.con.execute("VACUUM")
                self.con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return {"antes": antes, "despues": despues, "hasta": hasta, "mb_antes": round(usados / 2**20, 2),
                "mb_despues": round((self.bytes_usados() if not probar else carga * factor) / 2**20, 2)}


class Tabla:
    """clave -> valor JSON. Con cache=True, todo() se lee una vez y se mantiene al escribir (un solo proceso)."""

    def __init__(self, base, nombre, cache=False):
        self.base, self.nombre, self.usar_cache = base, nombre, cache
        self._cache = None
        base.sql(f"CREATE TABLE IF NOT EXISTS {nombre} (clave TEXT PRIMARY KEY, valor TEXT NOT NULL, fecha TEXT)")

    def olvidar(self):
        self._cache = None

    def todo(self):
        """Diccionario con todo. Con caché es el mismo objeto cada vez: no cambiarlo desde fuera."""
        if self.usar_cache and self._cache is not None:
            return self._cache
        with self.base.cerrojo:
            d = {k: json.loads(v) for k, v in self.base.sql(f"SELECT clave, valor FROM {self.nombre}")}
            if self.usar_cache:
                self._cache = d
        return d

    def get(self, clave, defecto=None):
        if self.usar_cache:
            return self.todo().get(clave, defecto)
        r = self.base.sql(f"SELECT valor FROM {self.nombre} WHERE clave=?", (clave,))
        return json.loads(r[0][0]) if r else defecto

    def __getitem__(self, clave):
        v = self.get(clave, KeyError)
        if v is KeyError:
            raise KeyError(clave)
        return v

    def __contains__(self, clave):
        if self.usar_cache:
            return clave in self.todo()
        return bool(self.base.sql(f"SELECT 1 FROM {self.nombre} WHERE clave=?", (clave,)))

    def __len__(self):
        if self.usar_cache and self._cache is not None:
            return len(self._cache)
        return self.base.sql(f"SELECT count(*) FROM {self.nombre}")[0][0]

    def put(self, clave, valor):
        with self.base.cerrojo:
            self.base.sql(f"INSERT OR REPLACE INTO {self.nombre} (clave, valor, fecha) VALUES (?, ?, ?)",
                          (clave, json.dumps(valor, ensure_ascii=False), time.strftime("%Y-%m-%d %H:%M")))
            if self._cache is not None:
                self._cache[clave] = valor

    __setitem__ = put

    def quitar(self, clave):
        with self.base.cerrojo:
            self.base.sql(f"DELETE FROM {self.nombre} WHERE clave=?", (clave,))
            if self._cache is not None:
                self._cache.pop(clave, None)

    def poner_varias(self, d):
        ahora = time.strftime("%Y-%m-%d %H:%M")
        self.base.lote(f"INSERT OR REPLACE INTO {self.nombre} (clave, valor, fecha) VALUES (?, ?, ?)",
                       [(k, json.dumps(v, ensure_ascii=False), ahora) for k, v in d.items()])
        self.olvidar()

    def con_prefijo(self, p):
        """[(clave, valor)] de las claves que empiezan por p, en orden."""
        filas = self.base.sql(f"SELECT clave, valor FROM {self.nombre} WHERE clave >= ? AND clave < ? ORDER BY clave",
                              (p, p + "\U0010ffff"))
        return [(k, json.loads(v)) for k, v in filas]

    def quitar_menos(self, quedan):
        """Borra las claves que no están en `quedan` (dentro de la transacción de limpiar)."""
        quedan = set(quedan)
        sobran = [(k,) for (k,) in self.base.sql(f"SELECT clave FROM {self.nombre}") if k not in quedan]
        self.base.con.executemany(f"DELETE FROM {self.nombre} WHERE clave=?", sobran)
        self.olvidar()
        return len(sobran)

    def carga(self):
        return self.base.sql(f"SELECT coalesce(sum(length(valor) + length(clave) + {FILA}), 0) FROM {self.nombre}")[0][0]


class Mensajes:
    """Mensajes de Telegram: (fuente, id) -> {id, fecha, tipo, texto, ...}. version(f) cambia al escribir, para cachés."""
    nombre = "mensajes"

    def __init__(self, base):
        self.base = base
        self._version = {}
        base.sql("CREATE TABLE IF NOT EXISTS mensajes (fuente TEXT NOT NULL, id INTEGER NOT NULL, fecha TEXT NOT NULL, "
                 "valor TEXT NOT NULL, PRIMARY KEY (fuente, id))")
        base.sql("CREATE INDEX IF NOT EXISTS mensajes_fecha ON mensajes (fecha)")

    def version(self, fuente=""):
        return self._version.get(fuente, 0)

    def olvidar(self):
        for f in list(self._version):
            self._version[f] += 1
        self._version[None] = self._version.get(None, 0) + 1

    def lista(self, fuente=""):
        return [json.loads(v) for (v,) in self.base.sql("SELECT valor FROM mensajes WHERE fuente=? ORDER BY id", (fuente,))]

    def meter(self, fuente, mensajes):
        """Añade los que no estén (por id). Da cuántos eran nuevos."""
        if not mensajes:
            return 0
        antes = self.cuantos(fuente)
        self.base.lote("INSERT OR IGNORE INTO mensajes (fuente, id, fecha, valor) VALUES (?, ?, ?, ?)",
                       [(fuente, m["id"], m["fecha"], json.dumps(m, ensure_ascii=False)) for m in mensajes])
        self._version[fuente] = self._version.get(fuente, 0) + 1
        return self.cuantos(fuente) - antes

    def vaciar(self, fuente=""):
        self.base.sql("DELETE FROM mensajes WHERE fuente=?", (fuente,))
        self._version[fuente] = self._version.get(fuente, 0) + 1

    def cuantos(self, fuente=None):
        if fuente is None:
            return len(self)
        return self.base.sql("SELECT count(*) FROM mensajes WHERE fuente=?", (fuente,))[0][0]

    def ids(self, fuente=None):
        q, a = ("SELECT id FROM mensajes", ()) if fuente is None else ("SELECT id FROM mensajes WHERE fuente=?", (fuente,))
        return {i for (i,) in self.base.sql(q, a)}

    def claves(self):
        """{(fuente, id)} de todos."""
        return set(self.base.sql("SELECT fuente, id FROM mensajes"))

    def __len__(self):
        return self.base.sql("SELECT count(*) FROM mensajes")[0][0]

    def carga(self):
        return self.base.sql(f"SELECT coalesce(sum(length(valor) + length(fuente) + length(fecha) + {FILA} + 16), 0) "
                             "FROM mensajes")[0][0]

    def borrar_hasta(self, fecha):
        self.base.con.execute("DELETE FROM mensajes WHERE fecha <= ?", (fecha,))
        self.olvidar()
