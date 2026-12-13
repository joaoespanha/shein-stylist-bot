"""O /meusgostos: o Perfil da Usuária, uma mensagem por Categoria; e o apagar de um recorte do
carrinho que ficou errado, pelo botão debaixo do Moodboard ou pedindo na conversa.

Não chama o Claude: o /meusgostos só lê o banco, e o apagar só tira uma Referência (o Resumo
vem dos Sinais, que ficam). Por isso não pega a trava do chat e responde na hora mesmo com uma
conversa ou um Raio-X em andamento."""

from dataclasses import dataclass
from typing import Any

from stylist_bot import moodboard
from stylist_bot.banco import Banco
from stylist_bot.emoji import remover_emoji
from stylist_bot.ferramentas import Caixa, Ferramenta, Resultado
from stylist_bot.imagem import Imagem
from stylist_bot.perfil import categoria_parecida

CONVITE = (
    "Ainda não sei nada do seu gosto. Me manda os prints do carrinho da Shein ou me conta um "
    'gosto seu, tipo "esse é meu gosto pra praia".'
)

SEM_RESUMO = "(ainda sem Resumo)"

TITULO_DO_PERFIL_GLOBAL = "Vale pra qualquer Categoria"

PREFIXO_DO_TAMANHO = "tamanho habitual: "
"""Como `perfil.chave_do_tamanho_habitual` monta a chave: o tipo de peça vem depois."""

APAGADA = "Apaguei essa foto. A peça continua anotada no seu gosto."
JA_SAIU = "Essa foto não está mais aqui."

REFERENCIAS_NO_MOODBOARD = 4
"""As mais recentes com imagem: a mesma grade 2x2 do Moodboard de Sugestões."""


@dataclass(frozen=True)
class Recorte:
    """Uma foto do Moodboard de Referências que é recorte do carrinho: a que a Usuária pode
    apagar."""

    numero: int
    """A posição no Moodboard, a partir de 1, como os botões de apagar a citam."""
    referencia_id: int


@dataclass(frozen=True)
class Gosto:
    """Uma mensagem do /meusgostos: o texto e, se houver, as imagens do Moodboard das
    Referências. O Moodboard só é montado na hora de mandar (`moodboard_de`), porque montar leva
    uns 200 ms por Categoria."""

    titulo: str
    """O que vai de legenda quando o texto não cabe na legenda da foto."""
    texto: str
    referencias: tuple[Imagem, ...] = ()
    recortes: tuple[Recorte, ...] = ()


def moodboard_de(gosto: Gosto) -> Imagem | None:
    """Monta o Moodboard das Referências do Gosto; None se nenhuma tem imagem. Com recortes
    do carrinho, as fotos levam o número que os botões de apagar citam."""
    if not gosto.referencias:
        return None
    return moodboard.montar_referencias(list(gosto.referencias), numerar=bool(gosto.recortes))


def montar(banco: Banco, chat_id: int) -> list[Gosto]:
    """O Perfil global numa primeira mensagem, depois uma por Categoria, na ordem em que
    nasceram; o convite se o Perfil está vazio. O bot não usa emoji, nem no que o Perfil guardou."""
    gostos: list[Gosto] = []
    perfil_global = banco.perfil_global(chat_id)
    if perfil_global:
        texto = remover_emoji(_escrever_perfil_global(perfil_global))
        gostos.append(Gosto(TITULO_DO_PERFIL_GLOBAL, texto))
    for nome in banco.nomes_das_categorias(chat_id):
        gosto = da_categoria(banco, chat_id, nome)
        if gosto is not None:
            gostos.append(gosto)
    return gostos or [Gosto("", CONVITE)]


def da_categoria(banco: Banco, chat_id: int, nome: str) -> Gosto | None:
    """A mensagem de uma Categoria: o Resumo e as Referências mais recentes com imagem, as de
    Sinal forte antes."""
    visao = banco.categoria(chat_id, nome, imagens=REFERENCIAS_NO_MOODBOARD)
    if visao is None:
        return None
    com_imagem = [r for r in visao.referencias if r.imagem is not None]
    imagens = tuple(r.imagem for r in com_imagem if r.imagem is not None)
    recortes = tuple(
        Recorte(numero, r.id) for numero, r in enumerate(com_imagem, start=1) if r.do_carrinho
    )
    texto = remover_emoji(f"{nome}\n{visao.resumo or SEM_RESUMO}")
    return Gosto(remover_emoji(nome), texto, imagens, recortes)


def apagar_recorte(banco: Banco, chat_id: int, referencia_id: int) -> Gosto | None:
    """Apaga a Referência de recorte do carrinho e devolve a mensagem da Categoria como fica
    sem ela; None se não era um recorte do carrinho dela (e nada foi apagado)."""
    categoria = banco.apagar_recorte_do_carrinho(chat_id, referencia_id)
    return None if categoria is None else da_categoria(banco, chat_id, categoria)


APAGAR_RECORTE = Ferramenta(
    nome="apagar_recorte_do_carrinho",
    descricao=(
        "Apaga a foto de uma Referência recortada de um print do carrinho que ficou errada "
        "(outra peça, um banner, metade de outra foto), quando ela pedir. Sem referencia, lista "
        "os recortes da Categoria com o id e o número da foto no /meusgostos; com referencia "
        "(um id da lista), apaga. Se não tiver certeza de qual foto ela quer dizer, pergunte "
        "antes de apagar. Só a foto sai: o Sinal do item continua no gosto dela. Fotos que ela "
        "mandou, colou ou amou não saem por aqui."
    ),
    esquema={
        "type": "object",
        "properties": {
            "categoria": {"type": "string"},
            "referencia": {
                "type": "integer",
                "description": "O id do recorte a apagar, da lista. Omita para listar.",
            },
        },
        "required": ["categoria"],
    },
)


def registrar_ferramenta(caixa: Caixa, banco: Banco, chat_id: int) -> None:
    """Põe na Caixa o apagar do recorte do carrinho, preso a esta Usuária. Só se ela tem algum
    recorte: fora disso, é ruído no prompt."""
    if not banco.tem_recorte_do_carrinho(chat_id):
        return

    async def apagar_recorte_do_carrinho(argumentos: dict[str, Any]) -> Resultado:
        pedida = str(argumentos["categoria"]).strip()
        existentes = banco.nomes_das_categorias(chat_id)
        nome = pedida if pedida in existentes else categoria_parecida(pedida, existentes)
        visao = None if nome is None else banco.categoria(chat_id, nome, imagens=0)
        gosto = None if nome is None else da_categoria(banco, chat_id, nome)
        if visao is None or gosto is None:
            return Resultado(f'Não existe Categoria "{pedida}" no Perfil dela.', erro=True)
        numeros = {r.referencia_id: r.numero for r in gosto.recortes}
        recortes = {r.id: r.descricao for r in visao.referencias if r.do_carrinho}
        linhas = "\n".join(
            f"- [{id_}] foto {numeros[id_]} no /meusgostos: {descricao}"
            if id_ in numeros
            else f"- [{id_}] fora do Moodboard do /meusgostos: {descricao}"
            for id_, descricao in recortes.items()
        )
        escolhida = argumentos.get("referencia")
        if escolhida is None:
            if not recortes:
                return Resultado(f'"{visao.nome}" não tem recorte do carrinho.')
            return Resultado(f'Recortes do carrinho em "{visao.nome}":\n{linhas}')
        referencia_id = int(escolhida)
        if referencia_id not in recortes:
            return Resultado(
                f"Nada foi apagado: {referencia_id} não é um recorte do carrinho em "
                f'"{visao.nome}". Recortes:\n{linhas or "nenhum"}',
                erro=True,
            )
        if banco.apagar_recorte_do_carrinho(chat_id, referencia_id) is None:
            # Um toque em "apagar" no /meusgostos chegou antes.
            return Resultado(f'Essa foto já tinha saído de "{visao.nome}".')
        return Resultado(
            f'Apagada a foto de "{visao.nome}": {recortes[referencia_id]}. O Sinal do item '
            "continua no gosto dela."
        )

    caixa.registrar(APAGAR_RECORTE, apagar_recorte_do_carrinho)


def _escrever_perfil_global(perfil_global: dict[str, str]) -> str:
    """Os Tamanhos habituais numa linha só ("M em vestido, 40 em calca"), o resto um por linha."""
    tamanhos = [
        f"{valor} em {chave.removeprefix(PREFIXO_DO_TAMANHO)}"
        for chave, valor in perfil_global.items()
        if chave.startswith(PREFIXO_DO_TAMANHO)
    ]
    linhas = [f"Tamanho habitual: {', '.join(tamanhos)}"] if tamanhos else []
    linhas += [
        f"{chave[:1].upper()}{chave[1:]}: {valor}"
        for chave, valor in perfil_global.items()
        if not chave.startswith(PREFIXO_DO_TAMANHO)
    ]
    return "\n".join([TITULO_DO_PERFIL_GLOBAL, *linhas])
