#!/usr/bin/env bash
# Arranca la web y la abre en el navegador. Para pararla: cierra esta ventana o pulsa Ctrl+C.
cd "$(dirname "$0")"
puerto=$(grep -E '^ENVIO_PUERTO=[0-9]+' envio/.env 2>/dev/null | cut -d= -f2)
url="http://localhost:${puerto:-8796}"
( sleep 4; if command -v xdg-open >/dev/null; then xdg-open "$url"; else open "$url"; fi ) >/dev/null 2>&1 &
echo "Web en $url (Ctrl+C para pararla)"
exec .venv/bin/python envio/app.py
