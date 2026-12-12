"""Os botões de Reação e a resposta a um Moodboard na casca do Telegram (sem rede)."""

from dataclasses import dataclass, field
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from conftest import CHAT_LIBERADO, ModeloFalso

from stylist_bot import reacoes, telegram
from stylist_bot.banco import SugestaoDoMoodboard
from stylist_bot.imagem import Imagem
from stylist_bot.stylist import Stylist

SUGESTOES = [
    SugestaoDoMoodboard(
        f"g{n}",
        f"Vestido {n}",
        Decimal("99.90"),
        f"https://br.shein.com/{n}",
        Imagem("image/jpeg", f"foto {n}".encode()),
    )
    for n in (1, 2)
]


@dataclass
class BotFalso:
    enviadas: list[str] = field(default_factory=list)

    async def send_message(self, chat_id: int, texto: str, **_: Any) -> Any:
        self.enviadas.append(texto)
        return SimpleNamespace(message_id=len(self.enviadas))

    async def send_chat_action(self, *_: Any) -> None:
        pass


@dataclass
class Contexto:
    bot: BotFalso = field(default_factory=BotFalso)
    chat_data: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToqueFalso:
    data: str
    avisos: list[str | None] = field(default_factory=list)
    teclados: list[Any] = field(default_factory=list)
    resposta_velha: bool = False
    """Simula o Telegram recusando a resposta a um toque antigo."""
    no_momento_da_resposta: list[Any] = field(default_factory=list)
    espiar: Any = None
    """Chamado quando o toque é respondido, para ver o que já tinha acontecido."""

    async def answer(self, texto: str | None = None) -> None:
        if self.espiar is not None:
            self.no_momento_da_resposta.append(self.espiar())
        if self.resposta_velha:
            raise RuntimeError("Query is too old")
        self.avisos.append(texto)

    async def edit_message_reply_markup(self, reply_markup: Any = None) -> None:
        self.teclados.append(reply_markup)


def handler(stylist: Stylist, nome: str) -> Any:
    app = telegram.criar_app("123:falso", stylist)
    for h in app.handlers[0]:
        if getattr(h.callback, "__name__", "") == nome:
            return h.callback
    raise AssertionError(f"handler {nome} não registrado")


def tocar(toque: ToqueFalso) -> Any:
    return SimpleNamespace(callback_query=toque, effective_chat=SimpleNamespace(id=CHAT_LIBERADO))


def rotulos(teclado: Any) -> list[list[str]]:
    return [[b.text for b in linha] for linha in teclado.inline_keyboard]


async def test_toque_no_coracao_registra_e_marca_o_botao_sem_mensagem_no_chat(
    stylist: Stylist,
) -> None:
    moodboard_id = stylist.banco.guardar_moodboard(CHAT_LIBERADO, "festa", SUGESTOES)
    toque, contexto = ToqueFalso(f"reacao:{moodboard_id}:2:amei"), Contexto()

    await handler(stylist, "ao_reagir")(tocar(toque), contexto)

    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert sinal.forca == "forte" and "Vestido 2" in sinal.motivo
    assert toque.avisos == ["Anotado: amou a 2"]
    [teclado] = toque.teclados
    assert rotulos(teclado) == [["❤️ 1", "❤️ 2 ✓"], ["👎 1", "👎 2"]]
    assert contexto.bot.enviadas == []


async def test_toque_antigo_que_o_telegram_recusa_ainda_grava_e_marca(stylist: Stylist) -> None:
    moodboard_id = stylist.banco.guardar_moodboard(CHAT_LIBERADO, "festa", SUGESTOES)
    toque = ToqueFalso(f"reacao:{moodboard_id}:1:nao_curti", resposta_velha=True)

    await handler(stylist, "ao_reagir")(tocar(toque), Contexto())

    assert len(stylist.banco.buscar_sinais(CHAT_LIBERADO)) == 1
    [teclado] = toque.teclados
    assert rotulos(teclado) == [["❤️ 1", "❤️ 2"], ["👎 1 ✓", "👎 2"]]


async def test_toque_num_moodboard_que_nao_existe_avisa_e_nao_grava(stylist: Stylist) -> None:
    toque = ToqueFalso("reacao:999:1:amei")

    await handler(stylist, "ao_reagir")(tocar(toque), Contexto())

    assert stylist.banco.buscar_sinais(CHAT_LIBERADO) == []
    assert toque.avisos == [telegram.MOODBOARD_SUMIU] and toque.teclados == []


async def test_texto_em_resposta_a_um_moodboard_vai_para_ele(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    moodboard_id = stylist.banco.guardar_moodboard(CHAT_LIBERADO, "festa", SUGESTOES)
    stylist.banco.ligar_mensagens_ao_moodboard(CHAT_LIBERADO, moodboard_id, [50, 51])
    mensagem = SimpleNamespace(
        text="odiei a cor da 2", reply_to_message=SimpleNamespace(message_id=51)
    )
    update = SimpleNamespace(
        effective_message=mensagem, effective_chat=SimpleNamespace(id=CHAT_LIBERADO)
    )

    await handler(stylist, "ao_texto")(update, Contexto())

    pergunta = modelo.chamadas[-1].mensagens[-1]["content"]
    assert pergunta.startswith("[Respondendo ao Moodboard de festa")
    assert pergunta.endswith("odiei a cor da 2")


async def test_toque_e_respondido_logo_que_o_sinal_e_gravado_antes_da_reescrita(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    moodboard_id = stylist.banco.guardar_moodboard(CHAT_LIBERADO, "festa", SUGESTOES)
    toque = ToqueFalso(f"reacao:{moodboard_id}:1:amei")
    toque.espiar = lambda: (
        len(stylist.banco.buscar_sinais(CHAT_LIBERADO)),
        len(modelo.chamadas_sem_ferramentas),
    )

    await handler(stylist, "ao_reagir")(tocar(toque), Contexto())

    # Na hora da resposta: Sinal gravado, Resumo ainda não reescrito.
    assert toque.no_momento_da_resposta == [(1, 0)]
    assert len(modelo.chamadas_sem_ferramentas) == 1


async def test_botao_com_dados_ruins_e_respondido_sem_gravar(stylist: Stylist) -> None:
    for dados in ("reacao:x:1:amei", "reacao:1:1:odio", "reacao:1"):
        toque = ToqueFalso(dados)
        await handler(stylist, "ao_reagir")(tocar(toque), Contexto())
        assert toque.avisos == [telegram.BOTAO_INVALIDO]
    assert stylist.banco.buscar_sinais(CHAT_LIBERADO) == []


async def test_peca_fora_do_moodboard_e_respondida_com_o_aviso_certo(stylist: Stylist) -> None:
    moodboard_id = stylist.banco.guardar_moodboard(CHAT_LIBERADO, "festa", SUGESTOES)
    toque = ToqueFalso(f"reacao:{moodboard_id}:9:amei")

    await handler(stylist, "ao_reagir")(tocar(toque), Contexto())

    assert toque.avisos == [reacoes.PECA_FORA_DO_MOODBOARD]
    assert stylist.banco.buscar_sinais(CHAT_LIBERADO) == []
