#!/usr/bin/env bash
# Inicia la sesión de Telegram con tu cuenta (una sola vez). Con la web parada.
cd "$(dirname "$0")"
.venv/bin/python envio/tg_login.py
