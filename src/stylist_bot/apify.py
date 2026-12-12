"""Adaptador do scraper: o actor `lentic_clockss/shein-scraper` do Apify, região br (ADR 0001)."""

from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx

from stylist_bot import sugestoes
from stylist_bot.banco import Banco
from stylist_bot.imagem import Imagem
from stylist_bot.sugestoes import Produto

ACTOR_URL = "https://api.apify.com/v2/acts/lentic_clockss~shein-scraper/run-sync-get-dataset-items"
CUSTO_POR_BUSCA = Decimal("0.03")
"""Dólares por Busca, estimado no piloto (#1): US$ 0,11 em 4 execuções."""
FUSO = ZoneInfo("America/Sao_Paulo")


def hoje_no_brasil() -> date:
    return datetime.now(FUSO).date()


class VitrineApify:
    def __init__(
        self,
        token: str,
        banco: Banco,
        cliente: httpx.AsyncClient | None = None,
        hoje: Callable[[], date] = hoje_no_brasil,
    ) -> None:
        self._token = token
        self._banco = banco
        # A busca leva de 20 a 30 s (piloto #1); o actor tem até 280 s.
        self._cliente = cliente or httpx.AsyncClient(timeout=300)
        self._hoje = hoje

    async def buscar(
        self, termo: str, tamanho: str | None, preco_maximo: Decimal | None
    ) -> list[Produto]:
        entrada: dict[str, object] = {
            "query": termo,
            "region": "br",
            "currency": "BRL",
            "maxResults": sugestoes.CANDIDATOS,
            "enrichLimit": sugestoes.CANDIDATOS,
        }
        # Filtro de tamanho da própria Shein: o principal (ADR 0002).
        if tamanho is not None:
            entrada["size"] = tamanho
        if preco_maximo is not None:
            entrada["maxPrice"] = int(preco_maximo)
        resposta = await self._cliente.post(
            ACTOR_URL,
            params={"timeout": 280},
            json=entrada,
            headers={"Authorization": f"Bearer {self._token}"},
        )
        self._banco.registrar_custo(self._hoje(), "apify", "busca", CUSTO_POR_BUSCA)
        resposta.raise_for_status()
        return [
            sugestoes.ler_item(item)
            for item in resposta.json()
            if isinstance(item, dict) and item.get("rowType", "product") == "product"
        ]


class BaixadorHttp:
    """Baixa miniaturas da Shein para a escolha do Claude e o Moodboard."""

    def __init__(self, cliente: httpx.AsyncClient | None = None) -> None:
        self._cliente = cliente or httpx.AsyncClient(timeout=20)

    async def baixar(self, url: str) -> Imagem:
        resposta = await self._cliente.get(url)
        resposta.raise_for_status()
        tipo = resposta.headers.get("content-type", "image/jpeg").split(";")[0]
        return Imagem(tipo, resposta.content)
