"""O núcleo do bot: decide se responde, monta o prompt e guarda a conversa."""

from typing import Protocol, TypedDict

from stylist_bot.banco import Banco, Papel
from stylist_bot.emoji import remover_emoji
from stylist_bot.prompt import montar_system

JANELA_DA_CONVERSA = 20
"""Quantas mensagens recentes da conversa vão para o modelo."""


INSTRUCAO_START = (
    "A Usuária acabou de abrir o bot com /start. Apresente-se em no máximo 3 linhas: "
    "quem você é, que você é um presente para ela, e peça os prints do carrinho da Shein "
    "para começar."
)


class Mensagem(TypedDict):
    role: Papel
    content: str


class ModeloIndisponivel(Exception):
    """O modelo não respondeu (erro de rede, limite, falha do provedor)."""


class Modelo(Protocol):
    async def responder(self, system: str, mensagens: list[Mensagem]) -> str: ...


class Stylist:
    def __init__(self, liberados: set[int], banco: Banco, modelo: Modelo, persona: str) -> None:
        self.liberados = liberados
        self.banco = banco
        self.modelo = modelo
        self.persona = persona

    def liberado(self, chat_id: int) -> bool:
        """Só chats liberados são Usuárias."""
        return chat_id in self.liberados

    async def start(self, chat_id: int) -> str | None:
        if not self.liberado(chat_id):
            return None
        return await self._conversar(chat_id, "/start", instrucao=INSTRUCAO_START)

    def _janela_da_conversa(self, chat_id: int) -> list[Mensagem]:
        janela: list[Mensagem] = [
            {"role": papel, "content": conteudo}
            for papel, conteudo in self.banco.ultimas_mensagens(chat_id, JANELA_DA_CONVERSA)
        ]
        # A API exige que a conversa abra com a Usuária.
        while janela and janela[0]["role"] != "user":
            janela.pop(0)
        return janela

    async def responder(self, chat_id: int, texto: str) -> str | None:
        if not self.liberado(chat_id):
            return None
        return await self._conversar(chat_id, texto)

    async def _conversar(self, chat_id: int, texto: str, instrucao: str | None = None) -> str:
        self.banco.guardar_mensagem(chat_id, "user", texto)
        system = montar_system(self.persona, self.banco.perfil_no_prompt(chat_id))
        if instrucao is not None:
            system = f"{system}\n\n{instrucao}"
        bruta = await self.modelo.responder(system, self._janela_da_conversa(chat_id))
        resposta = remover_emoji(bruta)
        self.banco.guardar_mensagem(chat_id, "assistant", resposta)
        return resposta
