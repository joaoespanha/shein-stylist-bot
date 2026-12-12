"""Adaptador do Apify (sem rede: httpx.MockTransport) e Moodboard 2x2."""

import io
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from PIL import Image
from test_sugestoes import FIXTURE, produtos_do_piloto

from stylist_bot.apify import ACTOR_URL, VitrineApify
from stylist_bot.banco import Banco
from stylist_bot.imagem import Imagem
from stylist_bot.moodboard import montar


async def test_busca_manda_filtros_da_shein_e_le_a_fixture(tmp_path: Path) -> None:
    pedidos: list[httpx.Request] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido)
        return httpx.Response(200, content=FIXTURE.read_bytes())

    banco = Banco(tmp_path / "b.db")
    cliente = httpx.AsyncClient(transport=httpx.MockTransport(responder))
    vitrine = VitrineApify("token-falso", banco, cliente, hoje=lambda: date(2026, 12, 12))
    produtos = await vitrine.buscar("vestido de festa midi", "M", Decimal("150"))

    assert len(produtos) == 20
    (pedido,) = pedidos
    assert str(pedido.url).startswith(ACTOR_URL)
    assert pedido.headers["Authorization"] == "Bearer token-falso"
    corpo = json.loads(pedido.content)
    assert corpo == {
        "query": "vestido de festa midi",
        "region": "br",
        "currency": "BRL",
        "maxResults": 20,
        "enrichLimit": 20,
        "size": "M",
        "maxPrice": 150,
    }
    assert banco.custo_do_dia(date(2026, 12, 12)).buscas == 1


async def test_busca_sem_tamanho_nem_orcamento_nao_manda_os_filtros(tmp_path: Path) -> None:
    corpos: list[dict[str, object]] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        corpos.append(json.loads(pedido.content))
        return httpx.Response(200, json=[])

    cliente = httpx.AsyncClient(transport=httpx.MockTransport(responder))
    await VitrineApify("t", Banco(tmp_path / "b.db"), cliente).buscar("biquíni", None, None)
    assert "size" not in corpos[0] and "maxPrice" not in corpos[0]


def _imagem(cor: str) -> Imagem:
    saida = io.BytesIO()
    Image.new("RGB", (405, 552), cor).save(saida, "JPEG")
    return Imagem("image/jpeg", saida.getvalue())


def test_moodboard_2x2_com_as_quatro_pecas() -> None:
    precos = [p.preco for p in produtos_do_piloto()[:4]]
    png = montar(precos, [_imagem(c) for c in ("red", "green", "blue", "yellow")])
    figura = Image.open(io.BytesIO(png.dados))
    assert png.media_type == "image/png"
    largura, altura = figura.size
    assert largura > altura * 0.6
    cores = [
        figura.getpixel((largura // 4, altura // 8)),
        figura.getpixel((3 * largura // 4, altura // 8)),
        figura.getpixel((largura // 4, 5 * altura // 8)),
        figura.getpixel((3 * largura // 4, 5 * altura // 8)),
    ]
    assert [max(range(3), key=lambda i: c[i]) for c in cores[:3]] == [0, 1, 2]  # type: ignore[index]


def test_moodboard_com_duas_sugestoes_nao_sobra_linha_vazia_e_mantem_o_preco() -> None:
    precos = [p.preco for p in produtos_do_piloto()[:2]]
    figura = Image.open(io.BytesIO(montar(precos, [_imagem("red"), _imagem("green")]).dados))
    assert figura.size == (2 * 405, 552)
    # A faixa preta do preço segue embaixo de cada peça.
    assert figura.convert("RGB").getpixel((400, 548)) == (0, 0, 0)


def _faixa(figura: Image.Image, posicao: int) -> bytes:
    """A faixa do preço embaixo da peça na `posicao` da grade de 2 colunas."""
    x, y = (posicao % 2) * 405, (posicao // 2) * 552
    return figura.convert("RGB").crop((x, y + 552 - 44, x + 405, y + 552)).tobytes()


def test_moodboard_com_uma_sugestao_e_um_quadro_so_com_o_preco() -> None:
    precos = [p.preco for p in produtos_do_piloto()[:4]]
    quatro = Image.open(io.BytesIO(montar(precos, [_imagem("red")] * 4).dados))
    figura = Image.open(io.BytesIO(montar(precos[:1], [_imagem("red")]).dados))
    assert figura.size == (405, 552)
    assert _faixa(figura, 0) == _faixa(quatro, 0)


def test_moodboard_com_tres_sugestoes_cada_preco_fica_embaixo_da_sua_peca() -> None:
    precos = [p.preco for p in produtos_do_piloto()[:4]]
    cores = ("red", "green", "blue")
    quatro = Image.open(io.BytesIO(montar(precos, [_imagem(c) for c in (*cores, "red")]).dados))
    figura = Image.open(io.BytesIO(montar(precos[:3], [_imagem(c) for c in cores]).dados))
    assert figura.size == (2 * 405, 2 * 552)
    # Mesmo número e preço, na mesma peça, que no Moodboard de quatro (as Reações usam o número).
    assert [_faixa(figura, i) for i in range(3)] == [_faixa(quatro, i) for i in range(3)]
    centros = [(202, 250), (607, 250), (202, 802)]
    rgb = figura.convert("RGB")
    assert [max(range(3), key=lambda i: rgb.getpixel(c)[i]) for c in centros] == [0, 1, 2]  # type: ignore[index]
    # O quarto quadro fica em branco, sem faixa.
    assert rgb.getpixel((607, 1100)) == (255, 255, 255)


def test_moodboard_com_imagem_quebrada_nao_falha() -> None:
    precos = [p.preco for p in produtos_do_piloto()[:4]]
    png = montar(precos, [Imagem("image/jpeg", b"lixo")] * 4)
    assert Image.open(io.BytesIO(png.dados)).size[0] > 0


def _vitrine(tmp_path: Path, responder):  # type: ignore[no-untyped-def]
    banco = Banco(tmp_path / "b.db")
    cliente = httpx.AsyncClient(transport=httpx.MockTransport(responder))
    return VitrineApify("t", banco, cliente, hoje=lambda: date(2026, 12, 12)), banco


async def test_linha_malformada_e_pulada(tmp_path: Path) -> None:
    linhas = [
        {"rowType": "product", "goodsId": "1", "title": "t"},
        *json.loads(FIXTURE.read_text()),
    ]
    vitrine, _ = _vitrine(tmp_path, lambda _: httpx.Response(200, json=linhas))
    assert len(await vitrine.buscar("vestido", None, None)) == 20


async def test_custo_registrado_mesmo_quando_a_chamada_cai(tmp_path: Path) -> None:
    def cair(pedido: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("demorou", request=pedido)

    vitrine, banco = _vitrine(tmp_path, cair)
    with pytest.raises(httpx.ReadTimeout):
        await vitrine.buscar("vestido", None, None)
    assert banco.custo_do_dia(date(2026, 12, 12)).buscas == 1


async def test_preco_maximo_arredonda_para_cima(tmp_path: Path) -> None:
    corpos: list[dict[str, object]] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        corpos.append(json.loads(pedido.content))
        return httpx.Response(200, json=[])

    vitrine, _ = _vitrine(tmp_path, responder)
    await vitrine.buscar("vestido", None, Decimal("150.10"))
    assert corpos[0]["maxPrice"] == 151
