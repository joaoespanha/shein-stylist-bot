"""Câmbio da PTAX contra uma resposta real gravada da API do Banco Central."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx

from stylist_bot.carrinho import Cotacao
from stylist_bot.ptax import Ptax

RESPOSTA_GRAVADA = Path(__file__).parent / "fixtures" / "ptax" / "dolar-2026-12-05-a-12.json"
RESERVA = Decimal("5.50")
SABADO = date(2026, 12, 12)


class Relogio:
    def __init__(self, hoje: date) -> None:
        self.hoje = hoje

    def __call__(self) -> date:
        return self.hoje


def ptax_com(responder: httpx.MockTransport, relogio: Relogio) -> Ptax:
    return Ptax(reserva=RESERVA, cliente=httpx.AsyncClient(transport=responder), hoje=relogio)


async def test_no_fim_de_semana_usa_a_ultima_ptax_de_venda_da_semana() -> None:
    pedidos: list[httpx.Request] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido)
        return httpx.Response(200, content=RESPOSTA_GRAVADA.read_bytes())

    ptax = ptax_com(httpx.MockTransport(responder), Relogio(SABADO))

    cotacao = await ptax.dolar()

    assert cotacao == Cotacao(valor=Decimal("5.7407"), data=date(2026, 12, 11), reserva=False)
    [pedido] = pedidos
    assert pedido.url.host == "olinda.bcb.gov.br"
    assert pedido.url.params["@dataFinalCotacao"] == "'12-12-2026'"


async def test_busca_a_ptax_uma_vez_por_dia() -> None:
    pedidos: list[httpx.Request] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido)
        return httpx.Response(200, content=RESPOSTA_GRAVADA.read_bytes())

    relogio = Relogio(SABADO)
    ptax = ptax_com(httpx.MockTransport(responder), relogio)

    await ptax.dolar()
    await ptax.dolar()
    assert len(pedidos) == 1

    relogio.hoje = date(2026, 12, 13)
    await ptax.dolar()
    assert len(pedidos) == 2


async def test_falha_na_api_usa_o_cambio_de_reserva_e_tenta_de_novo_depois() -> None:
    respostas = [
        httpx.Response(500),
        httpx.Response(200, json={"value": []}),
        httpx.Response(200, content=RESPOSTA_GRAVADA.read_bytes()),
    ]

    def responder(pedido: httpx.Request) -> httpx.Response:
        if not respostas:
            raise httpx.ConnectError("sem rede", request=pedido)
        return respostas.pop(0)

    ptax = ptax_com(httpx.MockTransport(responder), Relogio(SABADO))
    reserva = Cotacao(valor=RESERVA, data=None, reserva=True)

    assert await ptax.dolar() == reserva
    assert await ptax.dolar() == reserva
    assert (await ptax.dolar()).valor == Decimal("5.7407")


async def test_sem_rede_usa_o_cambio_de_reserva() -> None:
    def responder(pedido: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rede", request=pedido)

    ptax = ptax_com(httpx.MockTransport(responder), Relogio(SABADO))

    assert await ptax.dolar() == Cotacao(valor=RESERVA, data=None, reserva=True)


async def test_cotacao_malformada_usa_o_cambio_de_reserva() -> None:
    def responder(pedido: httpx.Request) -> httpx.Response:
        quebrada = {"value": [{"cotacaoVenda": "abc", "dataHoraCotacao": "2026-12-11 13:00"}]}
        return httpx.Response(200, json=quebrada)

    ptax = ptax_com(httpx.MockTransport(responder), Relogio(SABADO))

    assert await ptax.dolar() == Cotacao(valor=RESERVA, data=None, reserva=True)
