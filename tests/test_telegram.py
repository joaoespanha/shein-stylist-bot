from stylist_bot.telegram import Destino, destino_da_foto


def test_foto_com_legenda_vai_para_a_conversa_e_sem_legenda_para_a_faxina() -> None:
    assert destino_da_foto("meu gosto pra praia", None, {}) == "conversa"
    assert destino_da_foto(None, None, {}) == "faxina"
    assert destino_da_foto("   ", None, {}) == "faxina"


def test_a_primeira_mensagem_do_album_decide_o_album_inteiro() -> None:
    destinos: dict[str, Destino] = {}
    assert destino_da_foto("meu gosto pra trabalho", "a1", destinos) == "conversa"
    assert destino_da_foto(None, "a1", destinos) == "conversa"

    assert destino_da_foto(None, "a2", destinos) == "faxina"
    assert destino_da_foto(None, "a2", destinos) == "faxina"


async def test_canal_manda_aviso_foto_e_lista() -> None:
    from typing import Any

    from stylist_bot.imagem import Imagem
    from stylist_bot.telegram import CanalDoTelegram

    enviados: list[tuple[str, Any]] = []

    class BotFalso:
        async def send_message(self, chat_id: int, texto: str, **_: Any) -> None:
            enviados.append(("texto", texto))

        async def send_photo(self, chat_id: int, foto: bytes) -> None:
            enviados.append(("foto", foto))

    canal = CanalDoTelegram(BotFalso(), 1)
    await canal.avisar("garimpando")
    await canal.enviar_moodboard(Imagem("image/png", b"png"), "lista")
    assert enviados == [("texto", "garimpando"), ("foto", b"png"), ("texto", "lista")]


def test_resposta_em_varias_mensagens_sai_em_ordem_e_cada_uma_partida_no_limite() -> None:
    from stylist_bot.telegram import LIMITE_TELEGRAM, partes_da_resposta

    longa = "x" * (LIMITE_TELEGRAM + 1)
    assert partes_da_resposta(["Faxina", longa]) == ["Faxina", "x" * LIMITE_TELEGRAM, "x"]
    assert partes_da_resposta("oi") == ["oi"]
    assert partes_da_resposta(None) == []
