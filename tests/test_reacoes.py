"""Reações às Sugestões: botões de cada Moodboard e reações em texto livre, sem crédito."""

import asyncio
import sqlite3
from decimal import Decimal
from pathlib import Path

from conftest import (
    CHAT_LIBERADO,
    OUTRO_CHAT_LIBERADO,
    CanalFalso,
    ModeloFalso,
    VitrineDaFixture,
    chamar,
    itens_do_piloto,
    novo_stylist,
)

from stylist_bot import reacoes, sugestoes
from stylist_bot.imagem import Imagem
from stylist_bot.stylist import Stylist
from stylist_bot.sugestoes import Produto

CATEGORIA = "casamento de dia"
PEDIDO = {
    "categoria": CATEGORIA,
    "tipo_de_peca": "vestido",
    "pedido": "vestido pra casamento de dia, até 150",
    "termo_de_busca": "vestido midi floral",
    "preco_maximo": 150,
}


def candidatos_do_piloto() -> list[Produto]:
    produtos = [sugestoes.ler_item(item) for item in itens_do_piloto()]
    return sugestoes.candidatos(produtos, "M", Decimal("150"))


def miniatura(produto: Produto) -> Imagem:
    """O BaixadorFalso devolve a URL da imagem como bytes."""
    return Imagem("image/jpeg", produto.imagem.encode())


async def busca_feita(
    caminho_banco: Path, modelo: ModeloFalso, pecas: list[Produto]
) -> tuple[Stylist, CanalFalso]:
    """Uma Busca de verdade (fixture do piloto) que manda um Moodboard com `pecas`, nessa ordem."""
    stylist = novo_stylist(caminho_banco, modelo, vitrine=VitrineDaFixture())
    stylist.banco.definir_no_perfil_global(CHAT_LIBERADO, "tamanho habitual: vestido", "M")
    modelo.turnos.append(chamar("buscar_sugestoes", **PEDIDO))
    modelo.escolhas.append([p.goods_id for p in pecas])
    canal = CanalFalso()
    await stylist.responder(CHAT_LIBERADO, "quero um vestido pra casamento de dia", canal)
    return stylist, canal


async def test_toque_em_amei_registra_sinal_forte_e_vira_referencia_com_a_imagem(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    pecas = candidatos_do_piloto()[:4]
    stylist, canal = await busca_feita(caminho_banco, modelo, pecas)
    modelo.resumos = ["ama midi floral"]

    toque = await stylist.reagir(CHAT_LIBERADO, canal.ids_dos_moodboards[0], 2, "amei")

    assert toque is not None
    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert sinal.forca == "forte" and sinal.categoria == CATEGORIA
    assert pecas[1].titulo in sinal.motivo
    visao = stylist.banco.categoria(CHAT_LIBERADO, CATEGORIA)
    assert visao is not None
    assert visao.resumo == "ama midi floral"
    [referencia] = visao.referencias
    assert referencia.imagem == miniatura(pecas[1])
    assert pecas[1].titulo in referencia.descricao


async def test_toque_em_nao_curti_registra_sinal_forte_sem_referencia(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    pecas = candidatos_do_piloto()[:4]
    stylist, canal = await busca_feita(caminho_banco, modelo, pecas)
    modelo.resumos = ["evita babado"]

    toque = await stylist.reagir(CHAT_LIBERADO, canal.ids_dos_moodboards[0], 3, "nao_curti")

    assert toque is not None and toque.aviso == "Anotado: não curtiu a 3"
    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert sinal.forca == "forte" and "Não curtiu" in sinal.motivo
    assert pecas[2].titulo in sinal.motivo
    visao = stylist.banco.categoria(CHAT_LIBERADO, CATEGORIA)
    assert visao is not None
    assert visao.resumo == "evita babado" and visao.referencias == []


async def test_toque_repetido_nao_duplica_sinal_nem_referencia(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist, canal = await busca_feita(caminho_banco, modelo, candidatos_do_piloto()[:4])
    moodboard_id = canal.ids_dos_moodboards[0]

    await stylist.reagir(CHAT_LIBERADO, moodboard_id, 2, "amei")
    toque = await stylist.reagir(CHAT_LIBERADO, moodboard_id, 2, "amei")

    assert toque is not None and toque.aviso == "Já estava anotado: amou a 2"
    assert len(stylist.banco.buscar_sinais(CHAT_LIBERADO)) == 1
    visao = stylist.banco.categoria(CHAT_LIBERADO, CATEGORIA)
    assert visao is not None and len(visao.referencias) == 1
    # Nada novo, nada para reescrever.
    assert len(modelo.chamadas_sem_ferramentas) == 1


async def test_mudar_de_ideia_registra_outro_sinal_e_apaga_a_referencia_do_amei(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist, canal = await busca_feita(caminho_banco, modelo, candidatos_do_piloto()[:4])
    moodboard_id = canal.ids_dos_moodboards[0]

    await stylist.reagir(CHAT_LIBERADO, moodboard_id, 2, "amei")
    toque = await stylist.reagir(CHAT_LIBERADO, moodboard_id, 2, "nao_curti")

    assert toque is not None
    assert toque.aviso == "Anotado: não curtiu a 2"
    assert toque.reacoes == [None, "nao_curti", None, None]
    recente, antigo = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert recente.motivo.startswith("Não curtiu") and antigo.motivo.startswith("Amou")
    visao = stylist.banco.categoria(CHAT_LIBERADO, CATEGORIA)
    assert visao is not None and visao.referencias == []
    # O Sinal do amei fica no Histórico, sem apontar para a Referência apagada.
    with sqlite3.connect(caminho_banco) as conexao:
        assert conexao.execute("PRAGMA foreign_key_check").fetchall() == []


async def test_a_mesma_sugestao_amada_em_dois_moodboards_vira_uma_referencia_so(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    pecas = candidatos_do_piloto()[:4]
    stylist, canal = await busca_feita(caminho_banco, modelo, pecas)
    modelo.turnos.append(chamar("buscar_sugestoes", **PEDIDO))
    modelo.escolhas.append([p.goods_id for p in pecas])
    await stylist.responder(CHAT_LIBERADO, "mais uma vez", canal)

    for moodboard_id in canal.ids_dos_moodboards:
        await stylist.reagir(CHAT_LIBERADO, moodboard_id, 1, "amei")

    visao = stylist.banco.categoria(CHAT_LIBERADO, CATEGORIA)
    assert visao is not None and len(visao.referencias) == 1
    assert len(stylist.banco.buscar_sinais(CHAT_LIBERADO)) == 2


async def test_toque_entra_na_conversa_para_o_modelo_saber_depois(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist, canal = await busca_feita(caminho_banco, modelo, candidatos_do_piloto()[:4])
    moodboard_id = canal.ids_dos_moodboards[0]

    await stylist.reagir(CHAT_LIBERADO, moodboard_id, 2, "amei")
    await stylist.reagir(CHAT_LIBERADO, moodboard_id, 2, "amei")
    await stylist.responder(CHAT_LIBERADO, "e aí, gostou do que eu escolhi?")

    conversa = modelo.chamadas[-1].mensagens
    tocou = [m for m in conversa if m["content"].startswith("[Tocou")]
    assert tocou == [
        {"role": "user", "content": f"[Tocou em amei na Sugestão 2 do Moodboard de {CATEGORIA}]"}
    ]


async def test_toque_num_moodboard_de_outra_usuaria_nao_grava_nada(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist, canal = await busca_feita(caminho_banco, modelo, candidatos_do_piloto()[:4])
    moodboard_id = canal.ids_dos_moodboards[0]

    assert await stylist.reagir(OUTRO_CHAT_LIBERADO, moodboard_id, 2, "amei") is None
    fora = await stylist.reagir(CHAT_LIBERADO, moodboard_id, 9, "amei")
    assert fora is not None and fora.aviso == reacoes.PECA_FORA_DO_MOODBOARD
    assert stylist.banco.buscar_sinais(OUTRO_CHAT_LIBERADO) == []
    assert stylist.banco.buscar_sinais(CHAT_LIBERADO) == []


def resultado(modelo: ModeloFalso) -> str:
    """O texto que a ferramenta devolveu, como o modelo viu na volta seguinte."""
    return modelo.chamadas[-1].passos[-1].resultados[0].resultado.texto


async def test_odiei_a_cor_da_3_registra_o_sinal_com_o_motivo_no_ultimo_moodboard(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    pecas = candidatos_do_piloto()[:4]
    stylist, _ = await busca_feita(caminho_banco, modelo, pecas)
    modelo.turnos = [
        chamar(
            "reagir_a_sugestoes",
            reacoes=[
                {"numero": 2, "reacao": "amei", "motivo": "amei o decote"},
                {"numero": 3, "reacao": "nao_curti", "motivo": "odiei a cor"},
            ],
        )
    ]
    modelo.resumos = ["ama decote, evita amarelo"]
    modelo.respostas = ["Anotei!"]

    # Roda dentro da trava da conversa: não pode tentar pegá-la de novo.
    resposta = await asyncio.wait_for(
        stylist.responder(CHAT_LIBERADO, "amei a 2, odiei a cor da 3"), 5
    )

    assert resposta == "Anotei!"
    nao_curti, amei = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert nao_curti.forca == amei.forca == "forte"
    assert "odiei a cor" in nao_curti.motivo and pecas[2].titulo in nao_curti.motivo
    assert "amei o decote" in amei.motivo and pecas[1].titulo in amei.motivo
    visao = stylist.banco.categoria(CHAT_LIBERADO, CATEGORIA)
    assert visao is not None
    assert [r.imagem for r in visao.referencias] == [miniatura(pecas[1])]
    assert visao.resumo == "ama decote, evita amarelo"
    assert "ama decote, evita amarelo" in resultado(modelo)
    # O Resumo foi reescrito uma vez só, a partir das duas Reações, com os motivos dela.
    [reescrita] = modelo.chamadas_sem_ferramentas
    assert "odiei a cor" in reescrita.mensagens[0]["content"]
    assert "amei o decote" in reescrita.mensagens[0]["content"]


async def test_ferramenta_de_reacao_so_e_oferecida_depois_de_um_moodboard_enviado(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    # Como em produção: com vitrine e canal, a Busca é oferecida desde o primeiro "oi".
    stylist = novo_stylist(caminho_banco, modelo, vitrine=VitrineDaFixture())
    await stylist.responder(CHAT_LIBERADO, "oi", CanalFalso())
    ferramentas = [f.nome for f in modelo.chamadas[0].ferramentas]
    assert "buscar_sugestoes" in ferramentas and "reagir_a_sugestoes" not in ferramentas

    modelo.turnos.append(chamar("buscar_sugestoes", **PEDIDO))
    await stylist.responder(CHAT_LIBERADO, "quero um vestido", CanalFalso())
    await stylist.responder(CHAT_LIBERADO, "amei a 2", CanalFalso())
    assert "reagir_a_sugestoes" in [f.nome for f in modelo.chamadas[-1].ferramentas]


async def test_responder_a_um_moodboard_antigo_aplica_a_reacao_a_ele(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    antigas, novas = candidatos_do_piloto()[:4], candidatos_do_piloto()[4:8]
    stylist, canal = await busca_feita(caminho_banco, modelo, antigas)
    modelo.turnos.append(chamar("buscar_sugestoes", **PEDIDO))
    modelo.escolhas.append([p.goods_id for p in novas])
    await stylist.responder(CHAT_LIBERADO, "mostra outras", canal)
    lista_do_antigo = canal.mensagens[0][1]
    modelo.turnos = [
        chamar(
            "reagir_a_sugestoes",
            reacoes=[{"numero": 3, "reacao": "nao_curti", "motivo": "odiei a cor"}],
        )
    ]

    await stylist.responder(CHAT_LIBERADO, "odiei a cor da 3", respondendo_a=lista_do_antigo)

    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert antigas[2].titulo in sinal.motivo and "odiei a cor" in sinal.motivo
    # O modelo vê de que Moodboard ela fala, mesmo que já tenha saído da janela da conversa.
    pergunta = modelo.chamadas[-1].mensagens[-1]["content"]
    assert pergunta.startswith("[Respondendo ao Moodboard de casamento de dia")
    assert all(p.titulo in pergunta for p in antigas)
    assert pergunta.endswith("odiei a cor da 3")


async def test_responder_a_uma_mensagem_que_nao_e_moodboard_usa_o_ultimo(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    pecas = candidatos_do_piloto()[:4]
    stylist, _ = await busca_feita(caminho_banco, modelo, pecas)
    modelo.turnos = [chamar("reagir_a_sugestoes", reacoes=[{"numero": 1, "reacao": "amei"}])]

    await stylist.responder(CHAT_LIBERADO, "amei a 1", respondendo_a=1)

    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert pecas[0].titulo in sinal.motivo
    assert modelo.chamadas[-1].mensagens[-1]["content"] == "amei a 1"


async def test_duas_reacoes_a_mesma_sugestao_na_mesma_mensagem_valem_na_ordem(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist, _ = await busca_feita(caminho_banco, modelo, candidatos_do_piloto()[:4])
    modelo.turnos = [
        chamar(
            "reagir_a_sugestoes",
            reacoes=[
                {"numero": 2, "reacao": "amei"},
                {"numero": 2, "reacao": "nao_curti", "motivo": "pensando bem, não"},
            ],
        )
    ]

    await stylist.responder(CHAT_LIBERADO, "amei a 2... pensando bem, não")

    visao = stylist.banco.categoria(CHAT_LIBERADO, CATEGORIA)
    assert visao is not None and visao.referencias == []
    with sqlite3.connect(caminho_banco) as conexao:
        assert conexao.execute("PRAGMA foreign_key_check").fetchall() == []


async def test_numero_que_nao_existe_no_moodboard_nao_grava_e_o_modelo_fica_sabendo(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist, _ = await busca_feita(caminho_banco, modelo, candidatos_do_piloto()[:4])
    modelo.turnos = [chamar("reagir_a_sugestoes", reacoes=[{"numero": 7, "reacao": "amei"}])]

    await stylist.responder(CHAT_LIBERADO, "amei a 7")

    assert stylist.banco.buscar_sinais(CHAT_LIBERADO) == []
    assert "Sugestão 7: não existe nesse Moodboard; nada gravado." in resultado(modelo)


def sem_referencia_pendurada(caminho_banco: Path) -> bool:
    with sqlite3.connect(caminho_banco) as conexao:
        return conexao.execute("PRAGMA foreign_key_check").fetchall() == []


async def test_nao_curti_depois_de_um_amei_repetido_em_outro_moodboard_apaga_a_referencia(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    pecas = candidatos_do_piloto()[:4]
    stylist, canal = await busca_feita(caminho_banco, modelo, pecas)
    modelo.turnos.append(chamar("buscar_sugestoes", **PEDIDO))
    modelo.escolhas.append([p.goods_id for p in pecas])
    await stylist.responder(CHAT_LIBERADO, "mais uma vez", canal)
    primeiro, segundo = canal.ids_dos_moodboards

    await stylist.reagir(CHAT_LIBERADO, primeiro, 1, "amei")
    await stylist.reagir(CHAT_LIBERADO, segundo, 1, "amei")
    await stylist.reagir(CHAT_LIBERADO, segundo, 1, "nao_curti")

    visao = stylist.banco.categoria(CHAT_LIBERADO, CATEGORIA)
    assert visao is not None and visao.referencias == []
    assert sem_referencia_pendurada(caminho_banco)


async def test_nao_curti_apaga_a_referencia_da_foto_dela_com_a_mesma_imagem(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    pecas = candidatos_do_piloto()[:4]
    stylist, canal = await busca_feita(caminho_banco, modelo, pecas)
    stylist.banco.guardar_referencia(CHAT_LIBERADO, CATEGORIA, "print dela", miniatura(pecas[0]))
    moodboard_id = canal.ids_dos_moodboards[0]

    await stylist.reagir(CHAT_LIBERADO, moodboard_id, 1, "amei")
    visao = stylist.banco.categoria(CHAT_LIBERADO, CATEGORIA)
    assert visao is not None and len(visao.referencias) == 1
    # A Reação mais recente e explícita vence a Referência antiga com a mesma imagem.
    await stylist.reagir(CHAT_LIBERADO, moodboard_id, 1, "nao_curti")

    visao = stylist.banco.categoria(CHAT_LIBERADO, CATEGORIA)
    assert visao is not None and visao.referencias == []
    assert sem_referencia_pendurada(caminho_banco)


async def test_moodboard_que_nao_chegou_a_ela_nao_conta_como_o_ultimo(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    antigas = candidatos_do_piloto()[:4]
    stylist, _ = await busca_feita(caminho_banco, modelo, antigas)

    class CanalQueFalha(CanalFalso):
        async def enviar_moodboard(
            self, moodboard: Imagem, texto: str, moodboard_id: int, pecas: int
        ) -> list[int]:
            raise RuntimeError("Telegram fora")

    modelo.turnos.append(chamar("buscar_sugestoes", **PEDIDO))
    modelo.escolhas.append([p.goods_id for p in candidatos_do_piloto()[4:8]])
    await stylist.responder(CHAT_LIBERADO, "mostra outras", CanalQueFalha())
    modelo.turnos = [chamar("reagir_a_sugestoes", reacoes=[{"numero": 2, "reacao": "amei"}])]

    await stylist.responder(CHAT_LIBERADO, "amei a 2")

    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert antigas[1].titulo in sinal.motivo


async def test_item_ruim_na_chamada_nao_impede_os_bons_e_e_contado_um_a_um(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    pecas = candidatos_do_piloto()[:4]
    stylist, _ = await busca_feita(caminho_banco, modelo, pecas)
    modelo.turnos = [
        chamar(
            "reagir_a_sugestoes",
            reacoes=[
                {"numero": 2, "reacao": "amei"},
                {"reacao": "nao_curti", "motivo": "a cor"},
                {"numero": "dois", "reacao": "amei"},
                {"numero": 3, "reacao": "Amei"},
            ],
        )
    ]
    modelo.resumos = ["ama a 2"]

    await stylist.responder(CHAT_LIBERADO, "amei a 2, odiei a cor daquela outra")

    [sinal] = stylist.banco.buscar_sinais(CHAT_LIBERADO)
    assert sinal.motivo.startswith("Amou a Sugestão 2")
    visao = stylist.banco.categoria(CHAT_LIBERADO, CATEGORIA)
    assert visao is not None and visao.resumo == "ama a 2"
    texto = resultado(modelo)
    assert not modelo.chamadas[-1].passos[-1].resultados[0].resultado.erro
    assert "Item 2: faltou o número da Sugestão; nada gravado." in texto
    assert 'Item 3: número inválido ("dois"); nada gravado.' in texto
    assert 'Item 4: reação inválida ("Amei"); nada gravado.' in texto
    assert "Resumo da Categoria agora: ama a 2" in texto


async def test_toque_espera_a_trava_do_chat(caminho_banco: Path, modelo: ModeloFalso) -> None:
    stylist, canal = await busca_feita(caminho_banco, modelo, candidatos_do_piloto()[:4])
    trava = stylist._travas[CHAT_LIBERADO]
    # Faz o papel de uma conversa ou Raio-X em andamento neste chat.
    await trava.acquire()

    tarefa = asyncio.create_task(
        stylist.reagir(CHAT_LIBERADO, canal.ids_dos_moodboards[0], 2, "amei")
    )
    await asyncio.sleep(0.05)
    assert not tarefa.done()
    assert stylist.banco.buscar_sinais(CHAT_LIBERADO) == []

    trava.release()
    assert await asyncio.wait_for(tarefa, 5) is not None
    assert len(stylist.banco.buscar_sinais(CHAT_LIBERADO)) == 1
