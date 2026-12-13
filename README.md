# Komga ⇄ Telegram

Web pequeña, en tu propio servidor, para tu biblioteca de [Komga](https://komga.org) y tu cuenta de Telegram (no un bot):

- **Comic → Telegram** (pestaña *Enviar*): manda una serie de Komga a un grupo o tema de Telegram, con una foto,
  un pie (guion, dibujo, título, año y sinopsis) y los archivos en paquetes de 10. Marca lo ya enviado.
- **Telegram → Comic** (pestaña *Recibir*): lee los canales y grupos que elijas, junta cada portada con sus archivos
  y los descarga con un clic a una biblioteca de Komga, con autores, fecha y sinopsis.
- **Galería**: las portadas de las dos cosas en rejilla, con buscador y filtros.

Se instala una, la otra o las dos (`MODOS` en `envio/.env`).

**Tutorial de instalación paso a paso: https://volteret4.github.io/comics-telegram/**

## Resumen rápido

```bash
cd ~ && git clone https://github.com/volteret4/comics-telegram.git && cd comics-telegram
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp envio/.env.ejemplo envio/.env && chmod 600 envio/.env && nano envio/.env
.venv/bin/python envio/tg_login.py
.venv/bin/python envio/app.py
```

Y se abre http://localhost:8796. Para dejarla siempre encendida, el servicio de systemd `envio/comics-envio.service`
(ver el tutorial).

## Datos

- Configuración: `envio/.env` (no se versiona; nunca lo subas a ningún sitio).
- Sesión de Telegram y base de datos (SQLite): `~/.local/state/comics_envio/`. La sesión es como tener la cuenta
  abierta: no la copies ni la compartas.
