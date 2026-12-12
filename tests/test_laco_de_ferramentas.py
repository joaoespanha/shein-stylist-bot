import asyncio

from conftest import CHAT_LIBERADO, ModeloFalso, chamar

from stylist_bot.ferramentas import Caixa, ChamadaDeFerramenta, Ferramenta, Resultado, Turno
from stylist_bot.imagem import Imagem
from stylist_bot.stylist import (
    LIMITE_ATINGIDO,
    LIMITE_DE_FERRAMENTAS_POR_MENSAGEM,
    RESPOSTA_VAZIA,
    Stylist,
)

FOTO = Imagem("image/jpeg", b"foto")


async def test_conversa_declara_as_ferramentas_do_perfil(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    await stylist.responder(CHAT_LIBERADO, "oi")

    nomes = {f.nome for f in modelo.chamadas[-1].ferramentas}
    assert {"guardar_referencia", "atualizar_perfil_global", "ver_categoria", "buscar_sinais"} <= (
        nomes
    )


async def test_resultado_da_ferramenta_volta_ao_modelo_antes_da_resposta(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.turnos = [chamar("ver_categoria", nome="praia")]
    modelo.respostas = ["ainda não sei nada de praia"]

    assert await stylist.responder(CHAT_LIBERADO, "e praia?") == "ainda não sei nada de praia"

    primeira, segunda = modelo.chamadas
    assert primeira.passos == []
    [passo] = segunda.passos
    assert passo.turno.chamadas[0].nome == "ver_categoria"
    assert "praia" in passo.resultados[0].resultado.texto
    assert passo.resultados[0].id == passo.turno.chamadas[0].id
    # Só a resposta final entra na conversa guardada.
    await stylist.responder(CHAT_LIBERADO, "ok")
    assert [m["content"] for m in modelo.chamadas[-1].mensagens] == [
        "e praia?",
        "ainda não sei nada de praia",
        "ok",
    ]


async def test_limite_de_chamadas_por_mensagem_forca_resposta_em_texto(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.turnos = [chamar("buscar_sinais") for _ in range(LIMITE_DE_FERRAMENTAS_POR_MENSAGEM)]
    modelo.respostas = ["chega de busca"]

    assert await stylist.responder(CHAT_LIBERADO, "procura tudo") == "chega de busca"

    assert len(modelo.chamadas) == LIMITE_DE_FERRAMENTAS_POR_MENSAGEM + 1
    assert all(c.pode_chamar for c in modelo.chamadas[:-1])
    assert modelo.chamadas[-1].pode_chamar is False


async def test_chamada_alem_do_limite_nao_executa(stylist: Stylist, modelo: ModeloFalso) -> None:
    modelo.turnos = [chamar("buscar_sinais") for _ in range(LIMITE_DE_FERRAMENTAS_POR_MENSAGEM)]
    modelo.turnos.append(chamar("buscar_sinais", "teimosa"))

    modelo.respostas = ["fim"]

    assert await stylist.responder(CHAT_LIBERADO, "procura") == "fim"

    # A chamada teimosa recebe o aviso de limite em vez de executar.
    [resultado] = modelo.chamadas[-1].passos[-1].resultados
    assert resultado.resultado.texto == LIMITE_ATINGIDO
    assert resultado.resultado.erro
    assert modelo.chamadas[-1].pode_chamar is False


async def test_foto_com_legenda_vai_para_o_modelo_junto_da_mensagem(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.guardar_foto(CHAT_LIBERADO, "m1", FOTO)
    await stylist.responder_com_fotos(CHAT_LIBERADO, "meu gosto pra trabalho", "m1")

    chamada = modelo.chamadas[-1]
    assert chamada.imagens == [FOTO]
    assert chamada.mensagens[-1]["content"] == "[Mandou 1 foto(s)] meu gosto pra trabalho"


async def test_caixa_responde_erro_para_ferramenta_desconhecida_ou_que_falha() -> None:
    caixa = Caixa()

    async def quebra(_: dict[str, object]) -> Resultado:
        raise RuntimeError("bum")

    caixa.registrar(Ferramenta("quebra", "falha", {"type": "object"}), quebra)

    desconhecida = await caixa.executar(ChamadaDeFerramenta("1", "nao_existe", {}))
    falha = await caixa.executar(ChamadaDeFerramenta("2", "quebra", {}))
    assert desconhecida.resultado.erro and falha.resultado.erro
    assert falha.id == "2"


async def test_turno_so_com_texto_e_a_resposta_final() -> None:
    assert Turno("oi").chamadas == []


async def test_resposta_final_vazia_tenta_de_novo_e_nunca_guarda_vazio(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.respostas = ["", "agora sim"]

    assert await stylist.responder(CHAT_LIBERADO, "oi") == "agora sim"
    assert "vazia" in modelo.chamadas[-1].system

    modelo.respostas = ["", ""]
    assert await stylist.responder(CHAT_LIBERADO, "oi?") == RESPOSTA_VAZIA
    assert all(linha[1] for linha in stylist.banco.ultimas_mensagens(CHAT_LIBERADO, 10))


async def test_janela_pula_mensagens_vazias_guardadas(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    stylist.banco.guardar_mensagem(CHAT_LIBERADO, "user", "a")
    stylist.banco.guardar_mensagem(CHAT_LIBERADO, "assistant", "")

    await stylist.responder(CHAT_LIBERADO, "b")

    assert all(m["content"] for m in modelo.chamadas[-1].mensagens)


async def test_mensagens_do_mesmo_chat_sao_atendidas_uma_de_cada_vez(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    liberar = asyncio.Event()
    original = modelo.conversar
    em_andamento = 0
    maximo = 0

    async def devagar(*args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal em_andamento, maximo
        em_andamento += 1
        maximo = max(maximo, em_andamento)
        await liberar.wait()
        em_andamento -= 1
        return await original(*args, **kwargs)

    modelo.conversar = devagar  # type: ignore[method-assign]
    primeira = asyncio.create_task(stylist.responder(CHAT_LIBERADO, "um"))
    segunda = asyncio.create_task(stylist.responder(CHAT_LIBERADO, "dois"))
    await asyncio.sleep(0.01)
    liberar.set()
    await asyncio.gather(primeira, segunda)

    assert maximo == 1
    # A segunda mensagem já vê a primeira e a resposta dela.
    assert [m["content"] for m in modelo.chamadas[-1].mensagens][:2] == ["um", "resposta 1"]
