from pathlib import Path

from conftest import (
    CHAT_ESTRANHO,
    CHAT_LIBERADO,
    OUTRO_CHAT_LIBERADO,
    PERSONA,
    ModeloFalso,
    novo_stylist,
)

from stylist_bot.stylist import Stylist


async def test_mensagem_de_chat_nao_liberado_e_ignorada(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    assert await stylist.responder(CHAT_ESTRANHO, "oi") is None
    assert await stylist.start(CHAT_ESTRANHO) is None
    assert modelo.chamadas == []


async def test_chat_liberado_recebe_resposta_do_modelo_no_tom_da_persona(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.respostas = ["oi, perfeita"]

    assert await stylist.responder(CHAT_LIBERADO, "oi") == "oi, perfeita"

    [chamada] = modelo.chamadas
    assert PERSONA in chamada.system
    assert chamada.mensagens == [{"role": "user", "content": "oi"}]


async def test_lembra_o_que_foi_dito_mesmo_depois_de_reiniciar(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    antes = novo_stylist(caminho_banco, modelo)
    modelo.respostas = ["anotado: M em vestido"]
    await antes.responder(CHAT_LIBERADO, "uso M em vestido")

    depois = novo_stylist(caminho_banco, modelo)
    await depois.responder(CHAT_LIBERADO, "qual meu tamanho?")

    assert modelo.chamadas[-1].mensagens == [
        {"role": "user", "content": "uso M em vestido"},
        {"role": "assistant", "content": "anotado: M em vestido"},
        {"role": "user", "content": "qual meu tamanho?"},
    ]


async def test_conversas_de_usuarias_diferentes_nao_se_misturam(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    await stylist.responder(CHAT_LIBERADO, "segredo da primeira")
    await stylist.responder(OUTRO_CHAT_LIBERADO, "oi")

    assert modelo.chamadas[-1].mensagens == [{"role": "user", "content": "oi"}]


async def test_memoria_curta_leva_so_as_ultimas_mensagens_comecando_pela_usuaria(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    for n in range(1, 16):
        await stylist.responder(CHAT_LIBERADO, f"msg {n}")

    await stylist.responder(CHAT_LIBERADO, "msg 16")

    enviadas = modelo.chamadas[-1].mensagens
    # 30 mensagens guardadas + a nova = 31; as 20 últimas começam numa resposta
    # do bot (a da msg 6), que é descartada para a janela abrir com a Usuária.
    assert len(enviadas) == 19
    assert enviadas[0] == {"role": "user", "content": "msg 7"}
    assert enviadas[-1] == {"role": "user", "content": "msg 16"}


async def test_start_apresenta_o_bot_e_pede_os_prints_do_carrinho(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    modelo.respostas = ["apresentação", "beleza"]

    assert await stylist.start(CHAT_LIBERADO) == "apresentação"

    [chamada] = modelo.chamadas
    assert "3 linhas" in chamada.system
    assert "presente" in chamada.system
    assert "prints do carrinho" in chamada.system

    await stylist.responder(CHAT_LIBERADO, "mandei")
    assert modelo.chamadas[-1].mensagens[-2:] == [
        {"role": "assistant", "content": "apresentação"},
        {"role": "user", "content": "mandei"},
    ]
    assert "prints do carrinho" not in modelo.chamadas[-1].system


async def test_usuaria_nova_comeca_com_perfil_vazio_no_prompt(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    await stylist.responder(CHAT_LIBERADO, "oi")

    system = modelo.chamadas[-1].system
    assert "Perfil global: ainda vazio" in system
    assert "Categorias: nenhuma ainda" in system


async def test_resposta_nunca_leva_emoji(stylist: Stylist, modelo: ModeloFalso) -> None:
    modelo.respostas = ["amei 😍 esse vestido ✨ — é a sua cara ❤️👍🏽", "ok"]

    resposta = await stylist.responder(CHAT_LIBERADO, "olha esse")

    assert resposta == "amei esse vestido — é a sua cara"
    await stylist.responder(CHAT_LIBERADO, "e aí?")
    assert modelo.chamadas[-1].mensagens[1] == {
        "role": "assistant",
        "content": "amei esse vestido — é a sua cara",
    }
