"""Persistência em SQLite: Usuárias, Perfil e as mensagens da conversa."""

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Papel = Literal["user", "assistant"]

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
"""


@dataclass(frozen=True)
class PerfilNoPrompt:
    """O que o prompt base leva do Perfil (ADR 0003): o Perfil global e os nomes das Categorias."""

    perfil_global: dict[str, str]
    categorias: list[str]


class Banco:
    def __init__(self, caminho: Path) -> None:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self._conexao = sqlite3.connect(caminho)
        self._conexao.executescript(ESQUEMA)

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
