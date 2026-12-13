"""O Perfil visto pela conversa: Sinais, Referências, Resumo da Categoria e Perfil global."""

import asyncio
import difflib
import logging
import unicodedata
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from stylist_bot.banco import Banco, Forca, Pendencia, ProdutoDoLink
from stylist_bot.carrinho import Item
from stylist_bot.ferramentas import Caixa, Ferramenta, Resultado
from stylist_bot.imagem import Imagem

SINAIS_NA_REESCRITA = 30
"""Quantos Sinais da Categoria a reescrita do Resumo considera: todos os fortes e, até
completar, os fracos mais recentes."""

SEMELHANCA_MINIMA = 0.8

MINUTOS_DA_FOTO = 30
"""Por quanto tempo uma foto da conversa ainda serve como "a última foto" dela."""

log = logging.getLogger(__name__)

SYSTEM_DO_RESUMO = """\
Você mantém o Resumo da Categoria de uma Usuária num bot de moda: um texto curto (no máximo \
6 linhas) que destila o gosto dela nessa Categoria: o que gosta, o que evita, cores e Tamanho \
habitual quando houver. Responda só com o novo Resumo, sem introdução e sem emoji. Sinais \
fortes pesam mais que fracos; o mais recente vence quando houver contradição. Um Sinal fraco \
mostra intenção (uma peça que ela quer comprar), nunca rejeição."""

CAMPOS_DO_PERFIL_GLOBAL = ("tamanho habitual", "evita", "cartela", "estado")

TAMANHOS_SEM_NUMERO = {"unico", "u", "tamanho unico", "one size", "os"}
"""Já normalizados: "Único" não diz nada do Tamanho habitual dela."""


AbrirLink = Callable[[str], Awaitable[ProdutoDoLink | str]]
"""Abre um link da Shein colado pela Usuária: o produto com a foto, ou o motivo de não ter
aberto, em texto para o modelo contar a ela (ver `links.abridor`)."""


SEM_SCRAPER = (
    "Nada foi guardado: não consigo abrir links da Shein agora. Peça a ela um print da peça, ou "
    "que descreva a peça para guardar só em texto."
)


class ModeloDoResumo(Protocol):
    async def reescrever_resumo(self, system: str, pedido: str) -> str:
        """Devolve o Resumo novo; levanta exceção em recusa ou falha."""
        ...


def normalizar(nome: str) -> str:
    """Caixa, acento, espaços e plural final não distinguem Categorias."""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", nome) if not unicodedata.combining(c)
    )
    palavras = [p[:-1] if len(p) > 3 and p.endswith("s") else p for p in sem_acento.lower().split()]
    return " ".join(palavras)


def chave_do_tamanho_habitual(tipo_de_peca: str) -> str:
    """A chave do Perfil global para o Tamanho habitual de um tipo de peça ("calças" e "calça"
    dão a mesma). Use também para ler."""
    return f"tamanho habitual: {normalizar(tipo_de_peca)}"


def categoria_parecida(nome: str, existentes: list[str]) -> str | None:
    """A Categoria existente que parece ser a mesma que `nome`, se houver uma diferente dele."""
    alvo = normalizar(nome)
    for existente in existentes:
        if existente == nome:
            return None
    for existente in existentes:
        outro = normalizar(existente)
        if (
            alvo == outro
            or alvo in outro
            or outro in alvo
            or difflib.SequenceMatcher(None, alvo, outro).ratio() >= SEMELHANCA_MINIMA
        ):
            return existente
    return None


async def registrar_sinal(
    banco: Banco,
    modelo: ModeloDoResumo,
    chat_id: int,
    categoria: str,
    forca: Forca,
    motivo: str,
    referencia_id: int | None = None,
) -> str | None:
    """Guarda o Sinal no Histórico e reescreve o Resumo da Categoria; devolve o Resumo novo.

    Se a reescrita falhar ou vier vazia, o Sinal fica guardado, o Resumo antigo fica e a
    função devolve None (o próximo Sinal refaz o Resumo com todo o Histórico)."""
    banco.registrar_sinal(chat_id, categoria, forca, motivo, referencia_id)
    return await reescrever_resumo(banco, modelo, chat_id, categoria)


async def reescrever_resumo(
    banco: Banco, modelo: ModeloDoResumo, chat_id: int, categoria: str
) -> str | None:
    """Reescreve o Resumo da Categoria a partir dos Sinais já guardados no Histórico dela.

    Para quem grava vários Sinais de uma vez: grava todos e reescreve uma vez só. Devolve o
    Resumo novo; se a reescrita falhar ou vier vazia, o Resumo antigo fica e devolve None."""
    visao = banco.categoria(chat_id, categoria, imagens=0)
    antigo = visao.resumo if visao else ""
    sinais = banco.sinais_para_o_resumo(chat_id, categoria, SINAIS_NA_REESCRITA)
    linhas = "\n".join(f"- [{s.criado_em}, {s.forca}] {s.motivo}" for s in sinais)
    pedido = (
        f"Categoria: {categoria}\n"
        f"Resumo atual: {antigo or '(ainda vazio)'}\n"
        f"Sinais (mais recentes primeiro):\n{linhas}"
    )
    try:
        resumo = (await modelo.reescrever_resumo(SYSTEM_DO_RESUMO, pedido)).strip()
    except Exception:
        log.exception("Reescrita do Resumo de %r falhou", categoria)
        return None
    if not resumo:
        log.warning("Reescrita do Resumo de %r veio vazia", categoria)
        return None
    banco.definir_resumo(chat_id, categoria, resumo)
    return resumo


@dataclass(frozen=True)
class CarrinhoNoPerfil:
    """O que o Raio-X gravou no Perfil, para a stylist contar só o que foi gravado de fato."""

    categorias: dict[str, list[int]] = field(default_factory=dict)
    """Categoria -> números dos itens do carrinho que viraram Sinal fraco nela."""
    tamanhos: dict[str, str] = field(default_factory=dict)
    """Tipo de peça (como o Raio-X leu) -> Tamanho habitual gravado agora (só o que mudou)."""
    pendencias: dict[Pendencia, list[int]] = field(default_factory=dict)
    """Categorias deduzidas parecidas com uma dela -> itens cujo Sinal espera a resposta."""


async def alimentar_com_o_carrinho(
    banco: Banco,
    modelo: ModeloDoResumo,
    chat_id: int,
    itens: list[Item],
    recortes: dict[int, Imagem],
) -> CarrinhoNoPerfil:
    """Os itens que ficaram no Raio-X viram Sinais fracos e reescrevem os Resumos. Um item
    com recorte (pelo número, em `recortes`) vira também uma Referência com a foto dele; sem
    recorte, o Sinal é só texto.

    As perguntas de Categoria de um Raio-X anterior saem: os Sinais delas ficam sem
    Categoria, e só as perguntas deste Raio-X ficam abertas."""
    banco.descartar_pendencias(chat_id)
    existentes = banco.nomes_das_categorias(chat_id)
    novas: list[str] = []
    """Categorias que este Raio-X criou. Nenhuma é dela: um nome parecido com uma delas
    junta nela, sem pergunta."""
    perguntas: dict[str, Pendencia] = {}
    """As perguntas deste Raio-X, pelo nome sugerido normalizado: uma por nome."""
    categorias: dict[str, list[int]] = {}
    pendencias: dict[Pendencia, list[int]] = {}
    for item in itens:
        motivo = _motivo_do_item(item)
        nome = item.categoria
        if not nome:
            banco.registrar_sinal(chat_id, None, "fraco", motivo)
            continue
        if nome not in existentes and nome not in novas:
            pergunta = perguntas.get(normalizar(nome))
            if pergunta is None and (parecida := categoria_parecida(nome, existentes)):
                pergunta = perguntas[normalizar(nome)] = Pendencia(nome, parecida)
            if pergunta is not None:
                # A mesma regra do gosto declarado: nome parecido só junta se ela confirmar.
                sinal_id = banco.registrar_sinal(chat_id, None, "fraco", motivo)
                banco.guardar_pendencia(
                    chat_id,
                    sinal_id,
                    pergunta.sugerida,
                    pergunta.parecida,
                    _referencia_do_item(item),
                    recortes.get(item.numero),
                )
                pendencias.setdefault(pergunta, []).append(item.numero)
                continue
            if (feita := categoria_parecida(nome, novas)) is not None:
                nome = feita
            else:
                novas.append(nome)
        referencia_id = None
        recorte = recortes.get(item.numero)
        # A mesma foto já guardada na Categoria não vira outra Referência (só pega bytes
        # iguais: a caixa do modelo varia uns pixels de um Raio-X para outro).
        if recorte is not None and not banco.tem_referencia_com_imagem(chat_id, nome, recorte):
            referencia_id = banco.guardar_referencia(
                chat_id, nome, _referencia_do_item(item), recorte
            )
        banco.registrar_sinal(chat_id, nome, "fraco", motivo, referencia_id)
        categorias.setdefault(nome, []).append(item.numero)
    # Uma reescrita por Categoria, todas ao mesmo tempo: cada uma mexe só no seu Resumo.
    await asyncio.gather(*(reescrever_resumo(banco, modelo, chat_id, c) for c in categorias))
    return CarrinhoNoPerfil(
        categorias=categorias,
        tamanhos=_deduzir_tamanhos(banco, chat_id, itens),
        pendencias=pendencias,
    )


def _deduzir_tamanhos(banco: Banco, chat_id: int, itens: list[Item]) -> dict[str, str]:
    """O tamanho que mais aparece em cada tipo de peça vira o Tamanho habitual (ADR 0002),
    sem passar por cima do que ela declarou. Empate não vira nada: seria chute."""
    por_tipo: dict[str, Counter[str]] = {}
    nomes: dict[str, str] = {}
    for item in itens:
        tamanho = item.tamanho.strip().upper()
        if not item.tipo_de_peca or not tamanho or normalizar(tamanho) in TAMANHOS_SEM_NUMERO:
            continue
        chave = chave_do_tamanho_habitual(item.tipo_de_peca)
        nomes.setdefault(chave, item.tipo_de_peca.strip().lower())
        por_tipo.setdefault(chave, Counter())[tamanho] += 1
    gravados: dict[str, str] = {}
    perfil_global = banco.perfil_global(chat_id)
    for chave, contagem in por_tipo.items():
        (tamanho, vezes), *resto = contagem.most_common(2)
        if resto and resto[0][1] == vezes:
            continue
        atual = perfil_global.get(chave)
        if atual is not None and banco.origem_no_perfil_global(chat_id, chave) != "carrinho":
            continue
        if atual != tamanho:
            banco.definir_no_perfil_global(chat_id, chave, tamanho, origem="carrinho")
            gravados[nomes[chave]] = tamanho
    return gravados


def _motivo_do_item(item: Item) -> str:
    tamanho = f" ({item.tamanho})" if item.tamanho else ""
    descricao = f": {item.descricao}" if item.descricao else ""
    return f"No carrinho, ela quer comprar (passou pelo Raio-X): {item.nome}{tamanho}{descricao}"


def _referencia_do_item(item: Item) -> str:
    descricao = f": {item.descricao}" if item.descricao else ""
    return f"Do carrinho: {item.nome}{descricao}"


GUARDAR_REFERENCIA = Ferramenta(
    nome="guardar_referencia",
    descricao=(
        "Guarda uma Referência do gosto da Usuária numa Categoria, quando ela diz que algo é o "
        "gosto dela pra X ou cola um link de produto da Shein (com ou sem dizer a Categoria). "
        "Registra um Sinal forte e reescreve o Resumo da Categoria. Com link_da_shein, a "
        "ferramenta abre o produto e guarda a foto e o título dele (gasta uma das 8 Buscas do "
        "dia; o mesmo link de novo não gasta). Se ela não disse a Categoria, deduza e confirme "
        "com ela antes de chamar. Se a resposta disser que existe uma Categoria parecida, "
        "pergunte a ela se junta antes de chamar de novo."
    ),
    esquema={
        "type": "object",
        "properties": {
            "categoria": {"type": "string", "description": "Nome da Categoria, nas palavras dela."},
            "descricao": {
                "type": "string",
                "description": "Descrição da peça ou do visual: cor, modelagem, tecido, clima. "
                "Com link_da_shein, opcional: só o que ela disse da peça.",
            },
            "usar_ultima_imagem": {
                "type": "boolean",
                "description": "true se a Referência é a última foto (ou álbum) que ela mandou.",
            },
            "link_da_shein": {
                "type": "string",
                "description": "O link de produto da Shein que ela colou, como veio.",
            },
            "confirmou_categoria_nova": {
                "type": "boolean",
                "description": "true só se ela confirmou que é uma Categoria nova, separada da "
                "parecida.",
            },
        },
        "required": ["categoria", "usar_ultima_imagem"],
    },
)

ATUALIZAR_PERFIL_GLOBAL = Ferramenta(
    nome="atualizar_perfil_global",
    descricao=(
        "Corrige o Perfil global da Usuária. campo 'tamanho habitual' exige tipo_de_peca "
        "(ex.: calça, 40). 'evita' recebe a lista inteira atualizada, não só o item novo. "
        "'cartela' e 'estado' (sigla da UF onde ela mora) substituem o valor."
    ),
    esquema={
        "type": "object",
        "properties": {
            "campo": {"type": "string", "enum": list(CAMPOS_DO_PERFIL_GLOBAL)},
            "valor": {"type": "string"},
            "tipo_de_peca": {"type": "string"},
        },
        "required": ["campo", "valor"],
    },
)

VER_CATEGORIA = Ferramenta(
    nome="ver_categoria",
    descricao="Mostra o Resumo da Categoria e as Referências guardadas dela.",
    esquema={
        "type": "object",
        "properties": {"nome": {"type": "string"}},
        "required": ["nome"],
    },
)

BUSCAR_SINAIS = Ferramenta(
    nome="buscar_sinais",
    descricao=(
        "Vasculha o Histórico de Sinais da Usuária (mais recentes primeiro), por texto no motivo "
        "e/ou Categoria."
    ),
    esquema={
        "type": "object",
        "properties": {
            "texto": {"type": "string"},
            "categoria": {"type": "string"},
            "limite": {"type": "integer", "minimum": 1, "maximum": 50},
        },
    },
)


CONFIRMAR_CATEGORIA_DO_CARRINHO = Ferramenta(
    nome="confirmar_categoria_do_carrinho",
    descricao=(
        "Resolve a pergunta feita depois do Raio-X sobre uma Categoria deduzida do carrinho "
        "parecida com uma que ela já tem. Chame só depois que ela responder: juntar=true põe "
        "os Sinais na Categoria dela; juntar=false cria a Categoria sugerida."
    ),
    esquema={
        "type": "object",
        "properties": {
            "sugerida": {
                "type": "string",
                "description": "O nome sugerido na pergunta, entre aspas, como estava.",
            },
            "juntar": {
                "type": "boolean",
                "description": "true se ela disse que é a mesma Categoria que ela já tem.",
            },
        },
        "required": ["sugerida", "juntar"],
    },
)


def registrar_ferramentas(
    caixa: Caixa,
    banco: Banco,
    modelo: ModeloDoResumo,
    chat_id: int,
    imagens_da_mensagem: list[Imagem],
    abrir_link: AbrirLink | None = None,
) -> None:
    """Põe na Caixa desta mensagem as ferramentas do Perfil, presas a esta Usuária. Sem
    `abrir_link` (sem scraper), um link da Shein não é aberto."""

    async def guardar_referencia(argumentos: dict[str, Any]) -> Resultado:
        nome = str(argumentos["categoria"]).strip()
        descricao = str(argumentos.get("descricao") or "").strip()
        link = str(argumentos.get("link_da_shein") or "").strip()
        if not nome or not (descricao or link):
            return Resultado("Faltou a Categoria ou a descrição.", erro=True)
        existentes = banco.nomes_das_categorias(chat_id)
        parecida = categoria_parecida(nome, existentes)
        if parecida is not None and not argumentos.get("confirmou_categoria_nova"):
            return Resultado(
                f'Nada foi guardado. Já existe a Categoria "{parecida}", parecida com "{nome}". '
                "Pergunte a ela se é a mesma: se for, chame de novo com a existente; se não for, "
                "chame com confirmou_categoria_nova=true."
            )
        imagens: list[Imagem | None] = []
        origem = ""
        produto: ProdutoDoLink | None = None
        if link:
            if abrir_link is None:
                return Resultado(SEM_SCRAPER)
            aberto = await abrir_link(link)
            if isinstance(aberto, str):
                return Resultado(aberto)
            produto = aberto
            imagens = [produto.imagem]
            descricao = f"{descricao} ({produto.titulo})" if descricao else produto.titulo
            descricao = f"{descricao}, {produto.url}"
        elif argumentos.get("usar_ultima_imagem"):
            if imagens_da_mensagem:
                imagens = list(imagens_da_mensagem)
            else:
                envio = banco.envio_recente(chat_id, MINUTOS_DA_FOTO)
                if envio is None:
                    return Resultado(
                        "Nada foi guardado: não há foto recente dela na conversa (fotos sem "
                        "legenda viram print do carrinho). Peça para ela mandar a foto de novo "
                        "com a legenda.",
                        erro=True,
                    )
                imagens = list(envio.imagens)
                origem = f" Usei a foto enviada em {envio.criado_em} (UTC); confirme com ela."
        if imagens:
            # O modelo às vezes repete a chamada numa mensagem seguinte, porque a conversa
            # guarda só o texto: a mesma foto na mesma Categoria não vira outro Sinal.
            imagens = [
                i
                for i in imagens
                if i is None or not banco.tem_referencia_com_imagem(chat_id, nome, i)
            ]
            if not imagens:
                if produto is not None:
                    return Resultado(
                        f'Esse produto já estava guardado em "{nome}"; nada novo foi gravado.'
                    )
                return Resultado(
                    f'Essa foto já estava guardada em "{nome}"; nada novo foi gravado.'
                )
        ids = [banco.guardar_referencia(chat_id, nome, descricao, i) for i in imagens or [None]]
        motivo = (
            f"Mandou o link de um produto da Shein como gosto dela: {descricao}"
            if produto is not None
            else f"Disse que é o gosto dela: {descricao}"
        )
        resumo = await registrar_sinal(banco, modelo, chat_id, nome, "forte", motivo, ids[0])
        sobre_o_resumo = (
            f"Resumo da Categoria agora: {resumo}"
            if resumo is not None
            else "O Resumo da Categoria não foi refeito agora; será no próximo Sinal."
        )
        if produto is not None:
            esgotado = (
                " O produto está esgotado na Shein agora: conte a ela que a Referência ficou "
                "guardada mesmo assim, porque o gosto vale."
                if produto.esgotado
                else ""
            )
            return Resultado(
                f'Guardado em "{nome}" com a foto do produto: {produto.titulo}.{esgotado} '
                f"{sobre_o_resumo}",
                imagens=[produto.imagem],
            )
        return Resultado(
            f'Guardado em "{nome}" ({len(ids)} Referência(s)).{origem} {sobre_o_resumo}'
        )

    async def atualizar_perfil_global(argumentos: dict[str, Any]) -> Resultado:
        campo = str(argumentos["campo"])
        valor = str(argumentos["valor"]).strip()
        if campo not in CAMPOS_DO_PERFIL_GLOBAL or not valor:
            return Resultado(f"Campo inválido: {campo}", erro=True)
        chave = campo
        if campo == "tamanho habitual":
            peca = str(argumentos.get("tipo_de_peca") or "").strip()
            if not peca:
                return Resultado("Tamanho habitual precisa do tipo de peça.", erro=True)
            chave = chave_do_tamanho_habitual(peca)
        if campo == "estado":
            valor = valor.upper()
        banco.definir_no_perfil_global(chat_id, chave, valor)
        return Resultado(f"Perfil global atualizado: {chave} = {valor}")

    async def ver_categoria(argumentos: dict[str, Any]) -> Resultado:
        nome = str(argumentos["nome"]).strip()
        visao = banco.categoria(chat_id, nome, imagens=0)
        if visao is None:
            parecida = categoria_parecida(nome, banco.nomes_das_categorias(chat_id))
            if parecida is None:
                return Resultado(f'Não existe Categoria "{nome}" no Perfil dela.')
            visao = banco.categoria(chat_id, parecida, imagens=0)
            assert visao is not None
        referencias = "\n".join(f"- {r.descricao}" for r in visao.referencias) or "nenhuma"
        return Resultado(
            f"Categoria: {visao.nome}\nResumo: {visao.resumo or '(vazio)'}\n"
            f"Referências:\n{referencias}"
        )

    async def buscar_sinais(argumentos: dict[str, Any]) -> Resultado:
        sinais = banco.buscar_sinais(
            chat_id,
            texto=argumentos.get("texto") or None,
            categoria=argumentos.get("categoria") or None,
            limite=int(argumentos.get("limite", 20)),
        )
        if not sinais:
            return Resultado("Nenhum Sinal encontrado.")
        return Resultado(
            "\n".join(
                f"- {s.criado_em} [{s.forca}] {s.categoria or 'sem Categoria'}: {s.motivo}"
                for s in sinais
            )
        )

    async def confirmar_categoria_do_carrinho(argumentos: dict[str, Any]) -> Resultado:
        sugerida = str(argumentos["sugerida"]).strip()
        pendencias = banco.pendencias(chat_id)
        pendencia = next((p for p in pendencias if p.sugerida == sugerida), None) or next(
            (p for p in pendencias if normalizar(p.sugerida) == normalizar(sugerida)), None
        )
        if pendencia is None:
            abertas = ", ".join(f'"{p.sugerida}" (parecida com "{p.parecida}")' for p in pendencias)
            return Resultado(
                f'Nada foi gravado: não há pergunta sobre "{sugerida}". Pendentes: {abertas}.',
                erro=True,
            )
        destino = pendencia.parecida if argumentos.get("juntar") else pendencia.sugerida
        quantos = banco.resolver_pendencia(chat_id, pendencia.sugerida, destino)
        resumo = await reescrever_resumo(banco, modelo, chat_id, destino)
        sobre_o_resumo = (
            f"Resumo da Categoria agora: {resumo}"
            if resumo is not None
            else "O Resumo da Categoria não foi refeito agora; será no próximo Sinal."
        )
        return Resultado(
            f'{quantos} Sinal(is) do carrinho guardado(s) em "{destino}". {sobre_o_resumo}'
        )

    caixa.registrar(GUARDAR_REFERENCIA, guardar_referencia)
    caixa.registrar(ATUALIZAR_PERFIL_GLOBAL, atualizar_perfil_global)
    caixa.registrar(VER_CATEGORIA, ver_categoria)
    caixa.registrar(BUSCAR_SINAIS, buscar_sinais)
    # Só existe enquanto há pergunta do Raio-X sem resposta: fora disso, é ruído no prompt. A
    # descrição lista as perguntas, que podem já ter saído da janela da conversa.
    if abertas := banco.pendencias(chat_id):
        lista = "; ".join(f'"{p.sugerida}" (parecida com "{p.parecida}")' for p in abertas)
        descricao = f"{CONFIRMAR_CATEGORIA_DO_CARRINHO.descricao} Perguntas abertas: {lista}."
        caixa.registrar(
            replace(CONFIRMAR_CATEGORIA_DO_CARRINHO, descricao=descricao),
            confirmar_categoria_do_carrinho,
        )
