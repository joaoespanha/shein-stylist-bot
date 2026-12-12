"""Ferramentas da conversa: o que o modelo pode chamar e como o Stylist executa cada chamada."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from stylist_bot.imagem import Imagem

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Ferramenta:
    """A declaração que vai para o modelo: nome, para que serve e o JSON Schema dos argumentos."""

    nome: str
    descricao: str
    esquema: dict[str, object]


@dataclass(frozen=True)
class ChamadaDeFerramenta:
    id: str
    nome: str
    argumentos: dict[str, Any]


@dataclass(frozen=True)
class Resultado:
    """O que um executor devolve: texto e, se quiser, imagens para o modelo ver."""

    texto: str
    imagens: list[Imagem] = field(default_factory=list)
    erro: bool = False


@dataclass(frozen=True)
class ResultadoDeFerramenta:
    id: str
    """O id da ChamadaDeFerramenta que este resultado responde."""
    resultado: Resultado


@dataclass(frozen=True)
class Turno:
    """Uma volta do modelo: texto e as ferramentas que quer chamar (nenhuma = resposta final)."""

    texto: str
    chamadas: list[ChamadaDeFerramenta] = field(default_factory=list)
    bruto: list[dict[str, Any]] = field(default_factory=list, compare=False)
    """Os blocos da resposta como o provedor mandou (pensamento incluído), para repetir a volta
    sem mudar nada. Só o adaptador lê; vazio quando o Turno não veio de um modelo real."""


@dataclass(frozen=True)
class Passo:
    """Uma volta já feita dentro da mesma mensagem, com os resultados das chamadas dela."""

    turno: Turno
    resultados: list[ResultadoDeFerramenta]


Executor = Callable[[dict[str, Any]], Awaitable[Resultado]]
"""Executa uma chamada. É montado a cada mensagem e captura o contexto dela por closure."""


class Caixa:
    """As ferramentas de uma mensagem: declarações para o modelo e quem executa cada uma."""

    def __init__(self) -> None:
        self._ferramentas: dict[str, tuple[Ferramenta, Executor]] = {}

    def registrar(self, ferramenta: Ferramenta, executor: Executor) -> None:
        self._ferramentas[ferramenta.nome] = (ferramenta, executor)

    def declaracoes(self) -> list[Ferramenta]:
        return [ferramenta for ferramenta, _ in self._ferramentas.values()]

    async def executar(self, chamada: ChamadaDeFerramenta) -> ResultadoDeFerramenta:
        registro = self._ferramentas.get(chamada.nome)
        if registro is None:
            resultado = Resultado(f"Ferramenta desconhecida: {chamada.nome}", erro=True)
        else:
            try:
                resultado = await registro[1](chamada.argumentos)
            except Exception:
                log.exception("Ferramenta %s falhou", chamada.nome)
                resultado = Resultado(f"A ferramenta {chamada.nome} falhou.", erro=True)
        return ResultadoDeFerramenta(chamada.id, resultado)
