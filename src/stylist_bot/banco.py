"""Persistência em SQLite: Usuárias, Perfil, mensagens da conversa e prints do carrinho."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal, cast

from stylist_bot.carrinho import Print
from stylist_bot.imagem import Imagem

Papel = Literal["user", "assistant"]
Forca = Literal["fraco", "forte"]
Origem = Literal["declarado", "carrinho"]
"""De onde veio um valor do Perfil global: ela disse, ou o Raio-X deduziu dos prints."""
Reacao = Literal["amei", "nao_curti"]

_DO_CARRINHO = """(
    EXISTS (SELECT 1 FROM sinais s WHERE s.referencia_id = r.id AND s.forca = 'fraco')
    AND NOT EXISTS (SELECT 1 FROM sinais s WHERE s.referencia_id = r.id AND s.forca = 'forte')
)"""
"""A Referência `r` é recorte do carrinho: só Sinal fraco aponta para ela. Uma que ela também
amou ou declarou é de Sinal forte e não sai pelo apagar do recorte."""

LIMITE_DE_SINAIS = 50
"""O máximo de Sinais que uma busca devolve."""

ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarias (
    chat_id INTEGER PRIMARY KEY,
    perfil_global TEXT NOT NULL DEFAULT '{}',
    criada_em TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS categorias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES usuarias (chat_id),
    nome TEXT NOT NULL,
    resumo TEXT NOT NULL DEFAULT '',
    criada_em TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (chat_id, nome)
);
CREATE TABLE IF NOT EXISTS mensagens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    papel TEXT NOT NULL CHECK (papel IN ('user', 'assistant')),
    texto TEXT NOT NULL,
    criada_em TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS mensagens_por_chat ON mensagens (chat_id, id);
CREATE TABLE IF NOT EXISTS prints_pendentes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    media_type TEXT NOT NULL,
    dados BLOB NOT NULL,
    criado_em TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

ESQUEMA_DO_GOSTO = """
CREATE TABLE IF NOT EXISTS referencias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    categoria_id INTEGER NOT NULL REFERENCES categorias (id),
    descricao TEXT NOT NULL,
    media_type TEXT,
    imagem BLOB,
    criada_em TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sinais (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    categoria_id INTEGER REFERENCES categorias (id),
    forca TEXT NOT NULL CHECK (forca IN ('fraco', 'forte')),
    motivo TEXT NOT NULL,
    referencia_id INTEGER REFERENCES referencias (id),
    criado_em TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS sinais_por_chat ON sinais (chat_id, id);
CREATE INDEX IF NOT EXISTS sinais_por_referencia ON sinais (referencia_id);
CREATE TABLE IF NOT EXISTS imagens_da_conversa (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    envio TEXT NOT NULL,
    media_type TEXT NOT NULL,
    dados BLOB NOT NULL,
    criada_em TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

ESQUEMA_BUSCAS = """
CREATE TABLE IF NOT EXISTS buscas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    dia TEXT NOT NULL,
    termo TEXT NOT NULL,
    criada_em TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS buscas_por_dia ON buscas (chat_id, dia);
"""

ESQUEMA_CUSTOS = """
CREATE TABLE IF NOT EXISTS custos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dia TEXT NOT NULL,
    servico TEXT NOT NULL CHECK (servico IN ('claude', 'apify')),
    uso TEXT NOT NULL,
    dolares TEXT NOT NULL,
    tokens_entrada INTEGER NOT NULL DEFAULT 0,
    tokens_saida INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS custos_por_dia ON custos (dia);
"""

ESQUEMA_DOS_MOODBOARDS = """
CREATE TABLE IF NOT EXISTS moodboards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    categoria TEXT NOT NULL,
    criado_em TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS moodboards_por_chat ON moodboards (chat_id, id);
CREATE TABLE IF NOT EXISTS sugestoes_do_moodboard (
    moodboard_id INTEGER NOT NULL REFERENCES moodboards (id),
    numero INTEGER NOT NULL,
    goods_id TEXT NOT NULL,
    titulo TEXT NOT NULL,
    preco TEXT NOT NULL,
    url TEXT NOT NULL,
    media_type TEXT,
    miniatura BLOB,
    reacao TEXT CHECK (reacao IN ('amei', 'nao_curti')),
    referencia_id INTEGER REFERENCES referencias (id),
    relacao TEXT,
    PRIMARY KEY (moodboard_id, numero)
);
CREATE TABLE IF NOT EXISTS mensagens_do_moodboard (
    chat_id INTEGER NOT NULL,
    mensagem_id INTEGER NOT NULL,
    moodboard_id INTEGER NOT NULL REFERENCES moodboards (id),
    PRIMARY KEY (chat_id, mensagem_id)
);
"""


ESQUEMA_DO_CARRINHO = """
CREATE TABLE IF NOT EXISTS origens_do_perfil_global (
    chat_id INTEGER NOT NULL,
    chave TEXT NOT NULL,
    origem TEXT NOT NULL CHECK (origem IN ('declarado', 'carrinho')),
    PRIMARY KEY (chat_id, chave)
);
CREATE TABLE IF NOT EXISTS sinais_pendentes (
    sinal_id INTEGER PRIMARY KEY REFERENCES sinais (id),
    chat_id INTEGER NOT NULL,
    sugerida TEXT NOT NULL,
    parecida TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS leituras_iniciais (
    chat_id INTEGER PRIMARY KEY,
    enviada_em TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

ESQUEMA_DOS_LINKS = """
CREATE TABLE IF NOT EXISTS produtos_dos_links (
    goods_id TEXT PRIMARY KEY,
    titulo TEXT NOT NULL,
    url TEXT NOT NULL,
    url_da_imagem TEXT NOT NULL,
    esgotado INTEGER NOT NULL,
    media_type TEXT,
    imagem BLOB,
    lido_em TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

ESQUEMA_DA_COLORACAO = """
CREATE TABLE IF NOT EXISTS coloracoes_em_andamento (
    chat_id INTEGER PRIMARY KEY,
    respostas TEXT NOT NULL DEFAULT '{}',
    atualizada_em TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

ESQUEMA_DO_ENVIO_SEMANAL = """
CREATE TABLE IF NOT EXISTS envios_semanais (
    chat_id INTEGER NOT NULL,
    semana TEXT NOT NULL,
    estado TEXT NOT NULL,
    categoria TEXT,
    termo TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (chat_id, semana)
);
"""


@dataclass(frozen=True)
class Pendencia:
    """Sinais do carrinho à espera de ela dizer se a Categoria `sugerida` é a `parecida`."""

    sugerida: str
    parecida: str


@dataclass(frozen=True)
class CustoDoDia:
    total: Decimal
    """Em dólares."""
    buscas: int
    chamadas_ao_claude: int


@dataclass(frozen=True)
class PerfilNoPrompt:
    """O que o prompt base leva do Perfil (ADR 0003): o Perfil global e os nomes das Categorias."""

    perfil_global: dict[str, str]
    categorias: list[str]


@dataclass(frozen=True)
class Referencia:
    descricao: str
    imagem: Imagem | None
    id: int
    do_carrinho: bool
    """Recorte do carrinho: só Sinal fraco aponta para ela. A Usuária pode apagá-la."""


@dataclass(frozen=True)
class VisaoDaCategoria:
    """O que uma ferramenta lê de uma Categoria: o Resumo e as Referências mais recentes."""

    nome: str
    resumo: str
    referencias: list[Referencia]


@dataclass(frozen=True)
class EnvioDeFotos:
    imagens: list[Imagem]
    criado_em: str


@dataclass(frozen=True)
class Sinal:
    forca: Forca
    motivo: str
    categoria: str | None
    criado_em: str


@dataclass(frozen=True)
class SugestaoDoMoodboard:
    """Uma Sugestão como foi no Moodboard, com a Reação que ela já deu (se deu)."""

    goods_id: str
    titulo: str
    preco: Decimal
    url: str
    miniatura: Imagem | None
    reacao: Reacao | None = None
    referencia_id: int | None = None
    """A Referência que o "amei" criou, para desfazer se ela mudar de ideia."""
    relacao: str | None = None
    """O produto, igual para todas as cores; None nos Moodboards de antes de guardar isso."""


@dataclass(frozen=True)
class JaSugeridos:
    """O que já foi sugerido a uma Usuária: os goodsIds e os produtos (todas as cores)."""

    goods_ids: frozenset[str] = frozenset()
    relacoes: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ProdutoDoLink:
    """Um produto da Shein aberto a partir de um link que a Usuária colou."""

    goods_id: str
    titulo: str
    url: str
    imagem: Imagem
    esgotado: bool


@dataclass(frozen=True)
class ProdutoLido:
    """O que o scraper devolveu de um produto pelo id; a foto, baixada à parte, quando já veio."""

    goods_id: str
    titulo: str
    url: str
    url_da_imagem: str
    esgotado: bool
    foto: Imagem | None = None


@dataclass(frozen=True)
class MoodboardEnviado:
    id: int
    categoria: str
    criado_em: str
    sugestoes: list[SugestaoDoMoodboard]
    """Na ordem do Moodboard: a Sugestão 1 é a primeira."""


class Banco:
    def __init__(self, caminho: Path) -> None:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self._conexao = sqlite3.connect(caminho)
        self._conexao.executescript(ESQUEMA)
        self._conexao.executescript(ESQUEMA_DO_GOSTO)
        self._conexao.executescript(ESQUEMA_BUSCAS)
        self._conexao.executescript(ESQUEMA_CUSTOS)
        self._conexao.executescript(ESQUEMA_DO_CARRINHO)
        self._conexao.executescript(ESQUEMA_DOS_MOODBOARDS)
        self._conexao.executescript(ESQUEMA_DA_COLORACAO)
        self._conexao.executescript(ESQUEMA_DOS_LINKS)
        self._conexao.executescript(ESQUEMA_DO_ENVIO_SEMANAL)
        self._acrescentar_coluna("sugestoes_do_moodboard", "relacao", "TEXT")
        self._acrescentar_coluna("sinais_pendentes", "referencia", "TEXT")
        self._acrescentar_coluna("sinais_pendentes", "media_type", "TEXT")
        self._acrescentar_coluna("sinais_pendentes", "recorte", "BLOB")

    def _acrescentar_coluna(self, tabela: str, coluna: str, tipo: str) -> None:
        """Banco de antes da coluna: CREATE TABLE IF NOT EXISTS não mexe em tabela que já existe."""
        colunas = {linha[1] for linha in self._conexao.execute(f"PRAGMA table_info({tabela})")}
        if coluna not in colunas:
            with self._conexao:
                self._conexao.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}")

    def guardar_mensagem(self, chat_id: int, papel: Papel, texto: str) -> None:
        with self._conexao:
            self._conexao.execute(
                "INSERT INTO mensagens (chat_id, papel, texto) VALUES (?, ?, ?)",
                (chat_id, papel, texto),
            )

    def ultimas_mensagens(self, chat_id: int, limite: int) -> list[tuple[Papel, str]]:
        linhas = self._conexao.execute(
            "SELECT papel, texto FROM mensagens WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
            (chat_id, limite),
        ).fetchall()
        return [(papel, texto) for papel, texto in reversed(linhas)]

    def perfil_no_prompt(self, chat_id: int) -> PerfilNoPrompt:
        """Devolve o Perfil da Usuária, criando-o vazio no primeiro contato."""
        with self._conexao:
            self._conexao.execute("INSERT OR IGNORE INTO usuarias (chat_id) VALUES (?)", (chat_id,))
        (perfil_global,) = self._conexao.execute(
            "SELECT perfil_global FROM usuarias WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        categorias = [
            nome
            for (nome,) in self._conexao.execute(
                "SELECT nome FROM categorias WHERE chat_id = ? ORDER BY id", (chat_id,)
            )
        ]
        return PerfilNoPrompt(perfil_global=json.loads(perfil_global), categorias=categorias)

    def guardar_print(self, chat_id: int, print_: Print) -> int:
        """Guarda um print à espera do Raio-X e devolve quantos estão esperando."""
        with self._conexao:
            self._conexao.execute(
                "INSERT INTO prints_pendentes (chat_id, media_type, dados) VALUES (?, ?, ?)",
                (chat_id, print_.media_type, print_.dados),
            )
        (quantos,) = self._conexao.execute(
            "SELECT count(*) FROM prints_pendentes WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        return int(quantos)

    def prints_pendentes(self, chat_id: int) -> list[tuple[int, Print]]:
        """Os prints à espera do Raio-X, com o id de cada um para descartar só esses."""
        return [
            (int(id_), Print(media_type=media_type, dados=bytes(dados)))
            for id_, media_type, dados in self._conexao.execute(
                "SELECT id, media_type, dados FROM prints_pendentes WHERE chat_id = ? ORDER BY id",
                (chat_id,),
            )
        ]

    def descartar_prints(self, chat_id: int, ids: list[int]) -> None:
        """Descarta só os prints que o Raio-X leu: um que chegou no meio dele fica esperando."""
        with self._conexao:
            self._conexao.executemany(
                "DELETE FROM prints_pendentes WHERE chat_id = ? AND id = ?",
                [(chat_id, id_) for id_ in ids],
            )

    def definir_no_perfil_global(
        self, chat_id: int, chave: str, valor: str, origem: Origem = "declarado"
    ) -> None:
        with self._conexao:
            self._conexao.execute("INSERT OR IGNORE INTO usuarias (chat_id) VALUES (?)", (chat_id,))
            (bruto,) = self._conexao.execute(
                "SELECT perfil_global FROM usuarias WHERE chat_id = ?", (chat_id,)
            ).fetchone()
            # Em Python, não num caminho JSON: a chave pode ter aspas, espaço e acento.
            perfil_global = json.loads(bruto)
            perfil_global[chave] = valor
            self._conexao.execute(
                "UPDATE usuarias SET perfil_global = ? WHERE chat_id = ?",
                (json.dumps(perfil_global, ensure_ascii=False), chat_id),
            )
            self._conexao.execute(
                """INSERT OR REPLACE INTO origens_do_perfil_global (chat_id, chave, origem)
                VALUES (?, ?, ?)""",
                (chat_id, chave, origem),
            )

    def origem_no_perfil_global(self, chat_id: int, chave: str) -> Origem | None:
        """None para valores gravados antes de a origem existir: contam como declarados."""
        linha = self._conexao.execute(
            "SELECT origem FROM origens_do_perfil_global WHERE chat_id = ? AND chave = ?",
            (chat_id, chave),
        ).fetchone()
        return None if linha is None else cast(Origem, linha[0])

    def perfil_global(self, chat_id: int) -> dict[str, str]:
        return self.perfil_no_prompt(chat_id).perfil_global

    def _id_da_categoria(self, chat_id: int, nome: str) -> int | None:
        linha = self._conexao.execute(
            "SELECT id FROM categorias WHERE chat_id = ? AND nome = ?", (chat_id, nome)
        ).fetchone()
        return None if linha is None else int(linha[0])

    def garantir_categoria(self, chat_id: int, nome: str) -> int:
        """Devolve o id da Categoria com esse nome exato, criando-a se ainda não existe."""
        with self._conexao:
            self._conexao.execute("INSERT OR IGNORE INTO usuarias (chat_id) VALUES (?)", (chat_id,))
            self._conexao.execute(
                "INSERT OR IGNORE INTO categorias (chat_id, nome) VALUES (?, ?)", (chat_id, nome)
            )
        id_ = self._id_da_categoria(chat_id, nome)
        assert id_ is not None
        return id_

    def nomes_das_categorias(self, chat_id: int) -> list[str]:
        return [
            nome
            for (nome,) in self._conexao.execute(
                "SELECT nome FROM categorias WHERE chat_id = ? ORDER BY id", (chat_id,)
            )
        ]

    def guardar_referencia(
        self, chat_id: int, categoria: str, descricao: str, imagem: Imagem | None
    ) -> int:
        categoria_id = self.garantir_categoria(chat_id, categoria)
        with self._conexao:
            cursor = self._conexao.execute(
                """INSERT INTO referencias (chat_id, categoria_id, descricao, media_type, imagem)
                VALUES (?, ?, ?, ?, ?)""",
                (
                    chat_id,
                    categoria_id,
                    descricao,
                    imagem.media_type if imagem else None,
                    imagem.dados if imagem else None,
                ),
            )
        return int(cursor.lastrowid or 0)

    def registrar_sinal(
        self,
        chat_id: int,
        categoria: str | None,
        forca: Forca,
        motivo: str,
        referencia_id: int | None = None,
    ) -> int:
        categoria_id = None if categoria is None else self.garantir_categoria(chat_id, categoria)
        with self._conexao:
            cursor = self._conexao.execute(
                """INSERT INTO sinais (chat_id, categoria_id, forca, motivo, referencia_id)
                VALUES (?, ?, ?, ?, ?)""",
                (chat_id, categoria_id, forca, motivo, referencia_id),
            )
        return int(cursor.lastrowid or 0)

    def buscar_sinais(
        self, chat_id: int, texto: str | None = None, categoria: str | None = None, limite: int = 20
    ) -> list[Sinal]:
        """Os Sinais mais recentes primeiro, filtrando pelo texto do motivo e pela Categoria."""
        consulta = """SELECT s.forca, s.motivo, c.nome, s.criado_em FROM sinais s
            LEFT JOIN categorias c ON c.id = s.categoria_id WHERE s.chat_id = ?"""
        parametros: list[object] = [chat_id]
        if texto:
            consulta += " AND s.motivo LIKE ?"
            parametros.append(f"%{texto}%")
        if categoria is not None:
            consulta += " AND c.nome = ?"
            parametros.append(categoria)
        consulta += " ORDER BY s.id DESC LIMIT ?"
        # LIMIT negativo no SQLite é "sem limite": a faixa fica sempre entre 1 e 50.
        parametros.append(max(1, min(LIMITE_DE_SINAIS, limite)))
        return [
            Sinal(forca=forca, motivo=motivo, categoria=nome, criado_em=criado_em)
            for forca, motivo, nome, criado_em in self._conexao.execute(consulta, parametros)
        ]

    def sinais_para_o_resumo(self, chat_id: int, categoria: str, limite: int) -> list[Sinal]:
        """Todos os Sinais fortes da Categoria e, até completar `limite`, os fracos mais
        recentes; os mais recentes primeiro. Um carrinho grande não empurra os fortes para fora."""
        consulta = """SELECT s.forca, s.motivo, c.nome, s.criado_em, s.id FROM sinais s
            JOIN categorias c ON c.id = s.categoria_id
            WHERE s.chat_id = ? AND c.nome = ? AND s.forca = ? ORDER BY s.id DESC"""
        fortes = list(self._conexao.execute(consulta, (chat_id, categoria, "forte")))
        fracos = list(
            self._conexao.execute(
                consulta + " LIMIT ?", (chat_id, categoria, "fraco", max(0, limite - len(fortes)))
            )
        )
        return [
            Sinal(forca=forca, motivo=motivo, categoria=nome, criado_em=criado_em)
            for forca, motivo, nome, criado_em, _ in sorted(
                fortes + fracos, key=lambda linha: int(linha[4]), reverse=True
            )
        ]

    def guardar_pendencia(
        self,
        chat_id: int,
        sinal_id: int,
        sugerida: str,
        parecida: str,
        referencia: str = "",
        recorte: Imagem | None = None,
    ) -> None:
        """Um Sinal do carrinho à espera da pergunta de Categoria. Com `recorte` (a foto do
        item), a resposta cria também a Referência, descrita por `referencia`."""
        with self._conexao:
            self._conexao.execute(
                """INSERT INTO sinais_pendentes
                (sinal_id, chat_id, sugerida, parecida, referencia, media_type, recorte)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    sinal_id,
                    chat_id,
                    sugerida,
                    parecida,
                    referencia,
                    recorte.media_type if recorte else None,
                    recorte.dados if recorte else None,
                ),
            )

    def pendencias(self, chat_id: int) -> list[Pendencia]:
        return [
            Pendencia(sugerida, parecida)
            for sugerida, parecida in self._conexao.execute(
                """SELECT sugerida, parecida FROM sinais_pendentes WHERE chat_id = ?
                GROUP BY sugerida, parecida ORDER BY min(sinal_id)""",
                (chat_id,),
            )
        ]

    def descartar_pendencias(self, chat_id: int) -> None:
        """Esquece as perguntas abertas; os Sinais delas ficam sem Categoria."""
        with self._conexao:
            self._conexao.execute("DELETE FROM sinais_pendentes WHERE chat_id = ?", (chat_id,))

    def leitura_inicial_enviada(self, chat_id: int) -> bool:
        linha = self._conexao.execute(
            "SELECT 1 FROM leituras_iniciais WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        return linha is not None

    def marcar_leitura_inicial_enviada(self, chat_id: int) -> None:
        with self._conexao:
            self._conexao.execute(
                "INSERT OR IGNORE INTO leituras_iniciais (chat_id) VALUES (?)", (chat_id,)
            )

    def iniciar_coloracao(self, chat_id: int) -> None:
        """Abre o quiz da coloração do zero, descartando um anterior."""
        with self._conexao:
            self._conexao.execute(
                "INSERT OR REPLACE INTO coloracoes_em_andamento (chat_id) VALUES (?)", (chat_id,)
            )

    def coloracao_em_andamento(self, chat_id: int, minutos: int) -> dict[str, str] | None:
        """As respostas do quiz aberto, se teve movimento há no máximo `minutos`. Antes, apaga
        os quizzes abandonados: as respostas não ficam no banco depois que o quiz fecha."""
        with self._conexao:
            self._conexao.execute(
                "DELETE FROM coloracoes_em_andamento WHERE atualizada_em < datetime('now', ?)",
                (f"-{minutos} minutes",),
            )
        linha = self._conexao.execute(
            """SELECT respostas FROM coloracoes_em_andamento
            WHERE chat_id = ? AND atualizada_em >= datetime('now', ?)""",
            (chat_id, f"-{minutos} minutes"),
        ).fetchone()
        return None if linha is None else cast(dict[str, str], json.loads(linha[0]))

    def guardar_resposta_do_quiz(self, chat_id: int, respostas: dict[str, str]) -> None:
        with self._conexao:
            self._conexao.execute(
                """UPDATE coloracoes_em_andamento SET respostas = ?, atualizada_em = datetime('now')
                WHERE chat_id = ?""",
                (json.dumps(respostas, ensure_ascii=False), chat_id),
            )

    def encerrar_coloracao(self, chat_id: int) -> None:
        with self._conexao:
            self._conexao.execute(
                "DELETE FROM coloracoes_em_andamento WHERE chat_id = ?", (chat_id,)
            )

    def resolver_pendencia(self, chat_id: int, sugerida: str, categoria: str) -> int:
        """Põe na `categoria` os Sinais pendentes da `sugerida`, com a Referência de cada
        recorte guardado; devolve quantos Sinais eram."""
        categoria_id = self.garantir_categoria(chat_id, categoria)
        recortes = self._conexao.execute(
            """SELECT sinal_id, referencia, media_type, recorte FROM sinais_pendentes
            WHERE chat_id = ? AND sugerida = ? AND recorte IS NOT NULL ORDER BY sinal_id""",
            (chat_id, sugerida),
        ).fetchall()
        for sinal_id, referencia, media_type, dados in recortes:
            imagem = Imagem(media_type=media_type, dados=bytes(dados))
            if self.tem_referencia_com_imagem(chat_id, categoria, imagem):
                continue
            referencia_id = self.guardar_referencia(chat_id, categoria, referencia, imagem)
            with self._conexao:
                self._conexao.execute(
                    "UPDATE sinais SET referencia_id = ? WHERE id = ?", (referencia_id, sinal_id)
                )
        with self._conexao:
            cursor = self._conexao.execute(
                """UPDATE sinais SET categoria_id = ? WHERE id IN (
                    SELECT sinal_id FROM sinais_pendentes WHERE chat_id = ? AND sugerida = ?)""",
                (categoria_id, chat_id, sugerida),
            )
            self._conexao.execute(
                "DELETE FROM sinais_pendentes WHERE chat_id = ? AND sugerida = ?",
                (chat_id, sugerida),
            )
        return cursor.rowcount

    def definir_resumo(self, chat_id: int, categoria: str, resumo: str) -> None:
        self.garantir_categoria(chat_id, categoria)
        with self._conexao:
            self._conexao.execute(
                "UPDATE categorias SET resumo = ? WHERE chat_id = ? AND nome = ?",
                (resumo, chat_id, categoria),
            )

    def categoria(self, chat_id: int, nome: str, imagens: int = 3) -> VisaoDaCategoria | None:
        """Resumo e Referências; só as `imagens` primeiras com imagem trazem os bytes, para não
        encher a chamada do modelo. Primeiro as de Sinal forte (o que ela disse, mandou ou amou),
        depois as de Sinal fraco (os recortes do carrinho, que só mostram intenção): um carrinho
        cheio não empurra o que ela aprovou para fora das Sugestões e do /meusgostos. Em cada
        grupo, as mais recentes primeiro."""
        linha = self._conexao.execute(
            "SELECT id, resumo FROM categorias WHERE chat_id = ? AND nome = ?", (chat_id, nome)
        ).fetchone()
        if linha is None:
            return None
        categoria_id, resumo = linha
        referencias: list[Referencia] = []
        com_imagem = 0
        for id_, descricao, media_type, dados, do_carrinho in self._conexao.execute(
            f"""SELECT r.id, r.descricao, r.media_type, r.imagem, {_DO_CARRINHO}
            FROM referencias r
            WHERE r.categoria_id = ?
            ORDER BY EXISTS (
                SELECT 1 FROM sinais s WHERE s.referencia_id = r.id AND s.forca = 'fraco'
            ), r.id DESC""",
            (categoria_id,),
        ):
            imagem = None
            if dados is not None and com_imagem < imagens:
                imagem = Imagem(media_type=media_type, dados=bytes(dados))
                com_imagem += 1
            referencias.append(
                Referencia(
                    descricao=descricao, imagem=imagem, id=int(id_), do_carrinho=bool(do_carrinho)
                )
            )
        return VisaoDaCategoria(nome=nome, resumo=resumo, referencias=referencias)

    def tem_recorte_do_carrinho(self, chat_id: int) -> bool:
        """Se a Usuária tem algo para apagar na conversa: fora disso, a ferramenta não entra."""
        linha = self._conexao.execute(
            f"SELECT 1 FROM referencias r WHERE r.chat_id = ? AND {_DO_CARRINHO} LIMIT 1",
            (chat_id,),
        ).fetchone()
        return linha is not None

    def apagar_recorte_do_carrinho(self, chat_id: int, referencia_id: int) -> str | None:
        """Apaga a Referência se ela é um recorte do carrinho desta Usuária; os Sinais que
        apontavam para ela ficam, sem a Referência. Devolve a Categoria, ou None se não apagou
        (não existe, é de outra Usuária ou é de Sinal forte)."""
        with self._conexao:
            linha = self._conexao.execute(
                f"""SELECT c.nome FROM referencias r JOIN categorias c ON c.id = r.categoria_id
                WHERE r.id = ? AND r.chat_id = ? AND {_DO_CARRINHO}""",
                (referencia_id, chat_id),
            ).fetchone()
            if linha is None:
                return None
            self._conexao.execute(
                "UPDATE sinais SET referencia_id = NULL WHERE referencia_id = ?", (referencia_id,)
            )
            self._conexao.execute("DELETE FROM referencias WHERE id = ?", (referencia_id,))
        return str(linha[0])

    def tem_referencia_com_imagem(self, chat_id: int, categoria: str, imagem: Imagem) -> bool:
        (quantas,) = self._conexao.execute(
            """SELECT count(*) FROM referencias r JOIN categorias c ON c.id = r.categoria_id
            WHERE r.chat_id = ? AND c.nome = ? AND r.imagem = ?""",
            (chat_id, categoria, imagem.dados),
        ).fetchone()
        return bool(quantas)

    def guardar_imagem_da_conversa(self, chat_id: int, envio: str, imagem: Imagem) -> None:
        """Guarda uma foto que veio para a conversa; `envio` junta as fotos de um mesmo álbum."""
        with self._conexao:
            self._conexao.execute(
                """INSERT INTO imagens_da_conversa (chat_id, envio, media_type, dados)
                VALUES (?, ?, ?, ?)""",
                (chat_id, envio, imagem.media_type, imagem.dados),
            )

    def envio_recente(self, chat_id: int, minutos: int) -> EnvioDeFotos | None:
        """As fotos do envio mais recente (uma foto ou um álbum inteiro), se chegou há no máximo
        `minutos` e nenhum print do carrinho chegou depois dele."""
        linha = self._conexao.execute(
            """SELECT envio, criada_em FROM imagens_da_conversa WHERE chat_id = ?
            ORDER BY id DESC LIMIT 1""",
            (chat_id,),
        ).fetchone()
        if linha is None:
            return None
        envio, criada_em = linha
        (recente,) = self._conexao.execute(
            "SELECT ? >= datetime('now', ?)", (criada_em, f"-{minutos} minutes")
        ).fetchone()
        (prints_depois,) = self._conexao.execute(
            "SELECT count(*) FROM prints_pendentes WHERE chat_id = ? AND criado_em >= ?",
            (chat_id, criada_em),
        ).fetchone()
        if not recente or prints_depois:
            return None
        return EnvioDeFotos(self.imagens_do_envio(chat_id, envio), criada_em)

    def imagens_do_envio(self, chat_id: int, envio: str) -> list[Imagem]:
        return [
            Imagem(media_type=media_type, dados=bytes(dados))
            for media_type, dados in self._conexao.execute(
                """SELECT media_type, dados FROM imagens_da_conversa
                WHERE chat_id = ? AND envio = ? ORDER BY id""",
                (chat_id, envio),
            )
        ]

    def produto_lido(self, goods_id: str) -> ProdutoLido | None:
        """Um produto já lido pelo scraper a partir de um link, de qualquer Usuária: abrir o
        mesmo link de novo não paga o scraper nem gasta Busca, mesmo se a foto falhou."""
        linha = self._conexao.execute(
            """SELECT titulo, url, url_da_imagem, esgotado, media_type, imagem
            FROM produtos_dos_links WHERE goods_id = ?""",
            (goods_id,),
        ).fetchone()
        if linha is None:
            return None
        titulo, url, url_da_imagem, esgotado, media_type, imagem = linha
        foto = None if imagem is None else Imagem(media_type, bytes(imagem))
        return ProdutoLido(goods_id, titulo, url, url_da_imagem, bool(esgotado), foto)

    def guardar_produto_lido(self, produto: ProdutoLido) -> None:
        """Guarda o que o scraper leu, logo depois de ler: a foto vem depois, à parte."""
        with self._conexao:
            self._conexao.execute(
                """INSERT OR REPLACE INTO produtos_dos_links
                (goods_id, titulo, url, url_da_imagem, esgotado) VALUES (?, ?, ?, ?, ?)""",
                (
                    produto.goods_id,
                    produto.titulo,
                    produto.url,
                    produto.url_da_imagem,
                    int(produto.esgotado),
                ),
            )

    def guardar_foto_do_produto(self, goods_id: str, foto: Imagem) -> None:
        with self._conexao:
            self._conexao.execute(
                "UPDATE produtos_dos_links SET media_type = ?, imagem = ? WHERE goods_id = ?",
                (foto.media_type, foto.dados, goods_id),
            )

    def registrar_busca(self, chat_id: int, dia: date, termo: str) -> None:
        with self._conexao:
            self._conexao.execute(
                "INSERT INTO buscas (chat_id, dia, termo) VALUES (?, ?, ?)",
                (chat_id, dia.isoformat(), termo),
            )

    def buscas_no_dia(self, chat_id: int, dia: date) -> int:
        (quantas,) = self._conexao.execute(
            "SELECT count(*) FROM buscas WHERE chat_id = ? AND dia = ?",
            (chat_id, dia.isoformat()),
        ).fetchone()
        return int(quantas)

    def registrar_custo(
        self,
        dia: date,
        servico: Literal["claude", "apify"],
        uso: str,
        dolares: Decimal,
        entrada: int = 0,
        saida: int = 0,
    ) -> None:
        with self._conexao:
            self._conexao.execute(
                """INSERT INTO custos (dia, servico, uso, dolares, tokens_entrada, tokens_saida)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (dia.isoformat(), servico, uso, str(dolares), entrada, saida),
            )

    def custo_do_dia(self, dia: date) -> CustoDoDia:
        linhas = self._conexao.execute(
            "SELECT servico, dolares FROM custos WHERE dia = ?", (dia.isoformat(),)
        ).fetchall()
        return CustoDoDia(
            total=sum((Decimal(d) for _, d in linhas), Decimal(0)),
            buscas=sum(1 for s, _ in linhas if s == "apify"),
            chamadas_ao_claude=sum(1 for s, _ in linhas if s == "claude"),
        )

    # Moodboards e Reações

    def guardar_moodboard(
        self, chat_id: int, categoria: str, sugestoes: list[SugestaoDoMoodboard]
    ) -> int:
        """Guarda um Moodboard antes de enviar; devolve o id que vai nos botões de Reação."""
        with self._conexao:
            cursor = self._conexao.execute(
                "INSERT INTO moodboards (chat_id, categoria) VALUES (?, ?)", (chat_id, categoria)
            )
            moodboard_id = int(cursor.lastrowid or 0)
            self._conexao.executemany(
                """INSERT INTO sugestoes_do_moodboard
                (moodboard_id, numero, goods_id, titulo, preco, url, media_type, miniatura,
                relacao) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        moodboard_id,
                        numero,
                        s.goods_id,
                        s.titulo,
                        str(s.preco),
                        s.url,
                        s.miniatura.media_type if s.miniatura else None,
                        s.miniatura.dados if s.miniatura else None,
                        s.relacao,
                    )
                    for numero, s in enumerate(sugestoes, start=1)
                ],
            )
        return moodboard_id

    def moodboard(self, chat_id: int, moodboard_id: int) -> MoodboardEnviado | None:
        """Só devolve Moodboards desta Usuária."""
        linha = self._conexao.execute(
            "SELECT categoria, criado_em FROM moodboards WHERE id = ? AND chat_id = ?",
            (moodboard_id, chat_id),
        ).fetchone()
        if linha is None:
            return None
        categoria, criado_em = linha
        sugestoes = [
            SugestaoDoMoodboard(
                goods_id=goods_id,
                titulo=titulo,
                preco=Decimal(preco),
                url=url,
                miniatura=None if dados is None else Imagem(media_type, bytes(dados)),
                reacao=reacao,
                referencia_id=referencia_id,
                relacao=relacao,
            )
            for goods_id, titulo, preco, url, media_type, dados, reacao, referencia_id, relacao in (
                self._conexao.execute(
                    """SELECT goods_id, titulo, preco, url, media_type, miniatura, reacao,
                    referencia_id, relacao FROM sugestoes_do_moodboard WHERE moodboard_id = ?
                    ORDER BY numero""",
                    (moodboard_id,),
                )
            )
        ]
        return MoodboardEnviado(moodboard_id, categoria, criado_em, sugestoes)

    def ligar_mensagens_ao_moodboard(
        self, chat_id: int, moodboard_id: int, mensagens: list[int]
    ) -> None:
        """As mensagens do chat que mostram o Moodboard: responder a uma delas aponta para ele."""
        with self._conexao:
            self._conexao.executemany(
                """INSERT OR REPLACE INTO mensagens_do_moodboard
                (chat_id, mensagem_id, moodboard_id) VALUES (?, ?, ?)""",
                [(chat_id, mensagem, moodboard_id) for mensagem in mensagens],
            )

    def moodboard_da_mensagem(self, chat_id: int, mensagem_id: int) -> MoodboardEnviado | None:
        linha = self._conexao.execute(
            """SELECT moodboard_id FROM mensagens_do_moodboard
            WHERE chat_id = ? AND mensagem_id = ?""",
            (chat_id, mensagem_id),
        ).fetchone()
        return None if linha is None else self.moodboard(chat_id, int(linha[0]))

    def _id_do_ultimo_moodboard(self, chat_id: int) -> int | None:
        """Só conta Moodboard que chegou a ela: um envio que falhou não tem mensagens."""
        (id_,) = self._conexao.execute(
            "SELECT max(moodboard_id) FROM mensagens_do_moodboard WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        return None if id_ is None else int(id_)

    def ultimo_moodboard(self, chat_id: int) -> MoodboardEnviado | None:
        id_ = self._id_do_ultimo_moodboard(chat_id)
        return None if id_ is None else self.moodboard(chat_id, id_)

    def tem_moodboard_enviado(self, chat_id: int) -> bool:
        """Sem carregar as miniaturas."""
        return self._id_do_ultimo_moodboard(chat_id) is not None

    def gravar_reacao(
        self,
        chat_id: int,
        moodboard_id: int,
        numero: int,
        reacao: Reacao,
        motivo: str,
        descricao: str,
    ) -> None:
        """Grava uma Reação numa transação só: o Sinal forte, a Reação na Sugestão e a
        Referência.

        No amei, a Sugestão (e o Sinal) apontam para a Referência da Categoria que já tem a
        imagem dela, ou para uma nova com `descricao`. No não curti, saem todas as Referências
        da Categoria com a imagem da Sugestão (venham de outro Moodboard ou de uma foto dela) e
        a que estava ligada a ela; quem apontava para elas fica sem a Referência."""
        with self._conexao:
            linha = self._conexao.execute(
                """SELECT m.categoria, s.media_type, s.miniatura, s.referencia_id
                FROM sugestoes_do_moodboard s JOIN moodboards m ON m.id = s.moodboard_id
                WHERE m.id = ? AND m.chat_id = ? AND s.numero = ?""",
                (moodboard_id, chat_id, numero),
            ).fetchone()
            if linha is None:
                raise ValueError(f"Sugestão {numero} do Moodboard {moodboard_id} não existe")
            categoria, media_type, miniatura, ligada = linha
            # Sem garantir_categoria, que fecharia a transação no meio.
            self._conexao.execute("INSERT OR IGNORE INTO usuarias (chat_id) VALUES (?)", (chat_id,))
            self._conexao.execute(
                "INSERT OR IGNORE INTO categorias (chat_id, nome) VALUES (?, ?)",
                (chat_id, categoria),
            )
            (categoria_id,) = self._conexao.execute(
                "SELECT id FROM categorias WHERE chat_id = ? AND nome = ?", (chat_id, categoria)
            ).fetchone()
            mesma_imagem = (
                []
                if miniatura is None
                else [
                    int(id_)
                    for (id_,) in self._conexao.execute(
                        """SELECT id FROM referencias
                        WHERE chat_id = ? AND categoria_id = ? AND imagem = ? ORDER BY id""",
                        (chat_id, categoria_id, miniatura),
                    )
                ]
            )
            referencia_id: int | None = None
            if reacao == "amei":
                referencia_id = ligada if ligada is not None else next(iter(mesma_imagem), None)
                if referencia_id is None:
                    cursor = self._conexao.execute(
                        """INSERT INTO referencias
                        (chat_id, categoria_id, descricao, media_type, imagem)
                        VALUES (?, ?, ?, ?, ?)""",
                        (chat_id, categoria_id, descricao, media_type, miniatura),
                    )
                    referencia_id = int(cursor.lastrowid or 0)
            else:
                for apagada in {*mesma_imagem, *([ligada] if ligada is not None else [])}:
                    self._conexao.execute(
                        "UPDATE sinais SET referencia_id = NULL WHERE referencia_id = ?",
                        (apagada,),
                    )
                    self._conexao.execute(
                        """UPDATE sugestoes_do_moodboard SET referencia_id = NULL
                        WHERE referencia_id = ?""",
                        (apagada,),
                    )
                    self._conexao.execute("DELETE FROM referencias WHERE id = ?", (apagada,))
            self._conexao.execute(
                """INSERT INTO sinais (chat_id, categoria_id, forca, motivo, referencia_id)
                VALUES (?, ?, 'forte', ?, ?)""",
                (chat_id, categoria_id, motivo, referencia_id),
            )
            self._conexao.execute(
                """UPDATE sugestoes_do_moodboard SET reacao = ?, referencia_id = ?
                WHERE moodboard_id = ? AND numero = ?""",
                (reacao, referencia_id, moodboard_id, numero),
            )

    # Envio semanal

    def envio_semanal_feito(self, chat_id: int, semana: date) -> bool:
        """Já passou pelo envio dessa semana (enviado, pulado ou falho)."""
        linha = self._conexao.execute(
            "SELECT 1 FROM envios_semanais WHERE chat_id = ? AND semana = ?",
            (chat_id, semana.isoformat()),
        ).fetchone()
        return linha is not None

    def registrar_envio_semanal(
        self,
        chat_id: int,
        semana: date,
        estado: str,
        categoria: str | None = None,
        termo: str | None = None,
    ) -> None:
        """Grava (ou atualiza) o envio da semana. Com `termo`, a Busca foi feita: conta para o
        rodízio das Categorias."""
        with self._conexao:
            self._conexao.execute(
                """INSERT OR REPLACE INTO envios_semanais
                (chat_id, semana, estado, categoria, termo) VALUES (?, ?, ?, ?, ?)""",
                (chat_id, semana.isoformat(), estado, categoria, termo),
            )

    def ultimos_envios_semanais(self, chat_id: int) -> dict[str, tuple[date, str]]:
        """Por Categoria, a semana e o termo da última Busca do Envio semanal."""
        ultimos: dict[str, tuple[date, str]] = {}
        for categoria, semana, termo in self._conexao.execute(
            """SELECT categoria, semana, termo FROM envios_semanais
            WHERE chat_id = ? AND termo IS NOT NULL ORDER BY semana""",
            (chat_id,),
        ):
            ultimos[categoria] = (date.fromisoformat(semana), termo)
        return ultimos

    def ja_sugeridos(self, chat_id: int) -> JaSugeridos:
        """Os goodsIds e os produtos de todos os Moodboards de Sugestões já guardados para ela."""
        linhas = self._conexao.execute(
            """SELECT s.goods_id, s.relacao FROM sugestoes_do_moodboard s
            JOIN moodboards m ON m.id = s.moodboard_id WHERE m.chat_id = ?""",
            (chat_id,),
        ).fetchall()
        return JaSugeridos(
            goods_ids=frozenset(goods_id for goods_id, _ in linhas),
            relacoes=frozenset(relacao for _, relacao in linhas if relacao is not None),
        )
