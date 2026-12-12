"""Sugestões: leitura do scraper, dedup de cores, filtro de tamanho e preço e escolha do Claude."""

import json
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from stylist_bot import moodboard
from stylist_bot.banco import Banco, SugestaoDoMoodboard
from stylist_bot.ferramentas import Caixa, Ferramenta, Resultado
from stylist_bot.imagem import Imagem
from stylist_bot.perfil import chave_do_tamanho_habitual

log = logging.getLogger(__name__)

FUSO = ZoneInfo("America/Sao_Paulo")
"""O dia das Buscas e do log de custo é o dia no Brasil."""


def hoje_no_brasil() -> date:
    return datetime.now(FUSO).date()


CANDIDATOS = 20
"""Quantos produtos a Busca traz do scraper."""
ESCOLHIDAS = 4
"""Quantas Sugestões vão no Moodboard (2x2)."""
BUSCAS_POR_DIA = 8
"""Limite de Buscas por Usuária por dia (piloto #1)."""

AVISO_GARIMPANDO = "Garimpando na Shein pra você, leva uns 30 segundos..."
INSTRUCAO_LIMITE = (
    "A Usuária já usou as 8 Buscas de hoje. Não busque nada. Diga, no seu tom, que as Buscas "
    "de hoje acabaram e que amanhã tem mais."
)

ESQUEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "escolhas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"goodsId": {"type": "string"}, "motivo": {"type": "string"}},
                "required": ["goodsId", "motivo"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["escolhas"],
    "additionalProperties": False,
}

PEDIDO = """\
A Usuária pediu: {pedido}

Resumo da Categoria: {resumo}

As primeiras {referencias} imagem(ns) são Referências do gosto dela nessa Categoria. \
Depois vem uma miniatura de cada candidato, na ordem da lista abaixo.

Candidatos:
{candidatos}

Escolha as {escolhidas} peças que mais combinam com o pedido e com o gosto dela. \
Para cada uma, um motivo curto (uma frase) que fale com ela. Use só goodsId da lista."""


@dataclass(frozen=True)
class Produto:
    goods_id: str
    relacao: str
    """Mesmo valor para as variações de cor de um produto."""
    titulo: str
    preco: Decimal
    """Vem do texto da listagem (piloto #1: o número pode divergir no item enriquecido)."""
    url: str
    imagem: str
    tamanhos: frozenset[str] | None
    """Tamanhos disponíveis; None quando o scraper não trouxe a lista."""
    esgotado: bool

    def confirmar_tamanho(self, tamanho: str | None) -> bool:
        """Sem a lista de tamanhos, a Sugestão pede para conferir no link (ADR 0002)."""
        return tamanho is None or self.tamanhos is None


@dataclass(frozen=True)
class Escolha:
    produto: Produto
    motivo: str
    miniatura: Imagem | None = None
    """A miniatura já baixada para a escolha, reaproveitada no Moodboard."""


TIPOS_ACEITOS = {"image/jpeg", "image/png", "image/gif", "image/webp"}
"""Os tipos de imagem que o Claude aceita."""


def normalizar_tamanho(tamanho: str) -> str:
    return tamanho.strip().upper()


class Vitrine(Protocol):
    async def buscar(
        self, termo: str, tamanho: str | None, preco_maximo: Decimal | None
    ) -> list[Produto]: ...


class Escolhedor(Protocol):
    async def responder_com_imagens(
        self, system: str, pedido: str, imagens: list[Imagem], esquema: dict[str, object]
    ) -> str: ...


class Baixador(Protocol):
    async def baixar(self, url: str) -> Imagem: ...


class Canal(Protocol):
    """Por onde a ferramenta fala com a Usuária durante a mensagem (o Telegram)."""

    async def avisar(self, texto: str) -> None: ...

    async def enviar_moodboard(
        self, moodboard: Imagem, texto: str, moodboard_id: int, pecas: int
    ) -> list[int]:
        """Manda o Moodboard com os botões de Reação das `pecas` Sugestões; devolve os ids das
        mensagens enviadas, para achar o Moodboard quando ela responder a uma delas."""
        ...


FERRAMENTA = Ferramenta(
    nome="buscar_sugestoes",
    descricao=(
        "Busca peças reais na Shein Brasil para um pedido da Usuária e manda para ela um "
        "Moodboard com as 4 melhores, preço e link. Leva uns 30 segundos. Use quando ela pedir "
        "peças ou sugestões. Tire do texto dela a Categoria, o tipo de peça e o orçamento."
    ),
    esquema={
        "type": "object",
        "properties": {
            "categoria": {
                "type": "string",
                "description": "Categoria do Perfil (use o nome existente quando couber).",
            },
            "tipo_de_peca": {
                "type": "string",
                "description": "Tipo de peça no singular, ex.: vestido, calça.",
            },
            "pedido": {"type": "string", "description": "O que ela pediu, nas palavras dela."},
            "termo_de_busca": {
                "type": "string",
                "description": "Termo curto para a busca da Shein, ex.: 'vestido midi floral'.",
            },
            "preco_maximo": {"type": "number", "description": "Orçamento em reais, se ela deu."},
        },
        "required": ["categoria", "tipo_de_peca", "pedido", "termo_de_busca"],
    },
)


def registrar_ferramenta(
    caixa: Caixa,
    banco: Banco,
    escolhedor: Escolhedor,
    vitrine: Vitrine,
    baixador: Baixador,
    canal: Canal,
    chat_id: int,
    system: str,
    hoje: Callable[[], date] = hoje_no_brasil,
) -> None:
    """Põe buscar_sugestoes na Caixa desta mensagem, presa a esta Usuária e a este canal."""

    async def buscar_sugestoes(argumentos: dict[str, Any]) -> Resultado:
        dia = hoje()
        if banco.buscas_no_dia(chat_id, dia) >= BUSCAS_POR_DIA:
            return Resultado(INSTRUCAO_LIMITE)
        termo = str(argumentos["termo_de_busca"]).strip()
        # Conta logo após conferir, sem await no meio: duas mensagens juntas não passam de 8.
        # E conta antes de chamar o scraper, que cobra mesmo quando falha.
        banco.registrar_busca(chat_id, dia, termo)
        categoria = str(argumentos["categoria"]).strip()
        bruto = argumentos.get("preco_maximo")
        preco_maximo = Decimal(str(bruto)) if bruto not in (None, "") else None
        # Sem Tamanho habitual para o tipo de peça: busca sem filtro e pede para conferir.
        habitual = banco.perfil_global(chat_id).get(
            chave_do_tamanho_habitual(str(argumentos["tipo_de_peca"]))
        )
        tamanho = normalizar_tamanho(habitual) if habitual and habitual.strip() else None
        await canal.avisar(AVISO_GARIMPANDO)
        produtos = await vitrine.buscar(termo, tamanho, preco_maximo)
        lista_de_candidatos = candidatos(produtos, tamanho, preco_maximo)[:CANDIDATOS]
        if not lista_de_candidatos:
            return Resultado(
                f'Nada achado para "{termo}" no tamanho e orçamento dela. Conte isso a ela e '
                "sugira outro termo ou orçamento."
            )
        visao = banco.categoria(chat_id, categoria, imagens=3)
        resumo = visao.resumo if visao else ""
        referencias = [r.imagem for r in visao.referencias if r.imagem][:3] if visao else []
        escolhidas = await escolher(
            escolhedor,
            baixador,
            system,
            str(argumentos["pedido"]),
            resumo,
            referencias,
            lista_de_candidatos,
        )
        if not escolhidas:
            return Resultado(
                "Nada para mostrar: as fotos das peças não baixaram. Conte isso a ela e peça "
                "para tentar de novo daqui a pouco."
            )
        imagens = [e.miniatura or Imagem("image/jpeg", b"") for e in escolhidas]
        texto = escrever(escolhidas, tamanho)
        # Guardado antes de enviar: os botões de Reação levam o id do Moodboard.
        moodboard_id = banco.guardar_moodboard(
            chat_id,
            categoria,
            [
                SugestaoDoMoodboard(
                    e.produto.goods_id,
                    e.produto.titulo,
                    e.produto.preco,
                    e.produto.url,
                    e.miniatura,
                )
                for e in escolhidas
            ],
        )
        mensagens = await canal.enviar_moodboard(
            moodboard.montar([e.produto.preco for e in escolhidas], imagens),
            texto,
            moodboard_id,
            len(escolhidas),
        )
        banco.ligar_mensagens_ao_moodboard(chat_id, moodboard_id, mensagens)
        # Entra no histórico, para ela poder falar "gostei da 2" depois.
        banco.guardar_mensagem(chat_id, "assistant", texto)
        return Resultado(
            "Ela já recebeu o Moodboard e esta lista com preços e links:\n\n"
            f"{texto}\n\nResponda só um comentário curto, sem repetir a lista nem os links."
        )

    caixa.registrar(FERRAMENTA, buscar_sugestoes)


async def _baixar(baixador: Baixador, url: str) -> Imagem | None:
    """A miniatura pronta para o Claude, ou None se não baixou ou veio num tipo que ele recusa."""
    if not url:
        return None
    try:
        imagem = await baixador.baixar(url)
    except Exception:
        log.warning("Não baixou a imagem %s", url)
        return None
    tipo = "image/jpeg" if imagem.media_type == "image/jpg" else imagem.media_type
    if not imagem.dados or tipo not in TIPOS_ACEITOS:
        log.warning("Imagem %s veio vazia ou como %s", url, imagem.media_type)
        return None
    return Imagem(tipo, imagem.dados)


def ler_item(item: Mapping[str, Any]) -> Produto:
    goods_id = str(item["goodsId"])
    return Produto(
        goods_id=goods_id,
        relacao=str(item.get("productRelationId") or goods_id),
        titulo=" ".join(str(item.get("title", "")).split()),
        preco=_preco(item),
        url=str(item.get("url") or item.get("productUrl") or ""),
        imagem=str(item.get("image") or (item.get("images") or [""])[0]),
        tamanhos=_tamanhos(item.get("sizeAttrs")),
        esgotado=bool(item.get("soldOut")) or item.get("inStock") is False,
    )


def _preco(item: Mapping[str, Any]) -> Decimal:
    texto = str(item.get("priceText") or "")
    numero = re.sub(r"[^\d.,]", "", texto).replace(".", "").replace(",", ".")
    try:
        return Decimal(numero)
    except InvalidOperation:
        return Decimal(str(item["price"]))


def _tamanhos(atributos: object) -> frozenset[str] | None:
    if not isinstance(atributos, list) or not atributos:
        return None
    nomes = {
        normalizar_tamanho(str(a.get("attr_value_name") or a.get("value") or ""))
        for a in atributos
        if isinstance(a, dict)
    }
    nomes.discard("")
    return frozenset(nomes) or None


def candidatos(
    produtos: list[Produto], tamanho: str | None, preco_maximo: Decimal | None
) -> list[Produto]:
    """Filtra antes de deduplicar: se a cor mais barata não serve, outra cor ainda vale."""
    return deduplicar_cores(filtrar(produtos, tamanho, preco_maximo))


def deduplicar_cores(produtos: list[Produto]) -> list[Produto]:
    """Uma variação por produto (a mais barata), na ordem em que o produto apareceu."""
    melhores: dict[str, Produto] = {}
    for produto in produtos:
        atual = melhores.get(produto.relacao)
        if atual is None or produto.preco < atual.preco:
            melhores[produto.relacao] = produto
    return list(melhores.values())


def filtrar(
    produtos: list[Produto], tamanho: str | None, preco_maximo: Decimal | None
) -> list[Produto]:
    """Reconfere o que a Shein já filtrou: orçamento, estoque e a lista de tamanhos se vier."""
    return [
        p
        for p in produtos
        if not p.esgotado
        and (preco_maximo is None or p.preco <= preco_maximo)
        and (tamanho is None or p.tamanhos is None or tamanho in p.tamanhos)
    ]


async def escolher(
    escolhedor: Escolhedor,
    baixador: Baixador,
    system: str,
    pedido: str,
    resumo: str,
    referencias: list[Imagem],
    candidatos: list[Produto],
) -> list[Escolha]:
    """As 4 melhores com um motivo cada. Se a escolha falhar, as 4 mais baratas sem motivo:
    a Busca já foi paga."""
    baixados = [(p, await _baixar(baixador, p.imagem)) for p in candidatos]
    com_foto = [(p, m) for p, m in baixados if m is not None]
    if not com_foto:
        return []
    lista = "\n".join(
        f"{i}. goodsId {p.goods_id}: {p.titulo} (R$ {moodboard.reais(p.preco)})"
        for i, (p, _) in enumerate(com_foto, start=1)
    )
    texto = PEDIDO.format(
        pedido=pedido,
        resumo=resumo or "ainda vazio",
        referencias=len(referencias),
        candidatos=lista,
        escolhidas=min(ESCOLHIDAS, len(com_foto)),
    )
    pares: list[tuple[str, str]] = []
    try:
        bruta = await escolhedor.responder_com_imagens(
            system, texto, [*referencias, *(m for _, m in com_foto)], ESQUEMA
        )
        escolhas = json.loads(bruta)["escolhas"]
        pares = [(str(e["goodsId"]), str(e["motivo"])) for e in escolhas]
    except Exception:
        log.exception("Escolha das Sugestões falhou; ficam as mais baratas")
    por_id = {p.goods_id: (p, m) for p, m in com_foto}
    escolhidas: list[Escolha] = []
    for goods_id, motivo in pares:
        if goods_id in por_id and all(e.produto.goods_id != goods_id for e in escolhidas):
            produto, miniatura = por_id[goods_id]
            escolhidas.append(Escolha(produto, motivo, miniatura))
    # Se o modelo inventou, repetiu ou falhou, completa com os mais baratos.
    usados = {e.produto.goods_id for e in escolhidas}
    for p, m in sorted(com_foto, key=lambda par: par[0].preco):
        if len(escolhidas) >= ESCOLHIDAS:
            break
        if p.goods_id not in usados:
            escolhidas.append(Escolha(p, "", m))
    return escolhidas[:ESCOLHIDAS]


def escrever(escolhas: list[Escolha], tamanho: str | None) -> str:
    linhas = []
    for numero, e in enumerate(escolhas, start=1):
        linha = f"{numero}. {e.produto.titulo}, R$ {moodboard.reais(e.produto.preco)}"
        if e.motivo:
            linha += f"\n{e.motivo}"
        if e.produto.confirmar_tamanho(tamanho):
            linha += (
                f"\nconfirma o tamanho {tamanho} no link"
                if tamanho
                else "\nconfirma o tamanho no link"
            )
        linha += f"\n{e.produto.url}"
        linhas.append(linha)
    return "\n\n".join(linhas)
