"""O Perfil visto pela conversa: Sinais, Referências, Resumo da Categoria e Perfil global."""

import difflib
import unicodedata
from typing import Any, Protocol

from stylist_bot.banco import Banco, Forca
from stylist_bot.ferramentas import Caixa, Ferramenta, Resultado
from stylist_bot.imagem import Imagem

SINAIS_NA_REESCRITA = 30
"""Quantos Sinais recentes da Categoria a reescrita do Resumo considera."""

SEMELHANCA_MINIMA = 0.8

SYSTEM_DO_RESUMO = """\
Você mantém o Resumo da Categoria de uma Usuária num bot de moda: um texto curto (no máximo \
6 linhas) que destila o gosto dela nessa Categoria: o que gosta, o que evita, cores e Tamanho \
habitual quando houver. Responda só com o novo Resumo, sem introdução e sem emoji. Sinais \
fortes pesam mais que fracos; o mais recente vence quando houver contradição."""

CAMPOS_DO_PERFIL_GLOBAL = ("tamanho habitual", "evita", "cartela", "estado")


class ModeloDoResumo(Protocol):
    async def responder(self, system: str, mensagens: list[Any]) -> str: ...


def normalizar(nome: str) -> str:
    """Caixa, acento, espaços e plural final não distinguem Categorias."""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", nome) if not unicodedata.combining(c)
    )
    palavras = [p[:-1] if len(p) > 3 and p.endswith("s") else p for p in sem_acento.lower().split()]
    return " ".join(palavras)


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
) -> str:
    """Guarda o Sinal no Histórico e reescreve o Resumo da Categoria; devolve o Resumo novo."""
    banco.registrar_sinal(chat_id, categoria, forca, motivo, referencia_id)
    visao = banco.categoria(chat_id, categoria, imagens=0)
    antigo = visao.resumo if visao else ""
    sinais = banco.buscar_sinais(chat_id, categoria=categoria, limite=SINAIS_NA_REESCRITA)
    linhas = "\n".join(f"- [{s.criado_em}, {s.forca}] {s.motivo}" for s in sinais)
    pedido = (
        f"Categoria: {categoria}\n"
        f"Resumo atual: {antigo or '(ainda vazio)'}\n"
        f"Sinais (mais recentes primeiro):\n{linhas}"
    )
    resumo = (
        await modelo.responder(SYSTEM_DO_RESUMO, [{"role": "user", "content": pedido}])
    ).strip()
    banco.definir_resumo(chat_id, categoria, resumo)
    return resumo


GUARDAR_REFERENCIA = Ferramenta(
    nome="guardar_referencia",
    descricao=(
        "Guarda uma Referência do gosto da Usuária numa Categoria, quando ela diz que algo é o "
        "gosto dela pra X. Registra um Sinal forte e reescreve o Resumo da Categoria. Se ela não "
        "disse a Categoria, deduza e confirme com ela antes de chamar. Se a resposta disser que "
        "existe uma Categoria parecida, pergunte a ela se junta antes de chamar de novo."
    ),
    esquema={
        "type": "object",
        "properties": {
            "categoria": {"type": "string", "description": "Nome da Categoria, nas palavras dela."},
            "descricao": {
                "type": "string",
                "description": "Descrição da peça ou do visual: cor, modelagem, tecido, clima.",
            },
            "usar_ultima_imagem": {
                "type": "boolean",
                "description": "true se a Referência é a última foto (ou álbum) que ela mandou.",
            },
            "confirmou_categoria_nova": {
                "type": "boolean",
                "description": "true só se ela confirmou que é uma Categoria nova, separada da "
                "parecida.",
            },
        },
        "required": ["categoria", "descricao", "usar_ultima_imagem"],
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


def registrar_ferramentas(
    caixa: Caixa,
    banco: Banco,
    modelo: ModeloDoResumo,
    chat_id: int,
    imagens_da_mensagem: list[Imagem],
) -> None:
    """Põe na Caixa desta mensagem as ferramentas do Perfil, presas a esta Usuária."""

    async def guardar_referencia(argumentos: dict[str, Any]) -> Resultado:
        nome = str(argumentos["categoria"]).strip()
        descricao = str(argumentos["descricao"]).strip()
        if not nome or not descricao:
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
        if argumentos.get("usar_ultima_imagem"):
            imagens = list(imagens_da_mensagem or banco.ultimo_envio_de_imagens(chat_id))
            if not imagens:
                return Resultado("Nada foi guardado: não achei foto recente dela.", erro=True)
        ids = [banco.guardar_referencia(chat_id, nome, descricao, i) for i in imagens or [None]]
        resumo = await registrar_sinal(
            banco, modelo, chat_id, nome, "forte", f"Disse que é o gosto dela: {descricao}", ids[0]
        )
        return Resultado(
            f'Guardado em "{nome}" ({len(ids)} Referência(s)). Resumo da Categoria agora: {resumo}'
        )

    async def atualizar_perfil_global(argumentos: dict[str, Any]) -> Resultado:
        campo = str(argumentos["campo"])
        valor = str(argumentos["valor"]).strip()
        if campo not in CAMPOS_DO_PERFIL_GLOBAL or not valor:
            return Resultado(f"Campo inválido: {campo}", erro=True)
        chave = campo
        if campo == "tamanho habitual":
            peca = str(argumentos.get("tipo_de_peca") or "").strip().lower()
            if not peca:
                return Resultado("Tamanho habitual precisa do tipo de peça.", erro=True)
            chave = f"tamanho habitual: {peca}"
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
            limite=int(argumentos.get("limite") or 20),
        )
        if not sinais:
            return Resultado("Nenhum Sinal encontrado.")
        return Resultado(
            "\n".join(
                f"- {s.criado_em} [{s.forca}] {s.categoria or 'sem Categoria'}: {s.motivo}"
                for s in sinais
            )
        )

    caixa.registrar(GUARDAR_REFERENCIA, guardar_referencia)
    caixa.registrar(ATUALIZAR_PERFIL_GLOBAL, atualizar_perfil_global)
    caixa.registrar(VER_CATEGORIA, ver_categoria)
    caixa.registrar(BUSCAR_SINAIS, buscar_sinais)
