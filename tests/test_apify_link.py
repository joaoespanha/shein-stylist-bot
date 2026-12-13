"""Adaptador do Apify lendo um produto pelo id, para os links da Shein (sem rede)."""

import json
from datetime import date
from pathlib import Path

import httpx
from conftest import itens_do_piloto

from stylist_bot.apify import ACTOR_URL, VitrineApify
from stylist_bot.banco import Banco, ProdutoLido

HOJE = date(2026, 12, 12)
SUMIDO = Path(__file__).parent / "fixtures" / "scraper" / "detalhe-575008614-sumido.json"
"""Resposta real do actor (12/12/2026, productDetail, região br) para um produto do piloto
(#1) que não estava mais na vitrine: lista vazia, execução cobrada."""


def _vitrine(tmp_path: Path, responder):  # type: ignore[no-untyped-def]
    banco = Banco(tmp_path / "b.db")
    cliente = httpx.AsyncClient(transport=httpx.MockTransport(responder))
    return VitrineApify("token-falso", banco, cliente, hoje=lambda: HOJE), banco


async def test_detalhar_pede_um_produto_da_vitrine_br_e_le_a_linha(tmp_path: Path) -> None:
    pedidos: list[httpx.Request] = []
    # A linha do productDetail tem o formato da linha da busca (README do actor); vem do piloto.
    [linha, *_] = itens_do_piloto()

    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido)
        return httpx.Response(200, json=[linha])

    vitrine, banco = _vitrine(tmp_path, responder)
    produto = await vitrine.detalhar("575008614")

    assert produto is not None
    assert produto.goods_id == "575008614"
    assert produto.titulo.startswith("Vestido Feminino Midi Florido")
    assert produto.url_da_imagem.startswith("https://img.ltwebstatic.com/")
    (pedido,) = pedidos
    assert str(pedido.url).startswith(ACTOR_URL)
    assert pedido.headers["Authorization"] == "Bearer token-falso"
    assert json.loads(pedido.content) == {
        "mode": "productDetail",
        "goodsId": "575008614",
        "region": "br",
        "currency": "BRL",
        "maxResults": 1,
    }
    assert banco.custo_do_dia(HOJE).buscas == 1


async def test_produto_que_o_actor_nao_acha_vira_none_e_o_custo_fica(tmp_path: Path) -> None:
    vitrine, banco = _vitrine(tmp_path, lambda _: httpx.Response(200, content=SUMIDO.read_bytes()))

    assert await vitrine.detalhar("575008614") is None
    assert banco.custo_do_dia(HOJE).buscas == 1


async def test_erro_do_actor_ou_da_rede_vira_none_e_o_custo_fica(tmp_path: Path) -> None:
    def cair(pedido: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("demorou", request=pedido)

    vitrine, banco = _vitrine(tmp_path, cair)
    assert await vitrine.detalhar("1") is None
    recusado, _ = _vitrine(tmp_path, lambda _: httpx.Response(400, text="INVALID_INPUT: goodsId"))
    assert await recusado.detalhar("1") is None
    assert banco.custo_do_dia(HOJE).buscas == 2


async def test_linha_sem_titulo_ou_sem_foto_vira_none(tmp_path: Path) -> None:
    linhas = [
        {"rowType": "product", "goodsId": "1", "image": "https://img/1.jpg"},
        {"rowType": "product", "goodsId": "1", "title": "sem foto"},
    ]
    vitrine, _ = _vitrine(tmp_path, lambda _: httpx.Response(200, json=linhas))
    assert await vitrine.detalhar("1") is None


async def test_referencia_nao_precisa_de_preco(tmp_path: Path) -> None:
    linhas = [
        {
            "rowType": "product",
            "goodsId": "1",
            "title": "Blusa  de   linho",
            "images": ["https://img/1.jpg"],
            "productUrl": "https://br.shein.com/Blusa-p-1.html",
            "soldOut": True,
        }
    ]
    vitrine, _ = _vitrine(tmp_path, lambda _: httpx.Response(200, json=linhas))

    assert await vitrine.detalhar("1") == ProdutoLido(
        "1", "Blusa de linho", "https://br.shein.com/Blusa-p-1.html", "https://img/1.jpg", True
    )


async def test_linha_de_outro_produto_e_ignorada(tmp_path: Path) -> None:
    [linha, *_] = itens_do_piloto()
    vitrine, _ = _vitrine(tmp_path, lambda _: httpx.Response(200, json=[linha]))
    assert await vitrine.detalhar("123") is None
