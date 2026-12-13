import itertools
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from stylist_bot import sugestoes
from stylist_bot.apify import ler_produto_do_link
from stylist_bot.banco import Banco, ProdutoLido
from stylist_bot.carrinho import Cotacao, Print
from stylist_bot.ferramentas import ChamadaDeFerramenta, Ferramenta, Passo, Turno
from stylist_bot.imagem import Imagem
from stylist_bot.links import Seguidor
from stylist_bot.stylist import Mensagem, Stylist
from stylist_bot.sugestoes import Produto

CHAT_LIBERADO = 111
OUTRO_CHAT_LIBERADO = 222
CHAT_ESTRANHO = 999
HOJE = date(2026, 12, 12)
PERSONA = "Você é a Fulana, stylist de teste. Fala com gírias de teste."


@dataclass
class Chamada:
    system: str
    mensagens: list[Mensagem]
    imagens: list[Imagem] = field(default_factory=list)
    ferramentas: list[Ferramenta] = field(default_factory=list)
    passos: list[Passo] = field(default_factory=list)
    pode_chamar: bool = True


_ids = itertools.count(1)


def chamar(ferramenta: str, texto: str = "", /, **argumentos: Any) -> Turno:
    """Um Turno roteirizado em que o modelo chama uma ferramenta."""
    id_ = f"chamada-{next(_ids)}"
    chamada = ChamadaDeFerramenta(id=id_, nome=ferramenta, argumentos=argumentos)
    return Turno(texto, [chamada])


@dataclass
class ChamadaComPrints:
    system: str
    pedido: str
    prints: list[Print]


@dataclass
class ModeloFalso:
    """Faz o papel do Claude: grava cada chamada e devolve respostas prontas.

    Na conversa, devolve primeiro os `turnos` roteirizados (ex.: `chamar("ver_categoria", ...)`)
    e depois, como texto final, as `respostas`. Fora da conversa (reescrita do Resumo), devolve
    os `resumos`."""

    respostas: list[str] = field(default_factory=list)
    turnos: list[Turno] = field(default_factory=list)
    chamadas: list[Chamada] = field(default_factory=list)
    resumos: list[str | Exception] = field(default_factory=list)
    """Respostas da reescrita do Resumo; uma Exception é levantada no lugar."""
    chamadas_sem_ferramentas: list[Chamada] = field(default_factory=list)
    leituras: list[dict[str, Any]] = field(default_factory=list)
    """O que o modelo "lê" nos prints, uma leitura por Raio-X."""
    chamadas_com_prints: list[ChamadaComPrints] = field(default_factory=list)
    escolhas: list[list[str]] = field(default_factory=list)
    """goodsIds que o modelo escolhe, uma lista por Busca (vazia = deixa completar)."""
    chamadas_com_imagens: list[ChamadaComPrints] = field(default_factory=list)
    coloracoes: list[dict[str, Any] | Exception] = field(default_factory=list)
    """O que o modelo "lê" em cada selfie; uma Exception é levantada no lugar."""
    termos: list[dict[str, Any] | Exception] = field(default_factory=list)
    """O que o modelo propõe para cada Envio semanal; uma Exception é levantada no lugar."""

    async def responder_com_imagens(
        self,
        system: str,
        pedido: str,
        imagens: list[Imagem],
        esquema: dict[str, object],
        uso: str = "escolha",
    ) -> str:
        self.chamadas_com_imagens.append(ChamadaComPrints(system, pedido, list(imagens)))
        if uso == "envio_semanal":
            resposta = self.termos.pop(0)
            if isinstance(resposta, Exception):
                raise resposta
            return json.dumps(resposta)
        if uso == "coloracao":
            resposta = self.coloracoes.pop(0)
            if isinstance(resposta, Exception):
                raise resposta
            return json.dumps(resposta)
        ids = self.escolhas.pop(0) if self.escolhas else []
        return json.dumps({"escolhas": [{"goodsId": i, "motivo": f"motivo {i}"} for i in ids]})

    async def responder_em_json(
        self, system: str, pedido: str, prints: list[Print], esquema: dict[str, object]
    ) -> str:
        self.chamadas_com_prints.append(ChamadaComPrints(system, pedido, list(prints)))
        return json.dumps(self.leituras.pop(0))

    async def conversar(
        self,
        system: str,
        mensagens: list[Mensagem],
        imagens: list[Imagem],
        ferramentas: list[Ferramenta],
        passos: list[Passo],
        pode_chamar: bool,
    ) -> Turno:
        copia = [dict(m) for m in mensagens]
        self.chamadas.append(
            Chamada(system, copia, list(imagens), list(ferramentas), list(passos), pode_chamar)  # type: ignore[arg-type]
        )
        if self.turnos:
            return self.turnos.pop(0)
        if self.respostas:
            return Turno(self.respostas.pop(0))
        return Turno(f"resposta {len(self.chamadas)}")

    async def responder(self, system: str, mensagens: list[Mensagem]) -> str:
        raise AssertionError("a conversa usa conversar; o Resumo usa reescrever_resumo")

    async def reescrever_resumo(self, system: str, pedido: str) -> str:
        self.chamadas_sem_ferramentas.append(Chamada(system, [{"role": "user", "content": pedido}]))
        if self.resumos:
            resposta = self.resumos.pop(0)
            if isinstance(resposta, Exception):
                raise resposta
            return resposta
        return f"resumo {len(self.chamadas_sem_ferramentas)}"


@dataclass
class CambioFalso:
    cotacao: Cotacao = field(
        default_factory=lambda: Cotacao(Decimal("5.00"), date(2026, 12, 11), reserva=False)
    )

    async def dolar(self) -> Cotacao:
        return self.cotacao


@pytest.fixture
def cambio() -> CambioFalso:
    return CambioFalso()


@pytest.fixture
def caminho_banco(tmp_path: Path) -> Path:
    return tmp_path / "stylist.db"


@pytest.fixture
def modelo() -> ModeloFalso:
    return ModeloFalso()


FIXTURE_DO_PILOTO = (
    Path(__file__).parent / "fixtures" / "scraper" / "busca-vestido-festa-midi-M-ate-150.json"
)


def itens_do_piloto() -> list[dict[str, Any]]:
    return list(json.loads(FIXTURE_DO_PILOTO.read_text()))


DETALHE_REAL = Path(__file__).parent / "fixtures" / "scraper" / "detalhe-22143644.json"
"""Resposta real do actor (13/12/2026, productDetail, região br) para um produto vivo."""


def item_do_detalhe() -> dict[str, Any]:
    [item] = json.loads(DETALHE_REAL.read_text())
    return dict(item)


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


@dataclass
class CanalFalso:
    """Faz o papel do chat do Telegram na Busca: guarda o aviso e cada Moodboard enviado."""

    avisos: list[str] = field(default_factory=list)
    moodboards: list[tuple[Imagem, str]] = field(default_factory=list)
    ids_dos_moodboards: list[int] = field(default_factory=list)
    """O id de cada Moodboard enviado, o que vai nos botões de Reação."""
    mensagens: list[list[int]] = field(default_factory=list)
    """Os ids das mensagens de cada Moodboard (foto e lista), para responder a ele."""
    _proxima_mensagem: int = 1000

    async def avisar(self, texto: str) -> None:
        self.avisos.append(texto)

    async def enviar_moodboard(
        self, moodboard: Imagem, texto: str, moodboard_id: int, pecas: int
    ) -> list[int]:
        self.moodboards.append((moodboard, texto))
        self.ids_dos_moodboards.append(moodboard_id)
        ids = [self._proxima_mensagem, self._proxima_mensagem + 1]
        self._proxima_mensagem += 2
        self.mensagens.append(ids)
        return ids


class CatalogoFalso:
    """Faz o papel do actor do Apify lendo um produto pelo id: o produto da execução real do
    productDetail e as linhas do piloto (#1)."""

    def __init__(self, itens: list[dict[str, Any]] | None = None) -> None:
        linhas = itens if itens is not None else [item_do_detalhe(), *itens_do_piloto()]
        self.itens = {str(item["goodsId"]): item for item in linhas}
        self.pedidos: list[str] = []

    async def detalhar(self, goods_id: str) -> ProdutoLido | None:
        self.pedidos.append(goods_id)
        item = self.itens.get(goods_id)
        return None if item is None else ler_produto_do_link(item)


class BaixadorFalso:
    def __init__(self) -> None:
        self.urls: list[str] = []

    async def baixar(self, url: str) -> Imagem:
        self.urls.append(url)
        return Imagem("image/jpeg", url.encode())


def novo_stylist(
    caminho_banco: Path,
    modelo: ModeloFalso,
    cambio: CambioFalso | None = None,
    vitrine: VitrineDaFixture | None = None,
    baixador: BaixadorFalso | None = None,
    catalogo: CatalogoFalso | None = None,
    seguidor: Seguidor | None = None,
) -> Stylist:
    """Um Stylist novo sobre o mesmo arquivo de banco simula um reinício do bot."""
    return Stylist(
        liberados={CHAT_LIBERADO, OUTRO_CHAT_LIBERADO},
        banco=Banco(caminho_banco),
        modelo=modelo,
        persona=PERSONA,
        cambio=cambio or CambioFalso(),
        vitrine=vitrine,
        baixador=baixador or BaixadorFalso(),
        hoje=lambda: HOJE,
        catalogo=catalogo,
        seguidor=seguidor,
    )


@pytest.fixture
def stylist(caminho_banco: Path, modelo: ModeloFalso, cambio: CambioFalso) -> Stylist:
    return novo_stylist(caminho_banco, modelo, cambio)
