"""Câmbio do dia: a PTAX de venda do dólar, da API pública do Banco Central."""

import logging
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal

import httpx

from stylist_bot.carrinho import Cotacao

URL = (
    "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
    "CotacaoDolarPeriodo(dataInicial=@dataInicial,dataFinalCotacao=@dataFinalCotacao)"
)
JANELA = timedelta(days=7)
"""Fim de semana e feriado não têm PTAX: vale a última da semana."""

log = logging.getLogger(__name__)


class Ptax:
    def __init__(
        self,
        reserva: Decimal,
        cliente: httpx.AsyncClient | None = None,
        hoje: Callable[[], date] = date.today,
    ) -> None:
        self._reserva = Cotacao(valor=reserva, data=None, reserva=True)
        self._cliente = cliente or httpx.AsyncClient(timeout=10)
        self._hoje = hoje
        self._do_dia: tuple[date, Cotacao] | None = None

    async def dolar(self) -> Cotacao:
        """A PTAX mais recente, buscada uma vez por dia; se falhar, o câmbio de reserva."""
        hoje = self._hoje()
        if self._do_dia is not None and self._do_dia[0] == hoje:
            return self._do_dia[1]
        try:
            cotacao = await self._buscar(hoje)
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, ArithmeticError):
            log.warning("PTAX indisponível, usando o câmbio de reserva", exc_info=True)
            return self._reserva
        self._do_dia = (hoje, cotacao)
        return cotacao

    async def _buscar(self, hoje: date) -> Cotacao:
        resposta = await self._cliente.get(
            URL,
            params={
                "@dataInicial": f"'{hoje - JANELA:%m-%d-%Y}'",
                "@dataFinalCotacao": f"'{hoje:%m-%d-%Y}'",
                "$format": "json",
            },
        )
        resposta.raise_for_status()
        ultima = resposta.json(parse_float=Decimal)["value"][-1]
        return Cotacao(
            valor=Decimal(ultima["cotacaoVenda"]),
            data=date.fromisoformat(ultima["dataHoraCotacao"][:10]),
            reserva=False,
        )
