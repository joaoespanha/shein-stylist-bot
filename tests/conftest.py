import itertools
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from stylist_bot.banco import Banco
from stylist_bot.carrinho import Cotacao, Print
from stylist_bot.ferramentas import ChamadaDeFerramenta, Ferramenta, Passo, Turno
from stylist_bot.imagem import Imagem
from stylist_bot.stylist import Mensagem, Stylist

CHAT_LIBERADO = 111
OUTRO_CHAT_LIBERADO = 222
CHAT_ESTRANHO = 999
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
    """O que o modelo "lê" nos prints, uma leitura por Faxina."""
    chamadas_com_prints: list[ChamadaComPrints] = field(default_factory=list)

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
