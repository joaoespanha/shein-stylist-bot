# shein-stylist-bot

Bot de stylist pessoal no Telegram: lê prints do carrinho da Shein, monta um perfil de gosto por categoria e sugere peças reais com moodboard e recomendação de tamanho.

Protótipo pessoal de fim de semana, não é produto.

> Dados pessoais (prints, perfil, selfies) ficam em `data/`, que está no `.gitignore`. Segredos ficam no `.env`.

## Rodar

Pré-requisitos: `.env` preenchido (veja `.env.example`) e a personalidade do bot em `data/persona.md`.

```sh
docker compose up -d --build   # sobe o bot (long polling, sem webhook)
docker compose logs -f bot     # acompanha; chats não liberados aparecem aqui com o ID
```

Para liberar alguém: a pessoa manda uma mensagem ao bot, o ID aparece no log como `Chat não liberado ignorado: id=...`, ele entra em `ALLOWED_CHAT_IDS` no `.env` e o bot é reiniciado com `docker compose up -d`.

## Desenvolver

```sh
uv sync
uv run pytest
uv run ruff check src tests && uv run mypy
```
