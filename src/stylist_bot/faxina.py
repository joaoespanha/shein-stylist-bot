"""Faxina do carrinho: o que pedir ao modelo, como ler a resposta e como escrever a Faxina.

O modelo só lê os prints e dá a opinião de stylist (repetidos, Looks, o que comprar).
As contas de imposto e a divisão em pedidos são feitas aqui, nunca pelo modelo.
"""

import json
import unicodedata
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from stylist_bot.carrinho import (
    LIMITE_DE_ISENCAO_USD,
    Cotacao,
    Estimativa,
    Item,
    dividir,
    estimar,
    soma,
)

PEDIDO = """\
Estes são prints do carrinho da Shein da Usuária. Faça a Faxina do carrinho e responda \
no formato pedido:
- itens: cada peça do carrinho, numerada a partir de 1 na ordem em que aparece. Se os \
prints se sobrepõem e a mesma linha do carrinho aparece em dois deles, conte uma vez só. \
nome: curto, em português, até 5 palavras (tipo de peça + detalhe). preco: em reais, o \
preço que o carrinho cobra (com desconto, se houver). tamanho: o escolhido, ou "" se não \
aparece. vendedor_nacional: true só se o print indicar que o item sai do Brasil \
(vendedor nacional, armazém local, envio nacional).
- frete: o frete em reais, se aparecer no print; senão 0.
- repetidos: grupos de itens iguais ou que cumprem a mesma função, com um comentário \
curto de qual manter.
- looks: até 4 combinações de 2 ou mais itens que funcionam juntos, com a ocasião e um \
comentário curto.
- se_comprar_so: se ela fosse comprar só alguns, quais rendem mais (formam Looks e não se \
repetem), com o motivo numa frase. Itens vazio se o carrinho já está enxuto.
- comentario: uma frase de abertura, no seu tom.
Use os números dos itens para se referir a eles. Critique as peças, nunca o corpo dela. \
Não invente itens que não aparecem nos prints."""

_NUMEROS: dict[str, object] = {"type": "array", "items": {"type": "integer"}}


def _objeto(**campos: object) -> dict[str, object]:
    return {
        "type": "object",
        "properties": campos,
        "required": list(campos),
        "additionalProperties": False,
    }


ESQUEMA = _objeto(
    comentario={"type": "string"},
    itens={
        "type": "array",
        "items": _objeto(
            numero={"type": "integer"},
            nome={"type": "string"},
            preco={"type": "number"},
            tamanho={"type": "string"},
            vendedor_nacional={"type": "boolean"},
        ),
    },
    frete={"type": "number"},
    repetidos={"type": "array", "items": _objeto(itens=_NUMEROS, comentario={"type": "string"})},
    looks={
        "type": "array",
        "items": _objeto(itens=_NUMEROS, ocasiao={"type": "string"}, comentario={"type": "string"}),
    },
    se_comprar_so=_objeto(itens=_NUMEROS, motivo={"type": "string"}),
)

SEM_PRINTS = "Ainda não chegou nenhum print do carrinho aqui. Manda os prints que eu faço a Faxina."
SEM_ITENS = (
    "Não achei itens do carrinho nesses prints. Manda um print da tela do carrinho, "
    "com o nome e o preço das peças aparecendo?"
)

ICMS_PADRAO = Decimal("0.20")
"""Quando não se sabe o estado dela: a maior alíquota, para a estimativa não sair baixa."""
ICMS_DE_20 = {"AC", "AL", "BA", "CE", "PB", "PI", "RN", "RR", "SE"}
"""Estados que subiram o ICMS de compras internacionais para 20% em 2025; os demais, 17%."""
UFS = {
    "acre": "AC", "alagoas": "AL", "amapa": "AP", "amazonas": "AM", "bahia": "BA",
    "ceara": "CE", "distrito federal": "DF", "espirito santo": "ES", "goias": "GO",
    "maranhao": "MA", "mato grosso": "MT", "mato grosso do sul": "MS",
    "minas gerais": "MG", "para": "PA", "paraiba": "PB", "parana": "PR",
    "pernambuco": "PE", "piaui": "PI", "rio de janeiro": "RJ",
    "rio grande do norte": "RN", "rio grande do sul": "RS", "rondonia": "RO",
    "roraima": "RR", "santa catarina": "SC", "sao paulo": "SP", "sergipe": "SE",
    "tocantins": "TO",
}  # fmt: skip


@dataclass(frozen=True)
class Repetido:
    itens: list[int]
    comentario: str


@dataclass(frozen=True)
class Look:
    itens: list[int]
    ocasiao: str
    comentario: str


@dataclass(frozen=True)
class Leitura:
    """O que o modelo leu nos prints, com a opinião de stylist."""

    comentario: str
    itens: list[Item]
    frete: Decimal
    repetidos: list[Repetido]
    looks: list[Look]
    se_comprar_so: list[int]
    motivo: str


class LeituraInvalida(Exception):
    """O modelo devolveu algo que não segue o esquema."""


def ler(bruta: str) -> Leitura:
    try:
        dados = json.loads(bruta, parse_float=Decimal)
        itens = [
            Item(
                numero=int(i["numero"]),
                nome=str(i["nome"]).strip(),
                preco=Decimal(i["preco"]),
                tamanho=str(i["tamanho"]).strip(),
                vendedor_nacional=bool(i["vendedor_nacional"]),
            )
            for i in dados["itens"]
        ]
        existentes = {i.numero for i in itens}

        def numeros(valor: Any) -> list[int]:
            # O modelo às vezes cita um número que não está na lista de itens.
            return [int(n) for n in valor if int(n) in existentes]

        return Leitura(
            comentario=str(dados["comentario"]).strip(),
            itens=itens,
            frete=Decimal(dados["frete"]),
            repetidos=[
                Repetido(numeros(r["itens"]), str(r["comentario"])) for r in dados["repetidos"]
            ],
            looks=[
                Look(numeros(look["itens"]), str(look["ocasiao"]), str(look["comentario"]))
                for look in dados["looks"]
            ],
            se_comprar_so=numeros(dados["se_comprar_so"]["itens"]),
            motivo=str(dados["se_comprar_so"]["motivo"]).strip(),
        )
    except (ValueError, KeyError, TypeError, ArithmeticError) as erro:
        raise LeituraInvalida(bruta[:200]) from erro


def aliquota_icms(estado: str | None) -> Decimal:
    """Alíquota de ICMS de compra internacional do estado do Perfil global (UF ou nome)."""
    if not estado:
        return ICMS_PADRAO
    nome = unicodedata.normalize("NFKD", estado).encode("ascii", "ignore").decode().strip().lower()
    uf = UFS.get(nome, nome.upper())
    if uf in ICMS_DE_20:
        return Decimal("0.20")
    if uf in UFS.values():
        return Decimal("0.17")
    return ICMS_PADRAO


def escrever(leitura: Leitura, cotacao: Cotacao, aliquota: Decimal) -> str:
    if not leitura.itens:
        return SEM_ITENS
    blocos = [
        leitura.comentario,
        "Seu carrinho:\n" + "\n".join(_linha_do_item(i) for i in leitura.itens),
    ]
    if repetidos := [r for r in leitura.repetidos if len(r.itens) > 1]:
        blocos.append(
            "Repetidos:\n" + "\n".join(f"- {_e(r.itens)}: {r.comentario}" for r in repetidos)
        )
    if looks := [look for look in leitura.looks if len(look.itens) > 1]:
        blocos.append(
            "Looks:\n"
            + "\n".join(
                f"- {' + '.join(map(str, look.itens))} ({look.ocasiao}): {look.comentario}"
                for look in looks
            )
        )
    if 0 < len(leitura.se_comprar_so) < len(leitura.itens):
        blocos.append(
            f"Se comprar só {len(leitura.se_comprar_so)}, compra esses: "
            f"{_e(leitura.se_comprar_so)}. {_frase(leitura.motivo)}".strip()
        )
    blocos.append(_estimativa(leitura, cotacao, aliquota))
    blocos.append("É estimativa: o valor final sai no checkout da Shein.")
    return "\n\n".join(b for b in blocos if b)


def _estimativa(leitura: Leitura, cotacao: Cotacao, aliquota: Decimal) -> str:
    estimativa = estimar(leitura.itens, leitura.frete, cotacao.valor, aliquota)
    linhas = [f"Total estimado: {reais(estimativa.total)}"]
    linhas.append(f"- Itens importados: {reais(estimativa.importados - leitura.frete)}")
    if leitura.frete:
        linhas.append(f"- Frete: {reais(leitura.frete)}")
    if estimativa.imposto_importacao:
        linhas.append(
            f"- Imposto de importação (60%, menos US$ 20): {reais(estimativa.imposto_importacao)}"
        )
    linhas.append(f"- ICMS ({aliquota * 100:.0f}%): {reais(estimativa.icms)}")
    nacionais = [i.numero for i in leitura.itens if i.vendedor_nacional]
    if nacionais:
        linhas.append(
            f"- Vendedor nacional ({_e(nacionais)}), sem imposto: {reais(estimativa.nacionais)}"
        )
    if cotacao.reserva or cotacao.data is None:
        linhas.append(
            f"Câmbio de reserva (a PTAX não respondeu): {reais(cotacao.valor)} por dólar."
        )
    else:
        linhas.append(f"Câmbio: PTAX de {cotacao.data:%d/%m}, {reais(cotacao.valor)} por dólar.")
    texto = "\n".join(linhas)
    if estimativa.acima_do_limite:
        texto += "\n\n" + _divisao(leitura, cotacao, aliquota, estimativa)
    return texto


def _divisao(leitura: Leitura, cotacao: Cotacao, aliquota: Decimal, estimativa: Estimativa) -> str:
    limite = estimativa.limite_reais
    aviso = (
        f"Passou do Limite de isenção (US$ {LIMITE_DE_ISENCAO_USD} com frete, uns "
        f"{reais(limite)}), então entra imposto de importação."
    )
    pedidos = dividir(leitura.itens, leitura.frete, cotacao.valor)
    if len(pedidos) < 2:
        return aviso
    linhas = [aviso, f"Dá pra dividir em {len(pedidos)} pedidos abaixo do limite:"]
    for n, pedido in enumerate(pedidos, start=1):
        valor = soma(pedido)
        rotulo = "item" if len(pedido) == 1 else "itens"
        extra = ", sozinho já passa do limite" if valor + leitura.frete > limite else ""
        linhas.append(
            f"- Pedido {n}: {rotulo} {_e([i.numero for i in pedido])} ({reais(valor)}{extra})"
        )
    # Cada pedido paga o seu frete (o mesmo do carrinho) e o seu ICMS.
    total_dividido = estimativa.nacionais + sum(
        (estimar(pedido, leitura.frete, cotacao.valor, aliquota).total for pedido in pedidos),
        Decimal(0),
    )
    frete = f", com {reais(leitura.frete)} de frete em cada pedido" if leitura.frete else ""
    linhas.append(f"Dividido assim, o total estimado cai para uns {reais(total_dividido)}{frete}.")
    return "\n".join(linhas)


def _linha_do_item(item: Item) -> str:
    tamanho = f" ({item.tamanho})" if item.tamanho else ""
    nacional = ", vendedor nacional" if item.vendedor_nacional else ""
    return f"{item.numero}. {item.nome}{tamanho}: {reais(item.preco)}{nacional}"


def reais(valor: Decimal) -> str:
    centavos = valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return "R$ " + f"{centavos:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _e(numeros: list[int]) -> str:
    """[1, 2, 3] vira "1, 2 e 3"."""
    textos = [str(n) for n in numeros]
    if len(textos) < 2:
        return "".join(textos)
    return f"{', '.join(textos[:-1])} e {textos[-1]}"


def _frase(texto: str) -> str:
    return texto[:1].upper() + texto[1:]
