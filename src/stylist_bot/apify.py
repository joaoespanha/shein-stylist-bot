"""Adaptador do scraper: o actor `lentic_clockss/shein-scraper` do Apify, região br (ADR 0001)."""

import logging
from collections.abc import Callable, Mapping
from datetime import date
from decimal import ROUND_CEILING, Decimal
from typing import Any

import httpx

from stylist_bot import sugestoes
from stylist_bot.banco import Banco, ProdutoLido
from stylist_bot.imagem import Imagem
from stylist_bot.sugestoes import Produto, hoje_no_brasil

ACTOR_URL = "https://api.apify.com/v2/acts/lentic_clockss~shein-scraper/run-sync-get-dataset-items"
log = logging.getLogger(__name__)

CUSTO_POR_BUSCA = Decimal("0.03")
"""Dólares por Busca, estimado no piloto (#1): US$ 0,11 em 4 execuções."""
CUSTO_POR_LINK = Decimal("0.01")
"""Dólares por produto lido de um link: US$ 0,005 por execução mais US$ 0,003 pela linha
(preço do actor), arredondado para cima."""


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
            # Para cima: o filtro local (sugestoes.filtrar) confere o orçamento exato.
            entrada["maxPrice"] = int(preco_maximo.to_integral_value(ROUND_CEILING))
        try:
            resposta = await self._cliente.post(
                ACTOR_URL,
                params={"timeout": 280},
                json=entrada,
                headers={"Authorization": f"Bearer {self._token}"},
            )
        finally:
            # A execução do actor pode ter sido cobrada mesmo se a resposta não chegou.
            self._banco.registrar_custo(self._hoje(), "apify", "busca", CUSTO_POR_BUSCA)
        resposta.raise_for_status()
        produtos: list[Produto] = []
        for item in resposta.json():
            if not isinstance(item, dict) or item.get("rowType", "product") != "product":
                continue
            try:
                produtos.append(sugestoes.ler_item(item))
            except (KeyError, ValueError, TypeError, ArithmeticError):
                log.warning("Item do scraper fora do formato: %.200r", item)
        return produtos

    async def detalhar(self, goods_id: str) -> ProdutoLido | None:
        """Lê um produto da vitrine br pelo id (link da Shein); None se o actor não achou,
        recusou ou falhou: a Usuária recebe uma resposta amigável, não um erro."""
        entrada = {
            "mode": "productDetail",
            "goodsId": goods_id,
            "region": "br",
            "currency": "BRL",
            "maxResults": 1,
        }
        try:
            resposta = await self._cliente.post(
                ACTOR_URL,
                params={"timeout": 280},
                json=entrada,
                headers={"Authorization": f"Bearer {self._token}"},
            )
            resposta.raise_for_status()
            linhas = resposta.json()
        except (httpx.HTTPError, ValueError):
            log.exception("O actor não leu o produto %s", goods_id)
            return None
        finally:
            # Cobrado mesmo quando não acha o produto (piloto do #9: lista vazia, US$ 0,005).
            self._banco.registrar_custo(self._hoje(), "apify", "link", CUSTO_POR_LINK)
        for item in linhas if isinstance(linhas, list) else []:
            if not isinstance(item, dict) or item.get("rowType", "product") != "product":
                continue
            # Só o produto pedido: outro (uma variação, um relacionado) seria guardado com o id
            # errado, para todas as Usuárias.
            if str(item.get("goodsId")) != goods_id:
                continue
            try:
                return ler_produto_do_link(item)
            except ValueError:
                log.warning("Produto do scraper fora do formato: %.200r", item)
        return None


def ler_produto_do_link(item: Mapping[str, Any]) -> ProdutoLido:
    """Só o que uma Referência precisa: id, título, link e foto. Sem preço, que a linha do
    productDetail pode trazer noutro campo. Levanta ValueError sem título ou sem foto."""
    titulo = " ".join(str(item.get("title") or "").split())
    imagens = item.get("images")
    primeira = imagens[0] if isinstance(imagens, list) and imagens else ""
    foto = str(item.get("image") or primeira or "")
    if not titulo or not foto:
        raise ValueError("produto sem título ou sem foto")
    return ProdutoLido(
        goods_id=str(item["goodsId"]),
        titulo=titulo,
        url=str(item.get("url") or item.get("productUrl") or ""),
        url_da_imagem=foto,
        esgotado=bool(item.get("soldOut")) or item.get("inStock") is False,
    )


class BaixadorHttp:
    """Baixa miniaturas da Shein para a escolha do Claude e o Moodboard."""

    def __init__(self, cliente: httpx.AsyncClient | None = None) -> None:
        self._cliente = cliente or httpx.AsyncClient(timeout=20)

    async def baixar(self, url: str) -> Imagem:
        resposta = await self._cliente.get(url)
        resposta.raise_for_status()
        tipo = resposta.headers.get("content-type", "image/jpeg").split(";")[0]
        return Imagem(tipo, resposta.content)
