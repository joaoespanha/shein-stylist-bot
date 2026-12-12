"""Busca de Sugestões: leitura do scraper, dedup, filtro, corte pela Nota, escolha e limite."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from conftest import FIXTURE_DO_PILOTO, BaixadorFalso, itens_do_piloto

from stylist_bot import sugestoes
from stylist_bot.banco import Banco
from stylist_bot.imagem import Imagem
from stylist_bot.sugestoes import Produto

FIXTURE = FIXTURE_DO_PILOTO


def produtos_do_piloto() -> list[Produto]:
    return [sugestoes.ler_item(item) for item in itens_do_piloto()]


class EscolhedorFalso:
    def __init__(self, escolhas: list[dict[str, str]] | None = None) -> None:
        self.escolhas = escolhas
        self.chamadas: list[tuple[str, str, list[Imagem]]] = []

    async def responder_com_imagens(
        self, system: str, pedido: str, imagens: list[Imagem], esquema: dict[str, object]
    ) -> str:
        self.chamadas.append((system, pedido, list(imagens)))
        return json.dumps({"escolhas": self.escolhas or []})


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


def produto_do_piloto(goods_id: str) -> Produto:
    return next(p for p in produtos_do_piloto() if p.goods_id == goods_id)


def test_nota_e_avaliacoes_vem_do_scraper() -> None:
    produto = produto_do_piloto("575008614")
    assert produto.nota == Decimal("4.82") and produto.avaliacoes == 131


def test_nota_e_avaliacoes_ausentes_ou_fora_do_formato_nao_descartam_o_item() -> None:
    base = itens_do_piloto()[0]
    sem_nada = {k: v for k, v in base.items() if k not in ("ratingValue", "ratingCount")}
    for item in (
        sem_nada,
        base | {"ratingValue": None, "ratingCount": None},
        base | {"ratingValue": "ótima", "ratingCount": "muitas"},
        base | {"ratingValue": 7, "ratingCount": -3},
        base | {"ratingValue": True, "ratingCount": 2.5},
    ):
        produto = sugestoes.ler_item(item)
        assert produto.nota is None and produto.avaliacoes is None
        assert produto.goods_id == base["goodsId"]


def test_avaliacoes_em_texto_com_mais_viram_numero_e_1000_mais_e_o_teto() -> None:
    base = itens_do_piloto()[0]
    mil = sugestoes.ler_item(base | {"ratingValue": 4.6, "ratingCount": "1000+"})
    assert mil.avaliacoes == sugestoes.TETO_DE_AVALIACOES
    assert mil.nota_em_texto() == "nota 4.6 (1000+ avaliações)"
    assert sugestoes.ler_item(base | {"ratingCount": "57+"}).avaliacoes == 57
    assert sugestoes.ler_item(base | {"ratingCount": " 1000 + "}).avaliacoes == 1001


def test_zero_avaliacoes_e_sem_nota() -> None:
    base = itens_do_piloto()[0]
    for contagem in (0, "0"):
        produto = sugestoes.ler_item(base | {"ratingValue": 0, "ratingCount": contagem})
        assert produto.nota is None and produto.nota_em_texto() is None


def test_caimento_vem_do_scraper() -> None:
    produto = produto_do_piloto("565270180")
    assert produto.veste_pequeno == Decimal("25") and produto.veste_grande == Decimal("1")


def test_caimento_ausente_ou_fora_do_formato_nao_descarta_o_item() -> None:
    base = itens_do_piloto()[0]
    sem_caimento = {k: v for k, v in base.items() if k != "percentOverallFit"}
    for item in (
        sem_caimento,
        base | {"percentOverallFit": None},
        base | {"percentOverallFit": "95%"},
        base | {"percentOverallFit": {"true_size": "100%"}},
        base | {"percentOverallFit": {"small": "muito", "large": "150%"}},
    ):
        produto = sugestoes.ler_item(item)
        assert produto.veste_pequeno is None and produto.veste_grande is None
        assert produto.goods_id == base["goodsId"]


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


# Corte leve pela Nota


def test_corte_tira_nota_baixa_com_muitas_avaliacoes_e_mantem_com_poucas() -> None:
    restantes = [p.goods_id for p in sugestoes.candidatos(produtos_do_piloto(), "M", None)]
    assert "556998058" not in restantes  # 4.12, 207 avaliações
    assert "578518573" in restantes  # 4.4, 5 avaliações
    assert "571397853" in restantes  # 4.33, 24 avaliações: acima do corte
    assert len(restantes) == 13


def test_corte_que_deixaria_menos_de_4_nao_corta_nada() -> None:
    ids = ["556998058", "575008614", "87540750", "80719807"]
    quatro = [produto_do_piloto(i) for i in ids]
    assert [p.goods_id for p in sugestoes.candidatos(quatro, "M", None)] == ids
    cinco = [*quatro, produto_do_piloto("407753235")]
    assert [p.goods_id for p in sugestoes.candidatos(cinco, "M", None)] == [
        *ids[1:],
        "407753235",
    ]


def com_nota(goods_id: str, nota: str, avaliacoes: int) -> Produto:
    base = produto_do_piloto("575008614")
    return replace(
        base, goods_id=goods_id, relacao=goods_id, nota=Decimal(nota), avaliacoes=avaliacoes
    )


def test_corte_nos_limites_da_nota_e_das_avaliacoes() -> None:
    no_limite = com_nota("1", "4.3", 20)
    abaixo = com_nota("2", "4.29", 20)
    poucas = com_nota("3", "3.0", 19)
    boas = [com_nota("4", "4.9", 100), com_nota("5", "4.8", 300)]
    restantes = sugestoes.cortar_pela_nota([no_limite, abaixo, poucas, *boas])
    assert [p.goods_id for p in restantes] == ["1", "3", "4", "5"]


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


async def test_menos_de_4_candidatos_ainda_pede_os_motivos() -> None:
    candidatos = sugestoes.deduplicar_cores(produtos_do_piloto())[:2]
    ids = [p.goods_id for p in candidatos]
    escolhedor = EscolhedorFalso([{"goodsId": i, "motivo": f"m {i}"} for i in ids])
    escolhidas = await sugestoes.escolher(escolhedor, BaixadorFalso(), "s", "p", "", [], candidatos)
    assert [e.motivo for e in escolhidas] == [f"m {i}" for i in ids]
    assert len(escolhedor.chamadas) == 1


async def test_escolha_que_falha_cai_nos_4_mais_baratos_sem_motivo() -> None:
    class Quebrado(EscolhedorFalso):
        async def responder_com_imagens(
            self, system: str, pedido: str, imagens: list[Imagem], esquema: dict[str, object]
        ) -> str:
            raise RuntimeError("modelo indisponível")

    candidatos = sugestoes.deduplicar_cores(produtos_do_piloto())
    for resposta_ruim in (Quebrado(), EscolhedorQueNaoSegueOEsquema()):
        escolhidas = await sugestoes.escolher(
            resposta_ruim, BaixadorFalso(), "s", "p", "", [], candidatos
        )
        baratos = sorted(candidatos, key=lambda p: p.preco)[:4]
        assert [e.produto for e in escolhidas] == baratos
        assert all(e.motivo == "" for e in escolhidas)


async def test_lista_para_o_claude_mostra_a_nota_e_1001_como_1000_mais() -> None:
    base = itens_do_piloto()[0]
    sem_nota = sugestoes.ler_item(
        {k: v for k, v in base.items() if k not in ("ratingValue", "ratingCount")}
        | {"goodsId": "9"}
    )
    candidatos = [produto_do_piloto("575008614"), produto_do_piloto("189432300"), sem_nota]
    escolhedor = EscolhedorFalso([])
    await sugestoes.escolher(escolhedor, BaixadorFalso(), "s", "p", "", [], candidatos)
    linhas = escolhedor.chamadas[0][1].splitlines()
    assert any("goodsId 575008614:" in li and "nota 4.82 (131 avaliações)" in li for li in linhas)
    assert any("goodsId 189432300:" in li and "nota 4.75 (1000+ avaliações)" in li for li in linhas)
    (linha_sem_nota,) = [li for li in linhas if "goodsId 9:" in li]
    assert "nota" not in linha_sem_nota


async def test_lista_para_o_claude_com_uma_avaliacao_ou_sem_contagem() -> None:
    base = itens_do_piloto()[0]
    uma = sugestoes.ler_item(base | {"goodsId": "1", "ratingValue": 5, "ratingCount": 1})
    sem_contagem = sugestoes.ler_item(
        {k: v for k, v in base.items() if k != "ratingCount"}
        | {"goodsId": "2", "ratingValue": "4.5"}
    )
    escolhedor = EscolhedorFalso([])
    await sugestoes.escolher(escolhedor, BaixadorFalso(), "s", "p", "", [], [uma, sem_contagem])
    linhas = escolhedor.chamadas[0][1].splitlines()
    assert any(
        li.startswith("1. goodsId 1:") and li.endswith("nota 5 (1 avaliação)") for li in linhas
    )
    assert any(li.startswith("2. goodsId 2:") and li.endswith("nota 4.5") for li in linhas)


async def test_lista_para_o_claude_mostra_o_caimento_e_pede_preferir_bem_avaliadas() -> None:
    candidatos = [produto_do_piloto("565270180"), produto_do_piloto("583623015")]
    escolhedor = EscolhedorFalso([])
    await sugestoes.escolher(escolhedor, BaixadorFalso(), "s", "p", "", [], candidatos)
    pedido = escolhedor.chamadas[0][1]
    linhas = pedido.splitlines()
    (pequeno,) = [li for li in linhas if "goodsId 565270180:" in li]
    assert "veste pequeno, vale pegar um número acima" in pequeno
    (poucas_avaliacoes,) = [li for li in linhas if "goodsId 583623015:" in li]
    assert "veste" not in poucas_avaliacoes
    assert "bem avaliadas" in pedido and "caimento" in pedido


class EscolhedorQueNaoSegueOEsquema(EscolhedorFalso):
    async def responder_com_imagens(
        self, system: str, pedido: str, imagens: list[Imagem], esquema: dict[str, object]
    ) -> str:
        return "não é json"


class BaixadorComFalhas(BaixadorFalso):
    """A 2a miniatura dá 404, a 3a vem num tipo que o Claude não aceita."""

    async def baixar(self, url: str) -> Imagem:
        self.urls.append(url)
        if len(self.urls) == 2:
            raise RuntimeError("404")
        if len(self.urls) == 3:
            return Imagem("image/avif", b"x")
        return Imagem("image/jpeg", url.encode())


async def test_miniatura_que_falha_tira_o_candidato_e_nao_vai_vazia() -> None:
    candidatos = sugestoes.deduplicar_cores(produtos_do_piloto())
    sem_imagem = sugestoes.ler_item(
        itens_do_piloto()[0] | {"goodsId": "9", "image": "", "images": []}
    )
    escolhedor = EscolhedorFalso([])
    baixador = BaixadorComFalhas()
    escolhidas = await sugestoes.escolher(
        escolhedor, baixador, "s", "p", "", [], [*candidatos, sem_imagem]
    )
    _, pedido, imagens = escolhedor.chamadas[0]
    assert len(imagens) == len(candidatos) - 2
    assert all(i.dados and i.media_type == "image/jpeg" for i in imagens)
    assert candidatos[1].goods_id not in pedido and candidatos[2].goods_id not in pedido
    assert "goodsId 9" not in pedido
    # A miniatura já baixada vai para o Moodboard, sem baixar de novo.
    assert all(e.miniatura is not None and e.miniatura.dados for e in escolhidas)
    assert len(baixador.urls) == len(candidatos)


async def test_jpg_vira_jpeg() -> None:
    class Jpg(BaixadorFalso):
        async def baixar(self, url: str) -> Imagem:
            return Imagem("image/jpg", b"x")

    escolhedor = EscolhedorFalso([])
    await sugestoes.escolher(escolhedor, Jpg(), "s", "p", "", [], produtos_do_piloto()[:1])
    assert escolhedor.chamadas[0][2][0].media_type == "image/jpeg"


def test_filtro_antes_do_dedup_salva_a_outra_cor() -> None:
    base = itens_do_piloto()[0]
    barata_esgotada = sugestoes.ler_item(
        base | {"goodsId": "1", "priceText": "R$10,00", "soldOut": True}
    )
    cara_ok = sugestoes.ler_item(base | {"goodsId": "2", "priceText": "R$20,00"})
    barata_sem_m = sugestoes.ler_item(
        base
        | {
            "goodsId": "3",
            "productRelationId": "r",
            "priceText": "R$10,00",
            "sizeAttrs": [{"value": "G"}],
        }
    )
    cara_com_m = sugestoes.ler_item(
        base
        | {
            "goodsId": "4",
            "productRelationId": "r",
            "priceText": "R$20,00",
            "sizeAttrs": [{"value": "M"}],
        }
    )
    restantes = sugestoes.candidatos(
        [barata_esgotada, cara_ok, barata_sem_m, cara_com_m], "M", None
    )
    assert [p.goods_id for p in restantes] == ["2", "4"]


def test_tamanho_normalizado_dos_dois_lados() -> None:
    item = sugestoes.ler_item(itens_do_piloto()[0] | {"sizeAttrs": [{"value": " m "}]})
    assert item.tamanhos == {"M"}
    assert sugestoes.normalizar_tamanho(" m ") == "M"
    assert sugestoes.filtrar([item], sugestoes.normalizar_tamanho("m"), None) == [item]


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
    banco.registrar_custo(date(2026, 12, 11), "claude", "raio_x", Decimal("1"))
    custo = banco.custo_do_dia(dia)
    assert custo.total == Decimal("0.04")
    assert custo.buscas == 1 and custo.chamadas_ao_claude == 1


def test_texto_avisa_o_caimento_antes_do_link_so_com_avaliacoes_suficientes() -> None:
    pequeno = produto_do_piloto("565270180")  # 25% pequeno, 71 avaliações
    poucas = produto_do_piloto("583623015")  # 20% pequeno, 5 avaliações
    texto = sugestoes.escrever(
        [sugestoes.Escolha(pequeno, "Linda"), sugestoes.Escolha(poucas, "")], "M"
    )
    primeira, segunda = texto.split("\n\n")
    assert primeira.splitlines()[-3:] == [
        "confirma o tamanho M no link",
        "veste pequeno, vale pegar um número acima",
        pequeno.url,
    ]
    assert "veste" not in segunda


def test_texto_avisa_quando_veste_grande() -> None:
    base = itens_do_piloto()[0]
    grande = sugestoes.ler_item(
        base | {"percentOverallFit": {"true_size": "70%", "large": "28%", "small": "2%"}}
    )
    texto = sugestoes.escrever([sugestoes.Escolha(grande, "")], None)
    assert texto.splitlines()[-2:] == ["veste grande, vale pegar um número abaixo", grande.url]


def test_aviso_de_caimento_nos_limites() -> None:
    def caimento(pequeno: str, grande: str, avaliacoes: int) -> Produto:
        return replace(
            produto_do_piloto("575008614"),
            veste_pequeno=Decimal(pequeno),
            veste_grande=Decimal(grande),
            avaliacoes=avaliacoes,
        )

    assert caimento("20", "1", 20).aviso_de_caimento() == (
        "veste pequeno, vale pegar um número acima"
    )
    assert caimento("1", "20", 20).aviso_de_caimento() == (
        "veste grande, vale pegar um número abaixo"
    )
    assert caimento("20", "1", 19).aviso_de_caimento() is None
    assert caimento("19.9", "19.9", 1001).aviso_de_caimento() is None
