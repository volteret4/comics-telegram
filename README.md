# Komga ⇄ Telegram

Web pequeña que funciona en tu propio ordenador (Windows, Linux o Mac) y une tu biblioteca de cómics con
Telegram usando tu cuenta (no un bot). La biblioteca puede estar en [Komga](https://komga.org) o simplemente en
carpetas, una por serie.

- **Comic → Telegram** (pestaña *Enviar*): manda una serie a un grupo, canal o tema de Telegram, con una foto,
  un pie (guion, dibujo, título, año y sinopsis) y los archivos de 10 en 10. Marca lo ya enviado.
- **Telegram → Comic** (pestaña *Recibir*): lee los canales y grupos que elijas, junta cada portada con sus archivos
  y los descarga con un clic a tu biblioteca, con autores, fecha y sinopsis. Su **vigilante** avisa (por un bot tuyo)
  de las series que sigues y, si quieres, las descarga solas.
- **Galería**: las portadas en rejilla, con buscador y filtros.

No hace falta que el ordenador esté siempre encendido: al arrancar la web lee lo que llegó mientras estaba apagada.

**Tutorial paso a paso, adaptado a tu sistema, a tu biblioteca y a lo que quieras instalar:
https://volteret4.github.io/comics-telegram/**

## Resumen rápido

| | Windows | Linux o Mac |
|---|---|---|
| Instalar | doble clic en `instalar.bat` | `./instalar.sh` |
| Configurar | `envio\.env` (Bloc de notas) | `envio/.env` |
| Sesión de Telegram (una vez) | `sesion_telegram.bat` | `./sesion_telegram.sh` (Mac: `.command`) |
| Arrancar | `iniciar.bat` | `./iniciar.sh` (Mac: `iniciar.command`) |

Se abre en http://localhost:8796. Hace falta Python 3.10 o más nuevo y, para las portadas de .cbr y .pdf sin Komga,
7-Zip y Poppler (opcionales).

En `envio/.env`: `MODOS` (`enviar`, `recibir` o los dos), `CARPETAS` (sin Komga) o `KOMGA_URL`, `KOMGA_API_KEY` y
`KOMGA_RUTAS` (con Komga), y `TG_API_ID` / `TG_API_HASH` de https://my.telegram.org. Cada línea está explicada en
`envio/.env.ejemplo`.

## Tus datos

- Configuración: `envio/.env` (no se versiona; nunca lo subas a ningún sitio).
- Sesión de Telegram y base de datos (SQLite): `~/.local/state/comics_envio/` (en Windows,
  `C:\Users\<tú>\.local\state\comics_envio`). La sesión es como tener la cuenta abierta: no la copies ni la compartas.
- Sin Komga, lo que se corrige en la web se guarda en la carpeta de cada serie: `.ficha.json` y `series.json`
  (el formato que lee Komga, por si algún día lo usas).
