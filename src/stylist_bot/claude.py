"""Adaptador do Claude: implementa o Modelo que o Stylist usa."""

import base64
import io
import logging
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Literal, cast

import anthropic
from anthropic import AsyncAnthropic
from anthropic.types.beta import (
    BetaContentBlockParam,
    BetaImageBlockParam,
    BetaMessage,
    BetaMessageParam,
    BetaTextBlockParam,
    BetaToolParam,
)
from PIL import Image, UnidentifiedImageError

from stylist_bot import recorte
from stylist_bot.banco import Banco
from stylist_bot.carrinho import Print
from stylist_bot.ferramentas import ChamadaDeFerramenta, Ferramenta, Passo, Turno
from stylist_bot.imagem import Imagem
from stylist_bot.stylist import Mensagem, ModeloIndisponivel
from stylist_bot.sugestoes import hoje_no_brasil

TipoDeImagem = Literal["image/jpeg", "image/png", "image/gif", "image/webp"]

MODELO = "claude-sonnet-5-5"
PRECOS: dict[str, tuple[Decimal, Decimal]] = {
    "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
}
"""Dólares por milhão de tokens (entrada, saída), pelo modelo que de fato respondeu."""
RESPOSTA_RECUSADA = "Essa eu não consigo responder. Me pergunta de outro jeito?"

log = logging.getLogger(__name__)


class Claude:
    def __init__(
        self,
        cliente: AsyncAnthropic | None = None,
        banco: Banco | None = None,
        hoje: Callable[[], date] = hoje_no_brasil,
    ) -> None:
        self._cliente = cliente or AsyncAnthropic()
        self._banco = banco
        self._hoje = hoje

    def _registrar_custo(self, uso: str, resposta: BetaMessage) -> None:
        """Log de custo por dia: toda chamada ao Claude passa por aqui."""
        if self._banco is None:
            return
        entrada, saida = resposta.usage.input_tokens, resposta.usage.output_tokens
        precos = PRECOS.get(resposta.model)
        if precos is None:
            # Modelo de reserva sem preço na tabela: estima como o principal e avisa.
            log.warning("Sem preço para o modelo %s; estimado como %s", resposta.model, MODELO)
            precos = PRECOS[MODELO]
        dolares = (entrada * precos[0] + saida * precos[1]) / 1_000_000
        self._banco.registrar_custo(
            self._hoje(), "claude", uso, dolares, entrada=entrada, saida=saida
        )

    async def conversar(
        self,
        system: str,
        mensagens: list[Mensagem],
        imagens: list[Imagem],
        ferramentas: list[Ferramenta],
        passos: list[Passo],
        pode_chamar: bool,
    ) -> Turno:
        conversa = _conversa(mensagens)
        if imagens and conversa and conversa[-1]["role"] == "user":
            ultima = conversa[-1]["content"]
            assert isinstance(ultima, str)
            conteudo: list[BetaContentBlockParam] = [_bloco_de_imagem(i) for i in imagens]
            conteudo.append({"type": "text", "text": ultima})
            conversa[-1] = {"role": "user", "content": conteudo}
        for passo in passos:
            conversa.extend(_mensagens_do_passo(passo))
        tools: list[BetaToolParam] = [
            {"name": f.nome, "description": f.descricao, "input_schema": f.esquema}
            for f in ferramentas
        ]
        try:
            resposta = await self._cliente.beta.messages.create(
                model=MODELO,
                max_tokens=16000,
                system=system,
                messages=conversa,
                tools=tools,
                # Sem poder chamar, as ferramentas seguem declaradas porque os passos as citam.
                tool_choice={"type": "auto"} if pode_chamar else {"type": "none"},
                output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIError as erro:
            raise ModeloIndisponivel from erro
        self._registrar_custo("conversa", resposta)
        if resposta.stop_reason == "refusal":
            log.warning("Recusa do modelo: %s", resposta.stop_details)
            return Turno(RESPOSTA_RECUSADA)
        chamadas = [
            ChamadaDeFerramenta(id=b.id, nome=b.name, argumentos=dict(b.input))
            for b in resposta.content
            if b.type == "tool_use"
        ]
        # Os blocos voltam sem mudança na volta seguinte, pensamento incluído (exigido pela API
        # dentro de uma volta com ferramentas).
        bruto = [b.model_dump(mode="json", exclude_none=True) for b in resposta.content]
        return Turno(_texto(resposta), chamadas, bruto)

    async def reescrever_resumo(self, system: str, pedido: str) -> str:
        try:
            resposta = await self._cliente.beta.messages.create(
                model=MODELO,
                max_tokens=4000,
                system=system,
                messages=[{"role": "user", "content": pedido}],
                output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIError as erro:
            raise ModeloIndisponivel from erro
        self._registrar_custo("resumo", resposta)
        if resposta.stop_reason != "end_turn":
            log.warning("Reescrita do Resumo parou em %s", resposta.stop_reason)
            raise ModeloIndisponivel(f"reescrita do Resumo parou em {resposta.stop_reason}")
        return _texto(resposta)

    async def responder(self, system: str, mensagens: list[Mensagem]) -> str:
        conversa = _conversa(mensagens)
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
        self._registrar_custo("responder", resposta)
        if resposta.stop_reason == "refusal":
            log.warning("Recusa do modelo: %s", resposta.stop_details)
            return RESPOSTA_RECUSADA
        return _texto(resposta)

    async def responder_em_json(
        self, system: str, pedido: str, prints: list[Print], esquema: dict[str, object]
    ) -> str:
        # Numerados, para o modelo dizer em que print está a foto de cada item, e com o
        # tamanho em que ele os vê, que é o das caixas que ele devolve (ver `recorte`).
        conteudo: list[BetaContentBlockParam] = []
        for n, print_ in enumerate(prints, start=1):
            conteudo.append({"type": "text", "text": f"Print {n}{_tamanho_visto(print_)}:"})
            conteudo.append(_bloco_de_imagem(print_))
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
        self._registrar_custo("raio_x", resposta)
        if resposta.stop_reason != "end_turn":
            # Recusa ou corte no meio: o JSON não vem completo.
            log.warning(
                "Leitura dos prints parou em %s: %s", resposta.stop_reason, resposta.stop_details
            )
            raise ModeloIndisponivel(f"leitura dos prints parou em {resposta.stop_reason}")
        return _texto(resposta)

    async def responder_com_imagens(
        self,
        system: str,
        pedido: str,
        imagens: list[Imagem],
        esquema: dict[str, object],
        uso: str = "escolha",
    ) -> str:
        """Escolha das Sugestões (Referências e miniaturas) ou coloração (a selfie): olha as
        imagens e responde no esquema. `uso` nomeia a chamada no log de custo."""
        conteudo: list[BetaContentBlockParam] = [_bloco_de_imagem(i) for i in imagens]
        conteudo.append({"type": "text", "text": pedido})
        try:
            resposta = await self._cliente.beta.messages.create(
                model=MODELO,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": conteudo}],
                output_config={
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": esquema},
                },
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIError as erro:
            raise ModeloIndisponivel from erro
        self._registrar_custo(uso, resposta)
        if resposta.stop_reason != "end_turn":
            log.warning("%s parou em %s: %s", uso, resposta.stop_reason, resposta.stop_details)
            raise ModeloIndisponivel(f"{uso} parou em {resposta.stop_reason}")
        return _texto(resposta)


def _texto(resposta: BetaMessage) -> str:
    return "".join(bloco.text for bloco in resposta.content if bloco.type == "text")


def _conversa(mensagens: list[Mensagem]) -> list[BetaMessageParam]:
    # Um dict literal por papel só para o mypy escolher o TypedDict certo do SDK.
    return [
        {"role": "user", "content": m["content"]}
        if m["role"] == "user"
        else {"role": "assistant", "content": m["content"]}
        for m in mensagens
    ]


def _bloco_de_imagem(imagem: Imagem) -> BetaImageBlockParam:
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": cast(TipoDeImagem, imagem.media_type),
            "data": base64.standard_b64encode(imagem.dados).decode("ascii"),
        },
    }


def _tamanho_visto(print_: Print) -> str:
    """ " (LxA px)" com o tamanho a que a API reduz o print; vazio se ele não abre."""
    try:
        with Image.open(io.BytesIO(print_.dados)) as figura:
            largura, altura = recorte.tamanho_visto(*figura.size)
    except (UnidentifiedImageError, OSError):
        return ""
    return f" ({largura}x{altura} px)"


def _mensagens_do_passo(passo: Passo) -> list[BetaMessageParam]:
    """Uma volta já feita: o pedido de ferramentas do modelo e os resultados de cada uma."""
    pedido: list[BetaContentBlockParam]
    if passo.turno.bruto:
        pedido = cast(list[BetaContentBlockParam], list(passo.turno.bruto))
    else:
        pedido = []
        if passo.turno.texto:
            pedido.append({"type": "text", "text": passo.turno.texto})
        pedido.extend(
            {"type": "tool_use", "id": c.id, "name": c.nome, "input": c.argumentos}
            for c in passo.turno.chamadas
        )
    resultados: list[BetaContentBlockParam] = []
    for r in passo.resultados:
        conteudo: list[BetaTextBlockParam | BetaImageBlockParam] = [
            {"type": "text", "text": r.resultado.texto}
        ]
        conteudo.extend(_bloco_de_imagem(i) for i in r.resultado.imagens)
        resultados.append(
            {
                "type": "tool_result",
                "tool_use_id": r.id,
                "content": conteudo,
                "is_error": r.resultado.erro,
            }
        )
    return [{"role": "assistant", "content": pedido}, {"role": "user", "content": resultados}]
