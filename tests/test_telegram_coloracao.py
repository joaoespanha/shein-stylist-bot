"""A coloração na casca do Telegram: /coloracao, botões do quiz e a selfie (sem rede)."""

from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import CHAT_LIBERADO, ModeloFalso
from test_coloracao import SELFIE, arquivos_do_banco, leitura, responder_o_quiz
from test_telegram_fotos import Foto

from stylist_bot import coloracao, telegram
from stylist_bot.stylist import Stylist
from stylist_bot.telegram import Destino, destino_da_foto


@dataclass
class BotFalso:
    enviadas: list[tuple[str, Any]] = field(default_factory=list)
    fotos: list[bytes] = field(default_factory=list)

    async def send_message(self, chat_id: int, texto: str, **kwargs: Any) -> Any:
        self.enviadas.append((texto, kwargs.get("reply_markup")))
        return SimpleNamespace(message_id=len(self.enviadas))

    async def send_photo(self, chat_id: int, foto: bytes, **_: Any) -> Any:
        self.fotos.append(foto)
        return SimpleNamespace(message_id=100 + len(self.fotos))

    async def edit_message_text(self, texto: str, **_: Any) -> None:
        self.enviadas.append((f"(editado) {texto}", None))

    async def send_chat_action(self, *_: Any) -> None:
        pass


@dataclass
class Contexto:
    bot: BotFalso = field(default_factory=BotFalso)
    chat_data: dict[str, Any] = field(default_factory=dict)
    tarefas: list[Any] = field(default_factory=list)

    @property
    def application(self) -> Any:
        return SimpleNamespace(create_task=lambda coro, update=None: self.tarefas.append(coro))


@dataclass
class ToqueFalso:
    data: str
    avisos: list[str | None] = field(default_factory=list)
    edicoes: list[tuple[str, Any]] = field(default_factory=list)

    async def answer(self, texto: str | None = None) -> None:
        self.avisos.append(texto)

    async def edit_message_text(self, texto: str, reply_markup: Any = None, **_: Any) -> None:
        self.edicoes.append((texto, reply_markup))


def handler(stylist: Stylist, nome: str) -> Any:
    app = telegram.criar_app("123:falso", stylist)
    for h in app.handlers[0]:
        if getattr(h.callback, "__name__", "") == nome:
            return h.callback
    raise AssertionError(f"handler {nome} não registrado")


def chat() -> Any:
    return SimpleNamespace(id=CHAT_LIBERADO)


def foto(dados: bytes, legenda: str | None = None, album: str | None = None, id_: int = 1) -> Any:
    mensagem = SimpleNamespace(
        photo=[Foto(dados)], document=None, caption=legenda, media_group_id=album, message_id=id_
    )
    return SimpleNamespace(effective_message=mensagem, effective_chat=chat())


def botoes(teclado: Any) -> list[str]:
    return [b.callback_data for linha in teclado.inline_keyboard for b in linha]


def test_com_o_quiz_pela_metade_a_foto_fica_com_o_quiz_com_ou_sem_legenda() -> None:
    assert destino_da_foto(None, None, {}, quiz_pela_metade=True) == "quiz"
    assert destino_da_foto("eu", None, {}, quiz_pela_metade=True) == "quiz"


def test_esperando_selfie_a_foto_e_selfie_com_ou_sem_legenda() -> None:
    assert destino_da_foto(None, None, {}, esperando_selfie=True) == "selfie"
    assert destino_da_foto("eu", None, {}, esperando_selfie=True) == "selfie"
    destinos: dict[str, Destino] = {}
    assert destino_da_foto(None, "a1", destinos, esperando_selfie=True) == "selfie"
    # A selfie já foi analisada: o resto do álbum segue o álbum.
    assert destino_da_foto(None, "a1", destinos, esperando_selfie=False) == "selfie"


async def test_coloracao_manda_a_primeira_pergunta_com_botoes(stylist: Stylist) -> None:
    contexto = Contexto()

    await handler(stylist, "ao_coloracao")(SimpleNamespace(effective_chat=chat()), contexto)

    [(texto, teclado)] = contexto.bot.enviadas
    primeira = coloracao.PERGUNTAS[0]
    assert texto == primeira.texto
    assert botoes(teclado) == [f"cor:veias:{codigo}" for codigo, _ in primeira.opcoes]


async def test_toque_no_quiz_troca_pela_proxima_pergunta_e_no_fim_pede_a_selfie(
    stylist: Stylist,
) -> None:
    await handler(stylist, "ao_coloracao")(SimpleNamespace(effective_chat=chat()), Contexto())
    ao_quiz = handler(stylist, "ao_quiz")

    toque = ToqueFalso("cor:veias:verdes")
    await ao_quiz(SimpleNamespace(callback_query=toque, effective_chat=chat()), Contexto())
    [(texto, teclado)] = toque.edicoes
    assert texto == coloracao.PERGUNTAS[1].texto
    assert botoes(teclado)[0] == "cor:metal:dourado"
    assert toque.avisos == [None]

    for pergunta in coloracao.PERGUNTAS[1:]:
        toque = ToqueFalso(f"cor:{pergunta.chave}:{pergunta.opcoes[0][0]}")
        await ao_quiz(SimpleNamespace(callback_query=toque, effective_chat=chat()), Contexto())
    assert toque.edicoes == [(coloracao.PEDIR_SELFIE, None)]
    assert stylist.esperando_selfie(CHAT_LIBERADO)


async def test_selfie_volta_como_cartela_e_texto_e_nao_vira_print(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    responder_o_quiz(stylist)
    modelo.coloracoes = [leitura()]
    contexto = Contexto()

    await handler(stylist, "ao_foto")(foto(SELFIE.dados), contexto)

    [enviada] = modelo.chamadas_com_imagens
    assert enviada.prints[0].dados == SELFIE.dados
    assert len(contexto.bot.fotos) == 1 and contexto.bot.fotos[0].startswith(b"\x89PNG")
    [(texto, _)] = contexto.bot.enviadas
    assert "Outono suave" in texto and coloracao.AVISO_DE_BRINCADEIRA in texto
    assert stylist.banco.prints_pendentes(CHAT_LIBERADO) == []
    assert stylist.banco.envio_recente(CHAT_LIBERADO, 60) is None


async def test_album_como_selfie_analisa_so_a_primeira_foto(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    responder_o_quiz(stylist)
    modelo.coloracoes = [leitura()]
    contexto, ao_foto = Contexto(), handler(stylist, "ao_foto")

    await ao_foto(foto(SELFIE.dados, album="a1", id_=1), contexto)
    await ao_foto(foto(b"outra", album="a1", id_=2), contexto)

    assert len(modelo.chamadas_com_imagens) == 1
    assert stylist.banco.prints_pendentes(CHAT_LIBERADO) == []
    assert contexto.tarefas == []


async def test_selfie_que_nao_deu_pede_outra_sem_cartela(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    responder_o_quiz(stylist)
    modelo.coloracoes = [leitura(cores=[])]
    contexto = Contexto()

    await handler(stylist, "ao_foto")(foto(SELFIE.dados), contexto)

    assert contexto.bot.fotos == []
    assert contexto.bot.enviadas == [(coloracao.SELFIE_NAO_DEU, None)]


async def test_sem_quiz_aberto_foto_sem_legenda_continua_print(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    await handler(stylist, "ao_foto")(foto(b"print"), Contexto())

    assert len(stylist.banco.prints_pendentes(CHAT_LIBERADO)) == 1
    assert modelo.chamadas_com_imagens == []


@pytest.mark.parametrize("legenda", [None, "minha selfie"])
async def test_selfie_antes_de_terminar_o_quiz_nao_fica_guardada_e_volta_a_pergunta(
    stylist: Stylist, modelo: ModeloFalso, caminho_banco: Path, legenda: str | None
) -> None:
    stylist.iniciar_coloracao(CHAT_LIBERADO)
    contexto = Contexto()

    await handler(stylist, "ao_foto")(foto(SELFIE.dados, legenda), contexto)

    assert modelo.chamadas_com_imagens == []
    [(texto, teclado)] = contexto.bot.enviadas
    assert texto.startswith(coloracao.TERMINA_O_QUIZ)
    assert coloracao.PERGUNTAS[0].texto in texto
    assert botoes(teclado)[0] == "cor:veias:azuladas"
    assert contexto.tarefas == []
    stylist.banco._conexao.commit()
    for arquivo in arquivos_do_banco(caminho_banco):
        assert SELFIE.dados not in arquivo.read_bytes(), arquivo.name
