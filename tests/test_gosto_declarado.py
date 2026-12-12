from conftest import CHAT_LIBERADO, ModeloFalso, chamar

from stylist_bot.imagem import Imagem
from stylist_bot.stylist import Stylist

BLAZER = Imagem("image/jpeg", b"blazer bege")
SAIA = Imagem("image/jpeg", b"saia lapis")


def resultado(modelo: ModeloFalso, chamada: int = -1) -> str:
    """O texto que a ferramenta devolveu, como o modelo viu na volta seguinte."""
    return modelo.chamadas[chamada].passos[-1].resultados[0].resultado.texto


async def test_foto_com_meu_gosto_pra_trabalho_vira_referencia_e_resumo(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.turnos = [
        chamar(
            "guardar_referencia",
            categoria="trabalho",
            descricao="blazer bege de alfaiataria",
            usar_ultima_imagem=True,
        )
    ]
    modelo.resumos = ["alfaiataria em tons neutros"]
    modelo.respostas = ["anotado no seu Perfil"]

    stylist.guardar_foto(CHAT_LIBERADO, "m1", BLAZER)
    resposta = await stylist.responder_com_fotos(
        CHAT_LIBERADO, "esse é meu gosto pra trabalho", "m1"
    )

    assert resposta == "anotado no seu Perfil"
    visao = stylist.banco.categoria(CHAT_LIBERADO, "trabalho")
    assert visao is not None
    assert visao.resumo == "alfaiataria em tons neutros"
    [referencia] = visao.referencias
    assert referencia.descricao == "blazer bege de alfaiataria"
    assert referencia.imagem == BLAZER
    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert sinal.forca == "forte" and sinal.categoria == "trabalho"
    assert "alfaiataria em tons neutros" in resultado(modelo)
    # A Categoria nova já aparece no prompt da mensagem seguinte.
    await stylist.responder(CHAT_LIBERADO, "valeu")
    assert "Categorias: trabalho" in modelo.chamadas[-1].system


async def test_album_com_legenda_vai_inteiro_para_o_modelo_e_para_a_referencia(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_foto(CHAT_LIBERADO, "a1", BLAZER)
    stylist.guardar_foto(CHAT_LIBERADO, "a1", SAIA)
    modelo.turnos = [
        chamar(
            "guardar_referencia",
            categoria="trabalho",
            descricao="peças de alfaiataria",
            usar_ultima_imagem=True,
        )
    ]

    await stylist.responder_com_fotos(CHAT_LIBERADO, "meu gosto pra trabalho", "a1")

    assert modelo.chamadas[0].imagens == [BLAZER, SAIA]
    visao = stylist.banco.categoria(CHAT_LIBERADO, "trabalho")
    assert visao is not None
    assert {r.imagem for r in visao.referencias} == {BLAZER, SAIA}
    assert len(stylist.banco.buscar_sinais(CHAT_LIBERADO)) == 1


async def test_gosto_so_em_texto_vira_referencia_sem_imagem(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.turnos = [
        chamar(
            "guardar_referencia",
            categoria="praia",
            descricao="saída de praia de crochê",
            usar_ultima_imagem=False,
        )
    ]

    await stylist.responder(CHAT_LIBERADO, "pra praia eu amo saída de crochê")

    visao = stylist.banco.categoria(CHAT_LIBERADO, "praia")
    assert visao is not None and visao.referencias[0].imagem is None


async def test_nome_parecido_pergunta_antes_de_juntar(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.banco.guardar_referencia(CHAT_LIBERADO, "trabalho", "blazer", None)
    modelo.turnos = [
        chamar(
            "guardar_referencia",
            categoria="Trabalhos",
            descricao="camisa de seda",
            usar_ultima_imagem=True,
        )
    ]
    modelo.respostas = ['é a mesma de "trabalho"?']

    stylist.guardar_foto(CHAT_LIBERADO, "m1", SAIA)
    await stylist.responder_com_fotos(CHAT_LIBERADO, "meu gosto pra Trabalhos", "m1")

    assert "trabalho" in resultado(modelo) and "parecida" in resultado(modelo)
    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == ["trabalho"]
    assert stylist.banco.buscar_sinais(CHAT_LIBERADO) == []

    # Ela confirma na mensagem seguinte: a foto do envio anterior ainda serve.
    modelo.turnos = [
        chamar(
            "guardar_referencia",
            categoria="trabalho",
            descricao="camisa de seda",
            usar_ultima_imagem=True,
        )
    ]
    await stylist.responder(CHAT_LIBERADO, "sim, é a mesma")

    visao = stylist.banco.categoria(CHAT_LIBERADO, "trabalho")
    assert visao is not None and visao.referencias[0].imagem == SAIA


async def test_categoria_nova_confirmada_fica_separada_da_parecida(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.banco.guardar_referencia(CHAT_LIBERADO, "festa", "vestido", None)
    modelo.turnos = [
        chamar(
            "guardar_referencia",
            categoria="festa junina",
            descricao="vestido xadrez",
            usar_ultima_imagem=False,
            confirmou_categoria_nova=True,
        )
    ]

    await stylist.responder(CHAT_LIBERADO, "não, é outra")

    assert stylist.banco.nomes_das_categorias(CHAT_LIBERADO) == ["festa", "festa junina"]


async def test_em_calca_uso_40_atualiza_o_tamanho_habitual(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.turnos = [
        chamar(
            "atualizar_perfil_global", campo="tamanho habitual", tipo_de_peca="Calça", valor="40"
        )
    ]

    await stylist.responder(CHAT_LIBERADO, "em calça uso 40")

    assert stylist.banco.perfil_global(CHAT_LIBERADO) == {"tamanho habitual: calca": "40"}
    assert "confirm" not in resultado(modelo)
    await stylist.responder(CHAT_LIBERADO, "e aí")
    assert "tamanho habitual: calca: 40" in modelo.chamadas[-1].system


async def test_o_que_evita_e_regravado_inteiro(stylist: Stylist, modelo: ModeloFalso) -> None:
    modelo.turnos = [
        chamar("atualizar_perfil_global", campo="evita", valor="cropped"),
        chamar("atualizar_perfil_global", campo="evita", valor="cropped, estampa de oncinha"),
    ]

    await stylist.responder(CHAT_LIBERADO, "não uso cropped e nem oncinha")

    assert stylist.banco.perfil_global(CHAT_LIBERADO) == {"evita": "cropped, estampa de oncinha"}


async def test_tamanho_habitual_sem_tipo_de_peca_e_recusado(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.turnos = [chamar("atualizar_perfil_global", campo="tamanho habitual", valor="M")]

    await stylist.responder(CHAT_LIBERADO, "uso M")

    assert stylist.banco.perfil_global(CHAT_LIBERADO) == {}
    assert modelo.chamadas[-1].passos[-1].resultados[0].resultado.erro


async def test_o_que_voce_sabe_do_meu_gosto_pra_praia_vem_de_ver_categoria(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.banco.guardar_referencia(CHAT_LIBERADO, "praia", "saída de crochê", None)
    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", "ama crochê e tons terrosos")
    modelo.turnos = [chamar("ver_categoria", nome="praia")]
    modelo.respostas = ["você ama crochê e tons terrosos"]

    resposta = await stylist.responder(CHAT_LIBERADO, "o que você sabe do meu gosto pra praia?")

    assert resposta == "você ama crochê e tons terrosos"
    assert "ama crochê e tons terrosos" in resultado(modelo)
    assert "saída de crochê" in resultado(modelo)
    # O Resumo só chega pela ferramenta, nunca pelo prompt base.
    assert "crochê" not in modelo.chamadas[0].system


async def test_buscar_sinais_vasculha_o_historico(stylist: Stylist, modelo: ModeloFalso) -> None:
    stylist.banco.registrar_sinal(CHAT_LIBERADO, "praia", "forte", "amou biquíni verde")
    stylist.banco.registrar_sinal(CHAT_LIBERADO, "festa", "forte", "não curtiu paetê")
    modelo.turnos = [chamar("buscar_sinais", texto="verde")]

    await stylist.responder(CHAT_LIBERADO, "eu já falei de verde?")

    assert "amou biquíni verde" in resultado(modelo)
    assert "paetê" not in resultado(modelo)


async def test_prompt_base_nao_cresce_com_o_numero_de_sinais(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.banco.registrar_sinal(CHAT_LIBERADO, "praia", "forte", "amou crochê")
    await stylist.responder(CHAT_LIBERADO, "oi")
    antes = modelo.chamadas[-1].system

    for n in range(200):
        stylist.banco.registrar_sinal(CHAT_LIBERADO, "praia", "forte", f"sinal {n}")
        stylist.banco.guardar_referencia(CHAT_LIBERADO, "praia", f"referência {n}", None)
    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", "um resumo comprido " * 50)
    await stylist.responder(CHAT_LIBERADO, "oi de novo")

    assert modelo.chamadas[-1].system == antes


def envelhecer_fotos(stylist: Stylist, minutos: int) -> None:
    stylist.banco._conexao.execute(
        "UPDATE imagens_da_conversa SET criada_em = datetime('now', ?)", (f"-{minutos} minutes",)
    )


async def test_foto_antiga_da_conversa_nao_vira_referencia_de_outra_categoria(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_foto(CHAT_LIBERADO, "m1", BLAZER)
    await stylist.responder_com_fotos(CHAT_LIBERADO, "meu gosto pra praia", "m1")
    envelhecer_fotos(stylist, 60 * 24 * 9)
    modelo.turnos = [
        chamar("guardar_referencia", categoria="trabalho", descricao="x", usar_ultima_imagem=True)
    ]

    await stylist.responder(CHAT_LIBERADO, "esse é meu gosto pra trabalho")

    assert "Nada foi guardado" in resultado(modelo)
    assert stylist.banco.categoria(CHAT_LIBERADO, "trabalho") is None


async def test_print_do_carrinho_depois_da_foto_impede_usar_a_foto(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_foto(CHAT_LIBERADO, "m1", BLAZER)
    await stylist.responder_com_fotos(CHAT_LIBERADO, "olha isso", "m1")
    envelhecer_fotos(stylist, 2)
    stylist.guardar_print(CHAT_LIBERADO, SAIA)
    modelo.turnos = [
        chamar("guardar_referencia", categoria="trabalho", descricao="x", usar_ultima_imagem=True)
    ]

    await stylist.responder(CHAT_LIBERADO, "esse é meu gosto pra trabalho")

    assert "Nada foi guardado" in resultado(modelo)


async def test_resultado_diz_a_data_da_foto_usada_de_mensagem_anterior(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_foto(CHAT_LIBERADO, "m1", BLAZER)
    await stylist.responder_com_fotos(CHAT_LIBERADO, "olha isso", "m1")
    modelo.turnos = [
        chamar("guardar_referencia", categoria="trabalho", descricao="x", usar_ultima_imagem=True)
    ]

    await stylist.responder(CHAT_LIBERADO, "é meu gosto pra trabalho")

    assert "foto enviada em" in resultado(modelo)


async def test_falha_na_reescrita_do_resumo_guarda_e_avisa_sem_duplicar(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", "ama crochê")
    modelo.resumos = [RuntimeError("529")]
    modelo.turnos = [
        chamar("guardar_referencia", categoria="praia", descricao="y", usar_ultima_imagem=False)
    ]

    await stylist.responder(CHAT_LIBERADO, "meu gosto pra praia: y")

    texto = modelo.chamadas[-1].passos[-1].resultados[0].resultado
    assert not texto.erro and "Guardado" in texto.texto
    visao = stylist.banco.categoria(CHAT_LIBERADO, "praia")
    assert visao is not None and visao.resumo == "ama crochê"


async def test_reescrita_vazia_mantem_o_resumo_antigo(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    from stylist_bot import perfil

    stylist.banco.definir_resumo(CHAT_LIBERADO, "praia", "ama crochê")
    modelo.resumos = ["   "]

    assert (
        await perfil.registrar_sinal(stylist.banco, modelo, CHAT_LIBERADO, "praia", "forte", "amou")
        is None
    )
    visao = stylist.banco.categoria(CHAT_LIBERADO, "praia")
    assert visao is not None and visao.resumo == "ama crochê"


async def test_chave_do_tamanho_habitual_normaliza_a_peca(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    from stylist_bot.perfil import chave_do_tamanho_habitual

    modelo.turnos = [
        chamar("atualizar_perfil_global", campo="tamanho habitual", tipo_de_peca=p, valor=v)
        for p, v in [("Calças", "40"), ("calca", "42"), ('calça "skinny"', "38")]
    ]

    await stylist.responder(CHAT_LIBERADO, "em calça uso 40, não, 42")

    assert chave_do_tamanho_habitual("calça") == "tamanho habitual: calca"
    perfil_global = stylist.banco.perfil_global(CHAT_LIBERADO)
    assert perfil_global["tamanho habitual: calca"] == "42"
    assert perfil_global['tamanho habitual: calca "skinny"'] == "38"


async def test_buscar_sinais_com_limite_fora_da_faixa_fica_entre_1_e_50(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    for n in range(60):
        stylist.banco.registrar_sinal(CHAT_LIBERADO, "praia", "forte", f"sinal {n}")
    modelo.turnos = [chamar("buscar_sinais", limite=n) for n in (-1, 0, 500)]

    await stylist.responder(CHAT_LIBERADO, "tudo")

    linhas = [len(p.resultados[0].resultado.texto.splitlines()) for p in modelo.chamadas[-1].passos]
    assert linhas == [1, 1, 50]


async def test_guardar_de_novo_a_mesma_foto_na_mesma_categoria_nao_duplica(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    # Visto no smoke test real: na mensagem seguinte o modelo chamou a ferramenta de novo
    # "para confirmar", porque só o texto da resposta fica na conversa.
    stylist.guardar_foto(CHAT_LIBERADO, "m1", BLAZER)
    guardar = {"categoria": "trabalho", "descricao": "blazer", "usar_ultima_imagem": True}
    modelo.turnos = [chamar("guardar_referencia", **guardar)]
    await stylist.responder_com_fotos(CHAT_LIBERADO, "meu gosto pra trabalho", "m1")
    modelo.turnos = [chamar("guardar_referencia", **guardar)]

    await stylist.responder(CHAT_LIBERADO, "o que você sabe do meu gosto pra trabalho?")

    assert "já estava guardad" in resultado(modelo)
    visao = stylist.banco.categoria(CHAT_LIBERADO, "trabalho")
    assert visao is not None and len(visao.referencias) == 1
    assert len(stylist.banco.buscar_sinais(CHAT_LIBERADO)) == 1
