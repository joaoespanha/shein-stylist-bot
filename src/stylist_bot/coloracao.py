"""Coloração pessoal pela selfie (brincadeira): o quiz, a leitura do modelo e a Cartela."""

import json
import re
from dataclasses import dataclass

from stylist_bot.cartela import Cor
from stylist_bot.imagem import Imagem

MINUTOS_DA_COLORACAO = 30
"""Por quanto tempo o quiz (e a espera da selfie) fica aberto sem resposta."""


@dataclass(frozen=True)
class Pergunta:
    chave: str
    texto: str
    opcoes: tuple[tuple[str, str], ...]
    """(código, rótulo do botão)."""


PERGUNTAS = (
    Pergunta(
        "veias",
        "De que cor parecem as veias do seu pulso, na luz do dia?",
        (("azuladas", "Azuladas ou roxas"), ("verdes", "Esverdeadas"), ("misto", "Não sei dizer")),
    ),
    Pergunta(
        "metal",
        "Qual metal fica mais bonito em você?",
        (("dourado", "Dourado"), ("prateado", "Prateado"), ("os dois", "Os dois")),
    ),
    Pergunta(
        "sol",
        "No sol, sua pele...",
        (
            ("queima", "Queima fácil"),
            ("bronzeia", "Bronzeia fácil"),
            ("os dois", "Um pouco de cada"),
        ),
    ),
    Pergunta(
        "olhos",
        "Seus olhos são...",
        (("claros", "Claros"), ("mel", "Mel ou castanho-claro"), ("escuros", "Escuros")),
    ),
    Pergunta(
        "cabelo",
        "E o seu cabelo natural, sem tintura?",
        (("loiro", "Loiro"), ("ruivo", "Ruivo"), ("castanho", "Castanho"), ("preto", "Preto")),
    ),
)

PEDIR_SELFIE = (
    "Agora me manda uma selfie com luz natural, de frente pra janela, sem filtro e sem "
    f"maquiagem pesada (vale pelos próximos {MINUTOS_DA_COLORACAO} min). Eu olho as cores, te "
    "devolvo a Cartela e não guardo a foto."
)
TERMINA_O_QUIZ = "Termina o quiz primeiro, aí você me manda a selfie."
QUIZ_EXPIRADO = "Esse quiz já fechou. Manda /coloracao pra começar de novo."


def proxima_pergunta(respostas: dict[str, str]) -> Pergunta | None:
    """A primeira pergunta ainda sem resposta; None quando o quiz está completo."""
    return next((p for p in PERGUNTAS if p.chave not in respostas), None)


def opcao_valida(pergunta: Pergunta, codigo: str) -> bool:
    return any(c == codigo for c, _ in pergunta.opcoes)


SELFIE_NAO_DEU = (
    "Não consegui ler as cores direito nessa foto. Me manda outra selfie, de frente pra uma "
    "janela, sem filtro?"
)
AVISO_DE_BRINCADEIRA = (
    "Lembra: isso é só uma brincadeira. Cor boa é a que te deixa feliz, e nenhuma peça fica de "
    "fora por causa disso."
)
MINIMO_DE_CORES = 8
MAXIMO_DE_CORES = 12
MAXIMO_A_EVITAR = 5

INSTRUCAO = """\
Agora você faz uma coloração pessoal de brincadeira, pela selfie e pelo quiz dela. Fale só de \
cores: nunca comente rosto, traços, pele (manchas, rugas, olheiras), idade, peso ou corpo, nem \
para elogiar. Tudo positivo: as cores a evitar são as que brilham menos perto do rosto, nunca \
uma proibição. Escolha uma estação (ex.: Outono suave, Inverno brilhante) e de 8 a 12 cores \
que valorizam ela, mais de 2 a 5 que brilham menos. Nomes de cor curtos, em português, e o \
hex de cada uma. Em por_que, uma ou duas frases carinhosas, só sobre cores."""

PEDIDO = """\
Respostas do quiz:
{respostas}

A imagem é a selfie dela. Devolva a coloração no esquema."""

ESQUEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "estacao": {"type": "string"},
        "por_que": {"type": "string"},
        "cores": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"nome": {"type": "string"}, "hex": {"type": "string"}},
                "required": ["nome", "hex"],
                "additionalProperties": False,
            },
        },
        "evitar": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"nome": {"type": "string"}, "hex": {"type": "string"}},
                "required": ["nome", "hex"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["estacao", "por_que", "cores", "evitar"],
    "additionalProperties": False,
}

HEXA = re.compile(r"^#[0-9A-Fa-f]{6}$")


@dataclass(frozen=True)
class Leitura:
    estacao: str
    por_que: str
    cores: list[Cor]
    evitar: list[Cor]


@dataclass(frozen=True)
class Coloracao:
    """O que a Usuária recebe: o texto e a Cartela em imagem."""

    texto: str
    cartela: Imagem


def pedido(respostas: dict[str, str]) -> str:
    """As respostas nos rótulos que ela viu nos botões."""
    linhas = []
    for pergunta in PERGUNTAS:
        rotulo = dict(pergunta.opcoes).get(respostas.get(pergunta.chave, ""), "não respondeu")
        linhas.append(f"- {pergunta.texto} {rotulo}")
    return PEDIDO.format(respostas="\n".join(linhas))


def ler(bruta: str) -> Leitura | None:
    """A leitura do modelo, só com cores de hex válido; None se não der uma Cartela."""
    try:
        dados = json.loads(bruta)
        estacao = str(dados["estacao"]).strip()
        cores = _cores(dados["cores"])[:MAXIMO_DE_CORES]
        evitar = _cores(dados["evitar"], sem_hex_vale=True)[:MAXIMO_A_EVITAR]
        por_que = str(dados.get("por_que") or "").strip()
    except (ValueError, KeyError, TypeError):
        return None
    if not estacao or len(cores) < MINIMO_DE_CORES:
        return None
    return Leitura(estacao, por_que, cores, evitar)


def _cores(itens: object, sem_hex_vale: bool = False) -> list[Cor]:
    """As cores com nome. Hex inválido não vira amostra, porque a Cartela em imagem não teria
    como pintar: a cor some, ou, com `sem_hex_vale`, fica só com o nome (hexa vazio)."""
    if not isinstance(itens, list):
        raise TypeError("cores fora do esquema")
    cores = []
    for item in itens:
        if not isinstance(item, dict):
            continue
        nome, hexa = str(item.get("nome", "")).strip(), str(item.get("hex", "")).strip()
        if nome and HEXA.match(hexa):
            cores.append(Cor(nome, hexa.upper()))
        elif nome and sem_hex_vale:
            cores.append(Cor(nome, ""))
    return cores


def escrever(leitura: Leitura) -> str:
    partes = [f"Sua estação: {leitura.estacao}."]
    if leitura.por_que:
        partes.append(leitura.por_que)
    partes.append(f"Cores que te valorizam: {', '.join(c.nome for c in leitura.cores)}.")
    if leitura.evitar:
        partes.append(f"Brilham menos perto do rosto: {', '.join(c.nome for c in leitura.evitar)}.")
    partes.append(AVISO_DE_BRINCADEIRA)
    return "\n\n".join(partes)


def no_perfil(leitura: Leitura) -> str:
    """O valor de `cartela` no Perfil global: curto, sem hex, porque vai em todo prompt."""
    texto = f"{leitura.estacao}: {', '.join(c.nome for c in leitura.cores)}"
    if leitura.evitar:
        texto += f"; brilham menos perto do rosto: {', '.join(c.nome for c in leitura.evitar)}"
    return texto
