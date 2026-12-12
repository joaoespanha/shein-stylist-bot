"""Configuração lida do ambiente (.env via Docker Compose)."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

OBRIGATORIAS = ("TELEGRAM_TOKEN", "ANTHROPIC_API_KEY")
CAMBIO_RESERVA_PADRAO = Decimal("5.70")
"""Reais por dólar quando a PTAX não responde (perto da PTAX de dez/2026)."""


@dataclass(frozen=True)
class Config:
    telegram_token: str
    chats_liberados: set[int]
    pasta_dados: Path
    cambio_reserva: Decimal
    apify_token: str | None = None
    """Sem ele, o bot conversa mas não faz Busca."""

    @property
    def caminho_banco(self) -> Path:
        return self.pasta_dados / "stylist.db"

    @property
    def caminho_persona(self) -> Path:
        """A personalidade do bot fica fora do git (o repo é público)."""
        return self.pasta_dados / "persona.md"


def carregar_config(env: Mapping[str, str]) -> Config:
    faltando = [nome for nome in OBRIGATORIAS if not env.get(nome, "").strip()]
    if faltando:
        raise ValueError(f"Faltam variáveis no .env: {', '.join(faltando)}")
    return Config(
        telegram_token=env["TELEGRAM_TOKEN"],
        chats_liberados={
            int(parte) for parte in env.get("ALLOWED_CHAT_IDS", "").split(",") if parte.strip()
        },
        pasta_dados=Path(env.get("DATA_DIR", "data")),
        cambio_reserva=_cambio_reserva(env.get("CAMBIO_RESERVA", "")),
        apify_token=env.get("APIFY_TOKEN", "").strip() or None,
    )


def _cambio_reserva(valor: str) -> Decimal:
    if not valor.strip():
        return CAMBIO_RESERVA_PADRAO
    try:
        cambio = Decimal(valor.strip().replace(",", "."))
    except InvalidOperation:
        raise ValueError(f"CAMBIO_RESERVA inválido: {valor!r} (use algo como 5,70)") from None
    if cambio <= 0:
        raise ValueError(f"CAMBIO_RESERVA inválido: {valor!r} (use algo como 5,70)")
    return cambio
