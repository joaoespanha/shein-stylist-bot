"""Casca do Telegram: long polling, repassando /start, /meusgostos, texto, fotos de gosto,
prints e a coloração (/coloracao, quiz em botões e selfie); e o agendador do Envio semanal."""

import asyncio
import contextlib
import functools
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, MutableMapping
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from telegram import (
    Document,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    PhotoSize,
    Update,
)
from telegram.constants import ChatAction
from telegram.error import RetryAfter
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

from stylist_bot import coloracao, envio_semanal, meus_gostos
from stylist_bot.banco import Reacao
from stylist_bot.carrinho import Print
from stylist_bot.imagem import Imagem
from stylist_bot.reacoes import Toque
from stylist_bot.stylist import ModeloIndisponivel, Stylist

LIMITE_TELEGRAM = 4096
LIMITE_DA_LEGENDA = 1024
RESPOSTA_ERRO = "Deu um problema aqui do meu lado. Tenta de novo daqui a pouco?"
ANALISAR = "analisar"
TIPOS_DE_IMAGEM = {"image/jpeg", "image/png", "image/gif", "image/webp"}
ESPERA_DO_ALBUM = 2.0
"""Segundos para as outras fotos de um álbum chegarem antes de responder a legenda."""
BOTAO_ANALISAR = InlineKeyboardMarkup([[InlineKeyboardButton("Analisar", callback_data=ANALISAR)]])
REAGIR = "reacao"
ROTULOS_DAS_REACOES: dict[Reacao, str] = {"amei": "❤️", "nao_curti": "👎"}
REACOES: dict[str, Reacao] = {"amei": "amei", "nao_curti": "nao_curti"}
MOODBOARD_SUMIU = "Não achei esse Moodboard por aqui."
BOTAO_INVALIDO = "Esse botão não funciona mais."
QUIZ = "cor"
APAGAR = "apagar"
AGENDADOR = "agendador_do_envio_semanal"

log = logging.getLogger(__name__)

Contexto = ContextTypes.DEFAULT_TYPE
Destino = Literal["conversa", "carrinho", "selfie", "quiz"]


def destino_da_foto(
    legenda: str | None,
    album: str | None,
    destinos_dos_albuns: MutableMapping[str, Destino],
    esperando_selfie: bool = False,
    quiz_pela_metade: bool = False,
) -> Destino:
    """Com o quiz da coloração completo, a foto é a selfie, com ou sem legenda. Com o quiz pela
    metade, a foto (quase sempre a selfie adiantada) fica com o quiz: não é guardada em lugar
    nenhum. Fora dele, foto com legenda vai para a conversa (gosto); sem legenda, é print do
    carrinho.

    O Telegram põe a legenda só na primeira mensagem de um álbum, então essa primeira decide
    o álbum inteiro, guardado em `destinos_dos_albuns` pelo `media_group_id`."""
    if album is not None and album in destinos_dos_albuns:
        return destinos_dos_albuns[album]
    destino: Destino
    if esperando_selfie:
        destino = "selfie"
    elif quiz_pela_metade:
        destino = "quiz"
    else:
        destino = "conversa" if legenda and legenda.strip() else "carrinho"
    if album is not None:
        destinos_dos_albuns[album] = destino
    return destino


def teclado_de_reacoes(moodboard_id: int, reacoes: list[Reacao | None]) -> InlineKeyboardMarkup:
    """Uma linha de amei e uma de não curti, um botão por Sugestão; a Reação dada leva um ✓."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"{rotulo} {numero}{' ✓' if dada == reacao else ''}",
                    callback_data=f"{REAGIR}:{moodboard_id}:{numero}:{reacao}",
                )
                for numero, dada in enumerate(reacoes, start=1)
            ]
            for reacao, rotulo in ROTULOS_DAS_REACOES.items()
        ]
    )


def teclado_de_recortes(gosto: meus_gostos.Gosto) -> InlineKeyboardMarkup | None:
    """Um botão "apagar N" para cada foto do Moodboard de Referências que é recorte do
    carrinho; None se nenhuma é."""
    if not gosto.recortes:
        return None
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"apagar {r.numero}", callback_data=f"{APAGAR}:{r.referencia_id}"
                )
                for r in gosto.recortes
            ]
        ]
    )


def teclado_do_quiz(pergunta: coloracao.Pergunta) -> InlineKeyboardMarkup:
    """Uma opção por linha: os rótulos são compridos demais para lado a lado."""
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(rotulo, callback_data=f"{QUIZ}:{pergunta.chave}:{codigo}")]
            for codigo, rotulo in pergunta.opcoes
        ]
    )


class CanalDoTelegram:
    """O canal da Busca: o aviso de garimpando e o Moodboard saem direto no chat."""

    def __init__(self, bot: Any, chat_id: int) -> None:
        self._bot = bot
        self._chat_id = chat_id

    async def avisar(self, texto: str) -> None:
        await self._bot.send_message(self._chat_id, texto)

    async def enviar_moodboard(
        self, moodboard: Imagem, texto: str, moodboard_id: int, pecas: int
    ) -> list[int]:
        foto = await self._bot.send_photo(
            self._chat_id,
            moodboard.dados,
            reply_markup=teclado_de_reacoes(moodboard_id, [None] * pecas),
        )
        ids = [foto.message_id]
        for parte in _partir(texto):
            lista = await self._bot.send_message(
                self._chat_id, parte, disable_web_page_preview=True
            )
            ids.append(lista.message_id)
        return ids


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
        # Responder a uma mensagem do Moodboard faz a Reação em texto valer para ele.
        respondida = mensagem.reply_to_message
        respondendo_a = respondida.message_id if respondida is not None else None
        await atender(
            update,
            contexto,
            lambda chat_id: stylist.responder(
                chat_id, texto, CanalDoTelegram(contexto.bot, chat_id), respondendo_a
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
        album = mensagem.media_group_id
        dados_do_chat = contexto.chat_data if contexto.chat_data is not None else {}
        destinos = dados_do_chat.setdefault("destinos_dos_albuns", {})
        legenda = mensagem.caption
        album_ja_visto = album is not None and album in destinos
        da_vez = stylist.quiz_pela_metade(chat.id)
        destino = destino_da_foto(
            legenda, album, destinos, stylist.esperando_selfie(chat.id), da_vez is not None
        )
        if destino == "quiz":
            # A foto nem é baixada: o quiz vem antes da selfie, e ela não pode ficar guardada.
            if da_vez is not None and not album_ja_visto:
                await contexto.bot.send_message(
                    chat.id,
                    f"{coloracao.TERMINA_O_QUIZ}\n\n{da_vez.texto}",
                    reply_markup=teclado_do_quiz(da_vez),
                )
            return
        dados = bytes(await (await arquivo.get_file()).download_as_bytearray())
        if destino == "selfie":
            # Só a primeira foto de um álbum é a selfie; as outras não vão para lugar nenhum.
            if album_ja_visto:
                return
            selfie = Imagem(media_type=media_type, dados=dados)

            async def analisar(chat_id: int) -> str | None:
                resultado = await stylist.analisar_selfie(chat_id, selfie)
                if isinstance(resultado, coloracao.Coloracao):
                    await contexto.bot.send_photo(chat_id, resultado.cartela.dados)
                    return resultado.texto
                return resultado

            await atender(update, contexto, analisar)
            return
        if destino == "conversa":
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

    async def ao_coloracao(update: Update, contexto: Contexto) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        pergunta = stylist.iniciar_coloracao(chat.id)
        if pergunta is not None:
            await contexto.bot.send_message(
                chat.id, pergunta.texto, reply_markup=teclado_do_quiz(pergunta)
            )

    async def ao_quiz(update: Update, contexto: Contexto) -> None:
        """Toque numa opção do quiz: a mesma mensagem vira a próxima pergunta."""
        toque = update.callback_query
        chat = update.effective_chat
        if toque is None or chat is None:
            return
        with contextlib.suppress(Exception):
            await toque.answer()
        partes = (toque.data or "").split(":", 2)
        if len(partes) != 3:
            return
        proxima = stylist.responder_quiz(chat.id, partes[1], partes[2])
        if proxima is None:
            return
        # Um toque repetido não muda a mensagem, e o Telegram recusa a edição igual.
        with contextlib.suppress(Exception):
            if isinstance(proxima, coloracao.Pergunta):
                await toque.edit_message_text(proxima.texto, reply_markup=teclado_do_quiz(proxima))
            else:
                await toque.edit_message_text(proxima, reply_markup=None)

    async def ao_analisar(update: Update, contexto: Contexto) -> None:
        toque = update.callback_query
        if toque is None:
            return
        await toque.answer()
        # Tira o botão para um segundo toque não analisar de novo.
        with contextlib.suppress(Exception):
            await toque.edit_message_reply_markup(reply_markup=None)
        await atender(update, contexto, stylist.fazer_raio_x)

    async def ao_reagir(update: Update, contexto: Contexto) -> None:
        """Toque em ❤️ ou 👎 de uma Sugestão: Sinal forte direto, sem passar pela conversa."""
        toque = update.callback_query
        chat = update.effective_chat
        if toque is None:
            return
        lido = _ler_botao(toque.data)
        if chat is None or lido is None:
            # Todo toque é respondido, senão o botão fica girando.
            with contextlib.suppress(Exception):
                await toque.answer(BOTAO_INVALIDO)
            return
        moodboard_id, numero, reacao = lido
        respondido = False

        async def confirmar(feito: Toque) -> None:
            """Chamado logo que o Sinal está gravado, antes da reescrita do Resumo. Um toque que
            esperou a trava pode chegar velho demais para o Telegram aceitar a resposta."""
            nonlocal respondido
            respondido = True
            with contextlib.suppress(Exception):
                await toque.answer(feito.aviso)
            # Repetir a mesma Reação não muda o teclado, e o Telegram recusa a edição igual.
            with contextlib.suppress(Exception):
                await toque.edit_message_reply_markup(
                    reply_markup=teclado_de_reacoes(moodboard_id, feito.reacoes)
                )

        feito = await stylist.reagir(chat.id, moodboard_id, numero, reacao, confirmar)
        if not respondido:
            with contextlib.suppress(Exception):
                await toque.answer(feito.aviso if feito is not None else MOODBOARD_SUMIU)

    async def ao_apagar_recorte(update: Update, contexto: Contexto) -> None:
        """Toque em "apagar N" no /meusgostos: a foto sai e o Moodboard é refeito no lugar."""
        toque = update.callback_query
        chat = update.effective_chat
        if toque is None:
            return
        referencia_id = _ler_apagar(toque.data)
        if chat is None or referencia_id is None:
            with contextlib.suppress(Exception):
                await toque.answer(BOTAO_INVALIDO)
            return
        gosto = stylist.apagar_recorte(chat.id, referencia_id)
        with contextlib.suppress(Exception):
            await toque.answer(meus_gostos.JA_SAIU if gosto is None else meus_gostos.APAGADA)
        if gosto is None:
            return
        try:
            moodboard = await asyncio.to_thread(meus_gostos.moodboard_de, gosto)
            if moodboard is None:
                # Era a última foto da Categoria: a mensagem não fica sem foto, só sem botões.
                await toque.edit_message_reply_markup(reply_markup=None)
                return
            legenda, _ = _legenda(gosto)
            await toque.edit_message_media(
                InputMediaPhoto(moodboard.dados, caption=legenda),
                reply_markup=teclado_de_recortes(gosto),
            )
        except Exception:
            # A foto já saiu do Perfil: o próximo /meusgostos mostra sem ela.
            log.exception("Não refiz o Moodboard de %r depois de apagar", gosto.titulo)

    async def ao_meus_gostos(update: Update, contexto: Contexto) -> None:
        chat = update.effective_chat
        if chat is None:
            return
        for gosto in stylist.meus_gostos(chat.id) or []:
            try:
                await _mandar_gosto(contexto.bot, chat.id, gosto)
            except Exception:
                # Uma Categoria que o Telegram recusou não impede as outras de chegar.
                log.exception("Não consegui mandar o gosto %r", gosto.titulo)

    async def ligar_o_envio_semanal(app: Application) -> None:  # type: ignore[type-arg]
        """Sobe o agendador do Envio semanal junto com o bot. Sem vitrine não há Busca."""
        if stylist.vitrine is None:
            log.warning("Sem vitrine: o Envio semanal fica desligado.")
            return
        app.bot_data[AGENDADOR] = asyncio.create_task(
            envio_semanal.rodar(
                lambda: datetime.now(UTC),
                asyncio.sleep,
                lambda semana: stylist.envio_semanal_de_todas(
                    lambda chat_id: CanalDoTelegram(app.bot, chat_id), semana
                ),
            )
        )

    async def desligar_o_envio_semanal(app: Application) -> None:  # type: ignore[type-arg]
        """Cancela o agendador e espera ele terminar, antes de o bot fechar a conexão: um envio
        no meio sai pela trava e a semana já está gravada."""
        agendador = app.bot_data.pop(AGENDADOR, None)
        if agendador is not None:
            agendador.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await agendador

    app = (
        Application.builder()
        .token(token)
        .post_init(ligar_o_envio_semanal)
        .post_stop(desligar_o_envio_semanal)
        .build()
    )
    app.add_handler(TypeHandler(Update, barrar_nao_liberados), group=-1)
    app.add_handler(CommandHandler("start", ao_start))
    app.add_handler(CommandHandler("meusgostos", ao_meus_gostos))
    app.add_handler(CommandHandler("coloracao", ao_coloracao))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, ao_texto))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, ao_foto))
    app.add_handler(CallbackQueryHandler(ao_analisar, pattern=f"^{ANALISAR}$"))
    app.add_handler(CallbackQueryHandler(ao_reagir, pattern=f"^{REAGIR}:"))
    app.add_handler(CallbackQueryHandler(ao_quiz, pattern=f"^{QUIZ}:"))
    app.add_handler(CallbackQueryHandler(ao_apagar_recorte, pattern=f"^{APAGAR}:"))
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


async def _mandar_gosto(bot: Any, chat_id: int, gosto: meus_gostos.Gosto) -> None:
    """Com Moodboard, o texto vai na legenda da foto; se não couber, a legenda é o nome da
    Categoria e o texto vem logo depois. O Moodboard é montado aqui, fora do loop do bot, para a
    primeira Categoria sair logo; se ele não monta ou a foto não vai, o texto vai sozinho."""
    texto = gosto.texto
    if gosto.referencias:
        try:
            moodboard = await asyncio.to_thread(meus_gostos.moodboard_de, gosto)
            if moodboard is not None:
                legenda, cabe = _legenda(gosto)
                await _sem_flood(
                    lambda: bot.send_photo(
                        chat_id,
                        moodboard.dados,
                        caption=legenda,
                        reply_markup=teclado_de_recortes(gosto),
                    )
                )
                if cabe:
                    return
        except Exception:
            log.exception("Sem o Moodboard de %r: o texto vai sozinho", gosto.titulo)
    for parte in _partir(texto):
        await _sem_flood(functools.partial(bot.send_message, chat_id, parte))


def _legenda(gosto: meus_gostos.Gosto) -> tuple[str, bool]:
    """A legenda do Moodboard do Gosto e se o texto inteiro coube nela; se não coube, a
    legenda é o nome da Categoria e o texto vai depois."""
    cabe = len(gosto.texto) <= LIMITE_DA_LEGENDA
    return (gosto.texto if cabe else gosto.titulo[:LIMITE_DA_LEGENDA]), cabe


async def _sem_flood(enviar: Callable[[], Awaitable[Any]]) -> Any:
    """Muitas mensagens seguidas no mesmo chat esbarram no controle de flood do Telegram:
    espera o que ele pede e tenta de novo, uma vez."""
    try:
        return await enviar()
    except RetryAfter as erro:
        espera = erro.retry_after
        segundos = espera.total_seconds() if isinstance(espera, timedelta) else float(espera)
        await asyncio.sleep(segundos)
        return await enviar()


def partes_da_resposta(resposta: str | list[str] | None) -> list[str]:
    """Uma resposta pode ter várias mensagens (o Raio-X e a Leitura de estilo): saem em ordem."""
    mensagens = [resposta] if isinstance(resposta, str) else resposta or []
    return [parte for mensagem in mensagens for parte in _partir(mensagem)]


def _ler_botao(dados: str | None) -> tuple[int, int, Reacao] | None:
    """`reacao:<moodboard>:<número>:<reação>` -> (moodboard, número, reação), ou None."""
    partes = (dados or "").split(":")
    if len(partes) != 4 or partes[0] != REAGIR or partes[3] not in REACOES:
        return None
    try:
        return int(partes[1]), int(partes[2]), REACOES[partes[3]]
    except ValueError:
        return None


def _ler_apagar(dados: str | None) -> int | None:
    """`apagar:<id da Referência>` -> id, ou None."""
    prefixo, _, resto = (dados or "").partition(":")
    if prefixo != APAGAR or not resto.isdigit():
        return None
    return int(resto)


def _partir(texto: str) -> list[str]:
    """Quebra respostas longas no limite de tamanho de mensagem do Telegram."""
    return [texto[i : i + LIMITE_TELEGRAM] for i in range(0, len(texto), LIMITE_TELEGRAM)]
