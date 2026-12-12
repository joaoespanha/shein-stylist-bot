"""Moodboard: colagem 2x2 das Sugestões com o preço em cada peça."""

import io

from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError

from stylist_bot.imagem import Imagem
from stylist_bot.sugestoes import Escolha, reais

LARGURA, ALTURA = 405, 552
"""Tamanho da miniatura da Shein."""
FAIXA = 44


def montar(escolhas: list[Escolha], imagens: list[Imagem]) -> Imagem:
    """Recebe as Escolhas e a imagem de cada uma, na mesma ordem."""
    quadro = Image.new("RGB", (2 * LARGURA, 2 * ALTURA), "white")
    fonte = _fonte()
    for posicao, (escolha, imagem) in enumerate(zip(escolhas, imagens, strict=True)):
        x, y = (posicao % 2) * LARGURA, (posicao // 2) * ALTURA
        quadro.paste(_peca(imagem), (x, y))
        desenho = ImageDraw.Draw(quadro)
        desenho.rectangle((x, y + ALTURA - FAIXA, x + LARGURA, y + ALTURA), fill="black")
        desenho.text(
            (x + 12, y + ALTURA - FAIXA + 8),
            f"{posicao + 1}. R$ {reais(escolha.produto.preco)}",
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
