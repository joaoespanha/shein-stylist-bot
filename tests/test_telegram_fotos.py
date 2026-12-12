"""O handler de fotos do Telegram, com Update e contexto falsos (sem rede)."""

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import CHAT_LIBERADO, ModeloFalso

from stylist_bot import telegram
from stylist_bot.stylist import Stylist


@dataclass
class Foto:
    dados: bytes

    async def get_file(self) -> Any:
        async def baixar() -> bytearray:
            return bytearray(self.dados)

        return SimpleNamespace(download_as_bytearray=baixar)


@dataclass
class BotFalso:
    enviadas: list[str] = field(default_factory=list)

    async def send_message(self, chat_id: int, texto: str, **_: Any) -> Any:
        self.enviadas.append(texto)
        return SimpleNamespace(message_id=len(self.enviadas))

    async def edit_message_text(self, texto: str, **_: Any) -> None:
        self.enviadas.append(f"(editado) {texto}")

    async def send_chat_action(self, *_: Any) -> None:
        pass


@dataclass
class Contexto:
    bot: BotFalso = field(default_factory=BotFalso)
    chat_data: dict[str, Any] = field(default_factory=dict)
    tarefas: list[Any] = field(default_factory=list)

    @property
    def application(self) -> Any:
        return SimpleNamespace(create_task=lambda coro, update=None: self.tarefas.append(coro))


def atualizacao(dados: bytes, legenda: str | None, album: str | None, id_: int) -> Any:
    mensagem = SimpleNamespace(
        photo=[Foto(dados)],
        document=None,
        caption=legenda,
        media_group_id=album,
        message_id=id_,
    )
    return SimpleNamespace(
        effective_message=mensagem, effective_chat=SimpleNamespace(id=CHAT_LIBERADO)
    )


def ao_foto(stylist: Stylist) -> Any:
    app = telegram.criar_app("123:falso", stylist)
    for handler in app.handlers[0]:
        if getattr(handler.callback, "__name__", "") == "ao_foto":
            return handler.callback
    raise AssertionError("handler de foto não registrado")


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telegram, "ESPERA_DO_ALBUM", 0)


async def test_album_com_legenda_responde_uma_vez_com_todas_as_fotos_e_legendas(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    handler, contexto = ao_foto(stylist), Contexto()
    modelo.respostas = ["lindas"]

    await handler(atualizacao(b"1", "meu gosto pra trabalho", "a1", 1), contexto)
    await handler(atualizacao(b"2", None, "a1", 2), contexto)
    await handler(atualizacao(b"3", "essa também", "a1", 3), contexto)
    assert len(contexto.tarefas) == 1
    await contexto.tarefas[0]

    [chamada] = modelo.chamadas
    assert [i.dados for i in chamada.imagens] == [b"1", b"2", b"3"]
    assert "meu gosto pra trabalho" in chamada.mensagens[-1]["content"]
    assert "essa também" in chamada.mensagens[-1]["content"]
    assert contexto.bot.enviadas == ["lindas"]
    assert stylist.banco.prints_pendentes(CHAT_LIBERADO) == []


async def test_album_sem_legenda_vira_prints_do_carrinho(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    handler, contexto = ao_foto(stylist), Contexto()

    await handler(atualizacao(b"1", None, "a1", 1), contexto)
    await handler(atualizacao(b"2", None, "a1", 2), contexto)

    assert len(stylist.banco.prints_pendentes(CHAT_LIBERADO)) == 2
    assert modelo.chamadas == [] and contexto.tarefas == []


async def test_foto_avulsa_com_legenda_responde_na_hora(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    handler, contexto = ao_foto(stylist), Contexto()

    await handler(atualizacao(b"1", "meu gosto pra praia", None, 7), contexto)

    assert len(modelo.chamadas) == 1 and contexto.tarefas == []
