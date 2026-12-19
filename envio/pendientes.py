"""Envíos y descargas sin acabar, guardados en un .json de la carpeta de datos.

Si la web se cierra a medias (reinicio al guardar la configuración, Android que la mata, el ordenador que se apaga),
al volver a arrancar se ponen otra vez en cola. Una descarga se salta los archivos ya bajados enteros; un envío,
lo que ya había mandado (t["mandados"]), para no repetir mensajes en Telegram.
"""
import json
import threading
import time
from pathlib import Path


class Pendientes:
    def __init__(self, ruta, vivos):
        self.ruta, self.vivos = Path(ruta), set(vivos)
        self._cerrojo = threading.Lock()

    def guardar(self, trabajos):
        """Apunta los trabajos de `trabajos` (id -> trabajo) que siguen vivos; lo que empieza por _ no se guarda."""
        with self._cerrojo:
            vivos = [{k: v for k, v in t.items() if not k.startswith("_")} for t in list(trabajos.values())
                     if t.get("estado") in self.vivos and not t.get("parar")]
            try:
                tmp = self.ruta.with_name(self.ruta.name + ".tmp")
                tmp.write_text(json.dumps(vivos, ensure_ascii=False, default=str), encoding="utf-8")
                tmp.replace(self.ruta)
            except OSError as e:
                print("No se pueden guardar los trabajos pendientes:", e, flush=True)

    def retomar(self):
        """Los que quedaron a medias, ya listos para la cola."""
        try:
            lista = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        for t in lista:
            t.update(estado="en cola", fase="retomado: la app se cerró a medias", retomado=time.time())
        return lista


def esperar(listo, segundos=600):
    """Hasta que Telegram esté conectado (listo() -> bool), para no dar por fallido lo retomado al arrancar."""
    fin = time.time() + segundos
    while time.time() < fin and not listo():
        time.sleep(2)
