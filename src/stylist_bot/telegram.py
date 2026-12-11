"""Casca do Telegram: long polling, repassando /start e texto para o Stylist."""

import logging
from collections.abc import Awaitable, Callable

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from stylist_bot.stylist import ModeloIndisponivel, Stylist

LIMITE_TELEGRAM = 4096
RESPOSTA_ERRO = "Deu um problema aqui do meu lado. Tenta de novo daqui a pouco?"

log = logging.getLogger(__name__)

Contexto = ContextTypes.DEFAULT_TYPE


def criar_app(token: str, stylist: Stylist) -> Application:  # type: ignore[type-arg]
    async def atender(
        update: Update, contexto: Contexto, pedir: Callable[[int], Awaitable[str | None]]
    ) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        if not stylist.liberado(chat.id):
            # É assim que se descobre o chat ID para colocar em ALLOWED_CHAT_IDS.
            log.info("Chat não liberado ignorado: id=%s nome=%s", chat.id, chat.full_name)
            return
        await contexto.bot.send_chat_action(chat.id, ChatAction.TYPING)
        try:
            resposta = await pedir(chat.id)
        except ModeloIndisponivel:
            log.exception("O modelo não respondeu")
            resposta = RESPOSTA_ERRO
        for parte in _partir(resposta or ""):
            await contexto.bot.send_message(chat.id, parte)

    async def ao_start(update: Update, contexto: Contexto) -> None:
        await atender(update, contexto, stylist.start)

    async def ao_texto(update: Update, contexto: Contexto) -> None:
        mensagem = update.effective_message
        if mensagem is None or mensagem.text is None:
            return
        texto = mensagem.text
        await atender(update, contexto, lambda chat_id: stylist.responder(chat_id, texto))

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", ao_start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, ao_texto))
    return app


def _partir(texto: str) -> list[str]:
    """Quebra respostas longas no limite de tamanho de mensagem do Telegram."""
    return [texto[i : i + LIMITE_TELEGRAM] for i in range(0, len(texto), LIMITE_TELEGRAM)]
