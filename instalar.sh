#!/usr/bin/env bash
# Instala comics-telegram en esta carpeta: entorno de Python (.venv), lo que necesita y envio/.env
set -euo pipefail
cd "$(dirname "$0")"
PY=$(command -v python3 || command -v python || true)
[ -n "$PY" ] || { echo "Falta Python 3: instálalo (ver el tutorial) y vuelve a probar."; exit 1; }
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "Hace falta Python 3.10 o más nuevo."; exit 1; }
if [ ! -x .venv/bin/python ]; then
    "$PY" -m venv .venv || { echo "No se pudo crear el entorno. En Debian/Ubuntu: sudo apt install python3-venv"; exit 1; }
fi
.venv/bin/python -m pip install -q --upgrade pip
if ! .venv/bin/python -m pip install -q -r requirements.txt; then
    echo "Reintento sin cryptg (solo acelera las descargas)…"
    grep -v cryptg requirements.txt > .req.txt && .venv/bin/python -m pip install -q -r .req.txt; rm -f .req.txt
fi
if [ ! -f envio/.env ]; then
    cp envio/.env.ejemplo envio/.env && chmod 600 envio/.env
    echo "Creado envio/.env: ábrelo y rellénalo (ver el tutorial)."
fi
chmod +x iniciar.sh iniciar.command sesion_telegram.sh sesion_telegram.command 2>/dev/null || true
echo "Instalado."
