"""Imagem neutra: uma Referência, um print do carrinho ou o que uma ferramenta devolve."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Imagem:
    media_type: str
    dados: bytes
