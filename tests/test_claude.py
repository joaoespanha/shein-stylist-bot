import io
from types import SimpleNamespace
from typing import Any, cast

from anthropic import AsyncAnthropic
from anthropic.types.beta import BetaMessage
from PIL import Image

from stylist_bot.claude import Claude
from stylist_bot.ferramentas import (
    ChamadaDeFerramenta,
    Ferramenta,
    Passo,
    Resultado,
    ResultadoDeFerramenta,
    Turno,
)
from stylist_bot.imagem import Imagem

USO = {"input_tokens": 1, "output_tokens": 1}


class ClienteFalso:
    """Só o pedaço do SDK que o adaptador usa; grava os argumentos de cada chamada."""

    def __init__(self, resposta: dict[str, Any]) -> None:
        self.pedidos: list[dict[str, Any]] = []
        self.resposta = resposta
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **pedido: Any) -> BetaMessage:
        self.pedidos.append(pedido)
        return BetaMessage.model_validate(
            {"id": "m", "type": "message", "role": "assistant", "model": "x", "usage": USO}
            | self.resposta
        )


def claude(resposta: dict[str, Any]) -> tuple[Claude, ClienteFalso]:
    cliente = ClienteFalso(resposta)
    return Claude(cast(AsyncAnthropic, cliente)), cliente


async def test_pedido_de_ferramenta_vira_turno_com_chamadas() -> None:
    modelo, _ = claude(
        {
            "stop_reason": "tool_use",
            "content": [
                {"type": "text", "text": "vou olhar"},
                {"type": "tool_use", "id": "t1", "name": "ver_categoria", "input": {"nome": "a"}},
            ],
        }
    )

    turno = await modelo.conversar("s", [{"role": "user", "content": "oi"}], [], [], [], True)

    assert turno == Turno("vou olhar", [ChamadaDeFerramenta("t1", "ver_categoria", {"nome": "a"})])


async def test_conversa_leva_imagens_ferramentas_e_passos_no_formato_da_api() -> None:
    modelo, cliente = claude(
        {"stop_reason": "end_turn", "content": [{"type": "text", "text": "pronto"}]}
    )
    foto = Imagem("image/png", b"x")
    chamada = ChamadaDeFerramenta("t1", "ver_categoria", {"nome": "a"})
    passo = Passo(
        Turno("", [chamada]), [ResultadoDeFerramenta("t1", Resultado("resumo", imagens=[foto]))]
    )
    ferramenta = Ferramenta("ver_categoria", "mostra", {"type": "object"})

    turno = await modelo.conversar(
        "s", [{"role": "user", "content": "olha"}], [foto], [ferramenta], [passo], False
    )

    assert turno == Turno("pronto")
    [pedido] = cliente.pedidos
    assert pedido["tools"] == [
        {"name": "ver_categoria", "description": "mostra", "input_schema": {"type": "object"}}
    ]
    assert pedido["tool_choice"] == {"type": "none"}
    usuaria, pedido_de_ferramenta, resultado = pedido["messages"]
    assert [b["type"] for b in usuaria["content"]] == ["image", "text"]
    assert pedido_de_ferramenta == {
        "role": "assistant",
        "content": [
            {"type": "tool_use", "id": "t1", "name": "ver_categoria", "input": {"nome": "a"}}
        ],
    }
    [bloco] = resultado["content"]
    assert bloco["type"] == "tool_result" and bloco["tool_use_id"] == "t1"
    assert [b["type"] for b in bloco["content"]] == ["text", "image"]


async def test_recusa_na_conversa_vira_resposta_educada() -> None:
    modelo, _ = claude({"stop_reason": "refusal", "content": []})

    turno = await modelo.conversar("s", [{"role": "user", "content": "x"}], [], [], [], True)

    assert turno.chamadas == [] and "consigo" in turno.texto


async def test_turno_com_pensamento_e_repetido_sem_mudar_na_volta_seguinte() -> None:
    modelo, cliente = claude(
        {
            "stop_reason": "tool_use",
            "content": [
                {"type": "thinking", "thinking": "", "signature": "SIG"},
                {"type": "tool_use", "id": "t1", "name": "ver_categoria", "input": {"nome": "a"}},
            ],
        }
    )
    mensagens: list[Any] = [{"role": "user", "content": "oi"}]
    turno = await modelo.conversar("s", mensagens, [], [], [], True)
    passo = Passo(turno, [ResultadoDeFerramenta("t1", Resultado("ok"))])
    cliente.resposta = {"stop_reason": "end_turn", "content": [{"type": "text", "text": "fim"}]}

    await modelo.conversar("s", mensagens, [], [], [passo], True)

    repetido = cliente.pedidos[-1]["messages"][1]["content"]
    assert repetido[0] == {"type": "thinking", "thinking": "", "signature": "SIG"}
    assert repetido[1]["type"] == "tool_use" and repetido[1]["id"] == "t1"


async def test_recusa_na_reescrita_do_resumo_vira_erro() -> None:
    import pytest

    from stylist_bot.stylist import ModeloIndisponivel

    modelo, _ = claude({"stop_reason": "refusal", "content": []})

    with pytest.raises(ModeloIndisponivel):
        await modelo.reescrever_resumo("s", "pedido")


async def test_raio_x_numera_os_prints_com_o_tamanho_em_que_o_modelo_os_ve() -> None:
    modelo, cliente = claude(
        {"stop_reason": "end_turn", "content": [{"type": "text", "text": "{}"}]}
    )
    saida = io.BytesIO()
    Image.new("RGB", (3840, 2160), "white").save(saida, "PNG")
    grande = Imagem("image/png", saida.getvalue())
    quebrado = Imagem("image/jpeg", b"x")

    await modelo.responder_em_json("s", "faz o Raio-X", [grande, quebrado], {"type": "object"})

    [pedido] = cliente.pedidos
    [usuaria] = pedido["messages"]
    blocos = usuaria["content"]
    assert [b["type"] for b in blocos] == ["text", "image", "text", "image", "text"]
    # As caixas vêm em pixels do print reduzido: o rótulo diz esse tamanho ao modelo.
    assert blocos[0]["text"] == "Print 1 (2576x1449 px):"
    assert blocos[2]["text"] == "Print 2:"
    assert blocos[4]["text"] == "faz o Raio-X"
