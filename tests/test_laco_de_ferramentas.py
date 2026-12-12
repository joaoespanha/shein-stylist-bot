from conftest import CHAT_LIBERADO, ModeloFalso, chamar

from stylist_bot.ferramentas import Caixa, ChamadaDeFerramenta, Ferramenta, Resultado, Turno
from stylist_bot.imagem import Imagem
from stylist_bot.stylist import LIMITE_DE_FERRAMENTAS_POR_MENSAGEM, Stylist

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

    assert await stylist.responder(CHAT_LIBERADO, "procura") == "teimosa"
    assert len(modelo.chamadas) == LIMITE_DE_FERRAMENTAS_POR_MENSAGEM + 1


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
