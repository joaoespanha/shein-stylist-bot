from stylist_bot.telegram import Destino, destino_da_foto


def test_foto_com_legenda_vai_para_a_conversa_e_sem_legenda_para_o_carrinho() -> None:
    assert destino_da_foto("meu gosto pra praia", None, {}) == "conversa"
    assert destino_da_foto(None, None, {}) == "carrinho"
    assert destino_da_foto("   ", None, {}) == "carrinho"


def test_a_primeira_mensagem_do_album_decide_o_album_inteiro() -> None:
    destinos: dict[str, Destino] = {}
    assert destino_da_foto("meu gosto pra trabalho", "a1", destinos) == "conversa"
    assert destino_da_foto(None, "a1", destinos) == "conversa"

    assert destino_da_foto(None, "a2", destinos) == "carrinho"
    assert destino_da_foto(None, "a2", destinos) == "carrinho"


async def test_canal_manda_aviso_foto_com_botoes_de_reacao_e_lista() -> None:
    from types import SimpleNamespace
    from typing import Any

    from stylist_bot.imagem import Imagem
    from stylist_bot.telegram import CanalDoTelegram

    enviados: list[tuple[str, Any]] = []
    teclados: list[Any] = []

    class BotFalso:
        async def send_message(self, chat_id: int, texto: str, **_: Any) -> Any:
            enviados.append(("texto", texto))
            return SimpleNamespace(message_id=len(enviados))

        async def send_photo(self, chat_id: int, foto: bytes, reply_markup: Any = None) -> Any:
            enviados.append(("foto", foto))
            teclados.append(reply_markup)
            return SimpleNamespace(message_id=len(enviados))

    canal = CanalDoTelegram(BotFalso(), 1)
    await canal.avisar("garimpando")
    ids = await canal.enviar_moodboard(Imagem("image/png", b"png"), "lista", 7, 3)

    assert enviados == [("texto", "garimpando"), ("foto", b"png"), ("texto", "lista")]
    assert ids == [2, 3]
    [teclado] = teclados
    linhas = [[(b.text, b.callback_data) for b in linha] for linha in teclado.inline_keyboard]
    assert linhas == [
        [("❤️ 1", "reacao:7:1:amei"), ("❤️ 2", "reacao:7:2:amei"), ("❤️ 3", "reacao:7:3:amei")],
        [
            ("👎 1", "reacao:7:1:nao_curti"),
            ("👎 2", "reacao:7:2:nao_curti"),
            ("👎 3", "reacao:7:3:nao_curti"),
        ],
    ]


def test_resposta_em_varias_mensagens_sai_em_ordem_e_cada_uma_partida_no_limite() -> None:
    from stylist_bot.telegram import LIMITE_TELEGRAM, partes_da_resposta

    longa = "x" * (LIMITE_TELEGRAM + 1)
    assert partes_da_resposta(["Raio-X", longa]) == ["Raio-X", "x" * LIMITE_TELEGRAM, "x"]
    assert partes_da_resposta("oi") == ["oi"]
    assert partes_da_resposta(None) == []
