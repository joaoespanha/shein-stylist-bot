"""Adaptador do Apify (sem rede: httpx.MockTransport) e Moodboard 2x2."""

import io
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
from PIL import Image
from test_sugestoes import FIXTURE, produtos_do_piloto

from stylist_bot.apify import ACTOR_URL, VitrineApify
from stylist_bot.banco import Banco
from stylist_bot.imagem import Imagem
from stylist_bot.moodboard import montar
from stylist_bot.sugestoes import Escolha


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
    escolhas = [Escolha(p, "") for p in produtos_do_piloto()[:4]]
    png = montar(escolhas, [_imagem(c) for c in ("red", "green", "blue", "yellow")])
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


def test_moodboard_com_imagem_quebrada_nao_falha() -> None:
    escolhas = [Escolha(p, "") for p in produtos_do_piloto()[:4]]
    png = montar(escolhas, [Imagem("image/jpeg", b"lixo")] * 4)
    assert Image.open(io.BytesIO(png.dados)).size[0] > 0
