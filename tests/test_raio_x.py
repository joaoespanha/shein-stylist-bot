"""Raio-X do carrinho pelo núcleo do bot: prints acumulados, leitura do modelo e a resposta."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from conftest import (
    CHAT_ESTRANHO,
    CHAT_LIBERADO,
    OUTRO_CHAT_LIBERADO,
    PERSONA,
    CambioFalso,
    ModeloFalso,
    novo_stylist,
)

from stylist_bot import raio_x
from stylist_bot.carrinho import Cotacao, Print
from stylist_bot.stylist import Stylist


def item(
    numero: int,
    nome: str,
    preco: float,
    tamanho: str = "M",
    nacional: bool = False,
    tipo_de_peca: str = "vestido",
    categoria: str = "casual",
    descricao: str = "",
) -> dict[str, Any]:
    return {
        "numero": numero,
        "nome": nome,
        "preco": preco,
        "tamanho": tamanho,
        "vendedor_nacional": nacional,
        "tipo_de_peca": tipo_de_peca,
        "descricao": descricao or f"descrição de {nome.lower()}",
        "categoria": categoria,
        # Sem foto: o print 0 não existe. Ver test_recorte_do_carrinho.
        "foto": {"print": 0, "esquerda": 0, "topo": 0, "direita": 0, "base": 0},
    }


def leitura(itens: list[dict[str, Any]], frete: float = 0, **resto: Any) -> dict[str, Any]:
    """O JSON que o modelo devolve ao ler os prints (só itens e frete, se nada mais for dado)."""
    return {
        "comentario": "Bora pro Raio-X.",
        "itens": itens,
        "frete": frete,
        "repetidos": [],
        "looks": [],
        "se_comprar_so": {"itens": [], "motivo": ""},
        "cortar": [],
        "leitura_de_estilo": "Seu carrinho é leve e solar.",
        **resto,
    }


def print_do_carrinho(n: int) -> Print:
    return Print(media_type="image/jpeg", dados=f"print {n}".encode())


async def pedir_raio_x(stylist: Stylist, chat_id: int = CHAT_LIBERADO) -> list[str]:
    """As mensagens que o Raio-X manda: o Raio-X e, se houver, a Leitura de estilo."""
    mensagens = await stylist.fazer_raio_x(chat_id)
    assert mensagens is not None
    return mensagens


async def raio_x_de(stylist: Stylist) -> str:
    return (await pedir_raio_x(stylist))[0]


async def test_prints_se_acumulam_por_chat_ate_o_raio_x_mesmo_depois_de_reiniciar(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    antes = novo_stylist(caminho_banco, modelo)
    assert antes.guardar_print(CHAT_LIBERADO, print_do_carrinho(1)) == 1
    assert antes.guardar_print(CHAT_LIBERADO, print_do_carrinho(2)) == 2
    assert antes.guardar_print(OUTRO_CHAT_LIBERADO, print_do_carrinho(9)) == 1

    depois = novo_stylist(caminho_banco, modelo)
    assert depois.guardar_print(CHAT_LIBERADO, print_do_carrinho(3)) == 3


def test_print_de_chat_nao_liberado_e_ignorado(stylist: Stylist) -> None:
    assert stylist.guardar_print(CHAT_ESTRANHO, print_do_carrinho(1)) is None


async def test_raio_x_le_todos_os_prints_e_responde_o_raio_x(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    for n in (1, 2, 3):
        stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(n))
    modelo.leituras = [
        leitura(
            [
                item(1, "Vestido midi floral", 59.90),
                item(2, "Vestido midi floral", 59.90),
                item(3, "Rasteirinha dourada", 39.90, tamanho="37"),
                item(4, "Bolsa de palha", 29.90, tamanho="Único"),
            ],
            repetidos=[{"itens": [1, 2], "comentario": "o mesmo vestido duas vezes"}],
            looks=[{"itens": [1, 3, 4], "ocasiao": "praia", "comentario": "leve e solar"}],
            se_comprar_so={"itens": [1, 3], "motivo": "o vestido vira look com a rasteirinha"},
        )
    ]

    raio_x = await raio_x_de(stylist)

    [chamada] = modelo.chamadas_com_prints
    assert chamada.prints == [print_do_carrinho(n) for n in (1, 2, 3)]
    assert PERSONA in chamada.system
    assert "Bora pro Raio-X." in raio_x
    assert "1. Vestido midi floral (M): R$ 59,90" in raio_x
    assert "3. Rasteirinha dourada (37): R$ 39,90" in raio_x
    assert "1 e 2: o mesmo vestido duas vezes" in raio_x
    assert "1 + 3 + 4 (praia): leve e solar" in raio_x
    assert "Se comprar só 2, compra esses: 1 e 3. O vestido vira look com a rasteirinha" in raio_x
    # R$ 189,60 de itens; ICMS por dentro de 20%: 189,60 / 0,8 = R$ 237,00.
    assert "Total estimado: R$ 237,00" in raio_x
    assert "ICMS (20%): R$ 47,40" in raio_x
    assert "estimativa" in raio_x.lower()
    assert "Limite de isenção" not in raio_x


async def test_depois_do_raio_x_os_prints_recomecam_e_a_conversa_lembra_dele(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    modelo.leituras = [leitura([item(1, "Saia jeans", 49.90)])]
    mensagens = await pedir_raio_x(stylist)

    assert stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(2)) == 1
    await stylist.responder(CHAT_LIBERADO, "e a saia, combina com o quê?")
    # O Raio-X e a Leitura de estilo entram juntos, numa mensagem só da stylist.
    assert modelo.chamadas[-1].mensagens[-2:] == [
        {"role": "assistant", "content": "\n\n".join(mensagens)},
        {"role": "user", "content": "e a saia, combina com o quê?"},
    ]


async def test_raio_x_sem_prints_pede_os_prints_sem_chamar_o_modelo(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    [resposta] = await pedir_raio_x(stylist)

    assert "print" in resposta
    assert modelo.chamadas_com_prints == []
    assert await stylist.fazer_raio_x(CHAT_ESTRANHO) is None


async def test_item_de_vendedor_nacional_fica_fora_do_imposto(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    modelo.leituras = [
        leitura(
            [item(1, "Top canelado", 40.00), item(2, "Short alfaiataria", 70.00, nacional=True)]
        )
    ]

    raio_x = await raio_x_de(stylist)

    assert "2. Short alfaiataria (M): R$ 70,00, vendedor nacional" in raio_x
    # Só os R$ 40 pagam ICMS (R$ 10); o short entra pelo preço: 40 + 10 + 70.
    assert "ICMS (20%): R$ 10,00" in raio_x
    assert "Total estimado: R$ 120,00" in raio_x


async def test_acima_de_50_dolares_sugere_dividir_o_pedido_com_o_limite_em_reais(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    # Câmbio falso de R$ 5,00: o limite é R$ 250,00.
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    modelo.leituras = [
        leitura(
            [
                item(1, "Vestido longo", 200.00),
                item(2, "Macaquinho", 150.00),
                item(3, "Blusa ombro a ombro", 90.00),
                item(4, "Brinco argola", 40.00),
            ]
        )
    ]

    raio_x = await raio_x_de(stylist)

    assert "Limite de isenção (US$ 50 com frete, uns R$ 250,00)" in raio_x
    assert "- Pedido 1: itens 1 e 4 (R$ 240,00)" in raio_x
    assert "- Pedido 2: itens 2 e 3 (R$ 240,00)" in raio_x
    # Cada pedido de R$ 240 paga só ICMS: 240 / 0,8 = R$ 300; dois pedidos = R$ 600.
    assert "cai para uns R$ 600,00" in raio_x


async def test_falha_na_ptax_usa_o_cambio_de_reserva_sem_quebrar_o_raio_x(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    reserva = CambioFalso(Cotacao(Decimal("5.50"), data=None, reserva=True))
    stylist = novo_stylist(caminho_banco, modelo, reserva)
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    modelo.leituras = [leitura([item(1, "Saia midi", 80.00)])]

    raio_x = await raio_x_de(stylist)

    assert "Câmbio de reserva (a PTAX não respondeu): R$ 5,50 por dólar." in raio_x
    assert "Total estimado: R$ 100,00" in raio_x


async def test_aliquota_de_icms_vem_do_estado_no_perfil_global(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.banco.definir_no_perfil_global(CHAT_LIBERADO, "estado", "São Paulo")
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    modelo.leituras = [leitura([item(1, "Cropped", 83.00)])]

    raio_x = await raio_x_de(stylist)

    # SP cobra 17%: 83 / 0,83 = R$ 100,00, ICMS de R$ 17,00.
    assert "ICMS (17%): R$ 17,00" in raio_x
    assert "Total estimado: R$ 100,00" in raio_x


async def test_prints_sem_carrinho_pedem_outro_print_e_sao_descartados(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    modelo.leituras = [leitura([])]

    raio_x = await raio_x_de(stylist)

    assert "Não achei itens do carrinho" in raio_x
    assert stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(2)) == 1


def _campos_seguem_o_esquema(valor: Any, esquema: dict[str, Any], caminho: str = "$") -> None:
    """Confere os campos de cada objeto contra o esquema (o modelo falso não valida nada)."""
    if esquema.get("type") == "object":
        assert set(valor) == set(esquema["properties"]) == set(esquema["required"]), caminho
        for chave, sub in esquema["properties"].items():
            _campos_seguem_o_esquema(valor[chave], sub, f"{caminho}.{chave}")
    elif esquema.get("type") == "array":
        for n, elemento in enumerate(valor):
            _campos_seguem_o_esquema(elemento, esquema["items"], f"{caminho}[{n}]")


def test_o_esquema_pede_ao_modelo_todo_campo_que_o_raio_x_le() -> None:
    roteirizada = leitura(
        [item(1, "Vestido midi", 59.90)], cortar=[{"item": 1, "motivo": "repetido"}]
    )
    roteirizada["repetidos"] = [{"itens": [1], "comentario": "c"}]
    roteirizada["looks"] = [{"itens": [1], "ocasiao": "praia", "comentario": "c"}]

    _campos_seguem_o_esquema(roteirizada, raio_x.ESQUEMA)


@dataclass
class ModeloQueCede(ModeloFalso):
    """Cede a vez no meio de cada chamada, como o Claude de verdade: sem isso, dois Raios-X
    ao mesmo tempo nunca se cruzam no teste."""

    durante_a_leitura: Callable[[], object] | None = None

    async def responder_em_json(
        self, system: str, pedido: str, prints: list[Print], esquema: dict[str, object]
    ) -> str:
        await asyncio.sleep(0)
        if self.durante_a_leitura is not None:
            self.durante_a_leitura()
        return await super().responder_em_json(system, pedido, prints, esquema)

    async def reescrever_resumo(self, system: str, pedido: str) -> str:
        await asyncio.sleep(0)
        return await super().reescrever_resumo(system, pedido)


async def test_dois_toques_em_analisar_fazem_um_raio_x_so(caminho_banco: Path) -> None:
    modelo = ModeloQueCede()
    stylist = novo_stylist(caminho_banco, modelo)
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(2))
    modelo.leituras = [leitura([item(1, "Saia jeans", 49.90)])] * 2

    primeira, segunda = await asyncio.gather(pedir_raio_x(stylist), pedir_raio_x(stylist))

    assert len(modelo.chamadas_com_prints) == 1
    assert "Seu carrinho:" in primeira[0]
    assert segunda == [raio_x.SEM_PRINTS]
    assert len(stylist.banco.buscar_sinais(CHAT_LIBERADO)) == 1


async def test_print_que_chega_durante_o_raio_x_espera_o_proximo(caminho_banco: Path) -> None:
    modelo = ModeloQueCede()
    stylist = novo_stylist(caminho_banco, modelo)
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    modelo.durante_a_leitura = lambda: stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(2))
    modelo.leituras = [leitura([item(1, "Saia jeans", 49.90)])]

    await pedir_raio_x(stylist)

    [chamada] = modelo.chamadas_com_prints
    assert chamada.prints == [print_do_carrinho(1)]
    assert [p for _, p in stylist.banco.prints_pendentes(CHAT_LIBERADO)] == [print_do_carrinho(2)]


async def test_a_divisao_em_pedidos_deixa_de_fora_os_itens_cortados(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    # Câmbio falso de R$ 5,00: o limite é R$ 250,00.
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    modelo.leituras = [
        leitura(
            [
                item(1, "Vestido longo", 200.00),
                item(2, "Macaquinho", 150.00),
                item(3, "Blusa ombro a ombro", 90.00),
                item(4, "Brinco argola", 40.00),
            ],
            cortar=[{"item": 2, "motivo": "repete o vestido"}],
        )
    ]

    texto = await raio_x_de(stylist)

    # Com tudo: R$ 480 de itens, II de 480 x 0,6 - 100 = 188, base 668 / 0,8 = R$ 835.
    # Sem o 2: R$ 330, II de 330 x 0,6 - 100 = 98, base 428 / 0,8 = R$ 535.
    assert "Total estimado: R$ 835,00 com tudo, R$ 535,00 sem os cortados (item 2)" in texto
    assert "- Pedido 1: itens 1 e 4 (R$ 240,00)" in texto
    assert "- Pedido 2: item 3 (R$ 90,00)" in texto
    assert "Pedido 3" not in texto
    # 240 / 0,8 = 300 e 90 / 0,8 = 112,50.
    assert "cai para uns R$ 412,50" in texto


async def test_sem_os_cortados_o_carrinho_volta_para_baixo_do_limite(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    modelo.leituras = [
        leitura(
            [item(1, "Vestido longo", 200.00), item(2, "Macaquinho", 150.00)],
            cortar=[{"item": 2, "motivo": "repete o vestido"}],
        )
    ]

    texto = await raio_x_de(stylist)

    # Sem o 2, só R$ 200 de itens: só ICMS, 200 / 0,8 = R$ 250.
    assert "R$ 250,00 sem os cortados (item 2)" in texto
    assert "Limite de isenção" in texto
    assert "Sem os cortados, fica abaixo do limite: sem imposto de importação." in texto
    assert "Pedido 1" not in texto


async def test_carrinho_todo_cortado_nao_mostra_total_sem_os_cortados(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    modelo.leituras = [
        leitura([item(1, "Vestido longo", 300.00)], cortar=[{"item": 1, "motivo": "caro"}])
    ]

    texto = await raio_x_de(stylist)

    assert "sem os cortados" not in texto.lower()
    assert "Pedido 1" not in texto
