"""Carrinho alimenta o Perfil: depois do Raio-X, os itens que ficaram viram Sinais fracos."""

import sqlite3

import pytest
from conftest import CHAT_LIBERADO, ModeloFalso, chamar
from test_gosto_declarado import resultado
from test_raio_x import item, leitura, pedir_raio_x, print_do_carrinho

from stylist_bot.banco import Pendencia
from stylist_bot.perfil import SINAIS_NA_REESCRITA
from stylist_bot.stylist import Stylist


def carrinho(stylist: Stylist, modelo: ModeloFalso, *leituras: dict[str, object]) -> None:
    """Põe um print à espera e roteiriza o que o modelo lê nele."""
    stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(1))
    modelo.leituras.extend(leituras)


async def test_primeiro_raio_x_manda_a_leitura_de_estilo_e_os_itens_viram_sinais_fracos(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    carrinho(
        stylist,
        modelo,
        leitura(
            [
                item(1, "Vestido midi floral", 59.90, categoria="praia", descricao="midi azul"),
                item(2, "Blazer bege", 120.00, tipo_de_peca="blazer", categoria="trabalho"),
                item(3, "Rasteirinha", 39.90, tamanho="37", tipo_de_peca="sandália",
                     categoria="praia", descricao="rasteirinha dourada de tiras"),
            ],
            leitura_de_estilo="Você gosta de peças leves e de tons quentes.",
        ),
    )  # fmt: skip

    raio_x, leitura_de_estilo = await pedir_raio_x(stylist)

    assert "Seu carrinho:" in raio_x
    assert leitura_de_estilo.startswith("Você gosta de peças leves e de tons quentes.")
    assert "- praia: itens 1 e 3" in leitura_de_estilo
    assert "- trabalho: item 2" in leitura_de_estilo
    sinais = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert [(s.forca, s.categoria) for s in reversed(sinais)] == [
        ("fraco", "praia"),
        ("fraco", "trabalho"),
        ("fraco", "praia"),
    ]
    # O motivo diz que é intenção de compra: "ficou no Raio-X" o Claude lia como rejeição.
    assert sinais[-1].motivo == (
        "No carrinho, ela quer comprar (passou pelo Raio-X): Vestido midi floral (M): midi azul"
    )
    assert "rasteirinha dourada de tiras" in sinais[0].motivo
    # Um Resumo reescrito por Categoria, não um por Sinal, e o pedido mostra que são fracos.
    assert len(modelo.chamadas_sem_ferramentas) == 2
    for chamada in modelo.chamadas_sem_ferramentas:
        assert ", fraco]" in chamada.mensagens[0]["content"]
        assert "fortes pesam mais que fracos" in chamada.system
        assert "Sinal fraco mostra intenção" in chamada.system
    praia = stylist.banco.categoria(CHAT_LIBERADO, "praia")
    assert praia is not None and praia.resumo.startswith("resumo")
    # Sem a foto do item nos prints, o Sinal do carrinho é só texto: nenhuma Referência.
    assert praia.referencias == []


async def test_itens_cortados_no_raio_x_aparecem_nele_e_nao_viram_sinal(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    carrinho(
        stylist,
        modelo,
        leitura(
            [
                item(1, "Vestido midi floral", 59.90, categoria="praia"),
                item(2, "Vestido midi floral", 59.90, tamanho="G", categoria="praia"),
                item(3, "Cropped neon", 29.90, tipo_de_peca="cropped", categoria="balada"),
            ],
            cortar=[
                {"item": 2, "motivo": "repete o 1, e no G"},
                {"item": 3, "motivo": "não conversa com nada"},
                {"item": 9, "motivo": "item que não existe"},
            ],
        ),
    )

    raio_x, leitura_de_estilo = await pedir_raio_x(stylist)

    assert "Cortaria:\n- 2: repete o 1, e no G\n- 3: não conversa com nada" in raio_x
    assert "9" not in raio_x.split("Cortaria:")[1].split("\n\n")[0]
    assert "- praia: item 1" in leitura_de_estilo
    assert "balada" not in leitura_de_estilo
    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert sinal.categoria == "praia" and "(M)" in sinal.motivo
    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == ["praia"]


async def test_carrinho_todo_cortado_nao_grava_nada_e_so_o_primeiro_raio_x_manda_a_leitura(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    tudo_cortado = leitura(
        [item(1, "Saia jeans", 49.90)], cortar=[{"item": 1, "motivo": "já tem igual"}]
    )
    carrinho(stylist, modelo, tudo_cortado)

    raio_x, leitura_de_estilo = await pedir_raio_x(stylist)

    assert "Cortaria:" in raio_x
    # Nada foi gravado: vai só a Leitura de estilo inicial, sem nenhuma linha de "anotei".
    assert leitura_de_estilo == "Seu carrinho é leve e solar."
    assert stylist.banco.buscar_sinais(CHAT_LIBERADO) == []
    assert modelo.chamadas_sem_ferramentas == []
    carrinho(stylist, modelo, tudo_cortado)
    [_] = await pedir_raio_x(stylist)


async def test_raios_x_seguintes_mandam_so_o_que_foi_gravado(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    carrinho(stylist, modelo, leitura([item(1, "Saia jeans", 49.90)]))
    await pedir_raio_x(stylist)
    carrinho(
        stylist,
        modelo,
        leitura([item(1, "Saia midi", 59.90)], leitura_de_estilo="Uma leitura nova."),
    )

    _, mensagem = await pedir_raio_x(stylist)

    assert "Uma leitura nova." not in mensagem
    assert mensagem.startswith("Anotei no seu Perfil")


async def test_tamanhos_dos_prints_viram_tamanho_habitual_por_tipo_de_peca(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    carrinho(
        stylist,
        modelo,
        leitura(
            [
                item(1, "Vestido midi", 59.90, tamanho="m"),
                item(2, "Vestido longo", 89.90, tamanho="M"),
                item(3, "Vestido curto", 49.90, tamanho="G", descricao="o do presente"),
                item(4, "Rasteirinha", 39.90, tamanho="37", tipo_de_peca="Sandália"),
                item(5, "Bolsa de palha", 29.90, tamanho="Único", tipo_de_peca="bolsa"),
                item(6, "Brinco", 9.90, tamanho="", tipo_de_peca="brinco"),
                item(7, "Calça jeans", 99.90, tamanho="38", tipo_de_peca="calça"),
                item(8, "Calça alfaiataria", 99.90, tamanho="40", tipo_de_peca="calças"),
                item(9, "Short", 39.90, tamanho="P", tipo_de_peca="short"),
                item(10, "Short", 39.90, tamanho="G", tipo_de_peca="short"),
            ],
            cortar=[{"item": 10, "motivo": "repete o 9 em outro tamanho"}],
        ),
    )

    _, leitura_de_estilo = await pedir_raio_x(stylist)

    # Vale o tamanho que mais aparece; empate (calça) e tamanho único não viram nada; o
    # short cortado não conta.
    assert stylist.banco.perfil_global(CHAT_LIBERADO) == {
        "tamanho habitual: vestido": "M",
        "tamanho habitual: sandalia": "37",
        "tamanho habitual: short": "P",
    }
    assert (
        "Tamanho habitual: M em vestido, 37 em sandália e P em short. Se não for, me corrige."
        in leitura_de_estilo
    )


async def test_tamanho_do_carrinho_nao_sobrescreve_o_que_ela_declarou(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.turnos = [
        chamar(
            "atualizar_perfil_global", campo="tamanho habitual", tipo_de_peca="calça", valor="40"
        )
    ]
    await stylist.responder(CHAT_LIBERADO, "uso 40 em calça")
    carrinho(
        stylist,
        modelo,
        leitura([item(1, "Calça jeans", 99.90, tamanho="38", tipo_de_peca="calça")]),
    )

    _, leitura_de_estilo = await pedir_raio_x(stylist)

    assert stylist.banco.perfil_global(CHAT_LIBERADO)["tamanho habitual: calca"] == "40"
    assert "Tamanho habitual" not in leitura_de_estilo


async def test_tamanho_deduzido_de_um_carrinho_novo_atualiza_o_deduzido_antes(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    carrinho(stylist, modelo, leitura([item(1, "Vestido midi", 59.90, tamanho="M")]))
    await pedir_raio_x(stylist)
    carrinho(stylist, modelo, leitura([item(1, "Vestido longo", 89.90, tamanho="M")]))
    [_, mesma] = await pedir_raio_x(stylist)
    carrinho(stylist, modelo, leitura([item(1, "Vestido longo", 89.90, tamanho="G")]))
    [_, outra] = await pedir_raio_x(stylist)

    assert stylist.banco.perfil_global(CHAT_LIBERADO)["tamanho habitual: vestido"] == "G"
    assert "Tamanho habitual" not in mesma
    assert "Tamanho habitual: G em vestido." in outra


def ja_tem_a_categoria(stylist: Stylist, nome: str) -> None:
    stylist.banco.registrar_sinal(CHAT_LIBERADO, nome, "forte", "Disse que é o gosto dela")


async def test_categoria_deduzida_parecida_com_uma_dela_vira_pergunta_sem_juntar(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    ja_tem_a_categoria(stylist, "vestido de festa")
    carrinho(
        stylist,
        modelo,
        leitura(
            [
                item(1, "Vestido longo cetim", 129.90, categoria="vestido de festa"),
                item(2, "Vestido paetê", 99.90, categoria="vestidos de festa"),
                item(3, "Vestido tubinho", 89.90, categoria="vestidos de festa"),
            ],
            leitura_de_estilo="Leitura que só vai no primeiro Raio-X.",
        ),
    )

    _, mensagem = await pedir_raio_x(stylist)

    # Ter Categoria não conta: é o primeiro Raio-X dela, então vai a Leitura de estilo.
    assert mensagem.startswith("Leitura que só vai no primeiro Raio-X.")
    assert "- vestido de festa: item 1" in mensagem
    assert (
        'Os itens 2 e 3 eu poria em "vestidos de festa", que parece a "vestido de festa" que '
        "você já tem. Junto nela ou crio uma Categoria nova?"
    ) in mensagem
    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == ["vestido de festa"]
    sem_categoria = [s for s in stylist.banco.buscar_sinais(CHAT_LIBERADO) if s.categoria is None]
    assert len(sem_categoria) == 2 and all(s.forca == "fraco" for s in sem_categoria)


async def test_ela_manda_juntar_e_os_sinais_vao_para_a_categoria_que_ela_ja_tem(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    ja_tem_a_categoria(stylist, "vestido de festa")
    carrinho(stylist, modelo, leitura([item(1, "Vestido paetê", 99.90, categoria="festas")]))
    stylist.banco.definir_resumo(CHAT_LIBERADO, "vestido de festa", "brilho")
    await pedir_raio_x(stylist)
    modelo.turnos = [
        chamar("confirmar_categoria_do_carrinho", sugerida="festas", juntar=True),
    ]
    modelo.resumos = ["brilho e paetê"]

    await stylist.responder(CHAT_LIBERADO, "junta sim")

    [*_, sinal] = reversed(stylist.banco.buscar_sinais(CHAT_LIBERADO))
    assert sinal.categoria == "vestido de festa" and sinal.forca == "fraco"
    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == ["vestido de festa"]
    visao = stylist.banco.categoria(CHAT_LIBERADO, "vestido de festa")
    assert visao is not None and visao.resumo == "brilho e paetê"
    assert 'guardado(s) em "vestido de festa"' in resultado(modelo)
    # Resolvida, a pendência some e a ferramenta sai da mensagem seguinte.
    await stylist.responder(CHAT_LIBERADO, "valeu")
    nomes = [f.nome for f in modelo.chamadas[-1].ferramentas]
    assert "confirmar_categoria_do_carrinho" not in nomes


async def test_ela_prefere_categoria_nova_e_a_sugerida_nasce_com_os_sinais(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    ja_tem_a_categoria(stylist, "vestido de festa")
    carrinho(stylist, modelo, leitura([item(1, "Vestido paetê", 99.90, categoria="festas")]))
    await pedir_raio_x(stylist)
    modelo.turnos = [chamar("confirmar_categoria_do_carrinho", sugerida="Festas", juntar=False)]

    await stylist.responder(CHAT_LIBERADO, "não, é outra coisa")

    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == ["vestido de festa", "festas"]
    [sinal, _] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert sinal.categoria == "festas"
    assert stylist.banco.categoria(CHAT_LIBERADO, "festas") is not None


async def test_confirmar_categoria_sem_essa_pendencia_nao_grava_e_lista_as_que_existem(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    ja_tem_a_categoria(stylist, "vestido de festa")
    carrinho(stylist, modelo, leitura([item(1, "Vestido paetê", 99.90, categoria="festas")]))
    await pedir_raio_x(stylist)
    modelo.turnos = [chamar("confirmar_categoria_do_carrinho", sugerida="praia", juntar=True)]

    await stylist.responder(CHAT_LIBERADO, "junta a praia")

    assert '"festas" (parecida com "vestido de festa")' in resultado(modelo)
    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == ["vestido de festa"]


async def test_sem_pendencia_a_ferramenta_de_confirmar_nem_aparece(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    await stylist.responder(CHAT_LIBERADO, "oi")

    nomes = [f.nome for f in modelo.chamadas[-1].ferramentas]
    assert "confirmar_categoria_do_carrinho" not in nomes


async def test_nomes_parecidos_deduzidos_no_mesmo_raio_x_ficam_numa_categoria_so(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    carrinho(
        stylist,
        modelo,
        leitura(
            [
                item(1, "Biquíni", 59.90, categoria="Praia"),
                item(2, "Saída de praia", 69.90, categoria="praias"),
            ]
        ),
    )

    _, mensagem = await pedir_raio_x(stylist)

    # Nenhum dos dois nomes era dela: não há o que perguntar.
    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == ["Praia"]
    assert "- Praia: itens 1 e 2" in mensagem
    assert "?" not in mensagem.split("Anotei")[1]


async def test_falha_ao_gravar_no_perfil_nao_perde_o_raio_x(
    stylist: Stylist, modelo: ModeloFalso, monkeypatch: pytest.MonkeyPatch
) -> None:
    def quebrar(*_: object, **__: object) -> int:
        raise sqlite3.OperationalError("disco cheio")

    monkeypatch.setattr(stylist.banco, "registrar_sinal", quebrar)
    carrinho(stylist, modelo, leitura([item(1, "Saia jeans", 49.90)]))

    raio_x, leitura_de_estilo = await pedir_raio_x(stylist)

    assert "Seu carrinho:" in raio_x
    # A Leitura não diz que guardou nada: vai mesmo assim, sem as linhas do que foi gravado.
    assert leitura_de_estilo == "Seu carrinho é leve e solar."
    assert stylist.guardar_print(CHAT_LIBERADO, print_do_carrinho(2)) == 1


async def test_resumo_que_falha_nao_impede_a_leitura_nem_os_sinais(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.resumos = [RuntimeError("recusou")]
    carrinho(stylist, modelo, leitura([item(1, "Saia jeans", 49.90, categoria="casual")]))

    _, mensagem = await pedir_raio_x(stylist)

    assert "- casual: item 1" in mensagem
    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert sinal.categoria == "casual"


async def test_item_sem_categoria_deduzida_vira_sinal_sem_categoria(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    carrinho(stylist, modelo, leitura([item(1, "Meia", 9.90, tamanho="", categoria="")]))

    _, mensagem = await pedir_raio_x(stylist)

    assert mensagem == "Seu carrinho é leve e solar."
    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert sinal.categoria is None and sinal.forca == "fraco"
    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == []
    assert modelo.chamadas_sem_ferramentas == []
    # Sem Categoria nenhuma, o próximo Raio-X já não é o primeiro: a Leitura não se repete.
    carrinho(stylist, modelo, leitura([item(1, "Meia", 9.90, tamanho="", categoria="")]))
    [_] = await pedir_raio_x(stylist)


async def test_nomes_parecidos_novos_no_mesmo_raio_x_viram_uma_categoria_sem_pergunta(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    carrinho(
        stylist,
        modelo,
        leitura(
            [
                item(1, "Biquíni", 59.90, categoria="moda praia"),
                item(2, "Saída de praia", 69.90, categoria="praia"),
            ]
        ),
    )

    _, mensagem = await pedir_raio_x(stylist)

    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == ["moda praia"]
    assert "- moda praia: itens 1 e 2" in mensagem
    assert "?" not in mensagem.split("Anotei")[1]


async def test_grafias_da_mesma_sugerida_no_mesmo_raio_x_viram_uma_pergunta_so(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    ja_tem_a_categoria(stylist, "vestido de festa")
    carrinho(
        stylist,
        modelo,
        leitura(
            [
                item(1, "Vestido paetê", 99.90, categoria="festas"),
                item(2, "Vestido cetim", 89.90, categoria="Festas"),
            ]
        ),
    )

    _, mensagem = await pedir_raio_x(stylist)

    assert stylist.banco.pendencias(CHAT_LIBERADO) == [Pendencia("festas", "vestido de festa")]
    assert mensagem.count("Junto nela") == 1
    assert 'Os itens 1 e 2 eu poria em "festas"' in mensagem
    modelo.turnos = [chamar("confirmar_categoria_do_carrinho", sugerida="Festas", juntar=True)]
    await stylist.responder(CHAT_LIBERADO, "junta")
    assert "2 Sinal(is)" in resultado(modelo)
    assert stylist.banco.pendencias(CHAT_LIBERADO) == []


async def test_carrinho_grande_nao_tira_os_sinais_fortes_da_reescrita_do_resumo(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.banco.registrar_sinal(CHAT_LIBERADO, "casual", "forte", "FORTE: odeia estampa animal")
    carrinho(
        stylist,
        modelo,
        leitura([item(n, f"Peça {n}", 19.90) for n in range(1, SINAIS_NA_REESCRITA + 1)]),
    )

    await pedir_raio_x(stylist)

    [chamada] = modelo.chamadas_sem_ferramentas
    linhas = [linha for linha in chamada.mensagens[0]["content"].splitlines() if linha[:3] == "- ["]
    assert len(linhas) == SINAIS_NA_REESCRITA
    assert ", forte] FORTE: odeia estampa animal" in linhas[-1]
    # Os fracos que entram são os mais recentes: a peça 1 é a que fica de fora.
    assert not any(linha.endswith("Peça 1 (M): descrição de peça 1") for linha in linhas)


async def test_a_ferramenta_de_confirmar_lista_as_perguntas_abertas(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    ja_tem_a_categoria(stylist, "vestido de festa")
    carrinho(stylist, modelo, leitura([item(1, "Vestido paetê", 99.90, categoria="festas")]))
    await pedir_raio_x(stylist)

    await stylist.responder(CHAT_LIBERADO, "oi")

    [ferramenta] = [
        f for f in modelo.chamadas[-1].ferramentas if f.nome == "confirmar_categoria_do_carrinho"
    ]
    assert '"festas" (parecida com "vestido de festa")' in ferramenta.descricao


async def test_raio_x_novo_substitui_as_perguntas_antigas_e_os_sinais_ficam_sem_categoria(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    ja_tem_a_categoria(stylist, "vestido de festa")
    carrinho(stylist, modelo, leitura([item(1, "Vestido paetê", 99.90, categoria="festas")]))
    await pedir_raio_x(stylist)
    carrinho(
        stylist, modelo, leitura([item(1, "Vestido cetim", 89.90, categoria="vestidos de festa")])
    )

    await pedir_raio_x(stylist)

    assert stylist.banco.pendencias(CHAT_LIBERADO) == [
        Pendencia("vestidos de festa", "vestido de festa")
    ]
    [paete] = stylist.banco.buscar_sinais(CHAT_LIBERADO, texto="paetê")
    assert paete.categoria is None
    modelo.turnos = [chamar("confirmar_categoria_do_carrinho", sugerida="festas", juntar=True)]
    await stylist.responder(CHAT_LIBERADO, "junta as festas")
    assert "Nada foi gravado" in resultado(modelo)


async def test_tamanho_habitual_sem_origem_gravada_conta_como_declarado(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    # Um valor gravado antes de a origem existir: só o Perfil global, sem linha de origem.
    stylist.banco.definir_no_perfil_global(CHAT_LIBERADO, "tamanho habitual: vestido", "P")
    stylist.banco._conexao.execute("DELETE FROM origens_do_perfil_global")
    carrinho(stylist, modelo, leitura([item(1, "Vestido midi", 59.90, tamanho="G")]))

    _, mensagem = await pedir_raio_x(stylist)

    assert stylist.banco.perfil_global(CHAT_LIBERADO)["tamanho habitual: vestido"] == "P"
    assert "Tamanho habitual" not in mensagem
