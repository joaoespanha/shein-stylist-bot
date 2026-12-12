"""Busca de Sugestões: leitura do scraper, dedup de cores, filtro, escolha do Claude e limite."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from stylist_bot import sugestoes
from stylist_bot.banco import Banco
from stylist_bot.imagem import Imagem
from stylist_bot.sugestoes import Produto

FIXTURE = Path(__file__).parent / "fixtures" / "scraper" / "busca-vestido-festa-midi-M-ate-150.json"


def itens_do_piloto() -> list[dict[str, Any]]:
    return list(json.loads(FIXTURE.read_text()))


def produtos_do_piloto() -> list[Produto]:
    return [sugestoes.ler_item(item) for item in itens_do_piloto()]


class VitrineDaFixture:
    """Faz o papel do actor do Apify com os dados reais do piloto (#1)."""

    def __init__(self, itens: list[dict[str, Any]] | None = None) -> None:
        self.itens = itens if itens is not None else itens_do_piloto()
        self.buscas: list[tuple[str, str | None, Decimal | None]] = []

    async def buscar(
        self, termo: str, tamanho: str | None, preco_maximo: Decimal | None
    ) -> list[Produto]:
        self.buscas.append((termo, tamanho, preco_maximo))
        return [sugestoes.ler_item(item) for item in self.itens]


class EscolhedorFalso:
    def __init__(self, escolhas: list[dict[str, str]] | None = None) -> None:
        self.escolhas = escolhas
        self.chamadas: list[tuple[str, str, list[Imagem]]] = []

    async def responder_com_imagens(
        self, system: str, pedido: str, imagens: list[Imagem], esquema: dict[str, object]
    ) -> str:
        self.chamadas.append((system, pedido, list(imagens)))
        return json.dumps({"escolhas": self.escolhas or []})


class BaixadorFalso:
    def __init__(self) -> None:
        self.urls: list[str] = []

    async def baixar(self, url: str) -> Imagem:
        self.urls.append(url)
        return Imagem("image/jpeg", url.encode())


# Leitura do item do scraper


def test_preco_vem_do_texto_da_listagem() -> None:
    item = itens_do_piloto()[0] | {"price": 1.0, "priceText": "R$104,98"}
    assert sugestoes.ler_item(item).preco == Decimal("104.98")


def test_preco_com_milhar_no_texto() -> None:
    item = itens_do_piloto()[0] | {"priceText": "R$1.104,98"}
    assert sugestoes.ler_item(item).preco == Decimal("1104.98")


def test_piloto_nao_traz_lista_de_tamanhos() -> None:
    assert all(p.tamanhos is None for p in produtos_do_piloto())


def test_lista_de_tamanhos_quando_vem() -> None:
    item = itens_do_piloto()[0] | {"sizeAttrs": [{"attr_value_name": "M"}, {"value": "G"}]}
    assert sugestoes.ler_item(item).tamanhos == {"M", "G"}


# Dedup de variações de cor


def test_variacoes_de_cor_viram_um_produto_so_o_mais_barato() -> None:
    unicos = sugestoes.deduplicar_cores(produtos_do_piloto())
    relacoes = [p.relacao for p in unicos]
    assert len(relacoes) == len(set(relacoes)) == 14
    algodao = next(p for p in unicos if p.relacao == "z250313762227")
    assert algodao.preco == Decimal("88.85")


# Filtro de tamanho e preço (ADR 0002)


def test_filtro_tira_o_que_passa_do_orcamento() -> None:
    restantes = sugestoes.filtrar(produtos_do_piloto(), "M", Decimal("100"))
    assert restantes and all(p.preco <= Decimal("100") for p in restantes)


def test_filtro_tira_quem_tem_lista_sem_o_tamanho() -> None:
    base = itens_do_piloto()[0]
    sem_m = sugestoes.ler_item(base | {"goodsId": "1", "sizeAttrs": [{"value": "G"}]})
    com_m = sugestoes.ler_item(base | {"goodsId": "2", "sizeAttrs": [{"value": "M"}]})
    sem_lista = sugestoes.ler_item(base | {"goodsId": "3"})
    restantes = sugestoes.filtrar([sem_m, com_m, sem_lista], "M", None)
    assert [p.goods_id for p in restantes] == ["2", "3"]


def test_filtro_tira_esgotado() -> None:
    esgotado = sugestoes.ler_item(itens_do_piloto()[0] | {"soldOut": True})
    assert sugestoes.filtrar([esgotado], "M", None) == []


def test_confirmar_tamanho_quando_lista_nao_vem_ou_sem_tamanho() -> None:
    base = itens_do_piloto()[0]
    com_m = sugestoes.ler_item(base | {"sizeAttrs": [{"value": "M"}]})
    sem_lista = sugestoes.ler_item(base)
    assert not com_m.confirmar_tamanho("M")
    assert sem_lista.confirmar_tamanho("M")
    assert com_m.confirmar_tamanho(None)


# Escolha das 4 melhores


async def test_escolha_usa_resumo_referencias_e_miniaturas() -> None:
    candidatos = sugestoes.deduplicar_cores(produtos_do_piloto())
    ids = [p.goods_id for p in candidatos[:4]]
    escolhedor = EscolhedorFalso([{"goodsId": i, "motivo": f"motivo {i}"} for i in ids])
    referencias = [Imagem("image/png", b"ref1"), Imagem("image/png", b"ref2")]
    escolhidas = await sugestoes.escolher(
        escolhedor,
        BaixadorFalso(),
        "system",
        "casamento de dia",
        "Gosta de floral",
        referencias,
        candidatos,
    )
    assert [e.produto.goods_id for e in escolhidas] == ids
    assert escolhidas[0].motivo == f"motivo {ids[0]}"
    _, pedido, imagens = escolhedor.chamadas[0]
    assert "Gosta de floral" in pedido and "casamento de dia" in pedido
    assert all(p.goods_id in pedido for p in candidatos)
    assert imagens[:2] == referencias
    assert len(imagens) == 2 + len(candidatos)


async def test_escolha_inventada_e_completada_pelos_mais_baratos() -> None:
    candidatos = sugestoes.deduplicar_cores(produtos_do_piloto())
    escolhedor = EscolhedorFalso(
        [
            {"goodsId": "nao-existe", "motivo": "x"},
            {"goodsId": candidatos[5].goods_id, "motivo": "y"},
        ]
    )
    escolhidas = await sugestoes.escolher(escolhedor, BaixadorFalso(), "s", "p", "", [], candidatos)
    assert len(escolhidas) == 4
    assert escolhidas[0].produto.goods_id == candidatos[5].goods_id
    ids = [e.produto.goods_id for e in escolhidas]
    assert len(set(ids)) == 4 and "nao-existe" not in ids


async def test_menos_de_4_candidatos_escolhe_todos() -> None:
    candidatos = sugestoes.deduplicar_cores(produtos_do_piloto())[:2]
    escolhidas = await sugestoes.escolher(
        EscolhedorFalso([]), BaixadorFalso(), "s", "p", "", [], candidatos
    )
    assert len(escolhidas) == 2


async def test_escolha_fora_do_esquema_vira_erro() -> None:
    class Quebrado(EscolhedorFalso):
        async def responder_com_imagens(
            self, system: str, pedido: str, imagens: list[Imagem], esquema: dict[str, object]
        ) -> str:
            return "não é json"

    with pytest.raises(sugestoes.EscolhaInvalida):
        await sugestoes.escolher(
            Quebrado(), BaixadorFalso(), "s", "p", "", [], produtos_do_piloto()
        )


# Texto da resposta


def test_texto_traz_preco_link_motivo_e_confirmar_tamanho() -> None:
    produto = produtos_do_piloto()[0]
    texto = sugestoes.escrever([sugestoes.Escolha(produto, "Floral leve de dia")], "M")
    assert "R$ 104,98" in texto and produto.url in texto and "Floral leve de dia" in texto
    assert "confirma o tamanho M no link" in texto


# Limite de Buscas e log de custo


def test_nona_busca_do_dia_e_recusada(tmp_path: Path) -> None:
    banco = Banco(tmp_path / "b.db")
    dia = date(2026, 12, 12)
    for _ in range(8):
        assert banco.buscas_no_dia(1, dia) < sugestoes.BUSCAS_POR_DIA
        banco.registrar_busca(1, dia, "vestido")
    assert banco.buscas_no_dia(1, dia) == 8
    assert banco.buscas_no_dia(2, dia) == 0
    assert banco.buscas_no_dia(1, date(2026, 12, 13)) == 0


def test_custo_do_dia_soma_buscas_e_chamadas(tmp_path: Path) -> None:
    banco = Banco(tmp_path / "b.db")
    dia = date(2026, 12, 12)
    banco.registrar_custo(dia, "apify", "busca", Decimal("0.03"))
    banco.registrar_custo(dia, "claude", "conversa", Decimal("0.01"), entrada=100, saida=50)
    banco.registrar_custo(date(2026, 12, 11), "claude", "faxina", Decimal("1"))
    custo = banco.custo_do_dia(dia)
    assert custo.total == Decimal("0.04")
    assert custo.buscas == 1 and custo.chamadas_ao_claude == 1
