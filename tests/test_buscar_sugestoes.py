"""A ferramenta buscar_sugestoes no laço da conversa, com a fixture do piloto e sem crédito."""

import io
from decimal import Decimal
from pathlib import Path

from conftest import (
    CHAT_LIBERADO,
    HOJE,
    CanalFalso,
    ModeloFalso,
    VitrineDaFixture,
    chamar,
    itens_do_piloto,
    novo_stylist,
)
from PIL import Image

from stylist_bot import sugestoes
from stylist_bot.imagem import Imagem
from stylist_bot.stylist import LIMITE_DE_FERRAMENTAS_POR_MENSAGEM

PEDIDO = {
    "categoria": "casamento de dia",
    "tipo_de_peca": "vestido",
    "pedido": "vestido pra casamento de dia, até 150",
    "termo_de_busca": "vestido midi floral",
    "preco_maximo": 150,
}


def preparar(caminho_banco: Path, modelo: ModeloFalso, vitrine: VitrineDaFixture | None = None):  # type: ignore[no-untyped-def]
    stylist = novo_stylist(caminho_banco, modelo, vitrine=vitrine or VitrineDaFixture())
    stylist.banco.definir_no_perfil_global(CHAT_LIBERADO, "tamanho habitual: vestido", "M")
    return stylist


async def test_pedido_vira_moodboard_2x2_com_precos_e_links(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineDaFixture()
    stylist = preparar(caminho_banco, modelo, vitrine)
    stylist.banco.guardar_referencia(
        CHAT_LIBERADO, "casamento de dia", "floral leve", Imagem("image/png", b"ref")
    )
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    modelo.respostas = ["Separei 4, olha!"]
    canal = CanalFalso()

    resposta = await stylist.responder(CHAT_LIBERADO, "quero um vestido pra casamento", canal)

    assert resposta == "Separei 4, olha!"
    assert vitrine.buscas == [("vestido midi floral", "M", Decimal("150"))]
    assert canal.avisos == [sugestoes.AVISO_GARIMPANDO]
    ((moodboard, texto),) = canal.moodboards
    assert Image.open(io.BytesIO(moodboard.dados)).size == (810, 1104)
    assert texto.count("https://br.shein.com/") == 4 and texto.count("R$ ") == 4
    # Sem lista de tamanhos no piloto: todas pedem para confirmar (ADR 0002).
    assert texto.count("confirma o tamanho M no link") == 4
    # A escolha viu a Referência da Categoria primeiro.
    (escolha,) = modelo.chamadas_com_imagens
    assert escolha.prints[0] == Imagem("image/png", b"ref")
    resultado = modelo.chamadas[-1].passos[0].resultados[0].resultado
    assert not resultado.erro and "já recebeu o Moodboard" in resultado.texto


async def test_nenhuma_sugestao_acima_do_orcamento(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = preparar(caminho_banco, modelo)
    modelo.turnos = [chamar("buscar_sugestoes", **(PEDIDO | {"preco_maximo": 100}))]
    canal = CanalFalso()
    await stylist.responder(CHAT_LIBERADO, "até 100", canal)
    _, texto = canal.moodboards[0]
    precos = [
        Decimal(linha.split("R$ ")[1].replace(",", "."))
        for linha in texto.splitlines()
        if "R$ " in linha
    ]
    assert precos and all(p <= 100 for p in precos)


async def test_so_uma_cor_por_produto_vai_para_a_escolha(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = preparar(caminho_banco, modelo)
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    await stylist.responder(CHAT_LIBERADO, "vestido", CanalFalso())
    pedido = modelo.chamadas_com_imagens[0].pedido
    relacao_por_id = {i["goodsId"]: i["productRelationId"] for i in itens_do_piloto()}
    relacoes = [relacao_por_id[g] for g in relacao_por_id if f"goodsId {g}:" in pedido]
    # 14 produtos na fixture; o corte pela Nota tira um (556998058).
    assert len(relacoes) == len(set(relacoes)) == 13


async def test_nota_baixa_nao_chega_a_escolha_e_caimento_vai_no_texto(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = preparar(caminho_banco, modelo)
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    modelo.escolhas = [["565270180"]]
    canal = CanalFalso()
    await stylist.responder(CHAT_LIBERADO, "vestido", canal)
    pedido = modelo.chamadas_com_imagens[0].pedido
    assert "goodsId 556998058:" not in pedido  # 4.12 com 207 avaliações
    assert "goodsId 578518573:" in pedido  # 4.4 com só 5 avaliações
    _, texto = canal.moodboards[0]
    assert texto.split("\n\n")[0].splitlines()[-2] == "veste pequeno, vale pegar um número acima"


async def test_lista_das_sugestoes_entra_no_historico(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = preparar(caminho_banco, modelo)
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    modelo.respostas = ["Olha essas!"]
    canal = CanalFalso()
    await stylist.responder(CHAT_LIBERADO, "quero vestido", canal)
    historico = stylist.banco.ultimas_mensagens(CHAT_LIBERADO, 10)
    assert historico[1] == ("assistant", canal.moodboards[0][1])
    assert historico[-1] == ("assistant", "Olha essas!")


async def test_busca_conta_antes_do_aviso(caminho_banco: Path, modelo: ModeloFalso) -> None:
    stylist = preparar(caminho_banco, modelo)
    contagens: list[int] = []

    class CanalQueConta(CanalFalso):
        async def avisar(self, texto: str) -> None:
            contagens.append(stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE))

    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    await stylist.responder(CHAT_LIBERADO, "vestido", CanalQueConta())
    assert contagens == [1]


async def test_tamanho_habitual_minusculo_vai_normalizado(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineDaFixture()
    stylist = preparar(caminho_banco, modelo, vitrine)
    stylist.banco.definir_no_perfil_global(CHAT_LIBERADO, "tamanho habitual: vestido", " m")
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    await stylist.responder(CHAT_LIBERADO, "vestido", CanalFalso())
    assert vitrine.buscas[0][1] == "M"


async def test_sem_tamanho_habitual_busca_sem_filtro_e_pede_confirmar(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineDaFixture()
    stylist = novo_stylist(caminho_banco, modelo, vitrine=vitrine)
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    canal = CanalFalso()
    await stylist.responder(CHAT_LIBERADO, "vestido", canal)
    assert vitrine.buscas[0][1] is None
    assert canal.moodboards[0][1].count("confirma o tamanho no link") == 4


async def test_nona_busca_do_dia_e_recusada_sem_chamar_o_scraper(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineDaFixture()
    stylist = preparar(caminho_banco, modelo, vitrine)
    for _ in range(sugestoes.BUSCAS_POR_DIA):
        stylist.banco.registrar_busca(CHAT_LIBERADO, HOJE, "vestido")
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    modelo.respostas = ["Hoje já deu, amanhã tem mais!"]
    canal = CanalFalso()
    resposta = await stylist.responder(CHAT_LIBERADO, "mais um", canal)
    assert resposta == "Hoje já deu, amanhã tem mais!"
    assert vitrine.buscas == [] and canal.avisos == [] and canal.moodboards == []
    resultado = modelo.chamadas[-1].passos[0].resultados[0].resultado
    assert resultado.texto == sugestoes.INSTRUCAO_LIMITE


async def test_busca_conta_no_dia(caminho_banco: Path, modelo: ModeloFalso) -> None:
    stylist = preparar(caminho_banco, modelo)
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    await stylist.responder(CHAT_LIBERADO, "vestido", CanalFalso())
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 1


async def test_busca_sem_resultado_nao_manda_moodboard(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = preparar(caminho_banco, modelo, VitrineDaFixture([]))
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    canal = CanalFalso()
    await stylist.responder(CHAT_LIBERADO, "vestido", canal)
    assert canal.moodboards == []
    resultado = modelo.chamadas[-1].passos[0].resultados[0].resultado
    assert "Nada" in resultado.texto


async def test_limite_de_5_chamadas_vale_com_a_busca(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineDaFixture(itens_do_piloto())
    stylist = preparar(caminho_banco, modelo, vitrine)
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO) for _ in range(7)]
    await stylist.responder(CHAT_LIBERADO, "vestido", CanalFalso())
    assert len(vitrine.buscas) == LIMITE_DE_FERRAMENTAS_POR_MENSAGEM
    assert modelo.chamadas[-1].pode_chamar is False


async def test_sem_vitrine_nao_declara_a_ferramenta(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = novo_stylist(caminho_banco, modelo)
    stylist.vitrine = None
    await stylist.responder(CHAT_LIBERADO, "oi")
    assert "buscar_sugestoes" not in [f.nome for f in modelo.chamadas[0].ferramentas]


async def test_sem_canal_a_ferramenta_nao_e_oferecida(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = preparar(caminho_banco, modelo)
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    await stylist.responder(CHAT_LIBERADO, "vestido")
    assert "buscar_sugestoes" not in [f.nome for f in modelo.chamadas[0].ferramentas]
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 0


async def test_busca_que_falha_conta_no_dia(caminho_banco: Path, modelo: ModeloFalso) -> None:
    class VitrineQuebrada(VitrineDaFixture):
        async def buscar(
            self, termo: str, tamanho: str | None, preco_maximo: Decimal | None
        ) -> list[sugestoes.Produto]:
            raise RuntimeError("Apify fora")

    stylist = preparar(caminho_banco, modelo, VitrineQuebrada())
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    await stylist.responder(CHAT_LIBERADO, "vestido", CanalFalso())
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 1
    assert modelo.chamadas[-1].passos[0].resultados[0].resultado.erro


async def test_busca_dentro_da_conversa_nao_trava(caminho_banco: Path, modelo: ModeloFalso) -> None:
    import asyncio

    stylist = preparar(caminho_banco, modelo)
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    canal = CanalFalso()
    resposta = await asyncio.wait_for(stylist.responder(CHAT_LIBERADO, "vestido", canal), 5)
    assert resposta and canal.moodboards
    # A próxima mensagem do mesmo chat também passa: a trava foi solta.
    assert await asyncio.wait_for(stylist.responder(CHAT_LIBERADO, "e aí?", canal), 5)


async def test_resposta_vazia_depois_da_busca(caminho_banco: Path, modelo: ModeloFalso) -> None:
    stylist = preparar(caminho_banco, modelo)
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    modelo.respostas = ["", "Olha essas!"]
    canal = CanalFalso()
    resposta = await stylist.responder(CHAT_LIBERADO, "vestido", canal)
    assert resposta == "Olha essas!"
    historico = stylist.banco.ultimas_mensagens(CHAT_LIBERADO, 10)
    assert historico == [
        ("user", "vestido"),
        ("assistant", canal.moodboards[0][1]),
        ("assistant", "Olha essas!"),
    ]


async def test_tipo_de_peca_no_plural_acha_o_tamanho(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    from stylist_bot.perfil import chave_do_tamanho_habitual

    vitrine = VitrineDaFixture()
    stylist = novo_stylist(caminho_banco, modelo, vitrine=vitrine)
    stylist.banco.definir_no_perfil_global(CHAT_LIBERADO, chave_do_tamanho_habitual("calça"), "40")
    modelo.turnos = [chamar("buscar_sugestoes", **(PEDIDO | {"tipo_de_peca": "Calças"}))]
    await stylist.responder(CHAT_LIBERADO, "calça", CanalFalso())
    assert vitrine.buscas[0][1] == "40"
