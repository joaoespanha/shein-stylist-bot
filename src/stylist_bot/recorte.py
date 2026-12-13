"""Recorte da foto de cada item do carrinho, do print onde o modelo disse que ela está.

O modelo devolve a caixa em pixels da imagem que ele vê: o print já reduzido pela API, se
passou do limite do modelo. A conta de `tamanho_visto` é a da API, e a caixa volta para o
tamanho do print antes de recortar. Recorte que não parece a foto de uma peça é descartado:
o item continua virando Sinal, só sem imagem."""

import io
import logging
import math

from PIL import Image, ImageOps, UnidentifiedImageError

from stylist_bot.carrinho import Foto, Print
from stylist_bot.imagem import Imagem

LADO_MAXIMO = 2576
"""Limite do lado da imagem do modelo do Raio-X (`claude.MODELO`), no tier de alta resolução
da API. Um modelo de outro tier reduz o print para outro tamanho e desalinha as caixas."""
VISUAIS_MAXIMOS = 4784
"""Limite de tokens visuais por imagem do mesmo tier."""
PIXELS_POR_VISUAL = 28
"""Cada quadrado de 28x28 pixels é um token visual."""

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


def abrir(print_: Print) -> Image.Image:
    """O print de pé, como a API o mostra ao modelo: ela aplica a orientação do EXIF."""
    with Image.open(io.BytesIO(print_.dados)) as figura:
        return ImageOps.exif_transpose(figura).convert("RGB")


def recortar(prints: list[Print], foto: Foto | None) -> Imagem | None:
    """A foto do item recortada do print; None se não há caixa ou ela não parece uma foto.

    Nunca levanta: um recorte que falha não pode impedir o item de virar Sinal."""
    if foto is None or not 1 <= foto.print <= len(prints):
        return None
    try:
        return _recortar(abrir(prints[foto.print - 1]), foto)
    except (UnidentifiedImageError, OSError):
        log.warning("Print %d não abriu para o recorte", foto.print)
    except Exception:
        log.exception("Recorte do print %d falhou", foto.print)
    return None


def _recortar(figura: Image.Image, foto: Foto) -> Imagem | None:
    largura, altura = figura.size
    vista = tamanho_visto(largura, altura)

    def no_print(valor: float, eixo: int) -> int:
        """Um lado da caixa, preso dentro do print visto e levado ao tamanho do print."""
        return round(min(max(valor, 0), vista[eixo]) * figura.size[eixo] / vista[eixo])

    esquerda, direita = no_print(foto.esquerda, 0), no_print(foto.direita, 0)
    topo, base = no_print(foto.topo, 1), no_print(foto.base, 1)
    w, h = direita - esquerda, base - topo
    if (
        min(w, h) < LADO_MINIMO
        or max(w, h) > PROPORCAO_MAXIMA * min(w, h)
        or w * h > FRACAO_MAXIMA_DO_PRINT * largura * altura
    ):
        return None
    saida = io.BytesIO()
    figura.crop((esquerda, topo, direita, base)).save(saida, "JPEG", quality=85)
    return Imagem(media_type="image/jpeg", dados=saida.getvalue())
