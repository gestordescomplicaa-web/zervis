"""A Central de Atendimento: o WhatsApp e o agente num processo próprio, sempre ligado (ADR 0031).

Roda como `python -m zervis.atendimento`, de preferência num serviço do usuário
(`zervis-atendimento`, subido pelo Zé). Reiniciar o Zé, inclusive para aplicar melhorias, não
derruba o atendimento: o WhatsApp continua conectado e o agente continua respondendo.

- **API local** (`127.0.0.1`, porta livre escrita em `<estado>/atendimento.json`), com o token de
  `<config>/atendimento.token` (0600) em todo pedido. É por ela que o Zé mostra o WhatsApp,
  conecta, desconecta, devolve conversas e lê os eventos.
- **Eventos** (passou para você, mensagem para os avisos de lead quente) ficam numa fila curta no
  SQLite, numerados; o Zé busca com espera longa (`/eventos?depois=N`). Quem passou para você
  também fica no banco, que a página mostra mesmo se o evento se perder.
- A versão (`versao()`) é a impressão digital do código do atendimento: o Zé reinicia a Central
  quando ela muda, para nunca atender com código velho depois de uma atualização.
"""

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import os
import secrets
import signal
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from zervis import lugares, usuario
from zervis.atendimento import agente, camera_fala, grupos, ligacao, projeto, whatsapp

log = logging.getLogger(__name__)

TOKEN = lugares.CONFIG / "atendimento.token"
ESTADO = lugares.ESTADO / "atendimento.json"
EVENTOS = 200
AQUECER_S = 60.0  # confere se a persona ou o cérebro mudaram (a reserva antiga não serve)
RESUMIR_S = 30.0  # o resumo da ligação; sem ele, o Zé avisa mesmo assim
TOCAR_S = 45.0  # quanto o telefone toca antes de o Zé desistir
RECADO_MAXIMO = 1000
ESPERA_EVENTOS_S = 25.0
CAMERA = camera_fala.ID  # a conversa pela câmera, nas ligações e na ponte (ADR 0088)
CORPO_MAXIMO = 64 * 1024
TEXTO_ENVIADO_MAXIMO = 2000  # uma resposta ditada; mais que isto não é resposta falada


def versao(pasta: Path = Path(__file__).parent) -> str:
    """Muda quando o código do atendimento muda (o Go tem a própria impressão, em whatsapp.py)."""
    h = hashlib.sha256()
    for arquivo in sorted(pasta.glob("*.py")):
        h.update(arquivo.name.encode() + b"\0" + arquivo.read_bytes())
    return h.hexdigest()[:16]


def garantir_token(arquivo: Path = TOKEN) -> str:
    """O segredo entre o Zé e a Central; criado uma vez, só o dono lê."""
    try:
        if texto := arquivo.read_text().strip():
            return texto
    except OSError:
        pass
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    novo = secrets.token_hex(32)
    temporario = arquivo.with_suffix(".next")
    temporario.touch(mode=0o600)
    temporario.write_text(novo)
    temporario.replace(arquivo)
    return novo


class Eventos:
    """Fila numerada; persistente na Central, isolada em memória nos testes da fila."""

    def __init__(self, tamanho: int = EVENTOS, registros: agente.Registros | None = None) -> None:
        self.registros = registros
        self.tamanho = tamanho
        self._fila: list[dict[str, Any]] = []
        self._ultimo = 0
        self._mudou = threading.Condition()

    def publicar(self, tipo: str, **dados: Any) -> None:
        with self._mudou:
            if self.registros is not None:
                self.registros.publicar_evento(tipo, dados, self.tamanho)
            else:
                self._ultimo += 1
                self._fila.append(
                    {"id": self._ultimo, "tipo": tipo, "quando": time.time(), **dados}
                )
                self._fila = self._fila[-self.tamanho :]
            self._mudou.notify_all()

    def _ler(self, visto: int) -> tuple[list[dict[str, Any]], int]:
        if self.registros is not None:
            return self.registros.eventos(visto)
        if visto > self._ultimo:
            visto = 0
        return [e for e in self._fila if e["id"] > visto], self._ultimo

    def depois(self, visto: int, espera: float = 0.0) -> tuple[list[dict[str, Any]], int]:
        fim = time.monotonic() + espera
        with self._mudou:
            while True:
                lista, ultimo = self._ler(visto)
                restante = fim - time.monotonic()
                if lista or restante <= 0:
                    return lista, ultimo
                self._mudou.wait(min(restante, 0.2))


class Central:
    def __init__(
        self,
        criar_motor: Callable[[], agente.Motor],
        wa: whatsapp.WhatsApp | None = None,
        atendente: agente.Atendente | None = None,
        motor_de_voz: Callable[[], Any] | None = None,
        chave_deepgram: Callable[[], str | None] | None = None,
    ) -> None:
        self.versao = versao()  # a do código com que esta Central subiu
        self.motor_de_voz = motor_de_voz or _motor_de_voz
        self.chave_deepgram = chave_deepgram or _chave_deepgram
        self.ligacoes: set[str] = set()  # as chamadas em andamento
        self.atendidas: dict[str, ligacao.Chamada] = {}  # as que o agente atende, pelo id
        self.na_camera: ligacao.Chamada | None = None  # a conversa pela câmera (ADR 0088)
        self.ler_camera: Callable[[], Any] = _camera
        self.token = ""  # o da API, que também abre a ponte de áudio (ADR 0066)
        self._ponte: Any = None  # o servidor da ponte, aberto na primeira transferência
        self.porta_da_ponte = 0
        # As ligações que o Zé faz, pelo id da chamada: (atendeu, terminou com o motivo).
        self.saindo: dict[str, tuple[asyncio.Event, asyncio.Future[str]]] = {}
        # Pré-aquecimento (como o `prewarm` do Ligatia): a saudação já sintetizada e um motor
        # iniciado esperando a próxima ligação; a ligação começa sem esperar nenhum dos dois.
        self.saudacao: tuple[str, bytes] | None = None  # (texto e voz, o som)
        self.reserva: tuple[Any, str] | None = None  # (motor aquecido, o que ele recebeu)
        # Conectar o WhatsApp ao Zé é a escolha de deixá-lo ler as conversas privadas (a caixa de
        # entrada, ADR 0054): a captura vale enquanto ele está conectado, com ou sem o agente.
        self.whatsapp = wa or whatsapp.WhatsApp(
            self._recebida, lambda: True, ao_chamar=self._chamada_chegou
        )
        if isinstance(self.whatsapp, whatsapp.WhatsApp):
            self.whatsapp.ao_estado = self._estado_da_chamada
        self.atendente = atendente or agente.Atendente(
            criar_motor, self.whatsapp.enviar, self._passou, perfil=projeto.perfil
        )
        self.eventos = Eventos(registros=self.atendente.registros)
        self.grupos = grupos.Grupos(
            criar_motor, lambda c, t, k, r="": self.whatsapp.enviar_ao_grupo(c, t, k, r),
            self.eventos.publicar, idle_motor_s=360.0, usar_switch_auto=True,
        )  # fmt: skip
        self._servidor: ThreadingHTTPServer | None = None

    # --- o que chega do WhatsApp e do agente -------------------------------------------------

    def _recebida(self, r: whatsapp.Recebida) -> None:
        """Para o arquivo do Zé (ADR 0054 e 0056), tudo, inclusive grupo; para o agente, só o
        texto da conversa privada. A conversa de um número autorizado é à parte: um pedido ao Zé
        (ADR 0102)."""
        if not r.grupo and self._com_o_ze(r):
            if r.de_mim:  # a resposta do Zé, nessa conversa, não vai a lugar nenhum
                return
            if r.midia == "audio":  # baixar e transcrever leva segundos: fora do receptor
                threading.Thread(
                    target=self._pedido_falado, args=(r,), name="central-audio", daemon=True
                ).start()
                return
            self._publicar_pedido(r, r.texto, r.midia)
            return
        comum: dict[str, Any] = {
            "chat": r.chat, "texto": r.texto, "midia": r.midia, "evento": r.id, "hora": r.quando,
        }  # fmt: skip
        if r.grupo:
            comum |= {"grupo": True, "grupo_nome": r.grupo_nome}
        if r.de_mim:  # a sua resposta: no arquivo, e encerra a pendência do lead (ADR 0053)
            nome = {"nome": r.agenda} if r.agenda and not r.grupo else {}
            self.eventos.publicar("respondida", **nome, **comum)
        else:
            self.eventos.publicar("mensagem", nome=r.nome, telefone=r.telefone, **comum)
        if r.grupo:
            grupos.receber_ou_transcrever(
                self.grupos,
                r,
                getattr(self.whatsapp, "baixar_audio", None),
                self.chave_deepgram,
                baixar_midia=getattr(self.whatsapp, "baixar_midia", None),
            )
        elif not r.midia:
            self.atendente.receber(r)

    def _publicar_pedido(self, r: whatsapp.Recebida, texto: str, midia: str, **extra: Any) -> None:
        self.eventos.publicar(
            "pedido", chat=r.chat, texto=texto, midia=midia, evento=r.id, hora=r.quando, **extra
        )

    def _pedido_falado(self, r: whatsapp.Recebida) -> None:
        """O áudio do seu número (ADR 0103): o WaCalls baixa só este, o Deepgram transcreve, e o
        texto vira o pedido. Sem a chave ou sem fala reconhecida, o pedido leva o motivo."""
        from zervis.voz import deepgram

        if not (chave := self.chave_deepgram()):
            self._publicar_pedido(r, "", "audio", falha="sem_chave")
            return
        texto = ""
        try:
            dados, tipo = self.whatsapp.baixar_audio(r.id)
            texto = deepgram.transcrever(chave, dados, tipo)
        except (whatsapp.WhatsAppErro, deepgram.EscutaErro) as erro:
            log.warning("central: áudio do seu número não transcrito (%s)", erro)
        if texto:
            self._publicar_pedido(r, texto, "", audio=True)
        else:
            self._publicar_pedido(r, "", "audio", falha="transcricao")

    def _com_o_ze(self, r: whatsapp.Recebida) -> bool:
        """A conversa com um número que você autorizou a falar com o Zé: nem arquivo nem agente
        de atendimento. Lida a cada mensagem: o painel muda sem reiniciar a Central."""
        ligada, numeros = whatsapp.conversa()
        return ligada and whatsapp.autorizado(r.telefone, numeros)

    def _passou(self, nome: str, motivo: str) -> None:
        self.eventos.publicar("passou", nome=nome, motivo=motivo)

    # --- ligações -------------------------------------------------------------------------

    def _chamada_chegou(self, evento: dict[str, Any]) -> None:
        """Do fio do WaCalls: a decisão e a ligação rodam no laço do atendente."""
        self.atendente.agendar(self.atender_ligacao(evento))

    async def _contar_ao_ze(
        self,
        telefone: str,
        desfecho: str,
        duracao: float,
        conversa: list[dict[str, str]],
        quem: "asyncio.Future[str]",
    ) -> None:
        """O Zé fica sabendo do que foi falado: quem ligou (o nome da agenda), quanto durou, o
        resumo e a conversa (antes, só que houve a ligação: 06/11/2026)."""
        resumo = ""
        with contextlib.suppress(Exception):
            resumo = await asyncio.wait_for(
                ligacao.resumir(self.motor_de_voz(), conversa), RESUMIR_S
            )
        nome = ""
        with contextlib.suppress(Exception):
            nome = await quem
        self.eventos.publicar(
            "ligacao",
            telefone=telefone,
            nome=nome,
            desfecho=desfecho,
            duracao=round(duracao),
            resumo=resumo,
            conversa=conversa[-ligacao.CONVERSA_MAXIMA :],
        )

    # --- o Zé ligando para dar um recado (ADR 0067) ---------------------------------------------

    def _estado_da_chamada(self, evento: dict[str, Any]) -> None:
        """Do fio dos eventos do WaCalls: atendida ou encerrada, para as ligações que o Zé faz."""
        saida = self.saindo.get(str(evento.get("id", "")))
        if saida is None:
            return
        conectou, fim = saida
        laco = fim.get_loop()
        if evento.get("type") == "call-ended":
            motivo = str(evento.get("reason", ""))

            def terminar() -> None:
                if not fim.done():
                    fim.set_result(motivo)

            laco.call_soon_threadsafe(terminar)
        elif evento.get("status") == "connected":
            laco.call_soon_threadsafe(conectou.set)

    async def fazer_ligacao(self, pedido: dict[str, str]) -> None:
        """Liga, espera atender, dá o recado (com a conversa que vier: dúvida, resposta) e conta
        ao Zé como foi. Enquanto toca, o modelo escreve a primeira fala e a voz a sintetiza."""
        p = self.atendente.perfil
        dono = usuario.ler().nome or "quem me pediu"
        telefone, nome, recado = pedido["telefone"], pedido["nome"], pedido["recado"]
        inicio = time.monotonic()
        resultado, motivo, chamada, sessao = "falhou", "", "", ""
        conversa: list[dict[str, str]] = []
        falar = ligacao.falador(p.voz)
        laco = asyncio.get_running_loop()
        conectou, fim = asyncio.Event(), laco.create_future()
        self.ligacoes.add(pedido["id"])
        try:
            sessao, chamada = await asyncio.to_thread(self.whatsapp.ligar, telefone)
            self.saindo[chamada] = (conectou, fim)
            abertura = await ligacao.compor_abertura(self.motor_de_voz(), dono, nome, recado)
            som = await asyncio.to_thread(falar, ligacao.normalizar_voz(abertura))
            esperar = asyncio.ensure_future(conectou.wait())
            await asyncio.wait({esperar, fim}, timeout=TOCAR_S, return_when=asyncio.FIRST_COMPLETED)
            esperar.cancel()
            if fim.done():
                resultado, motivo = "nao_atendeu", fim.result()
                return
            if not conectou.is_set():
                resultado, motivo = "nao_atendeu", "timeout"
                return
            from websockets.asyncio.client import connect

            url, cabecalho = self.whatsapp.audio(sessao, chamada)
            async with connect(url, additional_headers=cabecalho, max_size=None) as conexao:
                ouvido = ligacao.Ouvido(str(self.chave_deepgram()))
                await ouvido.abrir()
                feita = ligacao.Chamada(
                    conexao, ouvido, self.motor_de_voz(), p, "", nome,
                    self.atendente.registros, lambda *_: None, falar=falar,
                    instrucoes=ligacao.sistema_do_recado(dono, nome, recado),
                    abertura=abertura, saudacao_pronta=som,
                )  # fmt: skip
                termino = asyncio.ensure_future(feita.atender())
                await asyncio.wait({termino, fim}, timeout=ligacao.CONVERSA_RECADO_S,
                                   return_when=asyncio.FIRST_COMPLETED)  # fmt: skip
                if not termino.done():
                    feita.encerrar.set()
                    await asyncio.wait({termino}, timeout=5)
                conversa = feita.conversa
                resultado = "entregue"
        except Exception as erro:
            log.warning("central: a ligação de recado falhou (%s)", type(erro).__name__)
            motivo = str(erro)[:160] if isinstance(erro, whatsapp.WhatsAppErro) else ""
        finally:
            self.ligacoes.discard(pedido["id"])
            self.saindo.pop(chamada, None)
            if chamada and not fim.done():
                with contextlib.suppress(Exception):
                    await asyncio.to_thread(self.whatsapp.desligar, sessao, chamada)
            resumo = ""
            with contextlib.suppress(Exception):
                resumo = await asyncio.wait_for(
                    ligacao.resumir(self.motor_de_voz(), conversa), RESUMIR_S
                )
            self.eventos.publicar(
                "ligacao_feita", id=pedido["id"], telefone=telefone, nome=nome,
                resultado=resultado, motivo=motivo, duracao=round(time.monotonic() - inicio),
                resumo=resumo, conversa=conversa[-ligacao.CONVERSA_MAXIMA :],
            )  # fmt: skip
            log.info("central: ligação de recado (%s %s)", resultado, motivo)

    # --- a conversa pela câmera (ADR 0088) ------------------------------------------------------

    async def conversar_na_camera(self) -> None:
        """A conversa pela câmera, do início ao fim (`camera_fala.conversar`)."""
        await camera_fala.conversar(self)

    # --- a ponte de áudio com o seu celular (ADR 0066) ------------------------------------------

    def decidir(self, chamada: str, atender: bool) -> bool:
        """Da thread da API: a resposta vai ao laço da ligação. Falso se ela não espera mais."""
        atendida = self.atendidas.get(chamada)
        if atendida is None or not atendida.em_espera:
            return False
        decisao = "atender" if atender else "recusar"
        return bool(self.atendente.executar(_decidir(atendida, decisao), prazo=5.0))

    def encerrar(self, chamada: str) -> None:
        """Você desligou pelo celular: a ponte fecha e a ligação termina."""
        if (atendida := self.atendidas.get(chamada)) is not None:
            self.atendente.agendar(_fechar_ponte(atendida))

    def abrir_ponte(self) -> int:
        """O servidor da ponte (WebSocket, só local, com o token da API), aberto uma vez."""
        if self._ponte is None:
            self._ponte = self.atendente.executar(self._servir_ponte(), prazo=10.0)
            self.porta_da_ponte = int(self._ponte.sockets[0].getsockname()[1])
        return self.porta_da_ponte

    async def _servir_ponte(self) -> Any:
        from websockets.asyncio.server import serve

        return await serve(self._na_ponte, "127.0.0.1", 0, max_size=2**16)

    async def _na_ponte(self, ws: Any) -> None:
        """`/ponte/<chamada>`: o Zé manda a sua voz e recebe a da pessoa, em PCM 16 kHz."""
        recebido = str(ws.request.headers.get("X-Atendimento-Token", ""))
        chamada = str(ws.request.path).removeprefix("/ponte/")
        atendida = self.atendidas.get(chamada)
        if not self.token or not hmac.compare_digest(recebido.encode(), self.token.encode()):
            await ws.close(4401, "token")
            return
        if atendida is None:
            await ws.close(4404, "ligação")
            return
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(atendida.ponte_pronta.wait(), 10.0)
        if not atendida.em_ponte:
            await ws.close(4409, "sem ponte")
            return

        async def da_pessoa() -> None:
            while True:
                await ws.send(await atendida.para_ponte.get())

        async def do_dono() -> None:
            async for mensagem in ws:
                if isinstance(mensagem, bytes):
                    atendida.ouvir_dono(mensagem)

        envio = asyncio.ensure_future(da_pessoa())
        recebe = asyncio.ensure_future(do_dono())
        fim = asyncio.ensure_future(atendida.ponte_fim.wait())
        try:
            # O fim (você desligou pelo celular) fecha na hora, sem esperar o próximo quadro.
            await asyncio.wait({recebe, fim}, return_when=asyncio.FIRST_COMPLETED)
            if recebe.done() and not recebe.cancelled() and recebe.exception() is not None:
                log.info("central: a ponte caiu")
        finally:
            for tarefa in (envio, recebe, fim):
                tarefa.cancel()
            atendida.ponte_fim.set()
            with contextlib.suppress(Exception):
                await ws.close()

    def _telefone_do_lid(self, lid: str) -> str:
        """O número de quem liga quando só veio o identificador: pela agenda (que guarda o par
        quando o WhatsApp já sincronizou) e, no modo teste, perguntando ao WhatsApp o
        identificador de cada número de teste."""
        if not lid:
            return ""
        with contextlib.suppress(Exception):
            agenda = self.whatsapp.agenda()
            if achado := next((c["telefone"] for c in agenda if c.get("lid") == lid), ""):
                return str(achado)
        p = self.atendente.perfil
        if p.modo != "teste":
            return ""
        for numero in p.numeros_teste:
            with contextlib.suppress(Exception):
                if any(
                    i.split("@")[0].split(":")[0] == lid for i in self.whatsapp.identidades(numero)
                ):
                    return numero
        return ""

    def _nome_na_agenda(self, telefone: str) -> str:
        """Como quem ligou está salvo na agenda do celular (vazio se não está)."""
        if not telefone:
            return ""
        procurados = set(whatsapp.variantes(telefone))
        try:
            agenda = self.whatsapp.agenda()
        except Exception:
            return ""
        return next((c["nome"] for c in agenda if c.get("telefone") in procurados), "")

    def vai_atender(self, telefone: str, chamada: str) -> str | None:
        """Por que não atender (o celular segue tocando), ou None para atender."""
        p = self.atendente.perfil
        if not p.ligacoes or not self.atendente.atende(telefone, p):
            return "fora das regras"
        if self.atendente.registros.pausado(telefone):
            return "conversa com você"
        if chamada in self.ligacoes or len(self.ligacoes) >= ligacao.LIGACOES_JUNTAS:
            return "ocupado"
        if not self.chave_deepgram() or not ligacao.voz_pronta():
            return "sem escuta ou voz"
        return None

    async def aquecer(self) -> None:
        p = self.atendente.perfil
        if not p.ligacoes or not ligacao.voz_pronta():
            return
        texto = ligacao.saudacao(p)
        if self.saudacao is None or self.saudacao[0] != f"{p.voz}|{texto}":
            falar = ligacao.falador(p.voz)
            pcm = await asyncio.to_thread(falar, ligacao.normalizar_voz(texto))
            self.saudacao = (f"{p.voz}|{texto}", pcm)
        instrucoes = ligacao.sistema(p, usuario.ler().nome)  # as mesmas que a ligação usa
        chave = json.dumps([instrucoes, p.cerebro], ensure_ascii=False)
        if self.reserva is not None and self.reserva[1] == chave:
            return  # sem renovar por tempo: cada aquecimento é uma chamada ao modelo
        self._soltar_reserva()
        motor = self.motor_de_voz()
        await ligacao.aquecer_motor(motor, instrucoes, texto)
        self.reserva = (motor, chave)
        log.info("central: ligação pré-aquecida")

    def _soltar_reserva(self) -> None:
        if self.reserva is not None:
            motor, _ = self.reserva
            self.reserva = None
            self.atendente.agendar(motor.fechar())

    def _tomar_reserva(self, p: agente.Perfil) -> tuple[Any, bool]:
        """O motor pré-aquecido, se ainda serve para esta persona e este cérebro."""
        instrucoes = ligacao.sistema(p, usuario.ler().nome)
        chave = json.dumps([instrucoes, p.cerebro], ensure_ascii=False)
        if self.reserva is not None and self.reserva[1] == chave:
            motor, _ = self.reserva
            self.reserva = None
            return motor, True
        self._soltar_reserva()
        return self.motor_de_voz(), False

    async def _aquecer_sempre(self) -> None:
        while True:
            try:
                await self.aquecer()
            except Exception:
                log.exception("central: pré-aquecimento falhou")
            await asyncio.sleep(AQUECER_S)

    async def atender_ligacao(self, evento: dict[str, Any]) -> None:
        sessao, chamada = str(evento.get("sessionId", "")), str(evento.get("id", ""))
        telefone = agente.numero(str(evento.get("phone", "")))
        peer = str(evento.get("peer", ""))
        if not telefone and peer.endswith("@lid"):
            # Só o identificador do WhatsApp, ainda sem o número (06/11/2026: no modo teste, o
            # número de teste ficava "fora das regras" e o telefone tocava sem atender). A
            # agenda sincronizada guarda o par.
            telefone = await asyncio.to_thread(self._telefone_do_lid, peer.split("@")[0])
        if (motivo := self.vai_atender(telefone, chamada)) is not None:
            log.info("central: ligação não atendida (%s)", motivo)
            return
        from websockets.asyncio.client import connect

        self.ligacoes.add(chamada)
        inicio = time.monotonic()
        desfecho = "falha"
        atendida: ligacao.Chamada | None = None
        quem = asyncio.ensure_future(asyncio.to_thread(self._nome_na_agenda, telefone))
        try:
            await asyncio.to_thread(self.whatsapp.atender, sessao, chamada)
            url, cabecalho = self.whatsapp.audio(sessao, chamada)
            p = self.atendente.perfil
            motor, iniciado = self._tomar_reserva(p)
            pronta = (
                self.saudacao[1]
                if self.saudacao and self.saudacao[0] == f"{p.voz}|{ligacao.saudacao(p)}"
                else None
            )
            async with connect(url, additional_headers=cabecalho, max_size=None) as conexao:
                ouvido = ligacao.Ouvido(str(self.chave_deepgram()))
                await ouvido.abrir()
                nome = await quem if quem.done() else ""  # sem esperar a agenda para atender

                def chamar(nome_dito: str, numero: str, assunto: str) -> None:
                    self.eventos.publicar(
                        "chamando", chamada=chamada, nome=nome or "", telefone=numero,
                        assunto=assunto,
                    )  # fmt: skip

                atendida = ligacao.Chamada(
                    conexao,
                    ouvido,
                    motor,
                    p,
                    telefone,
                    nome,
                    self.atendente.registros,
                    self._passou,
                    iniciado=iniciado,
                    saudacao_pronta=pronta,
                    falar=ligacao.falador(p.voz),
                    ao_chamar=chamar,
                    dono=usuario.ler().nome,
                )
                self.atendidas[chamada] = atendida
                desfecho = await atendida.atender()
        except Exception:
            log.exception("central: a ligação falhou")
        finally:
            self.ligacoes.discard(chamada)
            self.atendidas.pop(chamada, None)
            with contextlib.suppress(Exception):
                await asyncio.to_thread(self.whatsapp.desligar, sessao, chamada)
            duracao = time.monotonic() - inicio
            self.atendente.registros.ligacao(telefone, desfecho, duracao)
            conversa = atendida.conversa if atendida is not None else []
            await self._contar_ao_ze(telefone, desfecho, duracao, conversa, quem)
            log.info("central: ligação encerrada (%s)", desfecho)
            self.atendente.agendar(self.aquecer())  # a próxima ligação já começa aquecida

    # --- a API ----------------------------------------------------------------------------

    def responder(self, metodo: str, caminho: str, corpo: dict[str, Any]) -> tuple[int, Any]:
        url = urlsplit(caminho)
        rota = (metodo, url.path)
        if rota == ("GET", "/saude"):
            return 200, {"versao": self.versao, "pid": os.getpid()}
        if rota == ("GET", "/whatsapp"):
            return 200, self.whatsapp.para_tela()
        if rota == ("POST", "/whatsapp/conectar"):
            self.whatsapp.conectar_em_segundo_plano()
            return 200, {}
        if rota == ("POST", "/whatsapp/desconectar"):
            self.whatsapp.desconectar()
            return 200, {}
        if rota in (("POST", "/whatsapp/enviar"), ("POST", "/whatsapp/enviar-grupo")):
            texto = str(corpo.get("texto", "")).strip()
            if not 0 < len(texto) <= TEXTO_ENVIADO_MAXIMO:
                return 400, {"erro": "Texto vazio ou longo demais."}
            chave = str(corpo.get("chave", ""))[:80]
            if rota[1] == "/whatsapp/enviar-grupo":
                chat_g, resp_a = str(corpo.get("chat", "")), str(corpo.get("responder_a", ""))
                ident = self.whatsapp.enviar_ao_grupo(chat_g, texto, chave, resp_a)
            else:
                ident = self.whatsapp.enviar(
                    str(corpo.get("telefone", "")), texto, chave, chat=str(corpo.get("chat", ""))
                )
            return 200, {"id": ident}
        if rota == ("GET", "/whatsapp/agenda"):
            return 200, {"contatos": self.whatsapp.agenda()}
        if rota == ("GET", "/whatsapp/grupos"):  # para ligar um grupo a uma empresa (ADR 0105)
            return 200, {"grupos": self.whatsapp.grupos()}
        if rota == ("POST", "/ligacao/decidir"):
            # Você atende ou não quem pediu para falar com você (ADR 0066), pelo Zé.
            atender = corpo.get("atender") is True
            if not self.decidir(str(corpo.get("chamada", "")), atender):
                return 409, {"erro": "Essa ligação não espera mais."}
            return 200, {"porta": self.abrir_ponte() if atender else 0}
        if rota == ("POST", "/ligacao/fazer"):
            # O Zé liga para dar um recado seu (ADR 0067), já aprovado pela voz.
            pedido = {
                "id": str(corpo.get("id", ""))[:40],
                "telefone": agente.numero(str(corpo.get("telefone", ""))),
                "nome": " ".join(str(corpo.get("nome", "")).split())[:80],
                "recado": str(corpo.get("recado", "")).strip()[:RECADO_MAXIMO],
            }
            if not (8 <= len(pedido["telefone"]) <= 15 and pedido["recado"] and pedido["id"]):
                return 400, {"erro": "Falta o número ou o recado."}
            if self.ligacoes:
                return 409, {"erro": "Já há uma ligação em andamento."}
            self.atendente.agendar(self.fazer_ligacao(pedido))
            return 200, {}
        if rota == ("POST", "/ligacao/encerrar"):
            self.encerrar(str(corpo.get("chamada", "")))
            return 200, {}
        if rota == ("GET", "/camera"):
            return 200, {"em_conversa": CAMERA in self.ligacoes}
        if rota == ("POST", "/camera/atender"):
            # Quem usa abriu a conversa pela câmera (painel, app ou voz): ADR 0088.
            if CAMERA in self.ligacoes:
                return 409, {"erro": "A câmera já está em conversa."}
            self.ligacoes.add(CAMERA)
            self.atendente.agendar(self.conversar_na_camera())
            return 200, {}
        if rota == ("POST", "/camera/encerrar"):
            if (chamada := self.na_camera) is not None:
                self.atendente.agendar(_encerrar_camera(chamada))
            return 200, {}
        if rota == ("GET", "/pausados"):
            return 200, {"pausados": self.atendente.registros.pausados()}
        if rota == ("POST", "/devolver"):
            self.atendente.registros.devolver(str(corpo.get("telefone", "")))
            return 200, {}
        if rota == ("GET", "/eventos"):
            consulta = parse_qs(url.query)
            visto = int((consulta.get("depois") or ["0"])[0] or 0)
            espera = min(float((consulta.get("espera") or ["0"])[0] or 0), ESPERA_EVENTOS_S)
            lista, ultimo = self.eventos.depois(visto, espera)
            return 200, {"eventos": lista, "ultimo": ultimo}
        return 404, {"erro": "rota desconhecida"}

    def servir(self, token: str, porta: int = 0) -> int:
        central = self

        class Pedido(BaseHTTPRequestHandler):
            def log_message(self, formato: str, *args: Any) -> None:
                return

            def _enviar(self, codigo: int, dados: Any) -> None:
                corpo = json.dumps(dados, ensure_ascii=False).encode()
                self.send_response(codigo)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                    self.wfile.write(corpo)

            def _tratar(self, metodo: str) -> None:
                recebido = self.headers.get("X-Atendimento-Token", "")
                if not hmac.compare_digest(recebido.encode(), token.encode()):
                    self._enviar(401, {"erro": "token"})
                    return
                corpo: Any = {}
                tamanho = int(self.headers.get("Content-Length") or 0)
                if tamanho > CORPO_MAXIMO:
                    self._enviar(413, {})
                    return
                if tamanho:
                    try:
                        corpo = json.loads(self.rfile.read(tamanho))
                    except ValueError:
                        self._enviar(400, {"erro": "json"})
                        return
                try:
                    codigo, dados = central.responder(
                        metodo, self.path, corpo if isinstance(corpo, dict) else {}
                    )
                except whatsapp.WhatsAppErro as erro:
                    codigo, dados = 409, {"erro": str(erro)}
                except Exception:
                    log.exception("central: pedido falhou")
                    codigo, dados = 500, {"erro": "falha interna"}
                self._enviar(codigo, dados)

            def do_GET(self) -> None:
                self._tratar("GET")

            def do_POST(self) -> None:
                self._tratar("POST")

        self._servidor = ThreadingHTTPServer(("127.0.0.1", porta), Pedido)
        self._servidor.daemon_threads = True
        threading.Thread(target=self._servidor.serve_forever, name="central", daemon=True).start()
        return int(self._servidor.server_address[1])

    def iniciar(self) -> None:
        self._aquecimento = self.atendente.agendar(self._aquecer_sempre())
        if whatsapp.escolhido():
            try:
                self.whatsapp.iniciar()
            except whatsapp.WhatsAppErro as erro:
                log.warning("central: o WhatsApp não subiu: %s", erro)

    def parar(self) -> None:
        if self._servidor is not None:
            self._servidor.shutdown()
            self._servidor.server_close()
        self.whatsapp.parar()
        self.atendente.parar()
        self.grupos.parar()


async def _decidir(atendida: ligacao.Chamada, decisao: str) -> bool:
    return atendida.decidir(decisao)


async def _fechar_ponte(atendida: ligacao.Chamada) -> None:
    atendida.ponte_fim.set()


async def _encerrar_camera(chamada: ligacao.Chamada) -> None:
    """Quem usa encerrou: a despedida e o fim (o que estava sendo dito para)."""
    chamada.tocador.calar()
    await chamada._despedir("Vou encerrar por aqui. Até logo!")


def _camera() -> Any:
    from zervis import camera

    return camera.Camera(lugares.CONFIG / "camera.json").conexao()


def _motor_de_voz() -> Any:
    """O cérebro escolhido para o agente (página Atendimento); um por ligação."""
    from zervis.atendimento import cerebro

    return cerebro.criar(projeto.perfil().cerebro, lugares.DADOS / "atendente-voz")


def _chave_deepgram() -> str | None:
    from zervis import config
    from zervis.voz import deepgram

    try:
        return deepgram.ler_chave(config.carregar().caminho("escuta", "chave_deepgram"))
    except Exception:
        return None


def _motor() -> agente.Motor:
    from zervis.atendimento import cerebro

    motor: agente.Motor = cerebro.criar(
        projeto.perfil().cerebro, lugares.DADOS / "atendente-modelo"
    )
    return motor


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    token = garantir_token()
    central = Central(_motor)
    central.token = token
    porta = central.servir(token)
    ESTADO.parent.mkdir(parents=True, exist_ok=True)
    ESTADO.write_text(json.dumps({"porta": porta, "pid": os.getpid(), "versao": central.versao}))
    log.info("central de atendimento na porta local %d", porta)
    central.iniciar()
    fim = threading.Event()
    for sinal in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sinal, lambda *_: fim.set())
    while not fim.wait(3600):
        pass
    central.parar()
    log.info("central de atendimento encerrada")
