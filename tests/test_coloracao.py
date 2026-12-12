"""Coloração pessoal pela selfie: quiz, análise, Cartela em imagem e Perfil global."""

import io
from pathlib import Path
from typing import Any

import pytest
from conftest import (
    CHAT_ESTRANHO,
    CHAT_LIBERADO,
    OUTRO_CHAT_LIBERADO,
    CanalFalso,
    ModeloFalso,
    VitrineDaFixture,
    chamar,
    novo_stylist,
)
from PIL import Image, ImageFont

from stylist_bot import cartela, coloracao
from stylist_bot.cartela import Cor, desenhar
from stylist_bot.imagem import Imagem
from stylist_bot.stylist import ModeloIndisponivel, Stylist


def cores_na_imagem(dados: bytes) -> dict[tuple[int, int, int], int]:
    imagem = Image.open(io.BytesIO(dados)).convert("RGB")
    return {cor: quantas for quantas, cor in imagem.getcolors(maxcolors=1 << 24) or []}


def rgb(hexa: str) -> tuple[int, int, int]:
    return int(hexa[1:3], 16), int(hexa[3:5], 16), int(hexa[5:7], 16)


CORES = [
    Cor("terracota", "#C65D3B"),
    Cor("mostarda", "#D4A017"),
    Cor("verde-oliva", "#6B7F3A"),
    Cor("caramelo", "#AF6E4D"),
    Cor("ferrugem", "#B7410E"),
    Cor("creme", "#F3E5AB"),
    Cor("petróleo", "#1F5F6B"),
    Cor("vinho", "#722F37"),
]
EVITAR = [Cor("rosa neon", "#FF3EA5"), Cor("azul royal", "#2B4FD8")]


def test_cartela_em_imagem_mostra_cada_cor_e_cada_cor_a_evitar() -> None:
    cartela = desenhar("Outono suave", CORES, EVITAR)

    assert cartela.media_type == "image/png"
    contagem = cores_na_imagem(cartela.dados)
    for cor in CORES:
        # Uma amostra de verdade, não um pixel perdido de texto.
        assert contagem.get(rgb(cor.hexa), 0) > 2000, cor.nome
    for cor in EVITAR:
        assert contagem.get(rgb(cor.hexa), 0) > 500, cor.nome


def test_cartela_com_12_cores_cabe_inteira() -> None:
    doze = [
        *CORES,
        Cor("a", "#101010"),
        Cor("b", "#202020"),
        Cor("c", "#303030"),
        Cor("d", "#404040"),
    ]

    contagem = cores_na_imagem(desenhar("Outono suave", doze, EVITAR).dados)

    for cor in doze:
        assert contagem.get(rgb(cor.hexa), 0) > 2000, cor.nome


@pytest.mark.parametrize("cor", [Cor("branco", "#FFFFFF"), Cor("preto puro", "#000000")])
def test_o_x_da_cor_a_evitar_aparece_em_cor_clara_e_escura(cor: Cor) -> None:
    imagem = Image.open(io.BytesIO(desenhar("Outono suave", CORES, [cor]).dados)).convert("RGB")
    alvo = rgb(cor.hexa)
    # A amostra é o retângulo dos pixels exatamente da cor; o X fica dentro dela.
    amostra = [
        (x, y)
        for x in range(imagem.width)
        for y in range(imagem.height)
        if imagem.getpixel((x, y)) == alvo
    ]
    x0, x1 = min(x for x, _ in amostra), max(x for x, _ in amostra)
    y0, y1 = min(y for _, y in amostra), max(y for _, y in amostra)

    def distancia(pixel: Any) -> int:
        return sum(abs(a - b) for a, b in zip(pixel, alvo, strict=True))

    contraste = [
        (x, y)
        for x in range(x0, x1 + 1)
        for y in range(y0, y1 + 1)
        if distancia(imagem.getpixel((x, y))) > 300
    ]
    assert len(contraste) > 50, cor.nome


def fonte_com_acento_instalada() -> bool:
    try:
        ImageFont.truetype(cartela.FONTE_COM_ACENTO, 10)
    except OSError:
        return False
    return True


FORA_DA_FONTE = "\U0010fffd"
"""Um caractere que nenhuma fonte desenha: vira o quadradinho de letra que falta."""


@pytest.mark.skipif(not fonte_com_acento_instalada(), reason="sem fonts-dejavu-core no sistema")
def test_cartela_desenha_o_acento_com_a_fonte_do_sistema() -> None:
    com_acento = desenhar("Verão claro", CORES, EVITAR).dados

    # Nem tirou o acento, nem desenhou o "ã" como quadradinho.
    assert com_acento != desenhar("Verao claro", CORES, EVITAR).dados
    assert com_acento != desenhar(f"Ver{FORA_DA_FONTE}o claro", CORES, EVITAR).dados


def test_sem_a_fonte_com_acento_a_cartela_ainda_sai(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cartela, "FONTE_COM_ACENTO", "fonte-que-nao-existe.ttf")

    contagem = cores_na_imagem(desenhar("Verão claro", CORES, EVITAR).dados)

    assert all(contagem.get(rgb(c.hexa), 0) > 2000 for c in CORES)


def responder_o_quiz(stylist: Stylist) -> None:
    """Responde as perguntas com a primeira opção de cada uma."""
    pergunta = stylist.iniciar_coloracao(CHAT_LIBERADO)
    while isinstance(pergunta, coloracao.Pergunta):
        pergunta = stylist.responder_quiz(CHAT_LIBERADO, pergunta.chave, pergunta.opcoes[0][0])


def envelhecer_coloracao(stylist: Stylist, minutos: int) -> None:
    stylist.banco._conexao.execute(
        "UPDATE coloracoes_em_andamento SET atualizada_em = datetime('now', ?)",
        (f"-{minutos} minutes",),
    )


def test_quiz_faz_as_cinco_perguntas_em_ordem_e_depois_pede_a_selfie(stylist: Stylist) -> None:
    pergunta = stylist.iniciar_coloracao(CHAT_LIBERADO)
    vistas = []
    while isinstance(pergunta, coloracao.Pergunta):
        assert not stylist.esperando_selfie(CHAT_LIBERADO)
        vistas.append(pergunta.chave)
        pergunta = stylist.responder_quiz(CHAT_LIBERADO, pergunta.chave, pergunta.opcoes[-1][0])

    assert vistas == ["veias", "metal", "sol", "olhos", "cabelo"]
    assert pergunta == coloracao.PEDIR_SELFIE
    assert stylist.esperando_selfie(CHAT_LIBERADO)


def test_quiz_abandonado_expira_em_30_minutos(stylist: Stylist) -> None:
    responder_o_quiz(stylist)
    envelhecer_coloracao(stylist, coloracao.MINUTOS_DA_COLORACAO - 1)
    assert stylist.esperando_selfie(CHAT_LIBERADO)

    envelhecer_coloracao(stylist, coloracao.MINUTOS_DA_COLORACAO + 1)

    assert not stylist.esperando_selfie(CHAT_LIBERADO)
    assert stylist.responder_quiz(CHAT_LIBERADO, "veias", "azuladas") == coloracao.QUIZ_EXPIRADO
    # As respostas de um quiz abandonado não ficam no banco.
    linhas = stylist.banco._conexao.execute("SELECT COUNT(*) FROM coloracoes_em_andamento")
    assert linhas.fetchone()[0] == 0


def test_botao_de_um_quiz_antigo_nao_vale_depois_de_recomecar(stylist: Stylist) -> None:
    primeira = stylist.iniciar_coloracao(CHAT_LIBERADO)
    assert isinstance(primeira, coloracao.Pergunta)
    segunda = stylist.responder_quiz(CHAT_LIBERADO, "veias", "azuladas")
    assert isinstance(segunda, coloracao.Pergunta)

    stylist.iniciar_coloracao(CHAT_LIBERADO)

    # O botão da pergunta 2 do quiz anterior: a vez agora é da pergunta 1.
    assert stylist.responder_quiz(CHAT_LIBERADO, segunda.chave, "dourado") == primeira


def test_opcao_que_nao_existe_repete_a_pergunta(stylist: Stylist) -> None:
    primeira = stylist.iniciar_coloracao(CHAT_LIBERADO)

    assert stylist.responder_quiz(CHAT_LIBERADO, "veias", "roxo-neon") == primeira


def test_chat_nao_liberado_nao_faz_coloracao(stylist: Stylist) -> None:
    assert stylist.iniciar_coloracao(CHAT_ESTRANHO) is None
    assert stylist.responder_quiz(CHAT_ESTRANHO, "veias", "azuladas") is None
    assert not stylist.esperando_selfie(CHAT_ESTRANHO)


SELFIE = Imagem("image/jpeg", b"\xff\xd8 selfie-da-usuaria-bytes-unicos-9f3a7c \xff\xd9")


def leitura(cores: list[Cor] = CORES, evitar: list[Cor] = EVITAR, **extra: Any) -> dict[str, Any]:
    return {
        "estacao": "Outono suave",
        "por_que": "Seu tom quente e suave fica lindo com cores de terra.",
        "cores": [{"nome": c.nome, "hex": c.hexa} for c in cores],
        "evitar": [{"nome": c.nome, "hex": c.hexa} for c in evitar],
        **extra,
    }


async def test_selfie_e_quiz_viram_estacao_cartela_cores_a_evitar_e_aviso(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    responder_o_quiz(stylist)
    modelo.coloracoes = [leitura()]

    resultado = await stylist.analisar_selfie(CHAT_LIBERADO, SELFIE)

    assert isinstance(resultado, coloracao.Coloracao)
    [chamada] = modelo.chamadas_com_imagens
    assert chamada.prints == [SELFIE]
    # As respostas do quiz vão junto, nos rótulos que ela viu.
    assert "Azuladas ou roxas" in chamada.pedido and "Loiro" in chamada.pedido
    assert "só de cores" in chamada.system
    texto = resultado.texto
    assert "Outono suave" in texto
    assert "Seu tom quente e suave fica lindo com cores de terra." in texto
    assert "terracota" in texto and "vinho" in texto
    assert "rosa neon" in texto and "azul royal" in texto
    assert coloracao.AVISO_DE_BRINCADEIRA in texto
    contagem = cores_na_imagem(resultado.cartela.dados)
    assert all(contagem.get(rgb(c.hexa), 0) > 2000 for c in CORES)
    assert not stylist.esperando_selfie(CHAT_LIBERADO)


async def test_cartela_entra_no_perfil_global_como_texto_curto(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    responder_o_quiz(stylist)
    modelo.coloracoes = [leitura()]

    await stylist.analisar_selfie(CHAT_LIBERADO, SELFIE)

    assert stylist.banco.perfil_global(CHAT_LIBERADO) == {
        "cartela": "Outono suave: terracota, mostarda, verde-oliva, caramelo, ferrugem, creme, "
        "petróleo, vinho; brilham menos perto do rosto: rosa neon, azul royal"
    }


def arquivos_do_banco(caminho_banco: Path) -> list[Path]:
    return [p for p in caminho_banco.parent.iterdir() if p.name.startswith(caminho_banco.name)]


async def test_cor_a_evitar_sem_hex_valido_fica_no_texto_e_no_perfil_sem_amostra(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    responder_o_quiz(stylist)
    evitar = [Cor("preto puro", "preto"), Cor("rosa neon", "#FF3EA5")]
    modelo.coloracoes = [leitura(evitar=evitar)]

    resultado = await stylist.analisar_selfie(CHAT_LIBERADO, SELFIE)

    assert isinstance(resultado, coloracao.Coloracao)
    assert "Brilham menos perto do rosto: preto puro, rosa neon." in resultado.texto
    assert stylist.banco.perfil_global(CHAT_LIBERADO)["cartela"].endswith(
        "brilham menos perto do rosto: preto puro, rosa neon"
    )
    assert cores_na_imagem(resultado.cartela.dados).get(rgb("#FF3EA5"), 0) > 500


def test_pedido_da_selfie_nao_promete_apagar_e_diz_quanto_tempo_vale() -> None:
    assert "apag" not in coloracao.PEDIR_SELFIE
    assert "não guardo a foto" in coloracao.PEDIR_SELFIE
    assert f"{coloracao.MINUTOS_DA_COLORACAO} min" in coloracao.PEDIR_SELFIE


async def test_selfie_nao_fica_guardada_depois_da_analise(
    stylist: Stylist, modelo: ModeloFalso, caminho_banco: Path
) -> None:
    responder_o_quiz(stylist)
    modelo.coloracoes = [leitura()]

    await stylist.analisar_selfie(CHAT_LIBERADO, SELFIE)
    stylist.banco._conexao.commit()

    arquivos = arquivos_do_banco(caminho_banco)
    assert arquivos
    for arquivo in arquivos:
        assert SELFIE.dados not in arquivo.read_bytes(), arquivo.name
    # Na conversa fica só o resultado, em texto.
    papeis = [papel for papel, _ in stylist.banco.ultimas_mensagens(CHAT_LIBERADO, 10)]
    assert papeis == ["user", "assistant"]


async def test_leitura_sem_8_cores_validas_pede_outra_selfie_sem_gravar_nada(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    responder_o_quiz(stylist)
    poucas = [*CORES[:6], Cor("sem hex", "terracota"), Cor("curto", "#FFF")]
    modelo.coloracoes = [leitura(cores=poucas)]

    resultado = await stylist.analisar_selfie(CHAT_LIBERADO, SELFIE)

    assert resultado == coloracao.SELFIE_NAO_DEU
    assert stylist.banco.perfil_global(CHAT_LIBERADO) == {}
    # O quiz continua: ela só manda outra selfie.
    assert stylist.esperando_selfie(CHAT_LIBERADO)


async def test_mais_de_12_cores_fica_com_as_12_primeiras(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    responder_o_quiz(stylist)
    quinze = [Cor(f"cor {n}", f"#{n:02X}{n:02X}{n:02X}") for n in range(10, 25)]
    modelo.coloracoes = [leitura(cores=quinze)]

    resultado = await stylist.analisar_selfie(CHAT_LIBERADO, SELFIE)

    assert isinstance(resultado, coloracao.Coloracao)
    assert "cor 21" in resultado.texto and "cor 22" not in resultado.texto


async def test_modelo_fora_do_ar_deixa_o_quiz_aberto(stylist: Stylist, modelo: ModeloFalso) -> None:
    responder_o_quiz(stylist)
    modelo.coloracoes = [ModeloIndisponivel("fora")]

    with pytest.raises(ModeloIndisponivel):
        await stylist.analisar_selfie(CHAT_LIBERADO, SELFIE)

    assert stylist.esperando_selfie(CHAT_LIBERADO)


async def test_selfie_sem_quiz_aberto_nao_chama_o_modelo(
    stylist: Stylist, modelo: ModeloFalso
) -> None:
    assert await stylist.analisar_selfie(CHAT_LIBERADO, SELFIE) == coloracao.QUIZ_EXPIRADO
    assert await stylist.analisar_selfie(CHAT_ESTRANHO, SELFIE) is None
    assert modelo.chamadas_com_imagens == []


BUSCA = {
    "categoria": "casamento de dia",
    "tipo_de_peca": "vestido",
    "pedido": "vestido pra casamento de dia",
    "termo_de_busca": "vestido midi",
}


async def test_cartela_chega_a_escolha_das_sugestoes_como_preferencia_leve_sem_excluir_pecas(
    caminho_banco: Path, modelo: ModeloFalso
) -> None:
    stylist = novo_stylist(caminho_banco, modelo, vitrine=VitrineDaFixture())
    responder_o_quiz(stylist)
    modelo.coloracoes = [leitura()]
    await stylist.analisar_selfie(CHAT_LIBERADO, SELFIE)
    modelo.turnos = [
        chamar("buscar_sugestoes", **BUSCA),
        chamar("buscar_sugestoes", **BUSCA),
    ]

    await stylist.responder(CHAT_LIBERADO, "quero um vestido", CanalFalso())
    # A mesma Busca de quem não tem Cartela: a lista de candidatos tem que ser a mesma.
    await stylist.responder(OUTRO_CHAT_LIBERADO, "quero um vestido", CanalFalso())

    _, com_cartela, sem_cartela = modelo.chamadas_com_imagens
    assert "Outono suave: terracota" in com_cartela.system
    assert "Cartela é preferência leve" in com_cartela.system
    assert com_cartela.pedido == sem_cartela.pedido
    assert len(com_cartela.prints) == len(sem_cartela.prints)


async def test_conversa_sabe_mandar_para_a_coloracao(stylist: Stylist, modelo: ModeloFalso) -> None:
    await stylist.responder(CHAT_LIBERADO, "qual cor fica bem em mim?")

    assert "/coloracao" in modelo.chamadas[0].system
