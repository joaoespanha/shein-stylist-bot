"""O bot não usa emoji: se expressa com Figurinhas (ver GLOSSARY)."""

import re

_EMOJI = re.compile(
    "["
    "\U0001f000-\U0001faff"  # emoticons, símbolos, pictogramas, bandeiras, tons de pele
    "⌀-⏿"  # relógios, ampulheta etc.
    "☀-➿"  # símbolos diversos e dingbats (✨ ❤ ✅)
    "⬀-⯿"  # estrelas e setas (⭐)
    "️‍"  # seletor de variação e o "cola" (ZWJ) dos emojis compostos
    "]+"
)
_ESPACOS = re.compile(r"[ \t]{2,}")


def remover_emoji(texto: str) -> str:
    sem_emoji = _EMOJI.sub("", texto)
    linhas = [_ESPACOS.sub(" ", linha).strip() for linha in sem_emoji.split("\n")]
    return "\n".join(linhas).strip()
