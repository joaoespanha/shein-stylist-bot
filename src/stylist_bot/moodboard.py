"""Moodboard: colagem das Sugestões, com o preço em cada peça, ou das Referências de uma
Categoria. Até 4 imagens, em grade de 2 colunas que encolhe quando há menos."""

import io
from collections.abc import Sequence
from decimal import Decimal

from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError

from stylist_bot.imagem import Imagem

LARGURA, ALTURA = 405, 552
"""Tamanho da miniatura da Shein."""
FAIXA = 44
COLUNAS = 2


def reais(valor: Decimal) -> str:
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def montar(precos: list[Decimal], imagens: list[Imagem]) -> Imagem:
    """Moodboard de Sugestões: recebe o preço e a imagem de cada peça, na mesma ordem."""
    rotulos = [f"{n}. R$ {reais(preco)}" for n, preco in enumerate(precos, start=1)]
    return _colar(imagens, rotulos)


def montar_referencias(imagens: list[Imagem], numerar: bool = False) -> Imagem:
    """Moodboard de Referências: só as imagens, sem preço. Com `numerar`, cada uma leva o seu
    número num canto, para os botões de apagar do /meusgostos."""
    numeros = [str(n) for n in range(1, len(imagens) + 1)] if numerar else []
    return _colar(imagens, [None] * len(imagens), numeros)


def _colar(
    imagens: list[Imagem], rotulos: Sequence[str | None], numeros: Sequence[str] = ()
) -> Imagem:
    colunas = min(len(imagens), COLUNAS)
    linhas = -(-len(imagens) // COLUNAS)
    quadro = Image.new("RGB", (colunas * LARGURA, linhas * ALTURA), "white")
    fonte = _fonte()
    for posicao, (rotulo, imagem) in enumerate(zip(rotulos, imagens, strict=True)):
        x, y = (posicao % COLUNAS) * LARGURA, (posicao // COLUNAS) * ALTURA
        quadro.paste(_peca(imagem), (x, y))
        desenho = ImageDraw.Draw(quadro)
        if posicao < len(numeros):
            desenho.rectangle((x, y, x + FAIXA, y + FAIXA), fill="black")
            desenho.text((x + 14, y + 8), numeros[posicao], fill="white", font=fonte)
        if rotulo is None:
            continue
        desenho.rectangle((x, y + ALTURA - FAIXA, x + LARGURA, y + ALTURA), fill="black")
        desenho.text((x + 12, y + ALTURA - FAIXA + 8), rotulo, fill="white", font=fonte)
    saida = io.BytesIO()
    quadro.save(saida, "PNG")
    return Imagem("image/png", saida.getvalue())


def _peca(imagem: Imagem) -> Image.Image:
    try:
        peca = Image.open(io.BytesIO(imagem.dados)).convert("RGB")
    except (UnidentifiedImageError, OSError):
        # Foto que não baixou: fica o espaço cinza (com o preço, na Sugestão).
        return Image.new("RGB", (LARGURA, ALTURA), "lightgray")
    peca.thumbnail((LARGURA, ALTURA))
    fundo = Image.new("RGB", (LARGURA, ALTURA), "white")
    fundo.paste(peca, ((LARGURA - peca.width) // 2, (ALTURA - peca.height) // 2))
    return fundo


def _fonte() -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return ImageFont.load_default(size=26)
