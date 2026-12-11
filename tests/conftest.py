from dataclasses import dataclass, field
from pathlib import Path

import pytest

from stylist_bot.banco import Banco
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
class ModeloFalso:
    """Faz o papel do Claude: grava cada chamada e devolve respostas prontas."""

    respostas: list[str] = field(default_factory=list)
    chamadas: list[Chamada] = field(default_factory=list)

    async def responder(self, system: str, mensagens: list[Mensagem]) -> str:
        self.chamadas.append(Chamada(system, [dict(m) for m in mensagens]))  # type: ignore[misc]
        if self.respostas:
            return self.respostas.pop(0)
        return f"resposta {len(self.chamadas)}"


@pytest.fixture
def caminho_banco(tmp_path: Path) -> Path:
    return tmp_path / "stylist.db"


@pytest.fixture
def modelo() -> ModeloFalso:
    return ModeloFalso()


def novo_stylist(caminho_banco: Path, modelo: ModeloFalso) -> Stylist:
    """Um Stylist novo sobre o mesmo arquivo de banco simula um reinício do bot."""
    return Stylist(
        liberados={CHAT_LIBERADO, OUTRO_CHAT_LIBERADO},
        banco=Banco(caminho_banco),
        modelo=modelo,
        persona=PERSONA,
    )


@pytest.fixture
def stylist(caminho_banco: Path, modelo: ModeloFalso) -> Stylist:
    return novo_stylist(caminho_banco, modelo)
