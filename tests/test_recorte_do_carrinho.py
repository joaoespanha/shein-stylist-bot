"""Recorte das peças dos prints do carrinho: cada item que fica no Raio-X vira uma Referência
com a foto dele, recortada do print onde o modelo disse que ela está."""

import io
from typing import Any

from conftest import CHAT_LIBERADO, ModeloFalso, chamar
from PIL import Image, ImageDraw
from test_raio_x import item, leitura, pedir_raio_x

from stylist_bot import recorte
from stylist_bot.carrinho import Foto, Print
from stylist_bot.imagem import Imagem
from stylist_bot.stylist import Stylist

VERMELHO = (220, 20, 20)
AZUL = (20, 20, 220)
VESTIDO_PAETE = item(1, "Vestido paetê", 99.90, categoria="festas")
"""Parecido com "vestido de festa": fica esperando a pergunta de Categoria."""


def print_com_pecas(*pecas: tuple[tuple[int, int, int, int], tuple[int, int, int]]) -> Print:
    """Um print de 600x1200 em branco, com cada peça pintada na caixa dela."""
    figura = Image.new("RGB", (600, 1200), "white")
    desenho = ImageDraw.Draw(figura)
    for caixa, cor in pecas:
        desenho.rectangle(caixa, fill=cor)
    saida = io.BytesIO()
    figura.save(saida, "PNG")
    return Print(media_type="image/png", dados=saida.getvalue())


def com_foto(
    dados: dict[str, Any], print_: int, esquerda: int, topo: int, direita: int, base: int
) -> dict[str, Any]:
    """O item como o modelo lê, com a caixa da foto da peça em pixels do print."""
    caixa = {"esquerda": esquerda, "topo": topo, "direita": direita, "base": base}
    return {**dados, "foto": {"print": print_, **caixa}}


def abrir(dados: bytes) -> Image.Image:
    return Image.open(io.BytesIO(dados)).convert("RGB")


def cor_do_meio(figura: Image.Image) -> tuple[int, int, int]:
    r, g, b = figura.getpixel((figura.width // 2, figura.height // 2))  # type: ignore[misc]
    return r, g, b


def perto(cor: tuple[int, int, int], esperada: tuple[int, int, int]) -> bool:
    return all(abs(a - b) < 30 for a, b in zip(cor, esperada, strict=True))


async def test_item_que_fica_no_raio_x_vira_referencia_com_o_recorte_e_aparece_no_meusgostos(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_print(CHAT_LIBERADO, print_com_pecas(((100, 200, 299, 499), VERMELHO)))
    stylist.guardar_print(CHAT_LIBERADO, print_com_pecas(((300, 600, 499, 899), AZUL)))
    modelo.leituras.append(
        leitura(
            [
                com_foto(item(1, "Vestido vermelho", 59, categoria="praia"), 1, 100, 200, 300, 500),
                com_foto(item(2, "Saia azul", 49, categoria="praia"), 2, 300, 600, 500, 900),
            ]
        )
    )

    await pedir_raio_x(stylist)

    praia = stylist.banco.categoria(CHAT_LIBERADO, "praia", imagens=2)
    assert praia is not None
    # As mais recentes primeiro: a saia, depois o vestido, cada uma do seu print.
    saia, vestido = (abrir(r.imagem.dados) for r in praia.referencias if r.imagem is not None)
    assert vestido.size == (200, 300) and perto(cor_do_meio(vestido), VERMELHO)
    assert saia.size == (200, 300) and perto(cor_do_meio(saia), AZUL)
    assert [r.descricao for r in praia.referencias] == [
        "Do carrinho: Saia azul: descrição de saia azul",
        "Do carrinho: Vestido vermelho: descrição de vestido vermelho",
    ]
    [gosto] = [g for g in stylist.meus_gostos(CHAT_LIBERADO) or [] if g.titulo == "praia"]
    assert len(gosto.referencias) == 2


async def test_recorte_ruim_e_descartado_e_o_item_vira_sinal_em_texto_assim_mesmo(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_print(CHAT_LIBERADO, print_com_pecas(((100, 200, 299, 499), VERMELHO)))
    modelo.leituras.append(
        leitura(
            [
                # Um ícone, não a foto da peça.
                com_foto(item(1, "Brinco", 9.90, categoria="praia"), 1, 10, 10, 30, 30),
                # A tela inteira.
                com_foto(item(2, "Biquíni", 59.90, categoria="praia"), 1, 0, 0, 600, 1200),
                # Uma faixa: uma linha de texto do carrinho.
                com_foto(item(3, "Canga", 29.90, categoria="praia"), 1, 0, 500, 600, 560),
                # Um print que ela não mandou.
                com_foto(item(4, "Chapéu", 39.90, categoria="praia"), 3, 100, 200, 300, 500),
                # Caixa de trás pra frente.
                com_foto(item(5, "Saída", 69.90, categoria="praia"), 1, 300, 500, 100, 200),
                # O modelo não viu a foto.
                item(6, "Bolsa de palha", 29.90, categoria="praia"),
            ]
        )
    )

    _, leitura_de_estilo = await pedir_raio_x(stylist)

    assert "- praia: itens 1, 2, 3, 4, 5 e 6" in leitura_de_estilo
    assert len(stylist.banco.buscar_sinais(CHAT_LIBERADO)) == 6
    praia = stylist.banco.categoria(CHAT_LIBERADO, "praia")
    assert praia is not None and praia.referencias == []


async def test_print_que_nao_abre_como_imagem_nao_quebra_o_raio_x(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_print(CHAT_LIBERADO, Print(media_type="image/jpeg", dados=b"corrompido"))
    modelo.leituras.append(
        leitura([com_foto(item(1, "Vestido", 59.90, categoria="praia"), 1, 100, 200, 300, 500)])
    )

    _, leitura_de_estilo = await pedir_raio_x(stylist)

    assert "- praia: item 1" in leitura_de_estilo
    praia = stylist.banco.categoria(CHAT_LIBERADO, "praia")
    assert praia is not None and praia.referencias == []


def test_print_grande_que_a_api_reduz_tem_a_caixa_levada_de_volta_ao_tamanho_do_print() -> None:
    # O exemplo da documentação da API: 3840x2160 chega ao modelo como 2576x1449.
    assert recorte.tamanho_visto(3840, 2160) == (2576, 1449)
    assert recorte.tamanho_visto(1280, 590) == (1280, 590)
    figura = Image.new("RGB", (3840, 2160), "white")
    ImageDraw.Draw(figura).rectangle((1920, 1080, 2495, 1655), fill=VERMELHO)
    saida = io.BytesIO()
    figura.save(saida, "PNG")
    escala = 2576 / 3840
    # A caixa do quadrado vermelho como o modelo a vê, no print reduzido.
    foto = Foto(1, 1920 * escala, 1080 * escala, 2496 * escala, 1656 * escala)

    imagem = recorte.recortar([Print("image/png", saida.getvalue())], foto)

    assert imagem is not None
    pedaco = abrir(imagem.dados)
    assert abs(pedaco.width - 576) <= 2 and abs(pedaco.height - 576) <= 2
    assert perto(cor_do_meio(pedaco), VERMELHO)


async def test_recorte_de_item_que_espera_a_pergunta_de_categoria_vai_junto_com_a_resposta(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.banco.definir_resumo(CHAT_LIBERADO, "vestido de festa", "brilho")
    stylist.guardar_print(CHAT_LIBERADO, print_com_pecas(((100, 200, 299, 499), VERMELHO)))
    modelo.leituras.append(leitura([com_foto(VESTIDO_PAETE, 1, 100, 200, 300, 500)]))
    await pedir_raio_x(stylist)
    festa = stylist.banco.categoria(CHAT_LIBERADO, "vestido de festa")
    assert festa is not None and festa.referencias == []
    modelo.turnos = [chamar("confirmar_categoria_do_carrinho", sugerida="festas", juntar=True)]

    await stylist.responder(CHAT_LIBERADO, "junta sim")

    festa = stylist.banco.categoria(CHAT_LIBERADO, "vestido de festa")
    assert festa is not None
    [referencia] = festa.referencias
    assert referencia.descricao == "Do carrinho: Vestido paetê: descrição de vestido paetê"
    assert referencia.imagem is not None
    assert perto(cor_do_meio(abrir(referencia.imagem.dados)), VERMELHO)


async def test_pergunta_de_categoria_descartada_leva_o_recorte_junto(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.banco.definir_resumo(CHAT_LIBERADO, "vestido de festa", "brilho")
    stylist.guardar_print(CHAT_LIBERADO, print_com_pecas(((100, 200, 299, 499), VERMELHO)))
    modelo.leituras.append(leitura([com_foto(VESTIDO_PAETE, 1, 100, 200, 300, 500)]))
    await pedir_raio_x(stylist)
    # Um Raio-X novo descarta a pergunta do anterior: o Sinal dela fica sem Categoria.
    stylist.guardar_print(CHAT_LIBERADO, print_com_pecas())
    modelo.leituras.append(leitura([item(1, "Saia", 49.90, categoria="vestido de festa")]))
    await pedir_raio_x(stylist)
    modelo.turnos = [chamar("confirmar_categoria_do_carrinho", sugerida="festas", juntar=True)]

    await stylist.responder(CHAT_LIBERADO, "junta sim")

    festa = stylist.banco.categoria(CHAT_LIBERADO, "vestido de festa")
    assert festa is not None and festa.referencias == []


def test_print_girado_pelo_exif_e_recortado_de_pe_como_o_modelo_o_ve() -> None:
    # De pé, 600x1200 com a peça vermelha; guardado deitado, com o EXIF mandando girar.
    de_pe = Image.new("RGB", (600, 1200), "white")
    ImageDraw.Draw(de_pe).rectangle((100, 200, 299, 499), fill=VERMELHO)
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientação: girar 90 graus no sentido horário para ver.
    saida = io.BytesIO()
    de_pe.transpose(Image.Transpose.ROTATE_90).save(saida, "JPEG", exif=exif)

    imagem = recorte.recortar([Print("image/jpeg", saida.getvalue())], Foto(1, 100, 200, 300, 500))

    assert imagem is not None
    pedaco = abrir(imagem.dados)
    assert pedaco.size == (200, 300) and perto(cor_do_meio(pedaco), VERMELHO)


async def test_referencias_de_sinal_forte_vem_antes_dos_recortes_do_carrinho(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    # Um "amei" antigo: Referência com foto, ligada a um Sinal forte.
    amada = Imagem("image/jpeg", b"foto que ela amou")
    referencia_id = stylist.banco.guardar_referencia(CHAT_LIBERADO, "praia", "biquíni", amada)
    stylist.banco.registrar_sinal(CHAT_LIBERADO, "praia", "forte", "amou", referencia_id)
    # Depois, um carrinho com 4 peças da praia, cada uma com o seu recorte.
    caixas = [(50, 50, 249, 349), (300, 50, 499, 349), (50, 600, 249, 899), (300, 600, 499, 899)]
    cores = [VERMELHO, AZUL, (20, 160, 20), (200, 200, 20)]
    stylist.guardar_print(CHAT_LIBERADO, print_com_pecas(*zip(caixas, cores, strict=True)))
    modelo.leituras.append(
        leitura(
            [
                com_foto(item(n, f"Peça {n}", 30, categoria="praia"), 1, x0, y0, x1 + 1, y1 + 1)
                for n, (x0, y0, x1, y1) in enumerate(caixas, start=1)
            ]
        )
    )

    await pedir_raio_x(stylist)

    # As Sugestões olham as 3 primeiras com imagem; o /meusgostos, as 4.
    praia = stylist.banco.categoria(CHAT_LIBERADO, "praia", imagens=3)
    assert praia is not None
    com_imagem = [r for r in praia.referencias if r.imagem is not None]
    assert com_imagem[0].imagem == amada
    # Entre os recortes, os mais recentes primeiro.
    assert [r.descricao for r in com_imagem[1:]] == [
        "Do carrinho: Peça 4: descrição de peça 4",
        "Do carrinho: Peça 3: descrição de peça 3",
    ]
    [gosto] = [g for g in stylist.meus_gostos(CHAT_LIBERADO) or [] if g.titulo == "praia"]
    assert gosto.referencias[0] == amada and len(gosto.referencias) == 4
