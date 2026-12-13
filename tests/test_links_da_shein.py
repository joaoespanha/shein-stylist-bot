from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from conftest import (
    CHAT_LIBERADO,
    HOJE,
    BaixadorFalso,
    CatalogoFalso,
    ModeloFalso,
    chamar,
    item_do_detalhe,
    novo_stylist,
)

from stylist_bot import links
from stylist_bot.banco import ProdutoLido
from stylist_bot.ferramentas import Resultado, Turno
from stylist_bot.imagem import Imagem
from stylist_bot.stylist import Stylist
from stylist_bot.sugestoes import BUSCAS_POR_DIA


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("https://br.shein.com/Women-Midi-Dresses-p-575008614.html", "575008614"),
        (
            "https://br.shein.com/Women-Midi-Dresses-p-575008614.html?src_identifier=fc%3DAll"
            "&mallCode=1&scici=Search~~EditSearch~~1",
            "575008614",
        ),
        ("https://m.shein.com/br/Vestido-Midi-p-12345678.html", "12345678"),
        ("olha esse https://br.shein.com/Blazer-p-998877-cat-1727.html amei", "998877"),
        ("https://br.shein.com/Kit-p-3-Pecas-Conjunto-p-575008614.html", "575008614"),
        # Formato do link copiado do app/navegador (João, 13/12/2026), com o rastreio trocado.
        (
            "https://br.shein.com/ResortEase-Loose-Fit-Men-s-Solid-Color-Button-Up-Short-Sleeve-"
            "Casual-Shirt-Holiday-p-22143644.html?imgRatio=3-4&detailBusinessFrom=0-1_22143644%7C"
            "0-2&src_identifier=on%3DCATEGORY_RECOMMEND_COMPONENT%60cn%3DX%60ps%3D2_1_4"
            "&src_module=all&mallCode=1&pageListType=4",
            "22143644",
        ),
        # Link de compartilhar do app: o id vem num parâmetro.
        (
            "https://api-shein.shein.com/h5/sharejump/appsharejump?lan=pt&share_type=goods"
            "&site=iosbr&localcountry=BR&id=575008614&url_from=GM123",
            "575008614",
        ),
        ("https://br.shein.com/goods_detail?goods_id=4455667", "4455667"),
        # A página de verificação da Shein carrega o destino no parâmetro redirection.
        (
            "https://br.shein.com/risk/challenge?captcha_type=903&redirection="
            "https%3A%2F%2Fbr.shein.com%2FWomen-Midi-Dresses-p-575008614.html",
            "575008614",
        ),
    ],
)
def test_le_o_id_do_produto_no_link(texto: str, esperado: str) -> None:
    assert links.goods_id(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "https://www.zara.com/br/pt/vestido-midi-p02731047.html",
        "https://br.shein.com/category/Vestidos-sc-00200186.html",
        "https://shein.top/abc123",
        "meu gosto pra praia",
        "https://notshein.com/Blusa-p-123456.html",
        # id solto só vale no link de compartilhar do app.
        "https://br.shein.com/campaigns/promo?id=2030",
        "https://shein.com@evil.com/Vestido-p-123.html",
    ],
)
def test_sem_id_de_produto_da_shein_nao_le_nada(texto: str) -> None:
    assert links.goods_id(texto) is None


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("https://shein.top/abc123", "https://shein.top/abc123"),
        ("vê esse: https://onelink.shein.com/9/4abcd1234", "https://onelink.shein.com/9/4abcd1234"),
        ("https://br.shein.com/Blazer-p-998877.html", "https://br.shein.com/Blazer-p-998877.html"),
        ("https://www.zara.com/br/pt/vestido-midi-p02731047.html", None),
        ("sem link nenhum", None),
    ],
)
def test_acha_o_link_da_shein_no_texto(texto: str, esperado: str | None) -> None:
    assert links.link_da_shein(texto) == esperado


URL_DO_PRODUTO = (
    "https://br.shein.com/ResortEase-Loose-Fit-Men-s-Solid-Color-Button-Up-Short-Sleeve-Casual-"
    "Shirt-Holiday-p-22143644.html"
)
LINK = URL_DO_PRODUTO
"""O produto da execução real do actor (fixture detalhe-22143644.json), sem rastreio."""
TITULO = "ResortEase Loose Fit Men's Solid Color Button-Up Short Sleeve Casual Shirt, Holiday"
FOTO = (
    "https://img.ltwebstatic.com/v4/j/dps/PS202612108189/"
    "fc6523b2443d0fad76dba8fe4257162b95f41deae0e80c6d18942c3f939ebb8f_thumbnail_405x552.jpg"
)


@pytest.fixture
def catalogo() -> CatalogoFalso:
    return CatalogoFalso()


@pytest.fixture
def baixador() -> BaixadorFalso:
    return BaixadorFalso()


@pytest.fixture
def stylist(
    caminho_banco: Path, modelo: ModeloFalso, catalogo: CatalogoFalso, baixador: BaixadorFalso
) -> Stylist:
    return novo_stylist(caminho_banco, modelo, catalogo=catalogo, baixador=baixador)


def resultado(modelo: ModeloFalso) -> Resultado:
    """O que a ferramenta devolveu, como o modelo viu na volta seguinte."""
    return modelo.chamadas[-1].passos[-1].resultados[0].resultado


async def test_link_da_shein_vira_referencia_com_imagem_e_descricao(
    stylist: Stylist, modelo: ModeloFalso, catalogo: CatalogoFalso, baixador: BaixadorFalso
) -> None:
    modelo.turnos = [
        chamar(
            "guardar_referencia",
            categoria="festa",
            link_da_shein=LINK,
            usar_ultima_imagem=False,
        )
    ]
    modelo.resumos = ["vestidos midi florais"]
    modelo.respostas = ["guardei esse vestido"]

    resposta = await stylist.responder(CHAT_LIBERADO, f"{LINK} meu gosto pra festa")

    assert resposta == "guardei esse vestido"
    assert catalogo.pedidos == ["22143644"]
    foto = Imagem("image/jpeg", FOTO.encode())
    visao = stylist.banco.categoria(CHAT_LIBERADO, "festa")
    assert visao is not None and visao.resumo == "vestidos midi florais"
    [referencia] = visao.referencias
    assert referencia.imagem == foto
    assert TITULO in referencia.descricao and URL_DO_PRODUTO in referencia.descricao
    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert sinal.forca == "forte" and sinal.categoria == "festa" and TITULO in sinal.motivo
    # O modelo vê a peça de verdade para comentar com ela.
    devolvido = resultado(modelo)
    assert devolvido.imagens == [foto]
    assert TITULO in devolvido.texto and "vestidos midi florais" in devolvido.texto


def chamar_com_link(link: str, categoria: str = "festa") -> Turno:
    return chamar(
        "guardar_referencia", categoria=categoria, link_da_shein=link, usar_ultima_imagem=False
    )


async def test_link_que_nao_e_produto_da_shein_responde_sem_abrir_nem_guardar(
    stylist: Stylist, modelo: ModeloFalso, catalogo: CatalogoFalso
) -> None:
    zara = "https://www.zara.com/br/pt/vestido-midi-p02731047.html"
    modelo.turnos = [chamar_com_link(zara)]
    modelo.respostas = ["esse link não é da Shein, me manda o da Shein?"]

    resposta = await stylist.responder(CHAT_LIBERADO, f"{zara} meu gosto pra festa")

    assert resposta == "esse link não é da Shein, me manda o da Shein?"
    assert catalogo.pedidos == []
    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == []
    assert "não parece link de produto da Shein" in resultado(modelo).texto


async def test_produto_que_a_shein_nao_mostra_responde_sem_guardar(
    stylist: Stylist, modelo: ModeloFalso, catalogo: CatalogoFalso
) -> None:
    sumido = "https://br.shein.com/Vestido-p-111222333.html"
    modelo.turnos = [chamar_com_link(sumido)]

    await stylist.responder(CHAT_LIBERADO, f"{sumido} meu gosto pra festa")

    assert catalogo.pedidos == ["111222333"]
    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == []
    assert stylist.banco.buscar_sinais(CHAT_LIBERADO) == []
    assert "Nada foi guardado" in resultado(modelo).texto
    # A conversa segue: a próxima mensagem é atendida normalmente.
    assert await stylist.responder(CHAT_LIBERADO, "tá, depois te mando outro") is not None


class CatalogoQueCai(CatalogoFalso):
    async def detalhar(self, goods_id: str) -> ProdutoLido | None:
        self.pedidos.append(goods_id)
        raise httpx.ConnectTimeout("o scraper não respondeu")


async def test_scraper_fora_do_ar_responde_sem_guardar(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = novo_stylist(caminho_banco, modelo, catalogo=CatalogoQueCai())
    modelo.turnos = [chamar_com_link(LINK)]

    await stylist.responder(CHAT_LIBERADO, f"{LINK} meu gosto pra festa")

    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == []
    devolvido = resultado(modelo)
    assert "Nada foi guardado" in devolvido.texto and not devolvido.erro


class BaixadorQueFalha(BaixadorFalso):
    async def baixar(self, url: str) -> Imagem:
        raise httpx.ConnectError("sem rede")


async def test_foto_do_produto_que_nao_baixa_responde_sem_guardar(
    caminho_banco: Path, modelo: ModeloFalso, catalogo: CatalogoFalso
) -> None:
    stylist = novo_stylist(caminho_banco, modelo, catalogo=catalogo, baixador=BaixadorQueFalha())
    modelo.turnos = [chamar_com_link(LINK)]

    await stylist.responder(CHAT_LIBERADO, f"{LINK} meu gosto pra festa")

    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == []
    assert "foto do produto não baixou" in resultado(modelo).texto


async def test_sem_scraper_o_link_nao_e_aberto(caminho_banco: Path, modelo: ModeloFalso) -> None:
    stylist = novo_stylist(caminho_banco, modelo)
    modelo.turnos = [chamar_com_link(LINK)]

    await stylist.responder(CHAT_LIBERADO, f"{LINK} meu gosto pra festa")

    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == []
    assert "não consigo abrir links da Shein agora" in resultado(modelo).texto


async def test_mesmo_link_de_novo_nao_duplica_nem_chama_o_scraper(
    stylist: Stylist, modelo: ModeloFalso, catalogo: CatalogoFalso
) -> None:
    modelo.turnos = [chamar_com_link(LINK)]
    await stylist.responder(CHAT_LIBERADO, f"{LINK} meu gosto pra festa")
    # O modelo às vezes repete a chamada numa mensagem seguinte.
    modelo.turnos = [chamar_com_link(URL_DO_PRODUTO)]
    await stylist.responder(CHAT_LIBERADO, "valeu")

    assert catalogo.pedidos == ["22143644"]
    visao = stylist.banco.categoria(CHAT_LIBERADO, "festa")
    assert visao is not None and len(visao.referencias) == 1
    assert len(stylist.banco.buscar_sinais(CHAT_LIBERADO)) == 1
    assert "já estava guardad" in resultado(modelo).texto


async def test_link_ja_aberto_vale_para_outra_categoria_sem_chamar_o_scraper(
    stylist: Stylist, modelo: ModeloFalso, catalogo: CatalogoFalso
) -> None:
    modelo.turnos = [chamar_com_link(LINK, "festa")]
    await stylist.responder(CHAT_LIBERADO, f"{LINK} meu gosto pra festa")
    modelo.turnos = [chamar_com_link(LINK, "casamento"), chamar_com_link(LINK, "casamento")]
    await stylist.responder(CHAT_LIBERADO, "e pra casamento também")

    assert catalogo.pedidos == ["22143644"]
    casamento = stylist.banco.categoria(CHAT_LIBERADO, "casamento")
    assert casamento is not None
    [referencia] = casamento.referencias
    assert referencia.imagem == Imagem("image/jpeg", FOTO.encode())


async def test_abrir_link_novo_conta_como_busca_e_o_repetido_nao(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    zara = "https://www.zara.com/br/pt/vestido-midi-p02731047.html"
    modelo.turnos = [chamar_com_link(zara), chamar_com_link(LINK), chamar_com_link(LINK)]

    await stylist.responder(CHAT_LIBERADO, f"{zara} e {LINK}, meu gosto pra festa")

    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 1


async def test_link_que_a_shein_nao_mostra_tambem_conta_como_busca(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    # O actor cobra mesmo quando não acha o produto.
    modelo.turnos = [chamar_com_link("https://br.shein.com/Vestido-p-111222333.html")]

    await stylist.responder(CHAT_LIBERADO, "meu gosto pra festa")

    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 1


async def test_sem_buscas_no_dia_o_link_novo_nao_e_aberto(
    stylist: Stylist, modelo: ModeloFalso, catalogo: CatalogoFalso
) -> None:
    for numero in range(BUSCAS_POR_DIA):
        stylist.banco.registrar_busca(CHAT_LIBERADO, HOJE, f"busca {numero}")
    modelo.turnos = [chamar_com_link(LINK)]

    await stylist.responder(CHAT_LIBERADO, f"{LINK} meu gosto pra festa")

    assert catalogo.pedidos == []
    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == []
    assert "Buscas de hoje" in resultado(modelo).texto
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == BUSCAS_POR_DIA


async def test_categoria_parecida_pergunta_antes_de_abrir_o_link(
    stylist: Stylist, modelo: ModeloFalso, catalogo: CatalogoFalso
) -> None:
    stylist.banco.guardar_referencia(CHAT_LIBERADO, "festas", "vestido de paetê", None)
    modelo.turnos = [chamar_com_link(LINK, "festa")]

    await stylist.responder(CHAT_LIBERADO, f"{LINK} meu gosto pra festa")

    assert catalogo.pedidos == []
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 0
    assert 'Já existe a Categoria "festas"' in resultado(modelo).texto


async def test_produto_esgotado_com_foto_vira_referencia_e_avisa(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    catalogo = CatalogoFalso([{**item_do_detalhe(), "soldOut": True, "inStock": False}])
    stylist = novo_stylist(caminho_banco, modelo, catalogo=catalogo)
    modelo.turnos = [chamar_com_link(LINK)]

    await stylist.responder(CHAT_LIBERADO, f"{LINK} meu gosto pra festa")

    visao = stylist.banco.categoria(CHAT_LIBERADO, "festa")
    assert visao is not None and len(visao.referencias) == 1
    assert "esgotado" in resultado(modelo).texto


CURTO = "https://shein.top/abc123"
"""Formato de link curto do botão Compartilhar do app (não confirmado com um link real)."""


def _seguidor(rotas: dict[str, httpx.Response], pedidos: list[str]) -> links.SeguidorDeLinks:
    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(str(pedido.url))
        return rotas.get(str(pedido.url), httpx.Response(404))

    return links.SeguidorDeLinks(httpx.AsyncClient(transport=httpx.MockTransport(responder)))


def _para(destino: str) -> httpx.Response:
    return httpx.Response(302, headers={"Location": destino})


async def test_link_curto_segue_os_redirecionamentos_ate_o_id_sem_abrir_a_pagina() -> None:
    pedidos: list[str] = []
    seguidor = _seguidor(
        {
            CURTO: _para("https://onelink.shein.com/9/abcd"),
            "https://onelink.shein.com/9/abcd": _para(LINK),
        },
        pedidos,
    )

    assert await seguidor.seguir(CURTO) == "22143644"
    # Para no primeiro endereço com o id: a página do produto (com o anti-bot) não é pedida.
    assert pedidos == [CURTO, "https://onelink.shein.com/9/abcd"]


async def test_link_curto_que_cai_na_verificacao_da_shein_ainda_da_o_id() -> None:
    desafio = (
        "/risk/challenge?captcha_type=903&redirection="
        "https%3A%2F%2Fbr.shein.com%2FCamisa-p-22143644.html"
    )
    seguidor = _seguidor({CURTO: _para(desafio)}, [])

    assert await seguidor.seguir(CURTO) == "22143644"


async def test_link_curto_sem_destino_ou_com_erro_nao_da_id() -> None:
    sem_destino = _seguidor({CURTO: httpx.Response(200, text="<html></html>")}, [])
    assert await sem_destino.seguir(CURTO) is None

    def cair(pedido: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rede", request=pedido)

    com_erro = links.SeguidorDeLinks(httpx.AsyncClient(transport=httpx.MockTransport(cair)))
    assert await com_erro.seguir(CURTO) is None

    em_circulo = _seguidor({CURTO: _para(CURTO)}, pedidos := [])
    assert await em_circulo.seguir(CURTO) is None
    assert len(pedidos) == links.MAXIMO_DE_REDIRECIONAMENTOS


class SeguidorFalso:
    def __init__(self, destinos: dict[str, str]) -> None:
        self.destinos = destinos
        self.pedidos: list[str] = []

    async def seguir(self, url: str) -> str | None:
        self.pedidos.append(url)
        return self.destinos.get(url)


async def test_link_curto_do_app_vira_referencia(
    caminho_banco: Path, modelo: ModeloFalso, catalogo: CatalogoFalso
) -> None:
    stylist = novo_stylist(
        caminho_banco, modelo, catalogo=catalogo, seguidor=SeguidorFalso({CURTO: "22143644"})
    )
    modelo.turnos = [chamar_com_link(CURTO)]

    await stylist.responder(CHAT_LIBERADO, f"{CURTO} meu gosto pra festa")

    assert catalogo.pedidos == ["22143644"]
    visao = stylist.banco.categoria(CHAT_LIBERADO, "festa")
    assert visao is not None and len(visao.referencias) == 1


async def test_link_curto_que_nao_leva_a_produto_responde_sem_guardar(
    caminho_banco: Path, modelo: ModeloFalso, catalogo: CatalogoFalso
) -> None:
    stylist = novo_stylist(caminho_banco, modelo, catalogo=catalogo, seguidor=SeguidorFalso({}))
    modelo.turnos = [chamar_com_link(CURTO)]

    await stylist.responder(CHAT_LIBERADO, f"{CURTO} meu gosto pra festa")

    assert catalogo.pedidos == []
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 0
    assert "Nada foi guardado" in resultado(modelo).texto


async def test_sem_link_a_descricao_continua_obrigatoria(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.turnos = [chamar("guardar_referencia", categoria="festa", usar_ultima_imagem=False)]

    await stylist.responder(CHAT_LIBERADO, "meu gosto pra festa")

    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == []
    assert resultado(modelo).erro


async def test_redirecionamento_para_fora_da_shein_nao_e_seguido() -> None:
    pedidos: list[str] = []
    seguidor = _seguidor({CURTO: _para("http://169.254.169.254/latest/meta-data/")}, pedidos)

    assert await seguidor.seguir(CURTO) is None
    assert pedidos == [CURTO]


async def test_redirecionamento_para_pagina_da_shein_sem_id_nao_abre_a_pagina() -> None:
    pedidos: list[str] = []
    categoria = "https://br.shein.com/category/Vestidos-sc-00200186.html"
    seguidor = _seguidor({CURTO: _para(categoria)}, pedidos)

    assert await seguidor.seguir(CURTO) is None
    assert pedidos == [CURTO]


async def test_so_link_curto_e_pedido_e_endereco_invalido_nao_quebra() -> None:
    pedidos: list[str] = []
    assert await _seguidor({}, pedidos).seguir(URL_DO_PRODUTO.replace("-p-22143644", "")) is None
    assert pedidos == []
    quebrado = _seguidor({CURTO: _para("https://shein.top:99999/x")}, [])
    assert await quebrado.seguir(CURTO) is None


class CorpoQueNaoPodeSerLido(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        raise AssertionError("o corpo da resposta foi lido")
        yield b""


async def test_seguidor_le_so_o_cabecalho() -> None:
    def responder(pedido: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": LINK}, stream=CorpoQueNaoPodeSerLido())

    seguidor = links.SeguidorDeLinks(httpx.AsyncClient(transport=httpx.MockTransport(responder)))
    assert await seguidor.seguir(CURTO) == "22143644"


async def test_link_da_shein_sem_id_que_nao_e_curto_nao_chama_o_seguidor(
    caminho_banco: Path, modelo: ModeloFalso, catalogo: CatalogoFalso
) -> None:
    seguidor = SeguidorFalso({})
    stylist = novo_stylist(caminho_banco, modelo, catalogo=catalogo, seguidor=seguidor)
    categoria = "https://br.shein.com/category/Vestidos-sc-00200186.html"
    modelo.turnos = [chamar_com_link(categoria)]

    await stylist.responder(CHAT_LIBERADO, f"{categoria} meu gosto pra festa")

    assert seguidor.pedidos == []
    assert "não parece link de produto da Shein" in resultado(modelo).texto


class BaixadorQueFalhaUmaVez(BaixadorFalso):
    def __init__(self) -> None:
        super().__init__()
        self.falhou = False

    async def baixar(self, url: str) -> Imagem:
        if not self.falhou:
            self.falhou = True
            raise httpx.ConnectError("sem rede")
        return await super().baixar(url)


async def test_foto_que_falhou_tenta_de_novo_sem_chamar_o_scraper_nem_gastar_busca(
    caminho_banco: Path, modelo: ModeloFalso, catalogo: CatalogoFalso
) -> None:
    baixador = BaixadorQueFalhaUmaVez()
    stylist = novo_stylist(caminho_banco, modelo, catalogo=catalogo, baixador=baixador)
    modelo.turnos = [chamar_com_link(LINK)]
    await stylist.responder(CHAT_LIBERADO, f"{LINK} meu gosto pra festa")
    modelo.turnos = [chamar_com_link(LINK)]
    await stylist.responder(CHAT_LIBERADO, "tenta de novo")

    assert catalogo.pedidos == ["22143644"]
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 1
    visao = stylist.banco.categoria(CHAT_LIBERADO, "festa")
    assert visao is not None and len(visao.referencias) == 1
