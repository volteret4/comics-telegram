#!/usr/bin/env python3
"""Asistente de configuración de Komga ⇄ Telegram, con ventanas y paso a paso.

Pregunta lo necesario (con explicación y ejemplos), inicia la sesión de Telegram, escribe envio/.env y, en
Windows, crea un acceso directo en el escritorio. Se puede volver a abrir para cambiar la configuración: parte
de lo que ya hay en envio/.env.

    Windows: configurar.bat   ·   Linux o Mac: .venv/bin/python asistente.py
"""
import asyncio
import os
import re
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

AQUI = Path(__file__).resolve().parent
ENV = AQUI / "envio" / ".env"
EJEMPLO = AQUI / "envio" / ".env.ejemplo"
ESTADO = Path(os.path.expanduser("~/.local/state/comics_envio"))
SESION = ESTADO / "telegram"
WIN = os.name == "nt"
TITULO = "Cómics ⇄ Telegram · Asistente"


# ------------------------------------------------------------------ .env
def leer_env(p):
    d = {}
    if p.exists():
        for linea in p.read_text(encoding="utf-8").splitlines():
            if "=" in linea and not linea.lstrip().startswith("#"):
                k, v = linea.split("=", 1)
                d[k.strip()] = v.strip().strip("'\"")
    return d


def escribir_env(valores):
    """Sobre la plantilla (.env.ejemplo, con sus comentarios): lo nuevo, si no lo que ya había, si no el ejemplo."""
    antes = leer_env(ENV)
    plantilla = EJEMPLO.read_text(encoding="utf-8").splitlines() if EJEMPLO.exists() else []
    vistos, out = set(), []
    for linea in plantilla:
        m = re.match(r"^([A-Z_][A-Z0-9_]*)=(.*)$", linea)
        if m:
            k = m.group(1)
            vistos.add(k)
            out.append(f"{k}={valores.get(k, antes.get(k, m.group(2)))}")
        else:
            out.append(linea)
    for k, v in {**antes, **valores}.items():
        if k not in vistos:
            out.append(f"{k}={v}")
    ENV.write_text("\n".join(out) + "\n", encoding="utf-8")
    try:
        os.chmod(ENV, 0o600)
    except OSError:
        pass


# ------------------------------------------------------------------ Telegram (en su propio hilo con asyncio)
class Telegram:
    def __init__(self):
        self.bucle = asyncio.new_event_loop()
        threading.Thread(target=self.bucle.run_forever, daemon=True).start()
        self.cliente = None
        self.telefono = None

    def correr(self, coro, al_acabar):
        """Lanza coro en el hilo de Telegram; al_acabar(resultado, error) se llama en el de la ventana."""
        fut = asyncio.run_coroutine_threadsafe(coro, self.bucle)

        def mirar():
            if not fut.done():
                raiz.after(150, mirar)
                return
            try:
                al_acabar(fut.result(), None)
            except Exception as e:          # noqa: BLE001 — se enseña al usuario
                al_acabar(None, e)
        raiz.after(150, mirar)

    async def conectar(self, api_id, api_hash):
        from telethon import TelegramClient
        if self.cliente:
            await self.cliente.disconnect()
        ESTADO.mkdir(parents=True, exist_ok=True)
        self.cliente = TelegramClient(str(SESION), int(api_id), api_hash)
        await self.cliente.connect()
        if await self.cliente.is_user_authorized():
            return await self.cliente.get_me()
        return None

    async def pedir_codigo(self, telefono):
        self.telefono = telefono
        await self.cliente.send_code_request(telefono)

    async def entrar(self, codigo=None, clave=None):
        from telethon.errors import SessionPasswordNeededError
        if clave:
            await self.cliente.sign_in(password=clave)
        else:
            try:
                await self.cliente.sign_in(self.telefono, codigo)
            except SessionPasswordNeededError:
                return "clave"
        return await self.cliente.get_me()

    async def cerrar(self):
        if self.cliente:
            await self.cliente.disconnect()


def explicar_error(e):
    n = type(e).__name__
    return {
        "PhoneNumberInvalidError": "Ese teléfono no es válido. Ponlo con el prefijo del país, por ejemplo +34600111222.",
        "PhoneCodeInvalidError": "El código no es correcto. Revísalo en la app de Telegram.",
        "PhoneCodeExpiredError": "El código ha caducado. Pide otro.",
        "PasswordHashInvalidError": "La contraseña no es correcta.",
        "ApiIdInvalidError": "El api_id o el api_hash no son correctos. Vuelve al paso de los códigos de Telegram.",
        "FloodWaitError": f"Telegram pide esperar un rato antes de volver a intentarlo ({getattr(e, 'seconds', '?')} s).",
    }.get(n, f"{n}: {e}")


# ------------------------------------------------------------------ ventana
class Asistente:
    def __init__(self, raiz):
        self.raiz = raiz
        self.tg = Telegram()
        self.v = leer_env(ENV)
        self.datos = {
            "modos": tk.StringVar(value={"enviar": "enviar", "recibir": "recibir"}.get(self.v.get("MODOS", ""), "ambas")),
            "biblio": tk.StringVar(value="komga" if self.v.get("KOMGA_API_KEY") and not self.v.get("CARPETAS") else "carpetas"),
            "komga_url": tk.StringVar(value=self.v.get("KOMGA_URL") or "http://localhost:25600"),
            "komga_key": tk.StringVar(value=self.v.get("KOMGA_API_KEY", "")),
            "api_id": tk.StringVar(value=self.v.get("TG_API_ID", "")),
            "api_hash": tk.StringVar(value=self.v.get("TG_API_HASH", "")),
            "telefono": tk.StringVar(), "codigo": tk.StringVar(), "clave": tk.StringVar(),
            "gemini": tk.StringVar(value=self.v.get("GEMINI_API_KEY", "")),
            "bot": tk.StringVar(value=self.v.get("VIGILANTE_BOT_TOKEN", "")),
            "acceso": tk.StringVar(value="red" if self.v.get("ENVIO_HOST") == "0.0.0.0" else "local"),
            "usuario": tk.StringVar(value=self.v.get("ENVIO_USUARIO", "")),
            "contrasena": tk.StringVar(value=self.v.get("ENVIO_CLAVE", "")),
            "acceso_directo": tk.BooleanVar(value=WIN), "arrancar": tk.BooleanVar(value=True),
        }
        # bibliotecas en carpetas: [(nombre, ruta)]
        self.carpetas = []
        for parte in (self.v.get("CARPETAS") or "").split(";"):
            if "=" in parte:
                n, r = parte.split("=", 1)
                self.carpetas.append((n.strip(), r.strip()))
        # Komga: carpeta en Komga -> carpeta aquí
        self.rutas = dict(x.split("=", 1) for x in (self.v.get("KOMGA_RUTAS") or "").split(";") if "=" in x)
        self.komga_libs = []
        self.sesion_ok = None              # nombre de la cuenta si ya hay sesión
        self.paso = 0

        raiz.title(TITULO)
        raiz.geometry("760x600")
        raiz.minsize(640, 520)
        estilo = ttk.Style()
        if "vista" in estilo.theme_names():
            estilo.theme_use("vista")
        elif "clam" in estilo.theme_names():
            estilo.theme_use("clam")
        estilo.configure("Titulo.TLabel", font=("Segoe UI" if WIN else "", 17, "bold"))
        estilo.configure("Paso.TLabel", foreground="#8a5a2b")
        estilo.configure("Nota.TLabel", foreground="#555555")
        estilo.configure("Ok.TLabel", foreground="#15803d")
        estilo.configure("Mal.TLabel", foreground="#b91c1c")

        self.cabeza = ttk.Frame(raiz, padding=(26, 20, 26, 6))
        self.cabeza.pack(fill="x")
        self.num = ttk.Label(self.cabeza, style="Paso.TLabel")
        self.num.pack(anchor="w")
        self.titulo = ttk.Label(self.cabeza, style="Titulo.TLabel")
        self.titulo.pack(anchor="w")
        self.cuerpo = ttk.Frame(raiz, padding=(26, 6, 26, 6))
        self.cuerpo.pack(fill="both", expand=True)
        pie = ttk.Frame(raiz, padding=(26, 10, 26, 18))
        pie.pack(fill="x")
        self.atras = ttk.Button(pie, text="← Atrás", command=self.anterior)
        self.atras.pack(side="left")
        self.siguiente = ttk.Button(pie, text="Siguiente →", command=self.adelante)
        self.siguiente.pack(side="right")
        raiz.protocol("WM_DELETE_WINDOW", self.salir)
        self.mostrar()

    # -------------------------------------------------------------- ayudas para dibujar
    def texto(self, t, estilo=None, **kw):
        l = ttk.Label(self.cuerpo, text=t, wraplength=680, justify="left", style=estilo or "TLabel")
        l.pack(anchor="w", pady=kw.get("pady", (0, 8)))
        return l

    def campo(self, etiqueta, var, ejemplo="", oculto=False, ancho=46):
        f = ttk.Frame(self.cuerpo)
        f.pack(fill="x", pady=(4, 2))
        ttk.Label(f, text=etiqueta, width=18).pack(side="left")
        e = ttk.Entry(f, textvariable=var, width=ancho, show="•" if oculto else "")
        e.pack(side="left", fill="x", expand=True)
        if ejemplo:
            ttk.Label(self.cuerpo, text="Ejemplo: " + ejemplo, style="Nota.TLabel").pack(anchor="w", padx=(150, 0), pady=(0, 6))
        return e

    def boton(self, texto, accion, padre=None):
        b = ttk.Button(padre or self.cuerpo, text=texto, command=accion)
        b.pack(anchor="w", pady=4)
        return b

    def opcion(self, var, valor, texto, nota):
        f = ttk.Frame(self.cuerpo)
        f.pack(fill="x", pady=3)
        ttk.Radiobutton(f, text=texto, variable=var, value=valor).pack(anchor="w")
        ttk.Label(f, text=nota, style="Nota.TLabel", wraplength=640).pack(anchor="w", padx=(24, 0))

    # -------------------------------------------------------------- pasos
    def pasos(self):
        p = [self.p_bienvenida, self.p_que, self.p_biblioteca]
        p.append(self.p_carpetas if self.datos["biblio"].get() == "carpetas" else self.p_komga)
        p += [self.p_codigos, self.p_sesion]
        if self.datos["modos"].get() != "enviar":
            p.append(self.p_opcionales)
        p += [self.p_acceso, self.p_final]
        return p

    def mostrar(self):
        for w in self.cuerpo.winfo_children():
            w.destroy()
        pasos = self.pasos()
        self.paso = max(0, min(self.paso, len(pasos) - 1))
        self.num.config(text=f"Paso {self.paso + 1} de {len(pasos)}")
        self.atras.config(state="normal" if self.paso else "disabled")
        self.siguiente.config(text="Guardar y terminar" if self.paso == len(pasos) - 1 else "Siguiente →", state="normal")
        pasos[self.paso]()

    def anterior(self):
        self.paso -= 1
        self.mostrar()

    def adelante(self):
        pasos = self.pasos()
        comprobar = getattr(self, "ok_" + pasos[self.paso].__name__[2:], None)
        if comprobar and not comprobar():
            return
        if self.paso == len(pasos) - 1:
            self.guardar()
            return
        self.paso += 1
        self.mostrar()

    def salir(self):
        if messagebox.askokcancel(TITULO, "¿Salir sin guardar los cambios?"):
            self.tg.correr(self.tg.cerrar(), lambda *_: None)
            self.raiz.after(300, self.raiz.destroy)

    # 1
    def p_bienvenida(self):
        self.titulo.config(text="Bienvenida")
        self.texto("Este asistente deja lista la web que une tu biblioteca de cómics con Telegram. Te preguntará "
                   "unas pocas cosas, explicando cada una, y al final lo guarda todo.")
        self.texto("Ten a mano:")
        self.texto("•  Tu teléfono con Telegram (te llegará un código).\n"
                   "•  Si usas Komga: su dirección y una clave de API (en Komga: menú de tu cuenta › Claves de API).\n"
                   "•  Unos 10 minutos.")
        if ENV.exists():
            self.texto("Ya hay una configuración guardada: los campos vienen rellenos con ella. Cambia solo lo que quieras.",
                       "Nota.TLabel")

    # 2
    def p_que(self):
        self.titulo.config(text="¿Qué quieres usar?")
        self.opcion(self.datos["modos"], "enviar", "Comic → Telegram",
                    "Mandar series de tu biblioteca a un grupo, canal o tema de Telegram.")
        self.opcion(self.datos["modos"], "recibir", "Telegram → Comic",
                    "Leer canales de Telegram y descargar a tu biblioteca los cómics que llegan (y avisarte de los que sigues).")
        self.opcion(self.datos["modos"], "ambas", "Las dos",
                    "Puedes usar cada una cuando quieras.")

    # 3
    def p_biblioteca(self):
        self.titulo.config(text="¿Dónde tienes tus cómics?")
        self.opcion(self.datos["biblio"], "carpetas", "En carpetas de este ordenador",
                    "Una carpeta por serie con sus archivos (.cbz, .cbr, .pdf…). Es lo más sencillo.")
        self.opcion(self.datos["biblio"], "komga", "En Komga",
                    "Un servidor de cómics Komga (en este ordenador o en otro de tu casa).")

    # 4a
    def p_carpetas(self):
        self.titulo.config(text="Tus carpetas de cómics")
        self.texto("Añade la carpeta (o carpetas) donde guardas tus cómics. Cada una será una biblioteca. Dentro, "
                   "cada carpeta con cómics es una serie.")
        self.texto("Ejemplo: «Cómics» → " + (r"D:\Comics" if WIN else "/home/tú/Comics") +
                   ", y otra «Manga» → " + (r"D:\Manga" if WIN else "/home/tú/Manga"), "Nota.TLabel")
        self.lista = tk.Listbox(self.cuerpo, height=6)
        self.lista.pack(fill="x", pady=6)
        self.pintar_carpetas()
        f = ttk.Frame(self.cuerpo)
        f.pack(anchor="w")
        ttk.Button(f, text="Añadir carpeta…", command=self.anadir_carpeta).pack(side="left", padx=(0, 8))
        ttk.Button(f, text="Quitar la marcada", command=self.quitar_carpeta).pack(side="left")
        if self.datos["modos"].get() != "enviar":
            self.texto("Lo que descargues de Telegram irá a una subcarpeta «Telegram» de la biblioteca que elijas.",
                       "Nota.TLabel", pady=(12, 0))

    def pintar_carpetas(self):
        self.lista.delete(0, "end")
        for n, r in self.carpetas:
            self.lista.insert("end", f"{n}   →   {r}")

    def anadir_carpeta(self):
        r = filedialog.askdirectory(title="Elige una carpeta de cómics")
        if not r:
            return
        r = str(Path(r))
        nombre = Path(r).name or "Cómics"
        from tkinter import simpledialog
        nombre = simpledialog.askstring(TITULO, "¿Qué nombre le damos a esta biblioteca?", initialvalue=nombre) or nombre
        nombre = re.sub(r"[=;]", " ", nombre).strip() or "Cómics"
        self.carpetas.append((nombre, r))
        self.pintar_carpetas()

    def quitar_carpeta(self):
        sel = self.lista.curselection()
        if sel:
            del self.carpetas[sel[0]]
            self.pintar_carpetas()

    def ok_carpetas(self):
        if not self.carpetas:
            messagebox.showwarning(TITULO, "Añade al menos una carpeta con tus cómics.")
            return False
        return True

    # 4b
    def p_komga(self):
        self.titulo.config(text="Conectar con Komga")
        self.campo("Dirección", self.datos["komga_url"], "http://localhost:25600  ·  http://192.168.1.50:25600")
        self.campo("Clave de API", self.datos["komga_key"], "En Komga: menú de tu cuenta › Claves de API › crear", oculto=True)
        self.boton("Probar la conexión", self.probar_komga)
        self.estado_komga = self.texto("", pady=(4, 4))
        self.marco_rutas = ttk.Frame(self.cuerpo)
        self.marco_rutas.pack(fill="x")
        if self.komga_libs:
            self.pintar_rutas()

    def probar_komga(self):
        import requests
        url, key = self.datos["komga_url"].get().strip().rstrip("/"), self.datos["komga_key"].get().strip()
        try:
            r = requests.get(url + "/api/v1/libraries", headers={"X-API-Key": key}, timeout=15)
        except requests.RequestException as e:
            self.estado_komga.config(text=f"No se puede llegar a Komga en esa dirección ({type(e).__name__}). "
                                          "¿Está encendido? ¿Está bien la dirección?", style="Mal.TLabel")
            return False
        if r.status_code == 401:
            self.estado_komga.config(text="Komga dice que la clave de API no vale. Crea otra y pégala.", style="Mal.TLabel")
            return False
        if r.status_code >= 400:
            self.estado_komga.config(text=f"Komga respondió con un error ({r.status_code}).", style="Mal.TLabel")
            return False
        self.komga_libs = r.json()
        self.estado_komga.config(text=f"Conectado ✓  Bibliotecas: " + ", ".join(l["name"] for l in self.komga_libs),
                                 style="Ok.TLabel")
        self.pintar_rutas()
        return True

    def pintar_rutas(self):
        for w in self.marco_rutas.winfo_children():
            w.destroy()
        rec = self.datos["modos"].get() != "enviar"
        ttk.Label(self.marco_rutas, wraplength=680, justify="left", text=(
            "¿Dónde están en este ordenador las carpetas de esas bibliotecas? " +
            ("Hace falta para descargar desde Telegram: elige al menos una." if rec else
             "Es opcional: si están aquí, los archivos se mandan desde el disco; si no, se descargan de Komga."))).pack(anchor="w", pady=(8, 4))
        self.vars_rutas = {}
        for l in self.komga_libs:
            raiz_k = l["root"].rstrip("/") or l["root"]
            var = tk.StringVar(value=self.rutas.get(raiz_k, raiz_k if Path(raiz_k).is_dir() else ""))
            self.vars_rutas[raiz_k] = var
            f = ttk.Frame(self.marco_rutas)
            f.pack(fill="x", pady=2)
            ttk.Label(f, text=f"{l['name']}  ({raiz_k})", width=30).pack(side="left")
            ttk.Entry(f, textvariable=var).pack(side="left", fill="x", expand=True)
            ttk.Button(f, text="…", width=3, command=lambda v=var: self.elegir_en(v)).pack(side="left", padx=4)

    def elegir_en(self, var):
        r = filedialog.askdirectory(title="¿Dónde está esa carpeta en este ordenador?")
        if r:
            var.set(str(Path(r)))

    def ok_komga(self):
        if not self.komga_libs and not self.probar_komga():
            return False
        self.rutas = {k: v.get().strip() for k, v in getattr(self, "vars_rutas", {}).items() if v.get().strip()}
        if self.datos["modos"].get() != "enviar" and not self.rutas:
            messagebox.showwarning(TITULO, "Para descargar desde Telegram, di dónde está en este ordenador al menos "
                                           "una de las carpetas de Komga.")
            return False
        return True

    # 5
    def p_codigos(self):
        self.titulo.config(text="Códigos de Telegram para programas")
        self.texto("Para usar tu cuenta desde un programa, Telegram da dos códigos. Es gratis y se hace una vez:")
        self.texto("1.  Pulsa el botón de abajo y entra con tu teléfono (el código llega a la app de Telegram).\n"
                   "2.  Pulsa «API development tools».\n"
                   "3.  Rellena «App title» y «Short name» con lo que quieras (por ejemplo «Mis comics» y «miscomics»); "
                   "plataforma, «Desktop».\n"
                   "4.  Copia aquí «App api_id» y «App api_hash».")
        self.boton("Abrir my.telegram.org", lambda: webbrowser.open("https://my.telegram.org"))
        self.campo("api_id", self.datos["api_id"], "1234567  (solo números)")
        self.campo("api_hash", self.datos["api_hash"], "a1b2c3d4e5f6…  (32 letras y números en total)", oculto=True)
        self.texto("El api_hash es privado, como una contraseña: no lo compartas.", "Nota.TLabel", pady=(10, 0))

    def ok_codigos(self):
        i, h = self.datos["api_id"].get().strip(), self.datos["api_hash"].get().strip()
        if not re.fullmatch(r"\d{3,12}", i):
            messagebox.showwarning(TITULO, "El api_id son solo números (por ejemplo 1234567).")
            return False
        if not re.fullmatch(r"[0-9a-fA-F]{32}", h):
            messagebox.showwarning(TITULO, "El api_hash tiene 32 caracteres, letras de la a a la f y números.")
            return False
        self.datos["api_id"].set(i)
        self.datos["api_hash"].set(h.lower())
        return True

    # 6
    def p_sesion(self):
        self.titulo.config(text="Entrar en tu cuenta de Telegram")
        self.estado_tg = self.texto("Comprobando…")
        self.marco_tg = ttk.Frame(self.cuerpo)
        self.marco_tg.pack(fill="x")
        self.siguiente.config(state="disabled")
        self.tg.correr(self.tg.conectar(self.datos["api_id"].get(), self.datos["api_hash"].get()), self.tras_conectar)

    def tras_conectar(self, yo, error):
        if error:
            self.estado_tg.config(text="No se ha podido conectar: " + explicar_error(error), style="Mal.TLabel")
            return
        if yo:
            self.sesion_ok = yo.first_name or yo.username or "tu cuenta"
            self.estado_tg.config(text=f"Ya has entrado como {self.sesion_ok} ✓", style="Ok.TLabel")
            self.siguiente.config(state="normal")
            return
        self.estado_tg.config(text="Escribe tu teléfono con el prefijo del país y pulsa «Enviarme el código».",
                              style="TLabel")
        f = self.marco_tg
        self.cuerpo_tg = f
        e = ttk.Entry(f, textvariable=self.datos["telefono"], width=24)
        e.grid(row=0, column=0, sticky="w", pady=4)
        ttk.Label(f, text="Ejemplo: +34600111222", style="Nota.TLabel").grid(row=0, column=2, sticky="w", padx=8)
        self.b_codigo = ttk.Button(f, text="Enviarme el código", command=self.pedir_codigo)
        self.b_codigo.grid(row=0, column=1, padx=8)
        e.focus_set()

    def pedir_codigo(self):
        tel = re.sub(r"[\s-]", "", self.datos["telefono"].get())
        if not re.fullmatch(r"\+\d{7,15}", tel):
            messagebox.showwarning(TITULO, "Pon el teléfono con + y el prefijo del país, por ejemplo +34600111222.")
            return
        self.b_codigo.config(state="disabled")
        self.estado_tg.config(text="Pidiendo el código…", style="TLabel")
        self.tg.correr(self.tg.pedir_codigo(tel), self.tras_pedir)

    def tras_pedir(self, _, error):
        self.b_codigo.config(state="normal")
        if error:
            self.estado_tg.config(text=explicar_error(error), style="Mal.TLabel")
            return
        self.estado_tg.config(text="Te ha llegado un código a la app de Telegram (no por SMS). Escríbelo:", style="TLabel")
        f = self.cuerpo_tg
        e = ttk.Entry(f, textvariable=self.datos["codigo"], width=12)
        e.grid(row=1, column=0, sticky="w", pady=8)
        ttk.Button(f, text="Entrar", command=self.entrar).grid(row=1, column=1, padx=8)
        e.focus_set()

    def entrar(self):
        self.estado_tg.config(text="Entrando…", style="TLabel")
        self.tg.correr(self.tg.entrar(codigo=self.datos["codigo"].get().strip()), self.tras_entrar)

    def entrar_con_clave(self):
        self.estado_tg.config(text="Entrando…", style="TLabel")
        self.tg.correr(self.tg.entrar(clave=self.datos["clave"].get()), self.tras_entrar)

    def tras_entrar(self, yo, error):
        if error:
            self.estado_tg.config(text=explicar_error(error), style="Mal.TLabel")
            return
        if yo == "clave":
            self.estado_tg.config(text="Tu cuenta tiene verificación en dos pasos: escribe tu contraseña de Telegram.",
                                  style="TLabel")
            f = self.cuerpo_tg
            e = ttk.Entry(f, textvariable=self.datos["clave"], width=24, show="•")
            e.grid(row=2, column=0, sticky="w", pady=8)
            ttk.Button(f, text="Entrar", command=self.entrar_con_clave).grid(row=2, column=1, padx=8)
            e.focus_set()
            return
        self.sesion_ok = yo.first_name or yo.username or "tu cuenta"
        for w in self.cuerpo_tg.winfo_children():
            w.destroy()
        self.estado_tg.config(text=f"Has entrado como {self.sesion_ok} ✓", style="Ok.TLabel")
        self.texto("La sesión queda guardada en este ordenador. Es como tener tu cuenta abierta: no copies esa "
                   "carpeta a otro sitio. La puedes cerrar cuando quieras en Telegram › Ajustes › Dispositivos.",
                   "Nota.TLabel", pady=(10, 0))
        self.siguiente.config(state="normal")

    def ok_sesion(self):
        return bool(self.sesion_ok)

    # 7
    def p_opcionales(self):
        self.titulo.config(text="Extras para Telegram → Comic (opcionales)")
        self.texto("Fichas de cada obra (género, edad, autores, editorial…): una clave gratuita de Google AI Studio. "
                   "Sin ella todo funciona, sin esas fichas.")
        self.boton("Conseguir una clave de Gemini", lambda: webbrowser.open("https://aistudio.google.com/apikey"))
        self.campo("Clave de Gemini", self.datos["gemini"], "AIza…  (déjalo vacío si no quieres)", oculto=True)
        ttk.Separator(self.cuerpo).pack(fill="x", pady=12)
        self.texto("Avisos que suenan cuando llega una serie que vigilas: un bot tuyo. En Telegram, abre @BotFather, "
                   "escribe /newbot y sigue sus preguntas; te da un «token». Sin bot, los avisos van a tus "
                   "«Mensajes guardados», que no suenan.")
        self.boton("Abrir @BotFather", lambda: webbrowser.open("https://t.me/BotFather"))
        self.campo("Token del bot", self.datos["bot"], "123456789:AAH…  (déjalo vacío si no quieres)", oculto=True)
        self.estado_bot = self.texto("", pady=(2, 0))
        self.boton("Probar el bot", self.probar_bot)

    def probar_bot(self):
        import requests
        t = self.datos["bot"].get().strip()
        if not t:
            self.estado_bot.config(text="No hay token: los avisos irán a tus «Mensajes guardados».", style="Nota.TLabel")
            return
        try:
            r = requests.get(f"https://api.telegram.org/bot{t}/getMe", timeout=15).json()
        except Exception as e:      # noqa: BLE001
            self.estado_bot.config(text=f"No se ha podido comprobar ({type(e).__name__}).", style="Mal.TLabel")
            return
        if not r.get("ok"):
            self.estado_bot.config(text="Ese token no vale. Cópialo entero de @BotFather.", style="Mal.TLabel")
            return
        u = r["result"]["username"]
        self.estado_bot.config(text=f"Bot @{u} ✓  Ábrelo en Telegram y pulsa «Iniciar» (si no, no puede escribirte).",
                               style="Ok.TLabel")
        webbrowser.open(f"https://t.me/{u}")

    # 8
    def p_acceso(self):
        self.titulo.config(text="¿Desde dónde la vas a usar?")
        self.opcion(self.datos["acceso"], "local", "Solo desde este ordenador",
                    "Lo más seguro. La abrirás en el navegador de este ordenador.")
        self.opcion(self.datos["acceso"], "red", "También desde el móvil u otros ordenadores de casa",
                    "Pedirá un usuario y una contraseña que eliges ahora. No la abras a internet.")
        self.campo("Usuario", self.datos["usuario"], "yo")
        self.campo("Contraseña", self.datos["contrasena"], "una que no uses en otro sitio", oculto=True)

    def ok_acceso(self):
        if self.datos["acceso"].get() == "red" and not (self.datos["usuario"].get().strip() and self.datos["contrasena"].get()):
            messagebox.showwarning(TITULO, "Para usarla desde otros aparatos, pon un usuario y una contraseña.")
            return False
        return True

    # 9
    def p_final(self):
        self.titulo.config(text="Todo listo")
        modos = {"enviar": "Comic → Telegram", "recibir": "Telegram → Comic", "ambas": "las dos"}[self.datos["modos"].get()]
        bib = ("carpetas: " + ", ".join(n for n, _ in self.carpetas)) if self.datos["biblio"].get() == "carpetas" \
            else "Komga (" + self.datos["komga_url"].get() + ")"
        self.texto(f"•  Vas a usar: {modos}\n•  Biblioteca en {bib}\n•  Telegram: {self.sesion_ok}\n"
                   f"•  Acceso: {'solo este ordenador' if self.datos['acceso'].get() == 'local' else 'también desde casa'}")
        if WIN:
            ttk.Checkbutton(self.cuerpo, text="Crear un acceso directo «Cómics Telegram» en el escritorio",
                            variable=self.datos["acceso_directo"]).pack(anchor="w", pady=4)
        ttk.Checkbutton(self.cuerpo, text="Abrir la web al terminar", variable=self.datos["arrancar"]).pack(anchor="w", pady=4)
        self.texto("Para abrirla otro día: " + ("el acceso directo del escritorio (o iniciar.bat)." if WIN else
                                                 "iniciar.sh (en Mac, iniciar.command).") +
                   " Para cambiar algo, vuelve a abrir este asistente.", "Nota.TLabel", pady=(12, 0))

    # -------------------------------------------------------------- guardar
    def guardar(self):
        d = {k: v.get() for k, v in self.datos.items()}
        val = {"MODOS": {"ambas": "enviar,recibir"}.get(d["modos"], d["modos"]),
               "TG_API_ID": d["api_id"].strip(), "TG_API_HASH": d["api_hash"].strip()}
        if d["biblio"] == "carpetas":
            val.update(CARPETAS=";".join(f"{n}={r}" for n, r in self.carpetas), KOMGA_API_KEY="", KOMGA_RUTAS="")
        else:
            val.update(CARPETAS="", KOMGA_URL=d["komga_url"].strip().rstrip("/"), KOMGA_API_KEY=d["komga_key"].strip(),
                       KOMGA_RUTAS=";".join(f"{k}={v}" for k, v in self.rutas.items()))
        if d["modos"] != "enviar":
            val.update(GEMINI_API_KEY=d["gemini"].strip(), VIGILANTE_BOT_TOKEN=d["bot"].strip())
        if d["acceso"] == "red":
            val.update(ENVIO_HOST="0.0.0.0", ENVIO_USUARIO=d["usuario"].strip(), ENVIO_CLAVE=d["contrasena"])
        else:
            val.update(ENVIO_HOST="127.0.0.1")
        try:
            escribir_env(val)
        except OSError as e:
            messagebox.showerror(TITULO, f"No se ha podido guardar la configuración: {e}")
            return
        if WIN and d["acceso_directo"]:
            crear_acceso_directo()
        self.tg.correr(self.tg.cerrar(), lambda *_: None)      # la sesión la usará la web: que la suelte
        if d["arrancar"]:
            arrancar()
        messagebox.showinfo(TITULO, "Guardado. " + ("La web se abrirá en tu navegador en unos segundos." if d["arrancar"]
                                                     else "Ábrela cuando quieras con " + ("el acceso directo." if WIN else "iniciar.sh.")))
        self.raiz.after(300, self.raiz.destroy)


def crear_acceso_directo():
    destino = AQUI / "iniciar.bat"
    ps = ("$d=[Environment]::GetFolderPath('Desktop');"
          "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Cómics Telegram.lnk'));"
          f"$s.TargetPath='{destino}';$s.WorkingDirectory='{AQUI}';$s.WindowStyle=7;$s.Save()")
    try:
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       check=True, timeout=60, creationflags=0x08000000)
    except (OSError, subprocess.SubprocessError):
        messagebox.showwarning(TITULO, "No se ha podido crear el acceso directo. Usa iniciar.bat de la carpeta del programa.")


def arrancar():
    if WIN:
        os.startfile(str(AQUI / "iniciar.bat"))          # noqa: S606 — es el arranque del propio programa
    else:
        iniciar = AQUI / ("iniciar.command" if sys.platform == "darwin" else "iniciar.sh")
        subprocess.Popen([str(iniciar)], cwd=str(AQUI), start_new_session=True)


if __name__ == "__main__":
    if WIN:
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)      # letras nítidas en pantallas con zoom
        except Exception:      # noqa: BLE001
            pass
    raiz = tk.Tk()

    def avisar_error(tipo, valor, _traza):
        import traceback
        traceback.print_exception(tipo, valor, _traza)
        messagebox.showerror(TITULO, f"Algo ha fallado: {tipo.__name__}: {valor}\n\n"
                                     "Si se repite, avísalo en github.com/volteret4/comics-telegram/issues")
    raiz.report_callback_exception = avisar_error
    Asistente(raiz)
    raiz.mainloop()
