"""Configuração lida do ambiente (.env via Docker Compose)."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

OBRIGATORIAS = ("TELEGRAM_TOKEN", "ANTHROPIC_API_KEY")


@dataclass(frozen=True)
class Config:
    telegram_token: str
    chats_liberados: set[int]
    pasta_dados: Path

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
    )
