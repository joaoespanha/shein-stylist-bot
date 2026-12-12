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
