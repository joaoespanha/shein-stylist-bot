"""Envio semanal: toda sexta às 19h, um Moodboard de Sugestões novas que ela não pediu, uma
Categoria por semana."""

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Protocol

from stylist_bot import sugestoes
from stylist_bot.banco import Banco
from stylist_bot.emoji import remover_emoji
from stylist_bot.imagem import Imagem
from stylist_bot.sugestoes import FUSO, Baixador, Canal, PedidoDeBusca, Vitrine

log = logging.getLogger(__name__)

SEXTA = 4
"""`date.weekday()` da sexta."""
HORA_DO_ENVIO = time(19)
"""Sexta às 19h, horário de Brasília."""
FIM_DA_RECUPERACAO = time(22)
"""Se o bot estava fora do ar às 19h e volta até as 22h da mesma sexta, manda; depois, pula."""
MAIOR_SONO = 3600.0
"""Segundos: o agendador acorda pelo menos de hora em hora para conferir o relógio."""

ESQUEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "termo_de_busca": {"type": "string"},
        "tipo_de_peca": {"type": "string"},
        "pedido": {"type": "string"},
        "abertura": {"type": "string"},
    },
    "required": ["termo_de_busca", "tipo_de_peca", "pedido", "abertura"],
    "additionalProperties": False,
}

PEDIDO = """\
É sexta: hora do Envio semanal, um Moodboard com 4 peças novas da Shein que você manda para \
ela sem ela pedir. Desta vez, a Categoria é "{categoria}".

Resumo da Categoria: {resumo}
{ultimo_termo}
Proponha:
- termo_de_busca: termo curto para a busca da Shein, ex.: 'vestido midi floral';
- tipo_de_peca: o tipo de peça do termo, no singular, ex.: vestido, calça (prefira um tipo em \
que ela tenha Tamanho habitual);
- pedido: o que procurar, numa frase, para quem vai escolher as peças;
- abertura: uma linha, no seu tom, abrindo o Moodboard de sexta para ela."""


MARCA_NA_CONVERSA = "[Envio semanal: a stylist mandou, sem ela pedir, um Moodboard de {categoria}]"

ABERTURA_PADRAO = "Sexta é dia de garimpo: separei peças novas de {categoria} pra você."
"""Quando a abertura proposta vem vazia (o Telegram recusa mensagem vazia)."""

SEM_CATEGORIAS = "sem_categorias"
ENVIADO = "enviado"
PULADO_LIMITE = "pulado_limite"
JA_FEITO = "ja_feito"
BUSCANDO = "buscando"
FALHOU = "falhou"
SEM_PRODUTOS = "sem_produtos"


class Propositor(Protocol):
    async def responder_com_imagens(
        self,
        system: str,
        pedido: str,
        imagens: list[Imagem],
        esquema: dict[str, object],
        uso: str = "escolha",
    ) -> str: ...


@dataclass(frozen=True)
class Proposta:
    termo: str
    tipo_de_peca: str
    pedido: str
    abertura: str


def semana_devida(agora: datetime) -> date | None:
    """A sexta do envio, se `agora` (com fuso) está na janela de sexta, das 19h às 22h em
    Brasília; None fora dela."""
    local = agora.astimezone(FUSO)
    if local.weekday() == SEXTA and HORA_DO_ENVIO <= local.time() < FIM_DA_RECUPERACAO:
        return local.date()
    return None


def proxima_sexta(agora: datetime) -> datetime:
    """A próxima sexta às 19h em Brasília, estritamente depois de `agora`."""
    local = agora.astimezone(FUSO)
    dias = (SEXTA - local.weekday()) % 7
    alvo = datetime.combine(local.date() + timedelta(days=dias), HORA_DO_ENVIO, FUSO)
    return alvo if alvo > local else alvo + timedelta(days=7)


async def rodar(
    relogio: Callable[[], datetime],
    dormir: Callable[[float], Awaitable[None]],
    enviar_semana: Callable[[date], Awaitable[None]],
) -> None:
    """O agendador, dentro do próprio processo: na janela de sexta manda a semana uma vez e dorme
    até a próxima sexta às 19h, em pedaços de no máximo uma hora (relógio que pula, máquina
    suspensa). Roda até ser cancelado."""
    ultima: date | None = None
    while True:
        semana = semana_devida(relogio())
        if semana is not None and semana != ultima:
            ultima = semana
            try:
                await enviar_semana(semana)
            except Exception:
                log.exception("Envio semanal de %s falhou", semana)
        agora = relogio()
        await dormir(min((proxima_sexta(agora) - agora).total_seconds(), MAIOR_SONO))


def escolher_categoria(categorias: list[str], ultimos: dict[str, date]) -> str:
    """Rodízio: a Categoria com o Envio semanal mais antigo; a que nunca foi vem primeiro, e no
    empate vale a ordem de criação (`categorias` já vem nela)."""
    return min(categorias, key=lambda nome: ultimos.get(nome, date.min))


async def propor(
    modelo: Propositor, system: str, categoria: str, resumo: str, ultimo_termo: str | None
) -> Proposta:
    pedido = PEDIDO.format(
        categoria=categoria,
        resumo=resumo or "ainda vazio",
        ultimo_termo=(
            f'Na última vez dessa Categoria a busca foi "{ultimo_termo}": varie.\n'
            if ultimo_termo
            else ""
        ),
    )
    bruta = await modelo.responder_com_imagens(system, pedido, [], ESQUEMA, uso="envio_semanal")
    lido = json.loads(bruta)
    if not str(lido["termo_de_busca"]).strip():
        raise ValueError("proposta sem termo de busca")
    return Proposta(
        termo=str(lido["termo_de_busca"]).strip(),
        tipo_de_peca=str(lido["tipo_de_peca"]).strip(),
        pedido=str(lido["pedido"]).strip(),
        abertura=remover_emoji(str(lido["abertura"]))
        or ABERTURA_PADRAO.format(categoria=categoria),
    )


async def enviar(
    banco: Banco,
    modelo: Propositor,
    vitrine: Vitrine,
    baixador: Baixador,
    canal: Canal,
    chat_id: int,
    system: str,
    semana: date,
    hoje: Callable[[], date],
) -> str:
    """O Envio semanal de uma Usuária; devolve o estado gravado. Quem chama segura a trava."""
    categorias = banco.nomes_das_categorias(chat_id)
    if not categorias:
        # Sem Categorias não há o que mandar; nem grava a semana, para valer assim que tiver.
        return SEM_CATEGORIAS
    if banco.envio_semanal_feito(chat_id, semana):
        # Reinício dentro da janela de sexta: essa semana já passou por aqui.
        return JA_FEITO
    # O envio é uma das 8 Buscas do dia: sem Busca sobrando, a semana passa em branco. Confere
    # antes de chamar o Claude, para não pagar a proposta de uma Busca que não vai acontecer.
    if banco.buscas_no_dia(chat_id, hoje()) >= sugestoes.BUSCAS_POR_DIA:
        banco.registrar_envio_semanal(chat_id, semana, PULADO_LIMITE)
        return PULADO_LIMITE
    ultimos = banco.ultimos_envios_semanais(chat_id)
    categoria = escolher_categoria(categorias, {c: s for c, (s, _) in ultimos.items()})
    visao = banco.categoria(chat_id, categoria, imagens=0)
    ultimo_termo = ultimos[categoria][1] if categoria in ultimos else None
    try:
        proposta = await propor(
            modelo, system, categoria, visao.resumo if visao else "", ultimo_termo
        )
    except Exception:
        # Sem termo não há Busca: nada foi gasto no Apify. Sem `termo` gravado, a Categoria
        # continua a próxima do rodízio.
        log.exception("Envio semanal sem proposta de Busca (chat %s)", chat_id)
        banco.registrar_envio_semanal(chat_id, semana, FALHOU, categoria)
        return FALHOU
    # Sob a trava do chat, nenhuma outra Busca dela entrou durante a proposta.
    if not sugestoes.contar_busca(banco, chat_id, hoje(), proposta.termo):
        banco.registrar_envio_semanal(chat_id, semana, PULADO_LIMITE, categoria)
        return PULADO_LIMITE
    # Gravada antes do scraper, que cobra mesmo quando falha: um erro ou um reinício daqui em
    # diante não faz uma segunda Busca na mesma semana.
    banco.registrar_envio_semanal(chat_id, semana, BUSCANDO, categoria, proposta.termo)
    try:
        garimpo = await sugestoes.garimpar(
            banco,
            modelo,
            vitrine,
            baixador,
            canal,
            chat_id,
            system,
            PedidoDeBusca(categoria, proposta.tipo_de_peca, proposta.pedido, proposta.termo),
            abertura=proposta.abertura,
            excluir=banco.goods_ids_sugeridos(chat_id),
        )
    except Exception:
        log.exception("Envio semanal falhou na Busca (chat %s)", chat_id)
        banco.registrar_envio_semanal(chat_id, semana, FALHOU, categoria, proposta.termo)
        return FALHOU
    if garimpo.texto is None:
        banco.registrar_envio_semanal(chat_id, semana, SEM_PRODUTOS, categoria, proposta.termo)
        return SEM_PRODUTOS
    banco.registrar_envio_semanal(chat_id, semana, ENVIADO, categoria, proposta.termo)
    # Entra na conversa, para ela poder falar "amei a 2" depois. A marca da Usuária vem antes,
    # como no Raio-X, para a conversa não ter duas mensagens seguidas da stylist.
    banco.guardar_mensagem(chat_id, "user", MARCA_NA_CONVERSA.format(categoria=categoria))
    banco.guardar_mensagem(chat_id, "assistant", f"{proposta.abertura}\n\n{garimpo.texto}")
    return ENVIADO
