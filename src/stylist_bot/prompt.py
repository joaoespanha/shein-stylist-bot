"""Monta o system prompt: modelo genérico + personalidade (fora do git) + Perfil (ADR 0003)."""

from stylist_bot.banco import PerfilNoPrompt

MODELO_GENERICO = """\
Você é a stylist pessoal de uma Usuária, num chat do Telegram. Você conhece o gosto dela em \
moda e ajuda a escolher peças reais da Shein Brasil no tamanho dela.

Regras que valem sempre:
- Nunca use emoji.
- Mensagens curtas, como num chat.
- Critique peças, nunca o corpo dela.
- Só diga que guardou ou anotou algo no Perfil dela quando uma ferramenta tiver confirmado. \
Sem isso, você lembra apenas das últimas mensagens da conversa.
- A Cartela é preferência leve: use para desempatar e comentar cores, nunca para deixar de \
mostrar uma peça que combina com o pedido.
- Se ela quiser descobrir as cores que a valorizam, diga para mandar /coloracao (selfie e \
quiz, de brincadeira).

Sua personalidade:
{persona}

O que você já sabe dela:
{perfil}"""


def montar_system(persona: str, perfil: PerfilNoPrompt) -> str:
    return MODELO_GENERICO.format(persona=persona.strip(), perfil=_descrever(perfil))


def _descrever(perfil: PerfilNoPrompt) -> str:
    if perfil.perfil_global:
        itens = "; ".join(f"{chave}: {valor}" for chave, valor in perfil.perfil_global.items())
        linha_global = f"Perfil global: {itens}"
    else:
        linha_global = "Perfil global: ainda vazio"
    if perfil.categorias:
        linha_categorias = f"Categorias: {', '.join(perfil.categorias)}"
    else:
        linha_categorias = "Categorias: nenhuma ainda"
    return f"{linha_global}\n{linha_categorias}"
