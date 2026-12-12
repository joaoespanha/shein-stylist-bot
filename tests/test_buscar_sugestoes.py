"""A ferramenta buscar_sugestoes no laço da conversa, com a fixture do piloto e sem crédito."""

import io
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from conftest import (
    CHAT_LIBERADO,
    HOJE,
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


@dataclass
class CanalFalso:
    avisos: list[str] = field(default_factory=list)
    moodboards: list[tuple[Imagem, str]] = field(default_factory=list)

    async def avisar(self, texto: str) -> None:
        self.avisos.append(texto)

    async def enviar_moodboard(self, moodboard: Imagem, texto: str) -> None:
        self.moodboards.append((moodboard, texto))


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


async def test_nenhuma_sugestao_acima_do_orcamento_ou_repetida(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = preparar(caminho_banco, modelo)
    modelo.turnos = [chamar("buscar_sugestoes", **(PEDIDO | {"preco_maximo": 100}))]
    canal = CanalFalso()
    await stylist.responder(CHAT_LIBERADO, "até 100", canal)
    pedido = modelo.chamadas_com_imagens[0].pedido if modelo.chamadas_com_imagens else ""
    _, texto = canal.moodboards[0]
    precos = [
        Decimal(linha.split("R$ ")[1].replace(",", "."))
        for linha in texto.splitlines()
        if "R$ " in linha
    ]
    assert precos and all(p <= 100 for p in precos)
    assert pedido.count("z250313762227") == 0  # relação não vai, só o goodsId único
    ids = [linha for linha in pedido.splitlines() if "goodsId" in linha]
    assert len(ids) == len(set(ids))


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


async def test_sem_canal_a_busca_avisa_que_nao_tem_como_mandar(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = preparar(caminho_banco, modelo)
    modelo.turnos = [chamar("buscar_sugestoes", **PEDIDO)]
    await stylist.responder(CHAT_LIBERADO, "vestido")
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
