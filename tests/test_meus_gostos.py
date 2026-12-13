"""O /meusgostos: uma mensagem por Categoria, com o Resumo e o Moodboard das Referências."""

import asyncio
import io
import threading
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import CHAT_ESTRANHO, CHAT_LIBERADO
from PIL import Image
from telegram.error import BadRequest, RetryAfter
from telegram.ext import CommandHandler

from stylist_bot import meus_gostos, moodboard, telegram
from stylist_bot.imagem import Imagem
from stylist_bot.perfil import chave_do_tamanho_habitual
from stylist_bot.stylist import Stylist


def test_perfil_vazio_convida_a_mandar_os_prints_ou_um_gosto(stylist: Stylist) -> None:
    [gosto] = stylist.meus_gostos(CHAT_LIBERADO) or []

    assert gosto.texto == meus_gostos.CONVITE and meus_gostos.moodboard_de(gosto) is None
    assert "prints" in gosto.texto and "gosto" in gosto.texto


def test_cada_categoria_aparece_com_seu_resumo_na_ordem_em_que_nasceu(stylist: Stylist) -> None:
    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", "Gosta de biquíni de lacinho, evita neon.")
    stylist.banco.definir_resumo(CHAT_LIBERADO, "vestido de festa", "Midi, cetim, tons de vinho.")

    gostos = stylist.meus_gostos(CHAT_LIBERADO) or []

    assert [g.texto for g in gostos] == [
        "praia\nGosta de biquíni de lacinho, evita neon.",
        "vestido de festa\nMidi, cetim, tons de vinho.",
    ]
    assert [meus_gostos.moodboard_de(g) for g in gostos] == [None, None]


def test_categoria_ainda_sem_resumo_aparece_assim_mesmo(stylist: Stylist) -> None:
    stylist.banco.guardar_referencia(CHAT_LIBERADO, "trabalho", "blazer de linho", None)

    [gosto] = stylist.meus_gostos(CHAT_LIBERADO) or []

    assert gosto.texto == f"trabalho\n{meus_gostos.SEM_RESUMO}"


def foto(cor: str) -> Imagem:
    saida = io.BytesIO()
    Image.new("RGB", (moodboard.LARGURA, moodboard.ALTURA), cor).save(saida, "JPEG")
    return Imagem("image/jpeg", saida.getvalue())


def abrir(imagem: Imagem) -> Image.Image:
    return Image.open(io.BytesIO(imagem.dados)).convert("RGB")


def cor_dominante(figura: Image.Image, x: int, y: int) -> int:
    """0 vermelho, 1 verde, 2 azul."""
    pixel = figura.getpixel((x, y))
    assert isinstance(pixel, tuple)
    return max(range(3), key=lambda i: pixel[i])


def test_moodboard_de_referencias_nao_tem_faixa_de_preco() -> None:
    figura = abrir(moodboard.montar_referencias([foto("red")]))

    assert figura.size == (moodboard.LARGURA, moodboard.ALTURA)
    # Onde a Sugestão tem a faixa preta do preço, a Referência segue sendo a foto.
    assert cor_dominante(figura, moodboard.LARGURA - 5, moodboard.ALTURA - 5) == 0
    assert cor_dominante(figura, 10, moodboard.ALTURA - 10) == 0


def test_moodboard_de_referencias_encolhe_a_grade_com_poucas_imagens() -> None:
    lg, a = moodboard.LARGURA, moodboard.ALTURA
    assert abrir(moodboard.montar_referencias([foto("red")] * 2)).size == (2 * lg, a)
    assert abrir(moodboard.montar_referencias([foto("red")] * 3)).size == (2 * lg, 2 * a)
    figura = abrir(moodboard.montar_referencias([foto(c) for c in ("red", "green", "blue")]))
    assert [cor_dominante(figura, x, y) for x, y in ((lg // 2, a // 2), (3 * lg // 2, a // 2))] == [
        0,
        1,
    ]
    assert cor_dominante(figura, lg // 2, 3 * a // 2) == 2


def test_categoria_com_referencias_com_imagem_vem_com_moodboard_e_sem_imagem_so_texto(
    stylist: Stylist,
) -> None:
    banco = stylist.banco
    banco.guardar_referencia(CHAT_LIBERADO, "praia", "biquíni vermelho", foto("red"))
    banco.guardar_referencia(CHAT_LIBERADO, "praia", "saída de praia de crochê", None)
    banco.definir_resumo(CHAT_LIBERADO, "praia", "Vermelho e crochê.")
    banco.guardar_referencia(CHAT_LIBERADO, "trabalho", "blazer de linho", None)

    praia, trabalho = stylist.meus_gostos(CHAT_LIBERADO) or []

    figura = meus_gostos.moodboard_de(praia)
    assert praia.texto == "praia\nVermelho e crochê." and figura is not None
    assert abrir(figura).size == (moodboard.LARGURA, moodboard.ALTURA)
    assert meus_gostos.moodboard_de(trabalho) is None


def test_moodboard_leva_as_quatro_referencias_mais_recentes(stylist: Stylist) -> None:
    for cor in ("white", "red", "green", "blue", "black"):
        stylist.banco.guardar_referencia(CHAT_LIBERADO, "festa", f"vestido {cor}", foto(cor))

    [festa] = stylist.meus_gostos(CHAT_LIBERADO) or []

    png = meus_gostos.moodboard_de(festa)
    assert png is not None
    figura = abrir(png)
    lg, a = moodboard.LARGURA, moodboard.ALTURA
    assert figura.size == (2 * lg, 2 * a)
    # Mais recente primeiro: preto, azul, verde, vermelho; a primeira (branca) ficou de fora.
    centros = [
        (lg // 2, a // 2),
        (3 * lg // 2, a // 2),
        (lg // 2, 3 * a // 2),
        (3 * lg // 2, 3 * a // 2),
    ]
    assert figura.getpixel(centros[0]) == (0, 0, 0)
    assert [cor_dominante(figura, x, y) for x, y in centros[1:]] == [2, 1, 0]


def test_perfil_global_vem_numa_primeira_mensagem(stylist: Stylist) -> None:
    banco = stylist.banco
    banco.definir_no_perfil_global(CHAT_LIBERADO, chave_do_tamanho_habitual("vestidos"), "M")
    banco.definir_no_perfil_global(CHAT_LIBERADO, chave_do_tamanho_habitual("calça"), "40")
    banco.definir_no_perfil_global(CHAT_LIBERADO, "evita", "decote nas costas")
    banco.definir_no_perfil_global(CHAT_LIBERADO, "estado", "SP")
    banco.definir_resumo(CHAT_LIBERADO, "praia", "Vermelho.")

    primeiro, praia = stylist.meus_gostos(CHAT_LIBERADO) or []

    assert primeiro.texto == (
        f"{meus_gostos.TITULO_DO_PERFIL_GLOBAL}\n"
        "Tamanho habitual: M em vestido, 40 em calca\n"
        "Evita: decote nas costas\n"
        "Estado: SP"
    )
    assert meus_gostos.moodboard_de(primeiro) is None and praia.texto == "praia\nVermelho."


def test_so_com_perfil_global_nao_recebe_o_convite(stylist: Stylist) -> None:
    stylist.banco.definir_no_perfil_global(CHAT_LIBERADO, chave_do_tamanho_habitual("saia"), "P")

    [gosto] = stylist.meus_gostos(CHAT_LIBERADO) or []

    assert gosto.texto == f"{meus_gostos.TITULO_DO_PERFIL_GLOBAL}\nTamanho habitual: P em saia"


def test_texto_sai_sem_emoji(stylist: Stylist) -> None:
    stylist.banco.definir_no_perfil_global(CHAT_LIBERADO, "evita", "neon \U0001f6ab")
    stylist.banco.definir_resumo(
        CHAT_LIBERADO, "praia \u2600\ufe0f", "Ama vermelho \u2764\ufe0f e crochê."
    )

    primeiro, praia = stylist.meus_gostos(CHAT_LIBERADO) or []

    assert primeiro.texto.endswith("Evita: neon")
    assert (praia.titulo, praia.texto) == ("praia", "praia\nAma vermelho e crochê.")


def test_chat_nao_liberado_nao_recebe_nada(stylist: Stylist) -> None:
    assert stylist.meus_gostos(CHAT_ESTRANHO) is None


@dataclass
class BotFalso:
    """Guarda o que saiu no chat: ("texto", texto, None) ou ("foto", legenda, imagem)."""

    enviadas: list[tuple[str, str, bytes | None]] = field(default_factory=list)
    falhas: list[Exception] = field(default_factory=list)
    """Levantadas, uma por envio, antes de qualquer envio dar certo."""

    async def send_message(self, chat_id: int, texto: str, **_: Any) -> Any:
        self._talvez_falhar()
        self.enviadas.append(("texto", texto, None))
        return SimpleNamespace(message_id=len(self.enviadas))

    async def send_photo(self, chat_id: int, foto: bytes, caption: str = "", **_: Any) -> Any:
        self._talvez_falhar()
        self.enviadas.append(("foto", caption, foto))
        return SimpleNamespace(message_id=len(self.enviadas))

    def _talvez_falhar(self) -> None:
        if self.falhas:
            raise self.falhas.pop(0)

    async def send_chat_action(self, *_: Any) -> None:
        pass


def pedir(bot: BotFalso) -> tuple[Any, Any]:
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=CHAT_LIBERADO))
    return update, SimpleNamespace(bot=bot, chat_data={})


def handler(stylist: Stylist) -> Any:
    app = telegram.criar_app("123:falso", stylist)
    for h in app.handlers[0]:
        if getattr(h.callback, "__name__", "") == "ao_meus_gostos":
            assert isinstance(h, CommandHandler) and "meusgostos" in h.commands
            return h.callback
    raise AssertionError("/meusgostos não registrado")


async def test_comando_no_perfil_vazio_manda_o_convite(stylist: Stylist) -> None:
    bot = BotFalso()

    await handler(stylist)(*pedir(bot))

    assert bot.enviadas == [("texto", meus_gostos.CONVITE, None)]


async def test_comando_manda_o_moodboard_com_o_resumo_na_legenda_e_o_resto_em_texto(
    stylist: Stylist,
) -> None:
    banco = stylist.banco
    banco.guardar_referencia(CHAT_LIBERADO, "praia", "biquíni vermelho", foto("red"))
    banco.definir_resumo(CHAT_LIBERADO, "praia", "Vermelho e crochê.")
    banco.definir_resumo(CHAT_LIBERADO, "trabalho", "Linho e alfaiataria.")
    bot = BotFalso()

    await handler(stylist)(*pedir(bot))

    (tipo, legenda, png), segunda = bot.enviadas
    assert (tipo, legenda) == ("foto", "praia\nVermelho e crochê.")
    assert png is not None and abrir(Imagem("image/png", png)).size[0] > 0
    assert segunda == ("texto", "trabalho\nLinho e alfaiataria.", None)


async def test_resumo_que_nao_cabe_na_legenda_vai_em_texto_logo_depois_da_foto(
    stylist: Stylist,
) -> None:
    longo = ("gosta de vermelho " * 80).strip()  # mais que as 1024 letras da legenda
    stylist.banco.guardar_referencia(CHAT_LIBERADO, "praia", "biquíni", foto("red"))
    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", longo)
    bot = BotFalso()

    await handler(stylist)(*pedir(bot))

    assert [(tipo, texto) for tipo, texto, _ in bot.enviadas] == [
        ("foto", "praia"),
        ("texto", f"praia\n{longo}"),
    ]


async def test_texto_maior_que_uma_mensagem_sai_partido(stylist: Stylist) -> None:
    longo = "a" * (telegram.LIMITE_TELEGRAM + 10)
    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", longo)
    bot = BotFalso()

    await handler(stylist)(*pedir(bot))

    partes = [texto for _, texto, _ in bot.enviadas]
    assert [len(p) for p in partes] == [telegram.LIMITE_TELEGRAM, len(longo) + 6 - 4096]
    assert "".join(partes) == f"praia\n{longo}"


async def test_controle_de_flood_do_telegram_espera_e_manda_de_novo(stylist: Stylist) -> None:
    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", "Vermelho.")
    bot = BotFalso(falhas=[RetryAfter(0)])

    await handler(stylist)(*pedir(bot))

    assert bot.enviadas == [("texto", "praia\nVermelho.", None)]


async def test_erro_numa_categoria_nao_derruba_as_seguintes(stylist: Stylist) -> None:
    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", "Vermelho.")
    stylist.banco.definir_resumo(CHAT_LIBERADO, "trabalho", "Linho.")
    bot = BotFalso(falhas=[BadRequest("foto recusada")])

    await handler(stylist)(*pedir(bot))

    assert bot.enviadas == [("texto", "trabalho\nLinho.", None)]


async def test_foto_recusada_o_resumo_chega_em_texto(stylist: Stylist) -> None:
    stylist.banco.guardar_referencia(CHAT_LIBERADO, "praia", "biquíni", foto("red"))
    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", "Vermelho.")
    bot = BotFalso(falhas=[BadRequest("foto recusada")])

    await handler(stylist)(*pedir(bot))

    assert bot.enviadas == [("texto", "praia\nVermelho.", None)]


async def test_moodboard_que_quebra_nao_impede_o_texto_nem_as_outras_categorias(
    stylist: Stylist, monkeypatch: pytest.MonkeyPatch
) -> None:
    banco = stylist.banco
    for nome in ("praia", "festa"):
        banco.guardar_referencia(CHAT_LIBERADO, nome, "peça", foto("red"))
        banco.definir_resumo(CHAT_LIBERADO, nome, nome.capitalize() + ".")
    montar = moodboard.montar_referencias
    chamadas: list[int] = []

    def quebrar_a_primeira(imagens: list[Imagem], numerar: bool = False) -> Imagem:
        chamadas.append(1)
        if len(chamadas) == 1:
            raise ValueError("PIL quebrou")
        return montar(imagens, numerar)

    monkeypatch.setattr(moodboard, "montar_referencias", quebrar_a_primeira)
    bot = BotFalso()

    await handler(stylist)(*pedir(bot))

    assert [(tipo, texto) for tipo, texto, _ in bot.enviadas] == [
        ("texto", "praia\nPraia."),
        ("foto", "festa\nFesta."),
    ]


async def test_cada_moodboard_e_montado_na_hora_de_mandar_e_fora_do_loop(
    stylist: Stylist, monkeypatch: pytest.MonkeyPatch
) -> None:
    banco = stylist.banco
    for nome in ("praia", "festa"):
        banco.guardar_referencia(CHAT_LIBERADO, nome, "peça", foto("red"))
        banco.definir_resumo(CHAT_LIBERADO, nome, nome.capitalize() + ".")
    montar = moodboard.montar_referencias
    ordem: list[str] = []
    loop = threading.current_thread()

    def anotar(imagens: list[Imagem], numerar: bool = False) -> Imagem:
        assert threading.current_thread() is not loop, "montou o Moodboard no loop do bot"
        ordem.append("montou")
        return montar(imagens, numerar)

    class BotQueAnota(BotFalso):
        async def send_photo(self, chat_id: int, foto: bytes, caption: str = "", **_: Any) -> Any:
            ordem.append("mandou")
            return await super().send_photo(chat_id, foto, caption)

    monkeypatch.setattr(moodboard, "montar_referencias", anotar)

    await handler(stylist)(*pedir(BotQueAnota()))

    assert ordem == ["montou", "mandou", "montou", "mandou"]


async def test_responde_mesmo_com_a_trava_do_chat_presa(stylist: Stylist) -> None:
    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", "Vermelho.")
    bot = BotFalso()

    async with stylist._travas[CHAT_LIBERADO]:  # uma Busca ou um Raio-X em andamento
        await asyncio.wait_for(handler(stylist)(*pedir(bot)), timeout=2)

    assert bot.enviadas == [("texto", "praia\nVermelho.", None)]
