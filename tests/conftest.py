import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from stylist_bot.banco import Banco
from stylist_bot.carrinho import Cotacao, Print
from stylist_bot.stylist import Mensagem, Stylist

CHAT_LIBERADO = 111
OUTRO_CHAT_LIBERADO = 222
CHAT_ESTRANHO = 999
PERSONA = "Você é a Fulana, stylist de teste. Fala com gírias de teste."


@dataclass
class Chamada:
    system: str
    mensagens: list[Mensagem]


@dataclass
class ChamadaComPrints:
    system: str
    pedido: str
    prints: list[Print]


@dataclass
class ModeloFalso:
    """Faz o papel do Claude: grava cada chamada e devolve respostas prontas."""

    respostas: list[str] = field(default_factory=list)
    chamadas: list[Chamada] = field(default_factory=list)
    leituras: list[dict[str, Any]] = field(default_factory=list)
    """O que o modelo "lê" nos prints, uma leitura por Faxina."""
    chamadas_com_prints: list[ChamadaComPrints] = field(default_factory=list)

    async def responder_em_json(
        self, system: str, pedido: str, prints: list[Print], esquema: dict[str, object]
    ) -> str:
        self.chamadas_com_prints.append(ChamadaComPrints(system, pedido, list(prints)))
        return json.dumps(self.leituras.pop(0))

    async def responder(self, system: str, mensagens: list[Mensagem]) -> str:
        self.chamadas.append(Chamada(system, [dict(m) for m in mensagens]))  # type: ignore[misc]
        if self.respostas:
            return self.respostas.pop(0)
        return f"resposta {len(self.chamadas)}"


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


def novo_stylist(
    caminho_banco: Path, modelo: ModeloFalso, cambio: CambioFalso | None = None
) -> Stylist:
    """Um Stylist novo sobre o mesmo arquivo de banco simula um reinício do bot."""
    return Stylist(
        liberados={CHAT_LIBERADO, OUTRO_CHAT_LIBERADO},
        banco=Banco(caminho_banco),
        modelo=modelo,
        persona=PERSONA,
        cambio=cambio or CambioFalso(),
    )


@pytest.fixture
def stylist(caminho_banco: Path, modelo: ModeloFalso, cambio: CambioFalso) -> Stylist:
    return novo_stylist(caminho_banco, modelo, cambio)
