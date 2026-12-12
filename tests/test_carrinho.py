"""Estimativa de imposto e divisão em pedidos, com exemplos calculados à mão."""

from decimal import Decimal

from stylist_bot.carrinho import Item, dividir, estimar

CAMBIO = Decimal("5.00")  # limite de US$ 50 = R$ 250,00
ICMS_20 = Decimal("0.20")


def item(numero: int, preco: str, nacional: bool = False) -> Item:
    return Item(
        numero=numero,
        nome=f"peça {numero}",
        preco=Decimal(preco),
        tamanho="M",
        vendedor_nacional=nacional,
    )


def test_abaixo_do_limite_so_paga_icms_calculado_por_dentro() -> None:
    # R$ 150 + R$ 10 de frete = R$ 160; ICMS por dentro: 160 / 0,8 - 160 = R$ 40.
    estimativa = estimar([item(1, "100"), item(2, "50")], Decimal("10"), CAMBIO, ICMS_20)

    assert estimativa.importados == Decimal("160")
    assert estimativa.imposto_importacao == 0
    assert estimativa.icms == Decimal("40")
    assert estimativa.total == Decimal("200")
    assert estimativa.limite_reais == Decimal("250")
    assert not estimativa.acima_do_limite


def test_acima_do_limite_entra_imposto_de_importacao_de_60_com_desconto_de_20_dolares() -> None:
    # R$ 350 > R$ 250. II: 60% de 350 = 210, menos US$ 20 (R$ 100) = R$ 110.
    # ICMS por dentro sobre 350 + 110 = 460: 460 / 0,8 - 460 = R$ 115.
    estimativa = estimar([item(1, "200"), item(2, "150")], Decimal("0"), CAMBIO, ICMS_20)

    assert estimativa.acima_do_limite
    assert estimativa.imposto_importacao == Decimal("110")
    assert estimativa.icms == Decimal("115")
    assert estimativa.total == Decimal("575")


def test_vendedor_nacional_fica_fora_do_imposto_e_do_limite() -> None:
    # Só os R$ 100 importados pagam ICMS (R$ 25); os R$ 200 nacionais entram pelo preço.
    itens = [item(1, "100"), item(2, "200", nacional=True)]

    estimativa = estimar(itens, Decimal("0"), CAMBIO, ICMS_20)

    assert estimativa.importados == Decimal("100")
    assert estimativa.nacionais == Decimal("200")
    assert not estimativa.acima_do_limite
    assert estimativa.icms == Decimal("25")
    assert estimativa.total == Decimal("325")


def test_divide_os_importados_em_pedidos_abaixo_do_limite() -> None:
    itens = [
        item(1, "200"),
        item(2, "150"),
        item(3, "90"),
        item(4, "40"),
        item(5, "300", nacional=True),  # não entra em pedido nenhum: não paga imposto
        item(6, "260"),  # sozinho já passa de R$ 250: vai num pedido só dele
    ]

    pedidos = dividir(itens, Decimal("0"), CAMBIO)

    assert [[i.numero for i in pedido] for pedido in pedidos] == [[1, 4], [2, 3], [6]]


def test_cada_pedido_da_divisao_fica_abaixo_do_limite_contando_o_frete() -> None:
    # Itens somam R$ 240, abaixo de R$ 250, mas com R$ 20 de frete o pedido passa.
    # Cada pedido novo também paga frete: sobram R$ 230 por pedido para os itens.
    pedidos = dividir([item(1, "120"), item(2, "120")], Decimal("20"), CAMBIO)

    assert [[i.numero for i in pedido] for pedido in pedidos] == [[1], [2]]
