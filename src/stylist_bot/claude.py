"""Adaptador do Claude: implementa o Modelo que o Stylist usa."""

import base64
import logging
from typing import Literal, cast

import anthropic
from anthropic import AsyncAnthropic
from anthropic.types.beta import BetaContentBlockParam, BetaMessage, BetaMessageParam

from stylist_bot.carrinho import Print
from stylist_bot.stylist import Mensagem, ModeloIndisponivel

TipoDeImagem = Literal["image/jpeg", "image/png", "image/gif", "image/webp"]

MODELO = "claude-sonnet-5-5"
RESPOSTA_RECUSADA = "Essa eu não consigo responder. Me pergunta de outro jeito?"

log = logging.getLogger(__name__)


class Claude:
    def __init__(self, cliente: AsyncAnthropic | None = None) -> None:
        self._cliente = cliente or AsyncAnthropic()

    async def responder(self, system: str, mensagens: list[Mensagem]) -> str:
        # Um dict literal por papel só para o mypy escolher o TypedDict certo do SDK.
        conversa: list[BetaMessageParam] = [
            {"role": "user", "content": m["content"]}
            if m["role"] == "user"
            else {"role": "assistant", "content": m["content"]}
            for m in mensagens
        ]
        try:
            resposta = await self._cliente.beta.messages.create(
                model=MODELO,
                max_tokens=16000,
                system=system,
                messages=conversa,
                # Conversa de chat: esforço baixo deixa a resposta rápida e curta.
                output_config={"effort": "low"},
                # Se um classificador de segurança recusar por engano, o próprio servidor
                # refaz o pedido num modelo de reserva escolhido pela categoria da recusa.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIError as erro:
            raise ModeloIndisponivel from erro
        if resposta.stop_reason == "refusal":
            log.warning("Recusa do modelo: %s", resposta.stop_details)
            return RESPOSTA_RECUSADA
        return _texto(resposta)

    async def responder_em_json(
        self, system: str, pedido: str, prints: list[Print], esquema: dict[str, object]
    ) -> str:
        conteudo: list[BetaContentBlockParam] = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": cast(TipoDeImagem, p.media_type),
                    "data": base64.standard_b64encode(p.dados).decode("ascii"),
                },
            }
            for p in prints
        ]
        conteudo.append({"type": "text", "text": pedido})
        try:
            resposta = await self._cliente.beta.messages.create(
                model=MODELO,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": conteudo}],
                # Ler preço e tamanho de vários prints pede mais cuidado que a conversa.
                output_config={
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": esquema},
                },
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIError as erro:
            raise ModeloIndisponivel from erro
        if resposta.stop_reason != "end_turn":
            # Recusa ou corte no meio: o JSON não vem completo.
            log.warning(
                "Leitura dos prints parou em %s: %s", resposta.stop_reason, resposta.stop_details
            )
            raise ModeloIndisponivel(f"leitura dos prints parou em {resposta.stop_reason}")
        return _texto(resposta)


def _texto(resposta: BetaMessage) -> str:
    return "".join(bloco.text for bloco in resposta.content if bloco.type == "text")
