"""O núcleo do bot: decide se responde, monta o prompt e guarda a conversa."""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Protocol, TypedDict

from stylist_bot import (
    cartela,
    coloracao,
    envio_semanal,
    links,
    meus_gostos,
    perfil,
    raio_x,
    reacoes,
    recorte,
    sugestoes,
)
from stylist_bot.banco import Banco, MoodboardEnviado, Papel, Reacao
from stylist_bot.carrinho import Cotacao, Print
from stylist_bot.emoji import remover_emoji
from stylist_bot.ferramentas import (
    Caixa,
    Ferramenta,
    Passo,
    Resultado,
    ResultadoDeFerramenta,
    Turno,
)
from stylist_bot.imagem import Imagem
from stylist_bot.meus_gostos import Gosto
from stylist_bot.prompt import montar_system
from stylist_bot.sugestoes import Baixador, Canal, Vitrine, hoje_no_brasil

log = logging.getLogger(__name__)

JANELA_DA_CONVERSA = 20
"""Quantas mensagens recentes da conversa vão para o modelo."""

LIMITE_DE_FERRAMENTAS_POR_MENSAGEM = 5
"""Quantas chamadas de ferramenta o modelo pode fazer por mensagem da Usuária."""

RESPOSTA_VAZIA = "Me perdi aqui. Me fala de novo?"
"""Quando o modelo devolve texto vazio duas vezes: nunca se manda nem se guarda vazio."""

INSTRUCAO_RESPOSTA_VAZIA = (
    "Sua última resposta veio vazia. Responda a ela agora em texto, curto, com o que já tem."
)

LIMITE_ATINGIDO = "Limite de ferramentas desta mensagem atingido: responda a ela com o que já tem."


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
    async def conversar(
        self,
        system: str,
        mensagens: list[Mensagem],
        imagens: list[Imagem],
        ferramentas: list[Ferramenta],
        passos: list[Passo],
        pode_chamar: bool,
    ) -> Turno:
        """Uma volta da conversa. `imagens` vão junto da última mensagem da Usuária; `passos`
        são as voltas já feitas nesta mensagem. Com `pode_chamar` falso, o modelo só responde
        texto (as ferramentas seguem declaradas porque os passos as citam)."""
        ...

    async def responder(self, system: str, mensagens: list[Mensagem]) -> str:
        """Uma chamada simples, sem ferramentas."""
        ...

    async def reescrever_resumo(self, system: str, pedido: str) -> str:
        """Reescreve o Resumo da Categoria; levanta ModeloIndisponivel em recusa ou corte."""
        ...

    async def responder_em_json(
        self, system: str, pedido: str, prints: list[Print], esquema: dict[str, object]
    ) -> str:
        """Olha os prints e responde um JSON que segue o esquema."""
        ...

    async def responder_com_imagens(
        self,
        system: str,
        pedido: str,
        imagens: list[Imagem],
        esquema: dict[str, object],
        uso: str = "escolha",
    ) -> str:
        """Olha as imagens (Referências e miniaturas, ou a selfie) e responde um JSON no
        esquema. `uso` é o nome da chamada no log de custo."""
        ...


class Cambio(Protocol):
    async def dolar(self) -> Cotacao: ...


class Stylist:
    def __init__(
        self,
        liberados: set[int],
        banco: Banco,
        modelo: Modelo,
        persona: str,
        cambio: Cambio,
        vitrine: Vitrine | None = None,
        baixador: Baixador | None = None,
        hoje: Callable[[], date] = hoje_no_brasil,
        catalogo: links.Catalogo | None = None,
        seguidor: links.Seguidor | None = None,
    ) -> None:
        self.liberados = liberados
        self.banco = banco
        self.modelo = modelo
        self.persona = persona
        self.cambio = cambio
        self._travas: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.vitrine = vitrine
        """Sem vitrine (sem APIFY_TOKEN), o bot conversa mas não faz Busca."""
        self.baixador = baixador
        self.hoje = hoje
        self.catalogo = catalogo
        """Sem catálogo (sem APIFY_TOKEN), o bot não abre links da Shein."""
        self.seguidor = seguidor
        """Segue os links curtos do app até o id do produto; sem ele, só links com o id."""

    def liberado(self, chat_id: int) -> bool:
        """Só chats liberados são Usuárias."""
        return chat_id in self.liberados

    async def start(self, chat_id: int) -> str | None:
        if not self.liberado(chat_id):
            return None
        return await self._conversar(chat_id, "/start", instrucao=INSTRUCAO_START)

    def guardar_print(self, chat_id: int, print_: Print) -> int | None:
        """Junta um print do carrinho até o Raio-X; devolve quantos já chegaram."""
        if not self.liberado(chat_id):
            return None
        return self.banco.guardar_print(chat_id, print_)

    async def fazer_raio_x(self, chat_id: int) -> list[str] | None:
        """Raio-X do carrinho com todos os prints que chegaram desde o último. Devolve as
        mensagens a mandar, em ordem: o Raio-X e, se houver, a Leitura de estilo."""
        if not self.liberado(chat_id):
            return None
        # A trava cobre também a leitura dos prints e a reescrita dos Resumos: um segundo
        # toque em Analisar espera este Raio-X e não acha mais os prints que ela já leu.
        async with self._travas[chat_id]:
            pendentes = self.banco.prints_pendentes(chat_id)
            if not pendentes:
                return [raio_x.SEM_PRINTS]
            mensagens = await self._raio_x(chat_id, [p for _, p in pendentes])
            self.banco.descartar_prints(chat_id, [id_ for id_, _ in pendentes])
            return mensagens

    async def _raio_x(self, chat_id: int, prints: list[Print]) -> list[str]:
        perfil_no_prompt = self.banco.perfil_no_prompt(chat_id)
        bruta = await self.modelo.responder_em_json(
            montar_system(self.persona, perfil_no_prompt), raio_x.PEDIDO, prints, raio_x.ESQUEMA
        )
        try:
            leitura = raio_x.ler(bruta)
        except raio_x.LeituraInvalida as erro:
            raise ModeloIndisponivel("leitura do carrinho fora do esquema") from erro
        aliquota = raio_x.aliquota_icms(perfil_no_prompt.perfil_global.get("estado"))
        mensagens = [remover_emoji(raio_x.escrever(leitura, await self.cambio.dolar(), aliquota))]
        if leitura.itens:
            mensagens += await self._depois_do_raio_x(chat_id, leitura, prints)
        # Entra na conversa, para ela poder perguntar sobre o Raio-X (e responder a pergunta de
        # Categoria) depois. Numa mensagem só, para a conversa não ter duas seguidas da stylist.
        self.banco.guardar_mensagem(
            chat_id, "user", f"[Mandou {len(prints)} print(s) do carrinho e pediu o Raio-X]"
        )
        self.banco.guardar_mensagem(chat_id, "assistant", "\n\n".join(mensagens))
        return mensagens

    async def _depois_do_raio_x(
        self, chat_id: int, leitura: raio_x.Leitura, prints: list[Print]
    ) -> list[str]:
        """Grava no Perfil os itens que ficaram, com o recorte da foto de cada um, e escreve a
        segunda mensagem: a Leitura de estilo, só no primeiro Raio-X dela, e as linhas do que
        foi gravado de fato."""
        no_perfil = perfil.CarrinhoNoPerfil()
        try:
            mantidos = leitura.mantidos()
            recortes = {i.numero: r for i in mantidos if (r := recorte.recortar(prints, i.foto))}
            no_perfil = await perfil.alimentar_com_o_carrinho(
                self.banco, self.modelo, chat_id, mantidos, recortes
            )
        except Exception:
            # O Raio-X já está pronto: sai sem as linhas do que seria gravado.
            log.exception("O carrinho não alimentou o Perfil")
        primeira = bool(leitura.leitura_de_estilo) and not self.banco.leitura_inicial_enviada(
            chat_id
        )
        texto = raio_x.escrever_leitura_de_estilo(
            no_perfil, leitura.leitura_de_estilo if primeira else ""
        )
        if primeira:
            self.banco.marcar_leitura_inicial_enviada(chat_id)
        return [remover_emoji(texto)] if texto else []

    def _janela_da_conversa(self, chat_id: int) -> list[Mensagem]:
        janela: list[Mensagem] = [
            {"role": papel, "content": conteudo}
            for papel, conteudo in self.banco.ultimas_mensagens(chat_id, JANELA_DA_CONVERSA)
            # A API recusa mensagem vazia no meio da conversa.
            if conteudo.strip()
        ]
        # A API exige que a conversa abra com a Usuária.
        while janela and janela[0]["role"] != "user":
            janela.pop(0)
        return janela

    async def responder(
        self,
        chat_id: int,
        texto: str,
        canal: Canal | None = None,
        respondendo_a: int | None = None,
    ) -> str | None:
        """`respondendo_a` é a mensagem do chat a que ela respondeu: se for de um Moodboard, as
        Reações em texto valem para ele em vez do último."""
        if not self.liberado(chat_id):
            return None
        return await self._conversar(chat_id, texto, canal=canal, respondendo_a=respondendo_a)

    async def reagir(
        self,
        chat_id: int,
        moodboard_id: int,
        numero: int,
        reacao: Reacao,
        confirmar: Callable[[reacoes.Toque], Awaitable[None]] | None = None,
    ) -> reacoes.Toque | None:
        """Toque num botão de Reação do Moodboard: vira Sinal forte direto, sem a conversa.

        `confirmar` é chamado assim que o Sinal está gravado, antes da reescrita do Resumo
        (uma volta do Claude), para o toque não ficar esperando por ela. Devolve None se o
        Moodboard não é desta Usuária."""
        if not self.liberado(chat_id):
            return None
        # Pega a trava do chat: a reescrita do Resumo não pode cruzar com a de uma conversa ou
        # Raio-X em andamento. Só a casca do Telegram chama isto, nunca algo já dentro da trava.
        async with self._travas[chat_id]:
            moodboard = self.banco.moodboard(chat_id, moodboard_id)
            if moodboard is None:
                return None
            try:
                registrada = reacoes.gravar(self.banco, chat_id, moodboard, numero, reacao)
            except reacoes.SugestaoInexistente:
                return reacoes.Toque(
                    reacoes.PECA_FORA_DO_MOODBOARD, [s.reacao for s in moodboard.sugestoes]
                )
            if registrada.nova:
                # Entra na conversa, para o modelo saber do toque nas mensagens seguintes.
                palavra = "amei" if reacao == "amei" else "não curti"
                self.banco.guardar_mensagem(
                    chat_id,
                    "user",
                    f"[Tocou em {palavra} na Sugestão {numero} do Moodboard de "
                    f"{moodboard.categoria}]",
                )
            atualizado = self.banco.moodboard(chat_id, moodboard_id)
            assert atualizado is not None
            anotado = "Anotado" if registrada.nova else "Já estava anotado"
            toque = reacoes.Toque(
                f"{anotado}: {reacoes.COMO_SE_DIZ[reacao]} a {numero}",
                [s.reacao for s in atualizado.sugestoes],
            )
            if confirmar is not None:
                await confirmar(toque)
            if registrada.nova:
                await perfil.reescrever_resumo(
                    self.banco, self.modelo, chat_id, moodboard.categoria
                )
        return toque

    async def envio_semanal_de_todas(self, canal_de: Callable[[int], Canal], semana: date) -> None:
        """O Envio semanal de cada Usuária, uma de cada vez (uma execução do Apify por vez). O
        erro de uma não impede as outras."""
        for chat_id in sorted(self.liberados):
            try:
                estado = await self.envio_semanal(chat_id, canal_de(chat_id), semana)
                log.info("Envio semanal %s para o chat %s: %s", semana, chat_id, estado)
            except Exception:
                log.exception("Envio semanal %s falhou para o chat %s", semana, chat_id)

    async def envio_semanal(self, chat_id: int, canal: Canal, semana: date) -> str | None:
        """O Envio semanal da sexta `semana` para esta Usuária; devolve o estado gravado, ou None
        se ela não é Usuária ou o bot está sem vitrine."""
        if not self.liberado(chat_id) or self.vitrine is None or self.baixador is None:
            return None
        # Pega a trava do chat: espera a conversa, o Raio-X ou a Reação em andamento, e o que ela
        # mandar agora espera o envio. Só o agendador chama isto, nunca algo já dentro da trava.
        async with self._travas[chat_id]:
            system = montar_system(self.persona, self.banco.perfil_no_prompt(chat_id))
            return await envio_semanal.enviar(
                self.banco,
                self.modelo,
                self.vitrine,
                self.baixador,
                canal,
                chat_id,
                system,
                semana,
                self.hoje,
            )

    def meus_gostos(self, chat_id: int) -> list[meus_gostos.Gosto] | None:
        """O /meusgostos: só lê o banco, sem a trava (ver `meus_gostos`)."""
        if not self.liberado(chat_id):
            return None
        return meus_gostos.montar(self.banco, chat_id)

    def apagar_recorte(self, chat_id: int, referencia_id: int) -> Gosto | None:
        """Toque em "apagar N" no /meusgostos: tira a Referência de recorte do carrinho e
        devolve a Categoria como ficou; None se não era um recorte dela. Sem await nem Claude
        (o Resumo vem dos Sinais, que ficam): não precisa da trava do chat."""
        if not self.liberado(chat_id):
            return None
        return meus_gostos.apagar_recorte(self.banco, chat_id, referencia_id)

    def iniciar_coloracao(self, chat_id: int) -> coloracao.Pergunta | None:
        """/coloracao: abre o quiz do zero e devolve a primeira pergunta."""
        if not self.liberado(chat_id):
            return None
        self.banco.iniciar_coloracao(chat_id)
        return coloracao.PERGUNTAS[0]

    def responder_quiz(
        self, chat_id: int, chave: str, codigo: str
    ) -> coloracao.Pergunta | str | None:
        """Toque num botão do quiz: devolve a próxima pergunta ou, no fim, o pedido da selfie.

        Botão de outra pergunta (um quiz antigo) ou opção que não existe repete a da vez. Sem
        await nem Claude: não precisa da trava do chat."""
        if not self.liberado(chat_id):
            return None
        respostas = self.banco.coloracao_em_andamento(chat_id, coloracao.MINUTOS_DA_COLORACAO)
        if respostas is None:
            return coloracao.QUIZ_EXPIRADO
        da_vez = coloracao.proxima_pergunta(respostas)
        if da_vez is None:
            return coloracao.PEDIR_SELFIE
        if chave != da_vez.chave or not coloracao.opcao_valida(da_vez, codigo):
            return da_vez
        respostas[chave] = codigo
        self.banco.guardar_resposta_do_quiz(chat_id, respostas)
        return coloracao.proxima_pergunta(respostas) or coloracao.PEDIR_SELFIE

    def esperando_selfie(self, chat_id: int) -> bool:
        """O quiz está completo e aberto: a próxima foto dela é a selfie."""
        if not self.liberado(chat_id):
            return False
        respostas = self.banco.coloracao_em_andamento(chat_id, coloracao.MINUTOS_DA_COLORACAO)
        return respostas is not None and coloracao.proxima_pergunta(respostas) is None

    def quiz_pela_metade(self, chat_id: int) -> coloracao.Pergunta | None:
        """A pergunta da vez, se o quiz está aberto e ainda falta responder."""
        if not self.liberado(chat_id):
            return None
        respostas = self.banco.coloracao_em_andamento(chat_id, coloracao.MINUTOS_DA_COLORACAO)
        return None if respostas is None else coloracao.proxima_pergunta(respostas)

    async def analisar_selfie(
        self, chat_id: int, selfie: Imagem
    ) -> coloracao.Coloracao | str | None:
        """A selfie, com o quiz já respondido, vira estação, Cartela e cores a evitar.

        A selfie só existe nesta chamada: não vai para o banco, nem para a conversa, nem para o
        log. Fica o resultado, em texto, no Perfil global e na conversa."""
        if not self.liberado(chat_id):
            return None
        # A trava cobre a chamada do Claude e as escritas no Perfil global e na conversa. Só a
        # casca do Telegram chama isto, nunca algo já dentro da trava.
        async with self._travas[chat_id]:
            respostas = self.banco.coloracao_em_andamento(chat_id, coloracao.MINUTOS_DA_COLORACAO)
            if respostas is None or coloracao.proxima_pergunta(respostas) is not None:
                return coloracao.QUIZ_EXPIRADO
            system = montar_system(self.persona, self.banco.perfil_no_prompt(chat_id))
            bruta = await self.modelo.responder_com_imagens(
                f"{system}\n\n{coloracao.INSTRUCAO}",
                coloracao.pedido(respostas),
                [selfie],
                coloracao.ESQUEMA,
                uso="coloracao",
            )
            leitura = coloracao.ler(bruta)
            if leitura is None:
                return coloracao.SELFIE_NAO_DEU
            texto = remover_emoji(coloracao.escrever(leitura))
            self.banco.definir_no_perfil_global(chat_id, "cartela", coloracao.no_perfil(leitura))
            self.banco.encerrar_coloracao(chat_id)
            self.banco.guardar_mensagem(chat_id, "user", "[Mandou a selfie para a coloração]")
            self.banco.guardar_mensagem(chat_id, "assistant", texto)
            return coloracao.Coloracao(
                texto, cartela.desenhar(leitura.estacao, leitura.cores, leitura.evitar)
            )

    def guardar_foto(self, chat_id: int, envio: str, imagem: Imagem) -> None:
        """Guarda uma foto que veio para a conversa (não para o Raio-X). `envio` junta as fotos
        de um mesmo álbum, para uma Referência poder levar todas."""
        if self.liberado(chat_id):
            self.banco.guardar_imagem_da_conversa(chat_id, envio, imagem)

    async def responder_com_fotos(
        self, chat_id: int, legenda: str, envio: str, canal: Canal | None = None
    ) -> str | None:
        """Responde a legenda de um envio de fotos já guardadas com guardar_foto."""
        if not self.liberado(chat_id):
            return None
        imagens = self.banco.imagens_do_envio(chat_id, envio)
        texto = f"[Mandou {len(imagens)} foto(s)] {legenda}"
        return await self._conversar(chat_id, texto, imagens=imagens, canal=canal)

    def _montar_caixa(
        self,
        chat_id: int,
        imagens: list[Imagem],
        system: str,
        canal: Canal | None,
        respondido: MoodboardEnviado | None,
    ) -> Caixa:
        """Uma Caixa por mensagem: cada executor captura o contexto desta mensagem."""
        caixa = Caixa()
        abrir_link = (
            links.abridor(
                self.banco, self.catalogo, self.baixador, chat_id, self.hoje, self.seguidor
            )
            if self.catalogo is not None and self.baixador is not None
            else None
        )
        perfil.registrar_ferramentas(caixa, self.banco, self.modelo, chat_id, imagens, abrir_link)
        meus_gostos.registrar_ferramenta(caixa, self.banco, chat_id)
        # A Reação em texto só faz sentido com um Moodboard que ela já viu: o que respondeu ou
        # um já enviado. Um Moodboard da Busca desta mesma mensagem ela ainda não viu.
        if respondido is not None or self.banco.tem_moodboard_enviado(chat_id):
            reacoes.registrar_ferramenta(
                caixa,
                self.banco,
                self.modelo,
                chat_id,
                lambda: respondido or self.banco.ultimo_moodboard(chat_id),
            )
        # A Busca precisa do canal para avisar que está garimpando e mandar o Moodboard.
        if self.vitrine is not None and self.baixador is not None and canal is not None:
            sugestoes.registrar_ferramenta(
                caixa,
                self.banco,
                self.modelo,
                self.vitrine,
                self.baixador,
                canal,
                chat_id,
                system,
                self.hoje,
            )
        return caixa

    async def _conversar(
        self,
        chat_id: int,
        texto: str,
        instrucao: str | None = None,
        imagens: list[Imagem] | None = None,
        canal: Canal | None = None,
        respondendo_a: int | None = None,
    ) -> str:
        """Uma mensagem da Usuária de cada vez por chat: o álbum que responde depois de esperar
        as fotos e uma mensagem nova não se cruzam, nem duas buscas ao mesmo tempo."""
        async with self._travas[chat_id]:
            return await self._conversar_na_vez(
                chat_id, texto, instrucao, imagens or [], canal, respondendo_a
            )

    async def _conversar_na_vez(
        self,
        chat_id: int,
        texto: str,
        instrucao: str | None,
        imagens: list[Imagem],
        canal: Canal | None,
        respondendo_a: int | None = None,
    ) -> str:
        respondido = (
            None
            if respondendo_a is None
            else self.banco.moodboard_da_mensagem(chat_id, respondendo_a)
        )
        if respondido is not None:
            # O Moodboard antigo pode ter saído da janela da conversa: vai junto com a mensagem.
            texto = f"{reacoes.cabecalho_da_resposta(respondido)}\n{texto}"
        self.banco.guardar_mensagem(chat_id, "user", texto)
        system = montar_system(self.persona, self.banco.perfil_no_prompt(chat_id))
        if instrucao is not None:
            system = f"{system}\n\n{instrucao}"
        caixa = self._montar_caixa(chat_id, imagens, system, canal, respondido)
        mensagens = self._janela_da_conversa(chat_id)
        passos: list[Passo] = []
        chamadas_feitas = 0
        teimosias = 0
        while True:
            pode_chamar = chamadas_feitas < LIMITE_DE_FERRAMENTAS_POR_MENSAGEM
            turno = await self.modelo.conversar(
                system, mensagens, imagens, caixa.declaracoes(), list(passos), pode_chamar
            )
            if not turno.chamadas:
                break
            resultados: list[ResultadoDeFerramenta] = []
            for chamada in turno.chamadas:
                if chamadas_feitas >= LIMITE_DE_FERRAMENTAS_POR_MENSAGEM:
                    resultados.append(
                        ResultadoDeFerramenta(chamada.id, Resultado(LIMITE_ATINGIDO, erro=True))
                    )
                    continue
                chamadas_feitas += 1
                resultados.append(await caixa.executar(chamada))
            passos.append(Passo(turno, resultados))
            if not pode_chamar:
                # Chamou sem poder: recebe o aviso de limite e tem mais uma volta para responder.
                teimosias += 1
                if teimosias > 1:
                    break
        resposta = remover_emoji(turno.texto)
        if not resposta.strip():
            # Acontece às vezes depois de resultados de ferramenta: uma nova tentativa só de texto.
            turno = await self.modelo.conversar(
                f"{system}\n\n{INSTRUCAO_RESPOSTA_VAZIA}",
                mensagens,
                imagens,
                caixa.declaracoes(),
                list(passos),
                False,
            )
            resposta = remover_emoji(turno.texto)
        if not resposta.strip():
            resposta = RESPOSTA_VAZIA
        self.banco.guardar_mensagem(chat_id, "assistant", resposta)
        return resposta
