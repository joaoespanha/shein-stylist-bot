"""Reações às Sugestões: o amei ou não curti da Usuária a uma Sugestão de um Moodboard."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from stylist_bot import perfil
from stylist_bot.banco import Banco, MoodboardEnviado, Reacao, SugestaoDoMoodboard
from stylist_bot.ferramentas import Caixa, Ferramenta, Resultado
from stylist_bot.perfil import ModeloDoResumo

COMO_SE_DIZ: dict[Reacao, str] = {"amei": "amou", "nao_curti": "não curtiu"}
PECA_FORA_DO_MOODBOARD = "Essa peça não está nesse Moodboard."


@dataclass(frozen=True)
class Toque:
    """O que a casca mostra depois de um toque num botão de Reação."""

    aviso: str
    reacoes: list[Reacao | None]
    """A Reação de cada Sugestão do Moodboard depois do toque, para marcar os botões."""


def cabecalho_da_resposta(moodboard: MoodboardEnviado) -> str:
    """O que vai antes da mensagem dela quando ela responde a um Moodboard."""
    sugestoes = "; ".join(f"{n}. {s.titulo}" for n, s in enumerate(moodboard.sugestoes, start=1))
    return (
        f"[Respondendo ao Moodboard de {moodboard.categoria}, enviado em {moodboard.criado_em} "
        f"(UTC): {sugestoes}]"
    )


class SugestaoInexistente(Exception):
    """O número não é de nenhuma Sugestão do Moodboard."""


@dataclass(frozen=True)
class ReacaoRegistrada:
    numero: int
    sugestao: SugestaoDoMoodboard
    reacao: Reacao
    nova: bool
    """Falso quando ela repetiu a Reação que já tinha dado, sem motivo: nada foi gravado."""


def gravar(
    banco: Banco,
    chat_id: int,
    moodboard: MoodboardEnviado,
    numero: int,
    reacao: Reacao,
    motivo: str = "",
) -> ReacaoRegistrada:
    """Grava a Reação como Sinal forte na Categoria do Moodboard, sem reescrever o Resumo: quem
    grava várias de uma vez reescreve uma vez só no fim (perfil.reescrever_resumo).

    No amei, a Sugestão vira Referência com a imagem do produto (uma só por imagem na
    Categoria). No não curti, sai a Referência com a imagem dela na Categoria, mesmo que tenha
    vindo de uma foto dela: a Reação é mais recente e explícita. Os Sinais antigos ficam no
    Histórico. A mesma Reação de novo, sem motivo, não grava nada."""
    if not 1 <= numero <= len(moodboard.sugestoes):
        raise SugestaoInexistente(numero)
    sugestao = moodboard.sugestoes[numero - 1]
    if sugestao.reacao == reacao and not motivo:
        return ReacaoRegistrada(numero, sugestao, reacao, nova=False)
    verbo = COMO_SE_DIZ[reacao].capitalize()
    texto = f"{verbo} a Sugestão {numero} do Moodboard de {moodboard.categoria}: {sugestao.titulo}"
    if motivo:
        texto += f". Motivo: {motivo}"
    descricao = f"{sugestao.titulo} ({motivo})" if motivo else sugestao.titulo
    banco.gravar_reacao(chat_id, moodboard.id, numero, reacao, texto, descricao)
    return ReacaoRegistrada(numero, sugestao, reacao, nova=True)


FERRAMENTA = Ferramenta(
    nome="reagir_a_sugestoes",
    descricao=(
        "Registra a Reação da Usuária a Sugestões de um Moodboard (amei, não curti), com o "
        "motivo nas palavras dela. Os números são os das Sugestões do Moodboard a que ela "
        "respondeu; se não respondeu a nenhum, os do último Moodboard. Cada Reação vira um Sinal "
        "forte e reescreve o Resumo da Categoria; amei também guarda a peça como Referência."
    ),
    esquema={
        "type": "object",
        "properties": {
            "reacoes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "numero": {"type": "integer", "minimum": 1},
                        "reacao": {"type": "string", "enum": ["amei", "nao_curti"]},
                        "motivo": {
                            "type": "string",
                            "description": "O porquê, nas palavras dela; vazio se ela não disse.",
                        },
                    },
                    "required": ["numero", "reacao"],
                },
            }
        },
        "required": ["reacoes"],
    },
)


def registrar_ferramenta(
    caixa: Caixa,
    banco: Banco,
    modelo: ModeloDoResumo,
    chat_id: int,
    alvo: Callable[[], MoodboardEnviado | None],
) -> None:
    """Põe reagir_a_sugestoes na Caixa desta mensagem. `alvo` diz a que Moodboard os números se
    referem; é lido na hora da chamada, porque uma Busca na mesma mensagem muda o último."""

    async def reagir_a_sugestoes(argumentos: dict[str, Any]) -> Resultado:
        escolhido = alvo()
        if escolhido is None:
            return Resultado("Nenhum Moodboard foi enviado a ela ainda.", erro=True)
        linhas: list[str] = []
        gravou = False
        # Tudo lido antes de gravar: um item ruim não interrompe os outros no meio.
        for item, pedido in enumerate(_ler(argumentos.get("reacoes")), start=1):
            if isinstance(pedido, str):
                linhas.append(f"Item {item}: {pedido}; nada gravado.")
                continue
            numero, reacao, motivo = pedido
            # Relido a cada Reação: a anterior pode ter mudado a mesma Sugestão.
            moodboard = banco.moodboard(chat_id, escolhido.id) or escolhido
            try:
                registrada = gravar(banco, chat_id, moodboard, numero, reacao, motivo)
            except SugestaoInexistente:
                linhas.append(f"Sugestão {numero}: não existe nesse Moodboard; nada gravado.")
                continue
            linhas.append(_descrever(registrada, moodboard.categoria))
            gravou = gravou or registrada.nova
        if not linhas:
            return Resultado("Nenhuma Reação veio na chamada.", erro=True)
        if gravou:
            # Todas as Reações da mensagem já estão no Histórico: uma reescrita só.
            resumo = await perfil.reescrever_resumo(banco, modelo, chat_id, escolhido.categoria)
            linhas.append(
                f"Resumo da Categoria agora: {resumo}"
                if resumo is not None
                else "O Resumo da Categoria não foi refeito agora; será no próximo Sinal."
            )
        return Resultado("\n".join(linhas))

    caixa.registrar(FERRAMENTA, reagir_a_sugestoes)


REACOES_ACEITAS: dict[str, Reacao] = {"amei": "amei", "nao_curti": "nao_curti"}


def _ler(bruto: object) -> list[tuple[int, Reacao, str] | str]:
    """Cada item vira (número, Reação, motivo) ou o problema dele, em texto."""
    lidos: list[tuple[int, Reacao, str] | str] = []
    for pedido in bruto if isinstance(bruto, list) else []:
        if not isinstance(pedido, dict) or pedido.get("numero") in (None, ""):
            lidos.append("faltou o número da Sugestão")
            continue
        try:
            numero = int(pedido["numero"])
        except (TypeError, ValueError):
            lidos.append(f'número inválido ("{pedido["numero"]}")')
            continue
        # Só os dois valores do esquema: qualquer outro não vira um não curti por engano.
        bruta = pedido.get("reacao")
        reacao = REACOES_ACEITAS.get(bruta) if isinstance(bruta, str) else None
        if reacao is None:
            lidos.append(f'reação inválida ("{bruta}")')
            continue
        lidos.append((numero, reacao, str(pedido.get("motivo") or "").strip()))
    return lidos


def _descrever(registrada: ReacaoRegistrada, categoria: str) -> str:
    inicio = f"Sugestão {registrada.numero} ({registrada.sugestao.titulo})"
    if not registrada.nova:
        return f"{inicio}: já estava anotado que {COMO_SE_DIZ[registrada.reacao]}; nada novo."
    texto = f'{inicio}: Sinal forte "{COMO_SE_DIZ[registrada.reacao]}" guardado em "{categoria}"'
    if registrada.reacao == "amei":
        texto += ", com a peça como Referência"
    return texto + "."
