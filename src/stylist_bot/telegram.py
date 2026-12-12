"""Casca do Telegram: long polling, repassando /start, texto, fotos de gosto e prints."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, MutableMapping
from typing import Any, Literal

from telegram import Document, InlineKeyboardButton, InlineKeyboardMarkup, PhotoSize, Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

from stylist_bot.carrinho import Print
from stylist_bot.imagem import Imagem
from stylist_bot.stylist import ModeloIndisponivel, Stylist

LIMITE_TELEGRAM = 4096
RESPOSTA_ERRO = "Deu um problema aqui do meu lado. Tenta de novo daqui a pouco?"
ANALISAR = "analisar"
TIPOS_DE_IMAGEM = {"image/jpeg", "image/png", "image/gif", "image/webp"}
ESPERA_DO_ALBUM = 2.0
"""Segundos para as outras fotos de um álbum chegarem antes de responder a legenda."""
BOTAO_ANALISAR = InlineKeyboardMarkup([[InlineKeyboardButton("Analisar", callback_data=ANALISAR)]])

log = logging.getLogger(__name__)

Contexto = ContextTypes.DEFAULT_TYPE
Destino = Literal["conversa", "faxina"]


def destino_da_foto(
    legenda: str | None, album: str | None, destinos_dos_albuns: MutableMapping[str, Destino]
) -> Destino:
    """Foto com legenda vai para a conversa (gosto); sem legenda, é print do carrinho.

    O Telegram põe a legenda só na primeira mensagem de um álbum, então essa primeira decide
    o álbum inteiro, guardado em `destinos_dos_albuns` pelo `media_group_id`."""
    if album is not None and album in destinos_dos_albuns:
        return destinos_dos_albuns[album]
    destino: Destino = "conversa" if legenda and legenda.strip() else "faxina"
    if album is not None:
        destinos_dos_albuns[album] = destino
    return destino


class CanalDoTelegram:
    """O canal da Busca: o aviso de garimpando e o Moodboard saem direto no chat."""

    def __init__(self, bot: Any, chat_id: int) -> None:
        self._bot = bot
        self._chat_id = chat_id

    async def avisar(self, texto: str) -> None:
        await self._bot.send_message(self._chat_id, texto)

    async def enviar_moodboard(self, moodboard: Imagem, texto: str) -> None:
        await self._bot.send_photo(self._chat_id, moodboard.dados)
        for parte in _partir(texto):
            await self._bot.send_message(self._chat_id, parte, disable_web_page_preview=True)


def criar_app(token: str, stylist: Stylist) -> Application:  # type: ignore[type-arg]
    async def atender(
        update: Update,
        contexto: Contexto,
        pedir: Callable[[int], Awaitable[str | list[str] | None]],
    ) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        try:
            async with _digitando(contexto, chat.id):
                resposta = await pedir(chat.id)
        except ModeloIndisponivel:
            log.exception("O modelo não respondeu")
            resposta = RESPOSTA_ERRO
        for parte in partes_da_resposta(resposta):
            await contexto.bot.send_message(chat.id, parte)

    async def barrar_nao_liberados(update: Update, contexto: Contexto) -> None:
        """Roda antes de tudo, para qualquer tipo de update (comando, foto, figurinha)."""
        chat = update.effective_chat
        if chat is not None and not stylist.liberado(chat.id):
            # É assim que se descobre o chat ID para colocar em ALLOWED_CHAT_IDS.
            log.info("Chat não liberado ignorado: id=%s nome=%s", chat.id, chat.full_name)
            raise ApplicationHandlerStop

    async def ao_start(update: Update, contexto: Contexto) -> None:
        await atender(update, contexto, stylist.start)

    async def ao_texto(update: Update, contexto: Contexto) -> None:
        mensagem = update.effective_message
        if mensagem is None or mensagem.text is None:
            return
        texto = mensagem.text
        await atender(
            update,
            contexto,
            lambda chat_id: stylist.responder(
                chat_id, texto, CanalDoTelegram(contexto.bot, chat_id)
            ),
        )

    async def ao_foto(update: Update, contexto: Contexto) -> None:
        mensagem = update.effective_message
        chat = update.effective_chat
        if mensagem is None or chat is None:
            return
        arquivo: PhotoSize | Document
        if mensagem.photo:
            arquivo, media_type = mensagem.photo[-1], "image/jpeg"  # o maior tamanho
        elif mensagem.document and mensagem.document.mime_type in TIPOS_DE_IMAGEM:
            arquivo, media_type = mensagem.document, mensagem.document.mime_type
        else:
            return
        dados = bytes(await (await arquivo.get_file()).download_as_bytearray())
        album = mensagem.media_group_id
        dados_do_chat = contexto.chat_data if contexto.chat_data is not None else {}
        destinos = dados_do_chat.setdefault("destinos_dos_albuns", {})
        legenda = mensagem.caption
        if destino_da_foto(legenda, album, destinos) == "conversa":
            envio = album or f"mensagem-{mensagem.message_id}"
            stylist.guardar_foto(chat.id, envio, Imagem(media_type=media_type, dados=dados))
            if album is None:
                if legenda:
                    await atender(
                        update,
                        contexto,
                        lambda chat_id: stylist.responder_com_fotos(
                            chat_id, legenda, envio, CanalDoTelegram(contexto.bot, chat_id)
                        ),
                    )
                return
            # Num álbum, só a primeira mensagem agenda a resposta; legendas de outras fotos do
            # mesmo álbum entram nessa resposta em vez de abrir outra.
            legendas: dict[str, list[str]] = dados_do_chat.setdefault("legendas_dos_albuns", {})
            ja_agendado = album in legendas
            legendas.setdefault(album, [])
            if legenda:
                legendas[album].append(legenda)
            if ja_agendado:
                return

            async def responder_ao_album() -> None:
                await asyncio.sleep(ESPERA_DO_ALBUM)
                texto = "\n".join(legendas.get(album, []))
                await atender(
                    update,
                    contexto,
                    lambda chat_id: stylist.responder_com_fotos(
                        chat_id, texto, album, CanalDoTelegram(contexto.bot, chat_id)
                    ),
                )

            # Não bloqueia: as outras fotos do álbum precisam ser recebidas nesse meio-tempo.
            contexto.application.create_task(responder_ao_album(), update=update)
            return
        quantos = stylist.guardar_print(chat.id, Print(media_type=media_type, dados=dados))
        if quantos is None:
            return
        texto = (
            f"Recebi {quantos} print{'s' if quantos > 1 else ''}. Manda mais ou toca em Analisar."
        )
        # Um álbum chega como várias mensagens: atualiza o mesmo aviso em vez de repetir.
        anterior = dados_do_chat.get("aviso_do_album")
        if album is not None and anterior is not None and anterior[0] == album:
            await contexto.bot.edit_message_text(
                texto, chat_id=chat.id, message_id=anterior[1], reply_markup=BOTAO_ANALISAR
            )
            return
        aviso = await contexto.bot.send_message(chat.id, texto, reply_markup=BOTAO_ANALISAR)
        dados_do_chat["aviso_do_album"] = (album, aviso.message_id)

    async def ao_analisar(update: Update, contexto: Contexto) -> None:
        toque = update.callback_query
        if toque is None:
            return
        await toque.answer()
        # Tira o botão para um segundo toque não analisar de novo.
        with contextlib.suppress(Exception):
            await toque.edit_message_reply_markup(reply_markup=None)
        await atender(update, contexto, stylist.fazer_faxina)

    app = Application.builder().token(token).build()
    app.add_handler(TypeHandler(Update, barrar_nao_liberados), group=-1)
    app.add_handler(CommandHandler("start", ao_start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, ao_texto))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, ao_foto))
    app.add_handler(CallbackQueryHandler(ao_analisar, pattern=f"^{ANALISAR}$"))
    return app


@contextlib.asynccontextmanager
async def _digitando(contexto: Contexto, chat_id: int) -> AsyncIterator[None]:
    """Mantém o "digitando..." enquanto espera: o aviso do Telegram some em 5 segundos."""

    async def repetir() -> None:
        while True:
            with contextlib.suppress(Exception):
                await contexto.bot.send_chat_action(chat_id, ChatAction.TYPING)
            await asyncio.sleep(4)

    tarefa = asyncio.create_task(repetir())
    try:
        yield
    finally:
        tarefa.cancel()


def partes_da_resposta(resposta: str | list[str] | None) -> list[str]:
    """Uma resposta pode ter várias mensagens (a Faxina e a Leitura de estilo): saem em ordem."""
    mensagens = [resposta] if isinstance(resposta, str) else resposta or []
    return [parte for mensagem in mensagens for parte in _partir(mensagem)]


def _partir(texto: str) -> list[str]:
    """Quebra respostas longas no limite de tamanho de mensagem do Telegram."""
    return [texto[i : i + LIMITE_TELEGRAM] for i in range(0, len(texto), LIMITE_TELEGRAM)]
