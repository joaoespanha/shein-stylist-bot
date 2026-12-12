"""Ponto de entrada: `python -m stylist_bot`."""

import logging
import os
import sys

from stylist_bot.apify import BaixadorHttp, VitrineApify
from stylist_bot.banco import Banco
from stylist_bot.claude import Claude
from stylist_bot.config import carregar_config
from stylist_bot.links import SeguidorDeLinks
from stylist_bot.ptax import Ptax
from stylist_bot.stylist import Stylist
from stylist_bot.telegram import criar_app


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
    )
    # O httpx loga cada URL da API do Telegram, e a URL carrega o token do bot.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    log = logging.getLogger("stylist_bot")

    config = carregar_config(os.environ)
    if not config.caminho_persona.exists():
        sys.exit(f"Personalidade não encontrada em {config.caminho_persona} (fica fora do git).")
    if not config.chats_liberados:
        log.warning("ALLOWED_CHAT_IDS vazio: o bot não vai responder ninguém.")

    banco = Banco(config.caminho_banco)
    # O mesmo adaptador do Apify faz a Busca e lê o produto de um link (ADR 0001).
    vitrine = VitrineApify(config.apify_token, banco) if config.apify_token else None
    stylist = Stylist(
        liberados=config.chats_liberados,
        banco=banco,
        modelo=Claude(banco=banco),
        persona=config.caminho_persona.read_text(encoding="utf-8"),
        cambio=Ptax(reserva=config.cambio_reserva),
        vitrine=vitrine,
        baixador=BaixadorHttp(),
        catalogo=vitrine,
        seguidor=SeguidorDeLinks(),
    )
    if config.apify_token is None:
        log.warning("APIFY_TOKEN vazio: o bot conversa, mas não faz Busca nem abre links da Shein.")
    log.info("Bot no ar com %d chat(s) liberado(s).", len(config.chats_liberados))
    criar_app(config.telegram_token, stylist).run_polling()


if __name__ == "__main__":
    main()
