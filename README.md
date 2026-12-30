# Komga ⇄ Telegram

Web pequeña que funciona en tu propio ordenador (Windows, Linux o Mac) y une tu biblioteca de cómics con
Telegram usando tu cuenta (no un bot). La biblioteca puede estar en [Komga](https://komga.org) o simplemente en
carpetas, una por serie.

**[Instalación](#instalación)** · **[Uso](#uso)** · [Documentación](https://volteret4.github.io/docs/proyectos/comics-telegram/)

- **Comic → Telegram** (pestaña *Enviar*): manda una serie a un grupo, canal o tema de Telegram, con una foto,
  un pie (guion, dibujo, título, año y sinopsis) y los archivos de 10 en 10. Marca lo ya enviado.
- **Telegram → Comic** (pestaña *Recibir*): lee los canales y grupos que elijas, junta cada portada con sus archivos
  y los descarga con un clic a tu biblioteca, con autores, fecha y sinopsis. Su **vigilante** avisa (por un bot tuyo)
  de las series que sigues y, si quieres, las descarga solas.
- **Galería**: las portadas en rejilla, con buscador y filtros.
- **Cola**: los envíos y las descargas en marcha o en cola, con su progreso, para pararlos. Si la web se cierra a
  medias (al guardar Ajustes se reinicia, Android la mata, se apaga el ordenador), al volver a arrancar se retoman:
  las descargas se saltan los archivos ya bajados y los envíos lo ya mandado (`envios_pendientes.json` y
  `descargas_pendientes.json`, en la carpeta de datos).
- **Adónde bajar**: al descargar se elige una biblioteca (`<biblioteca>/Telegram/<serie>`), una de las **carpetas de
  descarga** (Ajustes › Biblioteca; `<carpeta>/<serie>`, sin escanear nada) u «Otra carpeta…» en ese momento. Se
  recuerda la última.
- **Datos y portadas**: en la ficha de una serie, «Buscar datos y portada» enseña lo que tienen Open Library,
  AniList, Google Books y ComicVine (con portada) para elegir. Recibir hace las fichas solo. Open Library y AniList
  no piden clave; Gemini (clasifica género, edad…) y Google Books piden una clave **gratuita** (Ajustes › Datos, portadas y avisos).
- **Funcionamiento** (Ajustes): siempre en marcha (lee los canales cada N minutos), **sincronizar cada X horas**
  (se pone en marcha sola, lee los canales, el vigilante avisa y baja lo suyo, espera a que acaben las descargas y se
  para; si la abres tú, se para tras 10 minutos sin usarla) o solo cuando la abres. Ahí mismo, «Sincronizar ahora»
  y «Parar la web». En Android lo lanza una alarma del sistema (la app no debe tener restricciones de batería); en
  el ordenador, `abrir.py --fondo` (lo que arranca al entrar) se queda de programador.
- **Tomos sueltos**: en Ajustes › Biblioteca, una carpeta dentro de cada biblioteca (p. ej. «Sueltos») para libros y
  cómics de un solo tomo: cada archivo es una serie, como el «directorio de one-shots» de Komga (con Komga, pon el
  mismo nombre allí). Al bajar de Telegram un solo archivo, «Tomo suelto» lo deja ahí, con su portada al lado.
- **Apps lectoras** (Moon+ Reader, ReadEra, Mihon y sus parientes: Kahon, TachiyomiSY, J2K, Komikku): en
  Ajustes › Biblioteca se importa la copia que exportan (.mrstd, .bak, .tachibk). Las series de Mihon se emparejan
  por título y dan autores, dibujantes, sinopsis, géneros, estado, categorías (como etiquetas) y leídos.
  Propone sus carpetas como bibliotecas y aprovecha autores, sinopsis, géneros y portadas de Moon+ (también las
  de los .cbr, que en el móvil no se pueden abrir) y los favoritos y leídos de las dos. Se guarda en
  `lectoras.json`, en la carpeta de datos: no se toca nada de las apps ni de los cómics.

No hace falta que el ordenador esté siempre encendido: al arrancar la web lee lo que llegó mientras estaba apagada.

**Tutorial paso a paso (Windows o Linux|Mac), adaptado a tu biblioteca y a lo que quieras instalar, o solo los comandos para copiar:
https://volteret4.github.io/comics-telegram/**

## Instalación

Lo más cómodo es el [tutorial paso a paso](https://volteret4.github.io/comics-telegram/), que se adapta a tu sistema. En Windows hay un [instalador](#instalador-fácil-para-windows) y en Android, una [app](#app-de-android). En Linux o Mac, con Python 3.10 o más nuevo:

```bash
git clone https://github.com/volteret4/comics-telegram.git && cd comics-telegram
```

```bash
./instalar.sh
```

```bash
.venv/bin/python abrir.py
```

## Uso

Se abre en <http://localhost:8796>. La primera vez, el [asistente](#asistente-en-el-navegador) pide tu biblioteca y tu cuenta de Telegram. Después, **Enviar** manda una serie a un grupo o canal, **Recibir** descarga lo que llega a los canales que elijas y **Cola** enseña lo que está en marcha. Todo se cambia en **Ajustes**.

## Instalador fácil para Windows

Descarga [Instalador-Comics-Telegram.bat](https://volteret4.github.io/comics-telegram/Instalador-Comics-Telegram.bat)
y ábrelo. Es un archivo de texto que se puede leer con el Bloc de notas antes de abrirlo: instala Python si falta
(winget), baja el programa a `%USERPROFILE%\comics-telegram`, prepara lo que necesita y pone la web en marcha.
Lo demás pasa en el navegador. Volver a abrir el instalador actualiza el programa sin tocar tu configuración.

## App de Android

`android/` es la misma web dentro de una app (Python con [Chaquopy](https://chaquo.com/chaquopy/)): no hace falta
ordenador. La barra de arriba y las pestañas (flotando abajo) son nativas y cada página va en su propio WebView, que no
se recarga al cambiar de pestaña; dentro de la app la web esconde su cabecera (`html.app`) y le cuenta a la app lo que
había en ella (título, estado de Telegram, botones, atrás). Tirar hacia abajo recarga; las carpetas se eligen con el
selector de Android. Mientras sube o baja algo, el aviso fijo dice qué y cuánto lleva. La web corre como servicio con un aviso fijo («Parar» la para), así que
el vigilante sigue con la app cerrada; en Ajustes, «Arrancar sola al encender el móvil». La primera vez la app pide
acceso a todos los archivos (para una biblioteca en carpetas del móvil o para descargar en ella; con Komga y solo
enviar no hace falta) y que el ahorro de batería no la limite. La carpeta de datos es siempre la de la app (no se
elige), para que las actualizaciones no pierdan nada.

- Se instala desde el repositorio F-Droid personal (pepecono, por Tailscale). GitHub Actions (`.github/workflows/apk.yml`)
  la compila con cada cambio en `android/` o `envio/` y publica `comicstelegram-N.apk` en Releases, firmada con la clave
  debug del arcolinux (secreto `DEBUG_KEYSTORE_B64`).
- Compilar a mano: `cd android && python3 -m pip wheel --no-deps -w app/ruedas pyaes && ./gradlew assembleDebug
  -PbuildPython=/ruta/a/python3.13` (Chaquopy necesita un Python 3.13; `-Pemulador` añade x86_64 para el emulador).
- Diferencias con el ordenador: sin Komga, las portadas de .cbr y .pdf no salen (no hay 7-Zip ni Poppler); con Komga
  se envía bajando los archivos de Komga, y recibir solo baja a carpetas del móvil (KOMGA_RUTAS a una carpeta que
  Komga lea, si la hay). Sin `cryptg`: Telethon cifra con la OpenSSL del Python de la app.

## Asistente en el navegador

`abrir.py` pone la web en marcha en segundo plano (sin ventana) si no lo está y la abre en el navegador. Sin
configurar, la web solo enseña el asistente (`/configurar`), en tres pasos (qué usar y biblioteca; códigos de
Telegram y entrar; todo listo, con lo opcional para después): pregunta cada dato con ejemplos, entra en Telegram
(el código se escribe en la página), guarda la configuración en la carpeta de datos, pone el arranque automático al
entrar en el ordenador y un acceso directo, y se reinicia con lo nuevo. Después está en **Ajustes** (el engranaje de arriba): una lista de
opciones que se abren y guardan cada una por separado (parar la web está en «Funcionamiento»).

| | Windows | Linux o Mac |
|---|---|---|
| Abrir (y configurar la primera vez) | acceso directo «Cómics Telegram» | `.venv/bin/python abrir.py` |
| Ajustes | `configurar.bat` o «Ajustes» en la web | `.venv/bin/python abrir.py --ajustes` |
| Arranque automático | carpeta Inicio | Linux: `~/.config/autostart`; Mac: `~/Library/LaunchAgents` |

En Ajustes (opción «Datos y copia de la configuración») se puede **exportar** la configuración a un archivo (con las claves, sin la sesión
de Telegram) e **importarla** en otro aparato, también desde la bienvenida de la primera vez.

`/configurar` solo funciona desde el propio ordenador (`localhost`), salvo si la web tiene usuario y contraseña. Las
claves guardadas no se devuelven nunca a la página. El asistente con ventanas de antes (`asistente.py`, necesita Tk)
sigue funcionando.

## Resumen rápido

| | Windows | Linux o Mac |
|---|---|---|
| Instalar | doble clic en `instalar.bat` | `./instalar.sh` |
| Configurar | `configurar.bat` (asistente) o `envio\.env` | `.venv/bin/python asistente.py` o `envio/.env` |
| Sesión de Telegram (una vez) | `sesion_telegram.bat` | `./sesion_telegram.sh` (Mac: `.command`) |
| Arrancar | `iniciar.bat` | `./iniciar.sh` (Mac: `iniciar.command`) |

Se abre en http://localhost:8796. Hace falta Python 3.10 o más nuevo y, para las portadas de .cbr y .pdf sin Komga,
7-Zip y Poppler (opcionales).

En `envio/.env`: `MODOS` (`enviar`, `recibir` o los dos), `CARPETAS` (sin Komga) o `KOMGA_URL`, `KOMGA_API_KEY` y
`KOMGA_RUTAS` (con Komga), y `TG_API_ID` / `TG_API_HASH` de https://my.telegram.org. Cada línea está explicada en
`envio/.env.ejemplo`.

## Tus datos

Todo va a la **carpeta de datos**: `~/.local/state/comics_envio/` por defecto (en Windows,
`C:\Users\<tú>\.local\state\comics_envio`). Se puede cambiar en Ajustes: lo que hay se mueve a la nueva al reiniciar
y en la de por defecto queda solo `carpeta_datos.txt` con la ruta. `COMICS_DATOS` (variable de entorno) manda sobre todo.

- Configuración: `config.env`, solo legible por ti. Sigue valiendo `envio/.env`; si están los dos, manda `config.env`.
  Nunca los subas a ningún sitio.
- Sesión de Telegram (`telegram.session`) y base de datos (`comics.db`, SQLite). La sesión es como tener la cuenta
  abierta: no la copies ni la compartas, ni pongas la carpeta de datos en la nube.
- `web.log`: lo que escribe la web cuando la arranca `abrir.py`.
- Sin Komga, lo que se corrige en la web se guarda en la carpeta de cada serie: `.ficha.json` y `series.json`
  (el formato que lee Komga, por si algún día lo usas).
