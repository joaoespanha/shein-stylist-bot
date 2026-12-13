"""Envio semanal: o Moodboard de sexta, sem ela pedir, com a fixture do piloto e sem crédito."""

import asyncio
import sqlite3
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from conftest import (
    CHAT_LIBERADO,
    HOJE,
    OUTRO_CHAT_LIBERADO,
    CanalFalso,
    ModeloFalso,
    VitrineDaFixture,
    itens_do_piloto,
    novo_stylist,
)

from stylist_bot import envio_semanal, sugestoes
from stylist_bot.stylist import ModeloIndisponivel, Stylist
from stylist_bot.sugestoes import Produto

SEXTA = date(2026, 12, 11)
SEXTA_SEGUINTE = date(2026, 12, 18)


def termo(termo_de_busca: str = "vestido praia", abertura: str = "Sextou! Separei 4.") -> Any:
    return {
        "termo_de_busca": termo_de_busca,
        "tipo_de_peca": "vestido",
        "pedido": f"peças novas: {termo_de_busca}",
        "abertura": abertura,
    }


def com_categorias(
    caminho_banco: Path,
    modelo: ModeloFalso,
    *categorias: str,
    vitrine: VitrineDaFixture | None = None,
) -> Stylist:
    stylist = novo_stylist(caminho_banco, modelo, vitrine=vitrine or VitrineDaFixture())
    stylist.banco.definir_no_perfil_global(CHAT_LIBERADO, "tamanho habitual: vestido", "M")
    for categoria in categorias:
        stylist.banco.definir_resumo(CHAT_LIBERADO, categoria, f"gosta de {categoria}")
    return stylist


async def test_usuaria_com_categoria_recebe_moodboard_de_4_e_conta_uma_busca(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineDaFixture()
    stylist = com_categorias(caminho_banco, modelo, "praia", vitrine=vitrine)
    modelo.termos = [termo("vestido praia", "Sextou! Separei 4 de praia.")]
    canal = CanalFalso()

    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    assert vitrine.buscas == [("vestido praia", "M", None)]
    assert canal.avisos == ["Sextou! Separei 4 de praia."]
    ((_, texto),) = canal.moodboards
    assert texto.count("https://br.shein.com/") == 4
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 1
    # A chamada do termo viu o Resumo da Categoria.
    (chamada_do_termo, _escolha) = modelo.chamadas_com_imagens
    assert "gosta de praia" in chamada_do_termo.pedido


async def test_usuaria_sem_categorias_nao_recebe_nada(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineDaFixture()
    stylist = com_categorias(caminho_banco, modelo, vitrine=vitrine)
    canal = CanalFalso()

    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    assert canal.avisos == [] and canal.moodboards == []
    assert vitrine.buscas == [] and modelo.chamadas_com_imagens == []
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 0


async def test_com_as_8_buscas_do_dia_usadas_o_envio_da_semana_e_pulado(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineDaFixture()
    stylist = com_categorias(caminho_banco, modelo, "praia", vitrine=vitrine)
    for i in range(sugestoes.BUSCAS_POR_DIA):
        stylist.banco.registrar_busca(CHAT_LIBERADO, HOJE, f"busca {i}")
    canal = CanalFalso()

    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    assert canal.avisos == [] and canal.moodboards == []
    assert vitrine.buscas == [] and modelo.chamadas_com_imagens == []
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == sugestoes.BUSCAS_POR_DIA


def categoria_enviada(stylist: Stylist, canal: CanalFalso) -> str:
    moodboard = stylist.banco.moodboard(CHAT_LIBERADO, canal.ids_dos_moodboards[-1])
    assert moodboard is not None
    return moodboard.categoria


async def test_semanas_seguidas_usam_categorias_diferentes(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = com_categorias(caminho_banco, modelo, "praia", "trabalho")
    modelo.termos = [termo("vestido praia"), termo("vestido trabalho"), termo("saída de praia")]
    canal = CanalFalso()
    enviadas = []

    for semana in (SEXTA, SEXTA_SEGUINTE, date(2026, 12, 25)):
        await stylist.envio_semanal(CHAT_LIBERADO, canal, semana)
        enviadas.append(categoria_enviada(stylist, canal))

    assert enviadas == ["praia", "trabalho", "praia"]


async def test_categoria_nova_entra_no_envio_da_semana_seguinte(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = com_categorias(caminho_banco, modelo, "praia")
    modelo.termos = [termo("vestido praia"), termo("vestido festa")]
    canal = CanalFalso()
    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)
    stylist.banco.definir_resumo(CHAT_LIBERADO, "festa", "gosta de festa")

    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA_SEGUINTE)

    assert categoria_enviada(stylist, canal) == "festa"


async def test_a_mesma_semana_so_e_enviada_uma_vez(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineDaFixture()
    stylist = com_categorias(caminho_banco, modelo, "praia", vitrine=vitrine)
    modelo.termos = [termo(), termo()]
    canal = CanalFalso()
    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    # O bot reiniciou dentro da janela de sexta.
    reiniciado = novo_stylist(caminho_banco, modelo, vitrine=vitrine)
    await reiniciado.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    assert len(canal.moodboards) == 1 and len(vitrine.buscas) == 1


@pytest.mark.parametrize(
    "falha", [ModeloIndisponivel("fora do ar"), termo("  ")], ids=["modelo fora", "termo vazio"]
)
async def test_proposta_que_falha_nao_gasta_busca_e_a_categoria_fica_para_a_proxima(
    caminho_banco: Path, modelo: ModeloFalso, falha: Any
) -> None:
    vitrine = VitrineDaFixture()
    stylist = com_categorias(caminho_banco, modelo, "praia", "trabalho", vitrine=vitrine)
    modelo.termos = [falha, termo("vestido praia")]
    canal = CanalFalso()

    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)
    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    assert canal.moodboards == [] and vitrine.buscas == []
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 0
    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA_SEGUINTE)
    assert categoria_enviada(stylist, canal) == "praia"


class VitrineQueFalha(VitrineDaFixture):
    async def buscar(
        self, termo: str, tamanho: str | None, preco_maximo: Decimal | None
    ) -> list[Produto]:
        self.buscas.append((termo, tamanho, preco_maximo))
        raise httpx.ConnectError("Apify fora do ar")


async def test_busca_que_falha_depois_de_contada_nao_tenta_de_novo_na_semana(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineQueFalha()
    stylist = com_categorias(caminho_banco, modelo, "praia", vitrine=vitrine)
    modelo.termos = [termo(), termo()]
    canal = CanalFalso()

    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)
    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    assert len(vitrine.buscas) == 1
    assert canal.avisos == [] and canal.moodboards == []
    assert stylist.banco.buscas_no_dia(CHAT_LIBERADO, HOJE) == 1


async def test_busca_sem_nada_no_tamanho_nao_manda_nem_a_abertura(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = com_categorias(caminho_banco, modelo, "praia", vitrine=VitrineDaFixture(itens=[]))
    modelo.termos = [termo()]
    canal = CanalFalso()

    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    assert canal.avisos == [] and canal.moodboards == []
    assert stylist.banco.ultimas_mensagens(CHAT_LIBERADO, 5) == []


async def test_pecas_ja_sugeridas_a_ela_nao_voltam_no_envio_semanal(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = com_categorias(caminho_banco, modelo, "praia")
    modelo.termos = [termo(), termo()]
    canal = CanalFalso()
    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA_SEGUINTE)

    primeiro, segundo = (
        stylist.banco.moodboard(CHAT_LIBERADO, id_) for id_ in canal.ids_dos_moodboards
    )
    assert primeiro is not None and segundo is not None
    assert len(segundo.sugestoes) == 4
    ja_vistas = {s.goods_id for s in primeiro.sugestoes}
    assert not ja_vistas & {s.goods_id for s in segundo.sugestoes}


async def test_amei_no_moodboard_semanal_vira_sinal_forte_e_referencia(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = com_categorias(caminho_banco, modelo, "praia")
    modelo.termos = [termo()]
    canal = CanalFalso()
    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    toque = await stylist.reagir(CHAT_LIBERADO, canal.ids_dos_moodboards[0], 1, "amei")

    assert toque is not None
    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert sinal.forca == "forte" and sinal.categoria == "praia"
    visao = stylist.banco.categoria(CHAT_LIBERADO, "praia")
    assert visao is not None and len(visao.referencias) == 1


async def test_envio_semanal_entra_na_conversa_para_ela_comentar_depois(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = com_categorias(caminho_banco, modelo, "praia")
    modelo.termos = [termo(abertura="Sextou! Separei 4 de praia.")]
    canal = CanalFalso()
    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    await stylist.responder(CHAT_LIBERADO, "amei a 2!", canal)

    # A conversa abre com a Usuária e não tem duas seguidas da stylist.
    marcador, envio, pergunta = modelo.chamadas[-1].mensagens
    assert marcador["role"] == "user" and "Envio semanal" in marcador["content"]
    assert "praia" in marcador["content"]
    assert envio["role"] == "assistant"
    assert envio["content"].startswith("Sextou! Separei 4 de praia.")
    assert envio["content"].count("https://br.shein.com/") == 4
    assert pergunta == {"role": "user", "content": "amei a 2!"}


async def test_abertura_vazia_ou_so_emoji_vira_a_abertura_padrao(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = com_categorias(caminho_banco, modelo, "praia")
    modelo.termos = [termo(abertura=" ✨🔥 ")]
    canal = CanalFalso()

    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    assert canal.avisos == [envio_semanal.ABERTURA_PADRAO.format(categoria="praia")]


BRT = ZoneInfo("America/Sao_Paulo")


@pytest.mark.parametrize(
    ("agora", "devida"),
    [
        (datetime(2026, 12, 11, 18, 59, tzinfo=BRT), None),
        (datetime(2026, 12, 11, 19, 0, tzinfo=BRT), SEXTA),
        (datetime(2026, 12, 11, 21, 59, tzinfo=BRT), SEXTA),
        (datetime(2026, 12, 11, 22, 0, tzinfo=BRT), None),
        (datetime(2026, 12, 12, 19, 30, tzinfo=BRT), None),
        (datetime(2026, 12, 10, 20, 0, tzinfo=BRT), None),
        # 23h UTC de sexta são 20h em Brasília.
        (datetime(2026, 12, 11, 23, 0, tzinfo=UTC), SEXTA),
        # 20h UTC de sexta são 17h em Brasília: ainda não.
        (datetime(2026, 12, 11, 20, 0, tzinfo=UTC), None),
    ],
)
def test_o_envio_e_devido_na_sexta_das_19h_as_22h_em_brasilia(
    agora: datetime, devida: date | None
) -> None:
    assert envio_semanal.semana_devida(agora) == devida


@pytest.mark.parametrize(
    ("agora", "proxima"),
    [
        (datetime(2026, 12, 11, 18, 0, tzinfo=BRT), datetime(2026, 12, 11, 19, 0, tzinfo=BRT)),
        (datetime(2026, 12, 11, 19, 0, tzinfo=BRT), datetime(2026, 12, 18, 19, 0, tzinfo=BRT)),
        (datetime(2026, 12, 12, 9, 0, tzinfo=BRT), datetime(2026, 12, 18, 19, 0, tzinfo=BRT)),
        (datetime(2026, 12, 7, 0, 0, tzinfo=BRT), datetime(2026, 12, 11, 19, 0, tzinfo=BRT)),
    ],
)
def test_a_proxima_sexta_as_19h_vem_sempre_depois_de_agora(
    agora: datetime, proxima: datetime
) -> None:
    assert envio_semanal.proxima_sexta(agora) == proxima


async def test_o_envio_da_semana_passa_por_todas_as_usuarias_mesmo_se_uma_falha(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = com_categorias(caminho_banco, modelo, "praia")
    stylist.banco.definir_resumo(OUTRO_CHAT_LIBERADO, "trabalho", "gosta de alfaiataria")
    modelo.termos = [termo()]
    canal = CanalFalso()

    def canal_de(chat_id: int) -> CanalFalso:
        # Falha fora da Busca (que tem o próprio tratamento): o laço é que segura o erro.
        if chat_id == CHAT_LIBERADO:
            raise RuntimeError("chat sumiu do Telegram")
        return canal

    await stylist.envio_semanal_de_todas(canal_de, SEXTA)

    assert len(canal.moodboards) == 1
    assert stylist.banco.buscas_no_dia(OUTRO_CHAT_LIBERADO, HOJE) == 1


class Tempo:
    """Relógio falso: `dormir` avança o relógio e para o laço depois de `limite`."""

    def __init__(self, agora: datetime, limite: datetime) -> None:
        self.agora = agora
        self.limite = limite
        self.sonos: list[float] = []

    def relogio(self) -> datetime:
        return self.agora

    async def dormir(self, segundos: float) -> None:
        self.sonos.append(segundos)
        self.agora += timedelta(seconds=segundos)
        if self.agora >= self.limite:
            raise asyncio.CancelledError


async def rodar_ate(inicio: datetime, limite: datetime) -> tuple[list[date], Tempo]:
    tempo = Tempo(inicio, limite)
    semanas: list[date] = []

    async def enviar_semana(semana: date) -> None:
        semanas.append(semana)

    with pytest.raises(asyncio.CancelledError):
        await envio_semanal.rodar(tempo.relogio, tempo.dormir, enviar_semana)
    return semanas, tempo


async def test_agendador_dispara_uma_vez_por_sexta_as_19h() -> None:
    semanas, tempo = await rodar_ate(
        datetime(2026, 12, 10, 12, 0, tzinfo=BRT), datetime(2026, 12, 19, 12, 0, tzinfo=BRT)
    )

    assert semanas == [SEXTA, SEXTA_SEGUINTE]
    # Dorme em pedaços: um relógio que pula não atrasa o envio em dias.
    assert max(tempo.sonos) <= envio_semanal.MAIOR_SONO


async def test_agendador_que_volta_na_janela_de_sexta_manda_na_hora() -> None:
    semanas, _ = await rodar_ate(
        datetime(2026, 12, 11, 20, 30, tzinfo=BRT), datetime(2026, 12, 11, 20, 31, tzinfo=BRT)
    )

    assert semanas == [SEXTA]


async def test_agendador_que_volta_depois_das_22h_pula_a_semana() -> None:
    semanas, _ = await rodar_ate(
        datetime(2026, 12, 11, 22, 30, tzinfo=BRT), datetime(2026, 12, 18, 18, 59, tzinfo=BRT)
    )

    assert semanas == []


async def test_erro_no_envio_nao_derruba_o_agendador() -> None:
    tempo = Tempo(
        datetime(2026, 12, 11, 18, 0, tzinfo=BRT), datetime(2026, 12, 19, 12, 0, tzinfo=BRT)
    )
    semanas: list[date] = []

    async def enviar_semana(semana: date) -> None:
        semanas.append(semana)
        raise RuntimeError("banco travou")

    with pytest.raises(asyncio.CancelledError):
        await envio_semanal.rodar(tempo.relogio, tempo.dormir, enviar_semana)

    assert semanas == [SEXTA, SEXTA_SEGUINTE]


def so_outras_cores(itens: list[dict[str, Any]], vistos: set[str]) -> list[dict[str, Any]]:
    """Os itens da fixture, mas os já vistos voltam como outra cor: goodsId novo, mesma relação."""
    return [
        item | {"goodsId": f"{item['goodsId']}9"} if str(item["goodsId"]) in vistos else item
        for item in itens
    ]


async def test_outra_cor_de_peca_ja_sugerida_nao_volta_mesmo_sem_a_cor_antiga_na_busca(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineDaFixture()
    stylist = com_categorias(caminho_banco, modelo, "praia", vitrine=vitrine)
    modelo.termos = [termo(), termo()]
    canal = CanalFalso()
    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)
    primeiro = stylist.banco.moodboard(CHAT_LIBERADO, canal.ids_dos_moodboards[0])
    assert primeiro is not None
    vistos = {s.goods_id for s in primeiro.sugestoes}
    relacoes_vistas = {
        i["productRelationId"] for i in itens_do_piloto() if str(i["goodsId"]) in vistos
    }
    vitrine.itens = so_outras_cores(itens_do_piloto(), vistos)
    relacao_de = {str(i["goodsId"]): i["productRelationId"] for i in vitrine.itens}

    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA_SEGUINTE)

    segundo = stylist.banco.moodboard(CHAT_LIBERADO, canal.ids_dos_moodboards[1])
    assert segundo is not None and segundo.sugestoes
    assert not {relacao_de[s.goods_id] for s in segundo.sugestoes} & relacoes_vistas


async def test_banco_de_antes_da_relacao_abre_e_segue_sem_repetir_pelo_goods_id(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    ja_visto = str(itens_do_piloto()[0]["goodsId"])
    antigo = sqlite3.connect(caminho_banco)
    antigo.executescript(
        """CREATE TABLE moodboards (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
        categoria TEXT NOT NULL, criado_em TEXT NOT NULL DEFAULT (datetime('now')));
        CREATE TABLE sugestoes_do_moodboard (moodboard_id INTEGER NOT NULL, numero INTEGER NOT NULL,
        goods_id TEXT NOT NULL, titulo TEXT NOT NULL, preco TEXT NOT NULL, url TEXT NOT NULL,
        media_type TEXT, miniatura BLOB, reacao TEXT, referencia_id INTEGER,
        PRIMARY KEY (moodboard_id, numero));"""
    )
    antigo.execute(f"INSERT INTO moodboards (chat_id, categoria) VALUES ({CHAT_LIBERADO}, 'praia')")
    antigo.execute(
        "INSERT INTO sugestoes_do_moodboard (moodboard_id, numero, goods_id, titulo, preco, url) "
        "VALUES (1, 1, ?, 'vestido', '99.90', 'https://br.shein.com/x')",
        (ja_visto,),
    )
    antigo.commit()
    antigo.close()
    stylist = com_categorias(caminho_banco, modelo, "praia")
    modelo.termos = [termo()]
    modelo.escolhas = [[ja_visto]]
    canal = CanalFalso()

    await stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA)

    novo = stylist.banco.moodboard(CHAT_LIBERADO, canal.ids_dos_moodboards[0])
    assert novo is not None and len(novo.sugestoes) == 4
    assert ja_visto not in {s.goods_id for s in novo.sugestoes}


async def test_envio_semanal_espera_a_conversa_em_andamento_no_chat(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    vitrine = VitrineDaFixture()
    stylist = com_categorias(caminho_banco, modelo, "praia", vitrine=vitrine)
    modelo.termos = [termo()]
    canal = CanalFalso()

    trava = stylist._travas[CHAT_LIBERADO]
    await trava.acquire()  # uma conversa, Raio-X ou Reação em andamento
    envio = asyncio.create_task(stylist.envio_semanal(CHAT_LIBERADO, canal, SEXTA))
    for _ in range(20):
        await asyncio.sleep(0)

    assert not envio.done()
    assert vitrine.buscas == [] and canal.avisos == [] and modelo.chamadas_com_imagens == []
    trava.release()
    assert await envio == envio_semanal.ENVIADO
    assert len(canal.moodboards) == 1
