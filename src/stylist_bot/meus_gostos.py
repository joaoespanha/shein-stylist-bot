"""O /meusgostos: o Perfil da Usuária, uma mensagem por Categoria.

Só lê o banco: não chama o Claude nem grava nada, por isso não pega a trava do chat e responde
na hora mesmo com uma conversa ou um Raio-X em andamento."""

from dataclasses import dataclass

from stylist_bot import moodboard
from stylist_bot.banco import Banco
from stylist_bot.emoji import remover_emoji
from stylist_bot.imagem import Imagem

CONVITE = (
    "Ainda não sei nada do seu gosto. Me manda os prints do carrinho da Shein ou me conta um "
    'gosto seu, tipo "esse é meu gosto pra praia".'
)

SEM_RESUMO = "(ainda sem Resumo)"

TITULO_DO_PERFIL_GLOBAL = "Vale pra qualquer Categoria"

PREFIXO_DO_TAMANHO = "tamanho habitual: "
"""Como `perfil.chave_do_tamanho_habitual` monta a chave: o tipo de peça vem depois."""

REFERENCIAS_NO_MOODBOARD = 4
"""As mais recentes com imagem: a mesma grade 2x2 do Moodboard de Sugestões."""


@dataclass(frozen=True)
class Gosto:
    """Uma mensagem do /meusgostos: o texto e, se houver, as imagens do Moodboard das
    Referências. O Moodboard só é montado na hora de mandar (`moodboard_de`), porque montar leva
    uns 200 ms por Categoria."""

    titulo: str
    """O que vai de legenda quando o texto não cabe na legenda da foto."""
    texto: str
    referencias: tuple[Imagem, ...] = ()


def moodboard_de(gosto: Gosto) -> Imagem | None:
    """Monta o Moodboard das Referências do Gosto; None se nenhuma tem imagem."""
    if not gosto.referencias:
        return None
    return moodboard.montar_referencias(list(gosto.referencias))


def montar(banco: Banco, chat_id: int) -> list[Gosto]:
    """O Perfil global numa primeira mensagem, depois uma por Categoria, na ordem em que
    nasceram; o convite se o Perfil está vazio. O bot não usa emoji, nem no que o Perfil guardou."""
    gostos: list[Gosto] = []
    perfil_global = banco.perfil_global(chat_id)
    if perfil_global:
        texto = remover_emoji(_escrever_perfil_global(perfil_global))
        gostos.append(Gosto(TITULO_DO_PERFIL_GLOBAL, texto))
    for nome in banco.nomes_das_categorias(chat_id):
        visao = banco.categoria(chat_id, nome, imagens=REFERENCIAS_NO_MOODBOARD)
        if visao is None:
            continue
        imagens = tuple(r.imagem for r in visao.referencias if r.imagem is not None)
        texto = remover_emoji(f"{nome}\n{visao.resumo or SEM_RESUMO}")
        gostos.append(Gosto(remover_emoji(nome), texto, imagens))
    return gostos or [Gosto("", CONVITE)]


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
