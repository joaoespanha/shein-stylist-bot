"""Cartela em imagem: a estação, as cores que valorizam a Usuária e as que brilham menos."""

import io
import math
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

from stylist_bot.imagem import Imagem

COLUNAS = 4
MARGEM = 24
LARGURA = 840
AMOSTRA = (LARGURA - (COLUNAS + 1) * MARGEM) // COLUNAS
"""Lado de cada amostra das cores da Cartela."""
ALTURA_DA_AMOSTRA = 130
ROTULO = 40
"""Espaço do nome da cor, embaixo da amostra."""
TOPO = 90
AMOSTRA_A_EVITAR = (120, 70)
RODAPE = 70
FUNDO = "#FAF7F2"
TINTA = "#2B2B2B"
AVISO_NA_IMAGEM = "É só uma brincadeira: use o que te deixar feliz."
FONTE_COM_ACENTO = "DejaVuSans.ttf"
"""Procurada nas pastas de fonte do sistema (o Dockerfile instala fonts-dejavu-core). Sem ela, a
Cartela sai com a fonte embutida do Pillow, que não desenha acento."""

Fonte = ImageFont.FreeTypeFont | ImageFont.ImageFont


@dataclass(frozen=True)
class Cor:
    nome: str
    hexa: str
    """No formato #RRGGBB; vazio numa cor a evitar sem hex válido, que fica sem amostra."""


def desenhar(estacao: str, cores: list[Cor], evitar: list[Cor]) -> Imagem:
    evitar = [cor for cor in evitar if cor.hexa]
    linhas = math.ceil(len(cores) / COLUNAS)
    altura_das_cores = linhas * (ALTURA_DA_AMOSTRA + ROTULO + MARGEM)
    altura_do_evitar = (60 + AMOSTRA_A_EVITAR[1] + ROTULO) if evitar else 0
    altura = TOPO + altura_das_cores + altura_do_evitar + RODAPE
    quadro = Image.new("RGB", (LARGURA, altura), FUNDO)
    desenho = ImageDraw.Draw(quadro)
    titulo, texto, pequeno = _fonte(40), _fonte(22), _fonte(20)

    def rotulo(nome: str, tamanho: int, largura: int) -> tuple[str, Fonte]:
        """O nome numa fonte que cabe embaixo da amostra: diminui até caber."""
        fonte = _fonte(tamanho)
        while tamanho > 12 and desenho.textlength(nome, font=fonte) > largura:
            tamanho -= 2
            fonte = _fonte(tamanho)
        return nome, fonte

    desenho.text((MARGEM, 24), estacao, fill=TINTA, font=titulo)
    for posicao, cor in enumerate(cores):
        x = MARGEM + (posicao % COLUNAS) * (AMOSTRA + MARGEM)
        y = TOPO + (posicao // COLUNAS) * (ALTURA_DA_AMOSTRA + ROTULO + MARGEM)
        desenho.rounded_rectangle((x, y, x + AMOSTRA, y + ALTURA_DA_AMOSTRA), 12, fill=cor.hexa)
        nome, fonte = rotulo(cor.nome, 22, AMOSTRA - 4)
        desenho.text((x + 4, y + ALTURA_DA_AMOSTRA + 8), nome, fill=TINTA, font=fonte)
    if evitar:
        y = TOPO + altura_das_cores + 10
        desenho.text((MARGEM, y), "Brilham menos perto do rosto", fill=TINTA, font=texto)
        y += 40
        largura, alto = AMOSTRA_A_EVITAR
        for posicao, cor in enumerate(evitar):
            x = MARGEM + posicao * (largura + MARGEM)
            desenho.rectangle((x, y, x + largura, y + alto), fill=cor.hexa)
            # Um risco fino no canto: dá para ver a cor inteira e saber que é para evitar.
            risco = _contraste(cor.hexa)
            desenho.line((x + largura - 24, y + 4, x + largura - 4, y + 24), fill=risco, width=4)
            desenho.line((x + largura - 24, y + 24, x + largura - 4, y + 4), fill=risco, width=4)
            nome, fonte = rotulo(cor.nome, 20, largura + MARGEM - 4)
            desenho.text((x + 2, y + alto + 6), nome, fill=TINTA, font=fonte)
    desenho.text((MARGEM, altura - RODAPE + 22), AVISO_NA_IMAGEM, fill=TINTA, font=pequeno)
    saida = io.BytesIO()
    quadro.save(saida, "PNG")
    return Imagem("image/png", saida.getvalue())


def _contraste(hexa: str) -> str:
    """Tinta escura sobre cor clara (azul gelo, branco), clara sobre cor escura."""
    r, g, b = (int(hexa[i : i + 2], 16) for i in (1, 3, 5))
    return TINTA if 0.299 * r + 0.587 * g + 0.114 * b > 150 else FUNDO


def _fonte(tamanho: int) -> Fonte:
    try:
        return ImageFont.truetype(FONTE_COM_ACENTO, tamanho)
    except OSError:
        return ImageFont.load_default(size=tamanho)

