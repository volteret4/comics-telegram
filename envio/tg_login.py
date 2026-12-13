#!/usr/bin/env python3
"""Inicia la sesión de Telegram con tu cuenta (una sola vez) y lista tus grupos (y sus temas) para elegir TG_CHAT y TG_TEMA.

Pide el teléfono, el código que te llega a Telegram y, si la tienes, la contraseña de dos pasos.
La sesión queda en ~/.local/state/comics_envio/telegram.session: es como tener la cuenta abierta,
no la copies ni la subas a ningún sitio.

Para la web parada mientras lo ejecutas (systemctl --user stop comics-envio) y arráncala después.
"""
import asyncio
import os
from pathlib import Path

from telethon import TelegramClient
from telethon.tl.functions.messages import GetForumTopicsRequest

AQUI = Path(__file__).resolve().parent
for linea in (AQUI / ".env").read_text().splitlines() if (AQUI / ".env").exists() else []:
    if "=" in linea and not linea.lstrip().startswith("#"):
        k, v = linea.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip("'\""))

ESTADO = Path(os.path.expanduser("~/.local/state/comics_envio"))
ESTADO.mkdir(parents=True, exist_ok=True)


async def main():
    api_id, api_hash = os.environ.get("TG_API_ID"), os.environ.get("TG_API_HASH")
    if not (api_id and api_hash):
        raise SystemExit("Pon TG_API_ID y TG_API_HASH en envio/.env (se sacan en https://my.telegram.org > API development tools)")
    cliente = TelegramClient(str(ESTADO / "telegram"), int(api_id), api_hash)
    await cliente.start()
    yo = await cliente.get_me()
    print(f"\nSesión iniciada como {yo.first_name} (@{yo.username or '-'})\n\nGrupos y chats (pon el id en TG_CHAT):")
    async for d in cliente.iter_dialogs(limit=200):
        if d.is_group or d.is_channel:
            print(f"  {d.id:>16}  {d.name}")
            if getattr(d.entity, "forum", False):
                r = await cliente(GetForumTopicsRequest(peer=d.entity, offset_date=None, offset_id=0,
                                                        offset_topic=0, limit=100))
                for t in r.topics:
                    if hasattr(t, "title"):
                        print(f"  {'':>16}    tema {t.id:>6}  {t.title}")
    print("\nSi el grupo tiene temas, pon en TG_TEMA el número o el nombre del tema (vacío = General).")
    os.chmod(ESTADO / "telegram.session", 0o600)
    await cliente.disconnect()


asyncio.run(main())
