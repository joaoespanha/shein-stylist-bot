"""Raio-X do carrinho: itens lidos dos prints e a estimativa de imposto (tudo em reais)."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from stylist_bot.imagem import Imagem

LIMITE_DE_ISENCAO_USD = Decimal("50")
"""Até aqui (itens de fora + frete) não há imposto federal, só ICMS (ver GLOSSARY)."""
ALIQUOTA_ACIMA_DO_LIMITE = Decimal("0.60")
DESCONTO_ACIMA_DO_LIMITE_USD = Decimal("20")


Print = Imagem
"""Um print do carrinho que a Usuária mandou, como o Telegram entregou."""


@dataclass(frozen=True)
class Cotacao:
    """Reais por dólar. Sem data quando é o câmbio de reserva (a PTAX não respondeu)."""

    valor: Decimal
    data: date | None
    reserva: bool


@dataclass(frozen=True)
class Foto:
    """Onde está a foto de um item: o print (a partir de 1) e a caixa, em pixels do print
    como o modelo o vê (ver `recorte.tamanho_visto`)."""

    print: int
    esquerda: float
    topo: float
    direita: float
    base: float


@dataclass(frozen=True)
class Item:
    numero: int
    nome: str
    preco: Decimal
    tamanho: str
    vendedor_nacional: bool
    tipo_de_peca: str = ""
    """No singular ("vestido", "calça"): é a chave do Tamanho habitual."""
    descricao: str = ""
    """Cor, modelagem, tecido: o texto do Sinal fraco que o item vira."""
    categoria: str = ""
    """A Categoria deduzida pelo Raio-X; vazia se ela não deduziu nenhuma."""
    foto: Foto | None = None
    """Onde o modelo viu a foto da peça; None se ela não aparece nos prints."""


@dataclass(frozen=True)
class Estimativa:
    importados: Decimal
    """Itens de fora mais o frete: é o que conta para o Limite de isenção."""
    nacionais: Decimal
    """Itens de vendedor nacional: já saem do Brasil com imposto, entram pelo preço."""
    imposto_importacao: Decimal
    icms: Decimal
    total: Decimal
    limite_reais: Decimal

    @property
    def acima_do_limite(self) -> bool:
        return self.importados > self.limite_reais


def estimar(
    itens: list[Item], frete: Decimal, cambio: Decimal, aliquota_icms: Decimal
) -> Estimativa:
    """Estimativa no Remessa Conforme. O valor final só sai no checkout da Shein."""
    importados = soma(i for i in itens if not i.vendedor_nacional) + frete
    nacionais = soma(i for i in itens if i.vendedor_nacional)
    limite = LIMITE_DE_ISENCAO_USD * cambio
    imposto_importacao = Decimal(0)
    if importados > limite:
        desconto = DESCONTO_ACIMA_DO_LIMITE_USD * cambio
        imposto_importacao = max(importados * ALIQUOTA_ACIMA_DO_LIMITE - desconto, Decimal(0))
    # ICMS "por dentro": a alíquota incide sobre o total já com o próprio ICMS.
    base = importados + imposto_importacao
    icms = base / (1 - aliquota_icms) - base
    return Estimativa(
        importados=importados,
        nacionais=nacionais,
        imposto_importacao=imposto_importacao,
        icms=icms,
        total=base + icms + nacionais,
        limite_reais=limite,
    )


def soma(itens: Iterable[Item]) -> Decimal:
    return sum((i.preco for i in itens), Decimal(0))


def dividir(itens: list[Item], frete: Decimal, cambio: Decimal) -> list[list[Item]]:
    """Reparte os itens importados em pedidos que fiquem até o Limite de isenção.

    Encaixa do mais caro para o mais barato no primeiro pedido onde couber. Cada pedido
    novo conta com o mesmo frete do carrinho, porque o limite inclui o frete.
    """
    limite = LIMITE_DE_ISENCAO_USD * cambio - frete
    pedidos: list[list[Item]] = []
    importados = [i for i in itens if not i.vendedor_nacional]
    for novo in sorted(importados, key=lambda i: i.preco, reverse=True):
        destino = next((p for p in pedidos if soma(p) + novo.preco <= limite), None)
        if destino is None:
            pedidos.append([novo])
        else:
            destino.append(novo)
    return sorted((sorted(p, key=lambda i: i.numero) for p in pedidos), key=lambda p: p[0].numero)
