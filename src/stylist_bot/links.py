"""Links da Shein como gosto: do link colado pela Usuária ao produto, com foto e título."""

import logging
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Protocol
from urllib.parse import parse_qsl, urljoin, urlsplit

import httpx

from stylist_bot.banco import Banco, ProdutoDoLink, ProdutoLido
from stylist_bot.perfil import AbrirLink
from stylist_bot.sugestoes import BUSCAS_POR_DIA, Baixador, _baixar

log = logging.getLogger(__name__)

NAO_E_LINK = (
    "Nada foi guardado: isso não parece link de produto da Shein. Conte a ela de leve e peça o "
    "link da página do produto, ou um print da peça."
)
NAO_ACHEI = (
    "Nada foi guardado: a Shein não mostrou esse produto (pode ter saído do ar, o link pode "
    "estar quebrado ou o scraper falhou). Conte a ela de leve e peça outro link ou um print."
)
SEM_FOTO = (
    "Nada foi guardado: a foto do produto não baixou. Conte a ela e peça para tentar de novo "
    "daqui a pouco, ou mandar um print da peça."
)
SEM_BUSCAS = (
    "Nada foi guardado: abrir um link da Shein gasta uma das 8 Buscas do dia, e as Buscas de "
    "hoje acabaram. Diga, no seu tom, que amanhã ela pode mandar o link de novo, ou que um "
    "print da peça dá para guardar já."
)
MAXIMO_DE_REDIRECIONAMENTOS = 5

URL = re.compile(r"https?://[^\s<>\"']+")
ID_NO_CAMINHO = re.compile(r"-p-(\d+)(?:-cat-\d+)?\.html$")
PARAMETROS_DO_ID = ("goods_id", "goodsId")
"""Parâmetros que só podem ser o id do produto."""
CAMINHO_DE_COMPARTILHAR = "sharejump"
"""O link de compartilhar do app (api-shein.shein.com/h5/sharejump/...): só nele um `id`
solto é o id do produto."""
HOSTS_DE_LINK_CURTO = {"shein.top", "onelink.shein.com"}
PARAMETROS_DE_DESTINO = ("redirection", "url", "link")
"""Parâmetros que carregam outro link dentro (a página de verificação, o redirecionador)."""


def _da_shein(host: str) -> bool:
    host = host.lower()
    return host in {"shein.com", "shein.top"} or host.endswith((".shein.com", ".shein.top"))


def link_da_shein(texto: str) -> str | None:
    """O primeiro link da Shein no texto, como veio; None se não houver."""
    for achado in URL.finditer(texto):
        url = achado.group(0).rstrip(".,;:!?)")
        if _da_shein(urlsplit(url).hostname or ""):
            return url
    return None


def goods_id(texto: str, _profundidade: int = 0) -> str | None:
    """O id do produto (o número depois de -p- ou o parâmetro do app) no link da Shein do
    texto; None se o link não traz o id (link curto, categoria) ou não é da Shein."""
    url = link_da_shein(texto)
    if url is None:
        return None
    partes = urlsplit(url)
    if achado := ID_NO_CAMINHO.search(partes.path):
        return achado.group(1)
    parametros = dict(parse_qsl(partes.query))
    nomes = list(PARAMETROS_DO_ID)
    if CAMINHO_DE_COMPARTILHAR in partes.path:
        nomes.append("id")
    for nome in nomes:
        valor = parametros.get(nome, "")
        if valor.isdigit():
            return valor
    if _profundidade < 2:
        for nome in PARAMETROS_DE_DESTINO:
            if dentro := goods_id(parametros.get(nome, ""), _profundidade + 1):
                return dentro
    return None


def link_curto(url: str) -> bool:
    """Um link do app que só leva ao produto redirecionando (shein.top, onelink, sharejump).
    Só esses são seguidos: a página da Shein em si nunca é pedida (ADR 0001)."""
    partes = urlsplit(url)
    host = (partes.hostname or "").lower()
    if partes.scheme not in {"http", "https"} or not _da_shein(host):
        return False
    return (
        host in HOSTS_DE_LINK_CURTO
        or host.endswith(".shein.top")
        or CAMINHO_DE_COMPARTILHAR in partes.path
    )


class Catalogo(Protocol):
    """Lê um produto da Shein pelo id (o adaptador do scraper, ADR 0001)."""

    async def detalhar(self, goods_id: str) -> ProdutoLido | None:
        """O produto, ou None se o scraper não achou ou falhou."""
        ...


class Seguidor(Protocol):
    async def seguir(self, url: str) -> str | None:
        """O id do produto achado nos redirecionamentos de um link curto; None se não achou."""
        ...


class SeguidorDeLinks:
    """Segue os redirecionamentos de um link curto do app (shein.top, onelink) até um endereço
    com o id do produto. Só lê o cabeçalho Location: não abre a página da Shein (que tem
    anti-bot) e não usa o Apify."""

    def __init__(self, cliente: httpx.AsyncClient | None = None) -> None:
        self._cliente = cliente or httpx.AsyncClient(timeout=10)

    async def seguir(self, url: str) -> str | None:
        atual = url
        for _ in range(MAXIMO_DE_REDIRECIONAMENTOS):
            # Antes de cada pedido: só link curto da Shein. Um redirecionamento para outro host
            # (um IP interno, um site qualquer) ou para uma página da Shein não é seguido.
            if not link_curto(atual):
                return None
            try:
                async with self._cliente.stream("GET", atual, follow_redirects=False) as resposta:
                    destino = resposta.headers.get("location")
                    redireciona = resposta.is_redirect
            except (httpx.HTTPError, httpx.InvalidURL, ValueError):
                log.warning("O link curto %s não respondeu", url)
                return None
            if not redireciona or not destino:
                return None
            atual = urljoin(atual, destino)
            if id_ := goods_id(atual):
                return id_
        return None


def abridor(
    banco: Banco,
    catalogo: Catalogo,
    baixador: Baixador,
    chat_id: int,
    hoje: Callable[[], date],
    seguidor: Seguidor | None = None,
) -> AbrirLink:
    """O que abre um link colado por esta Usuária: devolve o produto com a foto já baixada, ou
    o motivo de não ter aberto, em texto para o modelo contar a ela."""

    async def abrir(texto: str) -> ProdutoDoLink | str:
        id_ = goods_id(texto)
        link = link_da_shein(texto)
        if id_ is None and link is not None and seguidor is not None and link_curto(link):
            id_ = await seguidor.seguir(link)
        if id_ is None:
            return NAO_E_LINK
        lido = banco.produto_lido(id_)
        if lido is None:
            dia = hoje()
            if banco.buscas_no_dia(chat_id, dia) >= BUSCAS_POR_DIA:
                return SEM_BUSCAS
            # Como na Busca: conta sem await no meio e antes do scraper, que cobra mesmo se
            # falhar.
            banco.registrar_busca(chat_id, dia, f"link {id_}")
            try:
                lido = await catalogo.detalhar(id_)
            except Exception:
                log.exception("O scraper não abriu o produto %s", id_)
                lido = None
            if lido is None:
                return NAO_ACHEI
            if not lido.url:
                lido = replace(lido, url=link or "")
            # Guardado já: se a foto falhar, a nova tentativa só baixa a foto de novo.
            banco.guardar_produto_lido(lido)
        foto = lido.foto
        if foto is None:
            foto = await _baixar(baixador, lido.url_da_imagem)
            if foto is None:
                return SEM_FOTO
            banco.guardar_foto_do_produto(id_, foto)
        return ProdutoDoLink(id_, lido.titulo, lido.url, foto, lido.esgotado)

    return abrir
