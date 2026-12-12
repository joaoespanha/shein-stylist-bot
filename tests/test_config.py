from decimal import Decimal
from pathlib import Path

import pytest

from stylist_bot.config import carregar_config

BASE = {"TELEGRAM_TOKEN": "tok", "ANTHROPIC_API_KEY": "key"}


def test_le_os_chats_liberados_separados_por_virgula() -> None:
    config = carregar_config({**BASE, "ALLOWED_CHAT_IDS": " 111, -100222 ,333"})

    assert config.chats_liberados == {111, -100222, 333}


@pytest.mark.parametrize("valor", [None, "", "  ", " , "])
def test_sem_chats_liberados_ninguem_e_respondido(valor: str | None) -> None:
    env = dict(BASE) if valor is None else {**BASE, "ALLOWED_CHAT_IDS": valor}

    assert carregar_config(env).chats_liberados == set()


@pytest.mark.parametrize("faltando", ["TELEGRAM_TOKEN", "ANTHROPIC_API_KEY"])
def test_variavel_obrigatoria_faltando_da_erro_com_o_nome_dela(faltando: str) -> None:
    env = {chave: valor for chave, valor in BASE.items() if chave != faltando}

    with pytest.raises(ValueError, match=faltando):
        carregar_config(env)


def test_banco_e_personalidade_ficam_na_pasta_de_dados() -> None:
    padrao = carregar_config(BASE)
    assert padrao.caminho_banco == Path("data/stylist.db")
    assert padrao.caminho_persona == Path("data/persona.md")

    outra = carregar_config({**BASE, "DATA_DIR": "/app/data"})
    assert outra.caminho_banco == Path("/app/data/stylist.db")
    assert outra.caminho_persona == Path("/app/data/persona.md")


def test_cambio_de_reserva_tem_padrao_e_aceita_virgula() -> None:
    assert carregar_config(BASE).cambio_reserva == Decimal("5.70")
    assert carregar_config({**BASE, "CAMBIO_RESERVA": " 5,85 "}).cambio_reserva == Decimal("5.85")


@pytest.mark.parametrize("valor", ["abc", "0", "-1"])
def test_cambio_de_reserva_invalido_da_erro_com_o_nome_dela(valor: str) -> None:
    with pytest.raises(ValueError, match="CAMBIO_RESERVA"):
        carregar_config({**BASE, "CAMBIO_RESERVA": valor})


def test_apify_token_opcional_vira_none() -> None:
    from stylist_bot.config import carregar_config

    env = {"TELEGRAM_TOKEN": "t", "ANTHROPIC_API_KEY": "a"}
    assert carregar_config(env).apify_token is None
    assert carregar_config(env | {"APIFY_TOKEN": "x"}).apify_token == "x"
