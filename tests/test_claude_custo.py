"""O adaptador do Claude registra o custo de toda chamada, sem rede (cliente falso)."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from stylist_bot.banco import Banco
from stylist_bot.claude import Claude
from stylist_bot.imagem import Imagem

DIA = date(2026, 12, 12)


class ClienteFalso:
    def __init__(self, texto: str) -> None:
        self.pedidos: list[dict[str, Any]] = []
        self.texto = texto
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._criar))

    async def _criar(self, **pedido: Any) -> Any:
        self.pedidos.append(pedido)
        return SimpleNamespace(
            stop_reason="end_turn",
            stop_details=None,
            content=[
                SimpleNamespace(
                    type="text",
                    text=self.texto,
                    model_dump=lambda **_: {"type": "text", "text": self.texto},
                )
            ],
            model="claude-sonnet-5-5",
            usage=SimpleNamespace(input_tokens=1_000_000, output_tokens=100_000),
        )


def claude(tmp_path: Path, texto: str = "oi") -> tuple[Claude, ClienteFalso, Banco]:
    banco = Banco(tmp_path / "b.db")
    cliente = ClienteFalso(texto)
    return Claude(cliente, banco=banco, hoje=lambda: DIA), cliente, banco  # type: ignore[arg-type]


async def test_conversa_registra_custo(tmp_path: Path) -> None:
    modelo, _, banco = claude(tmp_path)
    await modelo.responder("s", [{"role": "user", "content": "oi"}])
    custo = banco.custo_do_dia(DIA)
    # Sonnet 5.5: US$ 2 por milhão de tokens de entrada e US$ 10 por milhão de saída.
    assert custo.total == Decimal("3")
    assert custo.chamadas_ao_claude == 1


async def test_escolha_com_imagens_manda_imagens_e_registra(tmp_path: Path) -> None:
    modelo, cliente, banco = claude(tmp_path, json.dumps({"escolhas": []}))
    bruta = await modelo.responder_com_imagens(
        "s", "pedido", [Imagem("image/png", b"x")], {"type": "object"}
    )
    assert json.loads(bruta) == {"escolhas": []}
    conteudo = cliente.pedidos[0]["messages"][0]["content"]
    assert conteudo[0]["type"] == "image" and conteudo[-1] == {"type": "text", "text": "pedido"}
    assert banco.custo_do_dia(DIA).chamadas_ao_claude == 1


async def test_conversa_com_ferramentas_registra_custo_como_conversa(tmp_path: Path) -> None:
    modelo, _, banco = claude(tmp_path)
    await modelo.conversar("s", [{"role": "user", "content": "oi"}], [], [], [], True)
    linha = banco._conexao.execute("SELECT uso FROM custos").fetchall()
    assert linha == [("conversa",)]


async def test_custo_pelo_modelo_que_respondeu(tmp_path: Path) -> None:
    from stylist_bot import claude as adaptador

    modelo, cliente, banco = claude(tmp_path)
    original = cliente._criar

    async def de_reserva(**pedido: Any) -> Any:
        resposta = await original(**pedido)
        resposta.model = "modelo-de-reserva"
        return resposta

    cliente.beta.messages.create = de_reserva
    adaptador.PRECOS["modelo-de-reserva"] = (Decimal("1"), Decimal("1"))
    try:
        await modelo.responder("s", [{"role": "user", "content": "oi"}])
    finally:
        del adaptador.PRECOS["modelo-de-reserva"]
    assert banco.custo_do_dia(DIA).total == Decimal("1.1")


async def test_reescrita_do_resumo_registra_custo_como_resumo(tmp_path: Path) -> None:
    modelo, _, banco = claude(tmp_path)
    await modelo.reescrever_resumo("s", "pedido")
    linha = banco._conexao.execute("SELECT uso FROM custos").fetchall()
    assert linha == [("resumo",)]


async def test_conversa_guarda_os_blocos_brutos(tmp_path: Path) -> None:
    modelo, _, _ = claude(tmp_path)
    turno = await modelo.conversar("s", [{"role": "user", "content": "oi"}], [], [], [], True)
    assert turno.bruto == [{"type": "text", "text": "oi"}]


async def test_coloracao_registra_custo_como_coloracao(tmp_path: Path) -> None:
    modelo, _, banco = claude(tmp_path, "{}")
    await modelo.responder_com_imagens(
        "s", "pedido", [Imagem("image/jpeg", b"selfie")], {"type": "object"}, uso="coloracao"
    )
    linha = banco._conexao.execute("SELECT uso FROM custos").fetchall()
    assert linha == [("coloracao",)]
