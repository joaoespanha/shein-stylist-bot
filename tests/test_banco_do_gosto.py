from pathlib import Path

from conftest import CHAT_LIBERADO, OUTRO_CHAT_LIBERADO, ModeloFalso

from stylist_bot import perfil
from stylist_bot.banco import Banco
from stylist_bot.imagem import Imagem


def foto(n: int) -> Imagem:
    return Imagem("image/jpeg", f"foto {n}".encode())


def test_categoria_traz_resumo_e_as_referencias_mais_recentes_com_poucas_imagens(
    caminho_banco: Path,
) -> None:
    banco = Banco(caminho_banco)
    for n in range(1, 6):
        banco.guardar_referencia(CHAT_LIBERADO, "trabalho", f"look {n}", foto(n))
    banco.guardar_referencia(CHAT_LIBERADO, "trabalho", "só texto", None)
    banco.definir_resumo(CHAT_LIBERADO, "trabalho", "alfaiataria neutra")

    visao = Banco(caminho_banco).categoria(CHAT_LIBERADO, "trabalho", imagens=3)

    assert visao is not None
    assert visao.resumo == "alfaiataria neutra"
    assert [r.descricao for r in visao.referencias] == [
        "só texto",
        "look 5",
        "look 4",
        "look 3",
        "look 2",
        "look 1",
    ]
    assert [r.imagem for r in visao.referencias] == [None, foto(5), foto(4), foto(3), None, None]


def test_categoria_inexistente_ou_de_outra_usuaria_nao_aparece(caminho_banco: Path) -> None:
    banco = Banco(caminho_banco)
    banco.guardar_referencia(CHAT_LIBERADO, "praia", "biquíni", None)

    assert banco.categoria(CHAT_LIBERADO, "festa") is None
    assert banco.categoria(OUTRO_CHAT_LIBERADO, "praia") is None


def test_buscar_sinais_filtra_por_texto_e_categoria_mais_recentes_primeiro(
    caminho_banco: Path,
) -> None:
    banco = Banco(caminho_banco)
    banco.registrar_sinal(CHAT_LIBERADO, "praia", "forte", "amou saída de praia de crochê")
    banco.registrar_sinal(CHAT_LIBERADO, "trabalho", "forte", "amou blazer de linho")
    banco.registrar_sinal(CHAT_LIBERADO, None, "fraco", "deixou cropped de linho no carrinho")

    linho = banco.buscar_sinais(CHAT_LIBERADO, texto="linho")
    assert [s.motivo for s in linho] == [
        "deixou cropped de linho no carrinho",
        "amou blazer de linho",
    ]
    assert linho[0].categoria is None and linho[0].forca == "fraco"
    assert [s.categoria for s in banco.buscar_sinais(CHAT_LIBERADO, categoria="praia")] == ["praia"]
    assert banco.buscar_sinais(OUTRO_CHAT_LIBERADO) == []


async def test_cada_sinal_novo_reescreve_o_resumo_da_categoria(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    banco = Banco(caminho_banco)
    banco.definir_resumo(CHAT_LIBERADO, "praia", "gosta de crochê")
    modelo.resumos = ["gosta de crochê e de verde"]

    novo = await perfil.registrar_sinal(
        banco, modelo, CHAT_LIBERADO, "praia", "forte", "amou biquíni verde"
    )

    assert novo == "gosta de crochê e de verde"
    visao = banco.categoria(CHAT_LIBERADO, "praia")
    assert visao is not None and visao.resumo == novo
    [reescrita] = modelo.chamadas_sem_ferramentas
    pedido = reescrita.mensagens[0]["content"]
    assert "gosta de crochê" in pedido and "amou biquíni verde" in pedido and "forte" in pedido


def test_nomes_parecidos_de_categoria() -> None:
    existentes = ["trabalho", "vestido de festa", "Praia"]
    assert perfil.categoria_parecida("trabalho", existentes) is None
    assert perfil.categoria_parecida("trabaho", existentes) == "trabalho"
    assert perfil.categoria_parecida("Trabalhos", existentes) == "trabalho"
    assert perfil.categoria_parecida("praia", existentes) == "Praia"
    assert perfil.categoria_parecida("festa", existentes) == "vestido de festa"
    assert perfil.categoria_parecida("academia", existentes) is None
