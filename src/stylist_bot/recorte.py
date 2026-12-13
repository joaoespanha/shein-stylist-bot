"""Recorte da foto de cada item do carrinho, do print onde o modelo disse que ela está.

O modelo devolve a caixa em pixels da imagem que ele vê: o print já reduzido pela API, se
passou do limite do modelo. A conta de `tamanho_visto` é a da API, e a caixa volta para o
tamanho do print antes de recortar. Recorte que não parece a foto de uma peça é descartado:
o item continua virando Sinal, só sem imagem."""

import io
import logging
import math

from PIL import Image, UnidentifiedImageError

from stylist_bot.carrinho import Foto, Print
from stylist_bot.imagem import Imagem

LADO_MAXIMO = 2576
VISUAIS_MAXIMOS = 4784
"""Limites de imagem do modelo do Raio-X (`claude.MODELO`), no tier de alta resolução da API.
Um modelo de outro tier reduz o print para outro tamanho e desalinha as caixas."""
PIXELS_POR_VISUAL = 28

LADO_MINIMO = 48
"""Em pixels do print: menor que isso é um ícone ou um pedaço de texto, não a foto da peça."""
PROPORCAO_MAXIMA = 4
"""Lado maior sobre o menor: foto de produto é retrato ou quadrada, não uma faixa."""
FRACAO_MAXIMA_DO_PRINT = 0.6
"""Uma caixa que pega quase o print todo é a tela inteira, não a foto de um item."""

log = logging.getLogger(__name__)


def tamanho_visto(largura: int, altura: int) -> tuple[int, int]:
    """O tamanho a que a API reduz uma imagem antes de o modelo vê-la (sem o enchimento)."""

    def cabe(w: int, h: int) -> bool:
        return (
            math.ceil(w / PIXELS_POR_VISUAL) * PIXELS_POR_VISUAL <= LADO_MAXIMO
            and math.ceil(h / PIXELS_POR_VISUAL) * PIXELS_POR_VISUAL <= LADO_MAXIMO
            and math.ceil(w / PIXELS_POR_VISUAL) * math.ceil(h / PIXELS_POR_VISUAL)
            <= VISUAIS_MAXIMOS
        )

    if cabe(largura, altura):
        return largura, altura
    if altura > largura:
        h, w = tamanho_visto(altura, largura)
        return w, h
    proporcao = largura / altura
    cabe_ate, nao_cabe = 1, largura
    while cabe_ate + 1 < nao_cabe:
        meio = (cabe_ate + nao_cabe) // 2
        if cabe(meio, max(round(meio / proporcao), 1)):
            cabe_ate = meio
        else:
            nao_cabe = meio
    return cabe_ate, max(round(cabe_ate / proporcao), 1)


def recortar(prints: list[Print], foto: Foto | None) -> Imagem | None:
    """A foto do item recortada do print; None se não há caixa ou ela não parece uma foto.

    Nunca levanta: um recorte que falha não pode impedir o item de virar Sinal."""
    if foto is None or not 1 <= foto.print <= len(prints):
        return None
    try:
        return _recortar(prints[foto.print - 1], foto)
    except (UnidentifiedImageError, OSError):
        log.warning("Print %d não abriu para o recorte", foto.print)
    except Exception:
        log.exception("Recorte do print %d falhou", foto.print)
    return None


def _recortar(print_: Print, foto: Foto) -> Imagem | None:
    with Image.open(io.BytesIO(print_.dados)) as figura:
        largura, altura = figura.size
        vista_w, vista_h = tamanho_visto(largura, altura)
        escala_x, escala_y = largura / vista_w, altura / vista_h
        esquerda = round(min(max(foto.esquerda, 0), vista_w) * escala_x)
        direita = round(min(max(foto.direita, 0), vista_w) * escala_x)
        topo = round(min(max(foto.topo, 0), vista_h) * escala_y)
        base = round(min(max(foto.base, 0), vista_h) * escala_y)
        w, h = direita - esquerda, base - topo
        if (
            min(w, h) < LADO_MINIMO
            or max(w, h) > PROPORCAO_MAXIMA * min(w, h)
            or w * h > FRACAO_MAXIMA_DO_PRINT * largura * altura
        ):
            return None
        saida = io.BytesIO()
        figura.convert("RGB").crop((esquerda, topo, direita, base)).save(saida, "JPEG", quality=85)
    return Imagem(media_type="image/jpeg", dados=saida.getvalue())
