"""Moodboard: colagem 2x2 das Sugestões com o preço em cada peça."""

import io
from decimal import Decimal

from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError

from stylist_bot.imagem import Imagem

LARGURA, ALTURA = 405, 552
"""Tamanho da miniatura da Shein."""
FAIXA = 44


def reais(valor: Decimal) -> str:
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def montar(precos: list[Decimal], imagens: list[Imagem]) -> Imagem:
    """Recebe o preço e a imagem de cada peça, na mesma ordem."""
    quadro = Image.new("RGB", (2 * LARGURA, 2 * ALTURA), "white")
    fonte = _fonte()
    for posicao, (preco, imagem) in enumerate(zip(precos, imagens, strict=True)):
        x, y = (posicao % 2) * LARGURA, (posicao // 2) * ALTURA
        quadro.paste(_peca(imagem), (x, y))
        desenho = ImageDraw.Draw(quadro)
        desenho.rectangle((x, y + ALTURA - FAIXA, x + LARGURA, y + ALTURA), fill="black")
        desenho.text(
            (x + 12, y + ALTURA - FAIXA + 8),
            f"{posicao + 1}. R$ {reais(preco)}",
            fill="white",
            font=fonte,
        )
    saida = io.BytesIO()
    quadro.save(saida, "PNG")
    return Imagem("image/png", saida.getvalue())


def _peca(imagem: Imagem) -> Image.Image:
    try:
        peca = Image.open(io.BytesIO(imagem.dados)).convert("RGB")
    except (UnidentifiedImageError, OSError):
        # Foto que não baixou: fica o espaço cinza, com o preço.
        return Image.new("RGB", (LARGURA, ALTURA), "lightgray")
    peca.thumbnail((LARGURA, ALTURA))
    fundo = Image.new("RGB", (LARGURA, ALTURA), "white")
    fundo.paste(peca, ((LARGURA - peca.width) // 2, (ALTURA - peca.height) // 2))
    return fundo


def _fonte() -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return ImageFont.load_default(size=26)
