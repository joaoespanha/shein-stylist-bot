"""Apagar uma Referência de recorte do carrinho que ficou errada: pelo botão no /meusgostos ou
pedindo na conversa. Só a imagem sai; o Sinal fraco do item fica no Histórico."""

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from conftest import CHAT_LIBERADO, OUTRO_CHAT_LIBERADO, ModeloFalso, chamar
from test_meus_gostos import abrir, foto
from test_telegram_reacoes import Contexto, ToqueFalso, handler, rotulos, tocar

from stylist_bot import meus_gostos, moodboard, telegram
from stylist_bot.imagem import Imagem
from stylist_bot.meus_gostos import APAGADA, JA_SAIU, Recorte
from stylist_bot.stylist import Stylist

APAGAR_RECORTE = "apagar_recorte_do_carrinho"


def recorte(stylist: Stylist, categoria: str, nome: str, cor: str) -> int:
    """Uma Referência como o Raio-X grava: o recorte ligado ao Sinal fraco do item."""
    banco = stylist.banco
    referencia_id = banco.guardar_referencia(
        CHAT_LIBERADO, categoria, f"Do carrinho: {nome}", foto(cor)
    )
    banco.registrar_sinal(CHAT_LIBERADO, categoria, "fraco", f"No carrinho: {nome}", referencia_id)
    return referencia_id


def amada(stylist: Stylist, categoria: str, nome: str, cor: str) -> int:
    """Uma Referência de Sinal forte: um gosto que ela disse ou um amei."""
    banco = stylist.banco
    referencia_id = banco.guardar_referencia(CHAT_LIBERADO, categoria, nome, foto(cor))
    banco.registrar_sinal(
        CHAT_LIBERADO, categoria, "forte", f"Disse que é o gosto dela: {nome}", referencia_id
    )
    return referencia_id


def test_meusgostos_aponta_quais_fotos_do_moodboard_sao_recortes_do_carrinho(
    stylist: Stylist,
) -> None:
    saia = recorte(stylist, "praia", "Saia azul", "blue")
    vestido = recorte(stylist, "praia", "Vestido verde", "green")
    amada(stylist, "praia", "biquíni vermelho", "red")

    [praia] = stylist.meus_gostos(CHAT_LIBERADO) or []

    # A amada vem primeiro (Sinal forte); depois os recortes, o mais recente antes.
    assert len(praia.referencias) == 3
    assert praia.recortes == (Recorte(2, vestido), Recorte(3, saia))


@dataclass
class BotFalso:
    """Guarda cada foto mandada com o teclado dela, e os textos."""

    fotos: list[tuple[str, Any]] = field(default_factory=list)
    textos: list[str] = field(default_factory=list)

    async def send_photo(self, chat_id: int, foto: bytes, caption: str = "", **kw: Any) -> Any:
        self.fotos.append((caption, kw.get("reply_markup")))
        return SimpleNamespace(message_id=len(self.fotos))

    async def send_message(self, chat_id: int, texto: str, **_: Any) -> Any:
        self.textos.append(texto)
        return SimpleNamespace(message_id=100 + len(self.textos))


async def test_meusgostos_poe_um_botao_de_apagar_so_nas_fotos_que_sao_recortes(
    stylist: Stylist,
) -> None:
    recorte(stylist, "praia", "Saia azul", "blue")
    recorte(stylist, "praia", "Vestido verde", "green")
    amada(stylist, "praia", "biquíni vermelho", "red")
    amada(stylist, "festa", "vestido de cetim", "black")
    bot = BotFalso()

    await handler(stylist, "ao_meus_gostos")(
        SimpleNamespace(effective_chat=SimpleNamespace(id=CHAT_LIBERADO)),
        SimpleNamespace(bot=bot, chat_data={}),
    )

    (_, praia), (_, festa) = bot.fotos
    assert rotulos(praia) == [["apagar 2", "apagar 3"]]
    assert festa is None


@dataclass
class ToqueEmApagar(ToqueFalso):
    """Guarda também a foto que o toque pôs no lugar do Moodboard, com legenda e teclado."""

    fotos: list[tuple[bytes, str, Any]] = field(default_factory=list)

    async def edit_message_media(self, media: Any, reply_markup: Any = None) -> None:
        self.fotos.append((media.media.input_file_content, media.caption, reply_markup))


def apagar(referencia_id: int) -> ToqueEmApagar:
    return ToqueEmApagar(f"apagar:{referencia_id}")


async def test_toque_em_apagar_tira_a_foto_e_refaz_o_moodboard_e_o_sinal_fica(
    stylist: Stylist,
) -> None:
    recorte(stylist, "praia", "Saia azul", "blue")
    vestido = recorte(stylist, "praia", "Vestido verde", "green")
    amada(stylist, "praia", "biquíni vermelho", "red")
    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", "Vermelho e azul.")
    toque = apagar(vestido)

    await handler(stylist, "ao_apagar_recorte")(tocar(toque), Contexto())

    assert toque.avisos == [APAGADA]
    [(png, legenda, teclado)] = toque.fotos
    # O Moodboard refeito: a amada e a saia, e só a saia com botão.
    assert abrir(Imagem("image/png", png)).size == (2 * moodboard.LARGURA, moodboard.ALTURA)
    assert legenda == "praia\nVermelho e azul."
    assert rotulos(teclado) == [["apagar 2"]]
    # Some das Sugestões (que leem banco.categoria) e do /meusgostos; o Sinal fraco fica.
    praia = stylist.banco.categoria(CHAT_LIBERADO, "praia", imagens=3)
    assert praia is not None
    assert [r.descricao for r in praia.referencias] == [
        "biquíni vermelho",
        "Do carrinho: Saia azul",
    ]
    motivos = [s.motivo for s in stylist.banco.buscar_sinais(CHAT_LIBERADO)]
    assert "No carrinho: Vestido verde" in motivos


async def test_apagar_a_ultima_foto_da_categoria_tira_os_botoes(stylist: Stylist) -> None:
    saia = recorte(stylist, "praia", "Saia azul", "blue")
    toque = apagar(saia)

    await handler(stylist, "ao_apagar_recorte")(tocar(toque), Contexto())

    assert toque.avisos == [APAGADA] and toque.fotos == []
    assert toque.teclados == [None]
    assert stylist.meus_gostos(CHAT_LIBERADO) == [
        meus_gostos.Gosto("praia", f"praia\n{meus_gostos.SEM_RESUMO}")
    ]


async def test_toque_que_nao_e_num_recorte_dela_nao_apaga_nada(stylist: Stylist) -> None:
    biquini = amada(stylist, "praia", "biquíni vermelho", "red")
    saia = recorte(stylist, "praia", "Saia azul", "blue")
    # Um recorte que ela também amou virou Sinal forte: não sai pelo apagar do recorte.
    stylist.banco.registrar_sinal(CHAT_LIBERADO, "praia", "forte", "amou a saia", saia)
    de_outra = stylist.banco.guardar_referencia(OUTRO_CHAT_LIBERADO, "praia", "Do carrinho", None)
    stylist.banco.registrar_sinal(OUTRO_CHAT_LIBERADO, "praia", "fraco", "carrinho", de_outra)

    for referencia_id in (biquini, saia, de_outra, 9999):
        toque = apagar(referencia_id)
        await handler(stylist, "ao_apagar_recorte")(tocar(toque), Contexto())
        assert toque.avisos == [JA_SAIU] and toque.fotos == [] and toque.teclados == []

    praia = stylist.banco.categoria(CHAT_LIBERADO, "praia")
    assert praia is not None and len(praia.referencias) == 2
    outra = stylist.banco.categoria(OUTRO_CHAT_LIBERADO, "praia")
    assert outra is not None and len(outra.referencias) == 1


async def test_botao_de_apagar_com_dados_ruins_e_respondido(stylist: Stylist) -> None:
    toque = ToqueEmApagar("apagar:abc")

    await handler(stylist, "ao_apagar_recorte")(tocar(toque), Contexto())

    assert toque.avisos == [telegram.BOTAO_INVALIDO]


def resultados(modelo: ModeloFalso) -> list[str]:
    """O texto de cada chamada de ferramenta da última mensagem, em ordem."""
    return [r.resultado.texto for p in modelo.chamadas[-1].passos for r in p.resultados]


async def test_na_conversa_lista_os_recortes_da_categoria_e_apaga_o_que_ela_pediu(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    saia = recorte(stylist, "praia", "Saia azul", "blue")
    recorte(stylist, "praia", "Vestido verde", "green")
    amada(stylist, "praia", "biquíni vermelho", "red")
    modelo.turnos += [
        chamar(APAGAR_RECORTE, categoria="praia"),
        chamar(APAGAR_RECORTE, categoria="praia", referencia=saia),
    ]
    modelo.respostas.append("Pronto, tirei a foto da saia.")

    resposta = await stylist.responder(CHAT_LIBERADO, "apaga a foto da saia azul da praia")

    assert resposta == "Pronto, tirei a foto da saia."
    lista, apagada = resultados(modelo)
    # Só os recortes, com a posição no Moodboard do /meusgostos; a amada não entra.
    assert f"[{saia}] foto 3 no /meusgostos: Do carrinho: Saia azul" in lista
    assert "foto 2 no /meusgostos: Do carrinho: Vestido verde" in lista
    assert "biquíni" not in lista
    assert "Saia azul" in apagada
    [gosto] = stylist.meus_gostos(CHAT_LIBERADO) or []
    assert len(gosto.referencias) == 2
    assert "No carrinho: Saia azul" in [
        s.motivo for s in stylist.banco.buscar_sinais(CHAT_LIBERADO)
    ]


async def test_na_conversa_referencia_de_sinal_forte_nao_e_apagada(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    recorte(stylist, "praia", "Saia azul", "blue")
    biquini = amada(stylist, "praia", "biquíni vermelho", "red")
    modelo.turnos.append(chamar(APAGAR_RECORTE, categoria="praia", referencia=biquini))
    modelo.respostas.append("Essa eu não consigo tirar.")

    await stylist.responder(CHAT_LIBERADO, "apaga o biquíni da praia")

    [resultado] = modelo.chamadas[-1].passos[-1].resultados
    assert resultado.resultado.erro
    praia = stylist.banco.categoria(CHAT_LIBERADO, "praia")
    assert praia is not None and len(praia.referencias) == 2


async def test_sem_recorte_do_carrinho_a_ferramenta_nem_aparece(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    amada(stylist, "praia", "biquíni vermelho", "red")
    modelo.respostas.append("Oi!")

    await stylist.responder(CHAT_LIBERADO, "oi")

    assert APAGAR_RECORTE not in [f.nome for f in modelo.chamadas[-1].ferramentas]
