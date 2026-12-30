"""O lado do Zé da Central de Atendimento: sobe o serviço, fala com a API e traz os eventos.

A Central (`central.py`) roda fora do Zé, no serviço do usuário `zervis-atendimento` (ou como
processo filho onde não há systemd). O Zé:

- sobe a Central quando o WhatsApp está escolhido ou quando a pessoa pede para conectar, e a
  reinicia se a versão do código dela não for a mesma do Zé (depois de uma atualização);
- mostra o estado pela API e manda "conectar", "desconectar" e "devolver";
- busca os eventos com espera longa: "passou" vira o aviso falado; "mensagem" vai para os avisos
  de lead quente. Ao subir, só repassa o que passou para você na última hora.
"""

import contextlib
import json
import logging
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zervis import ambiente as variaveis
from zervis import lugares
from zervis.atendimento import central, whatsapp
from zervis.portal import tunel

log = logging.getLogger(__name__)

UNIDADE = "zervis-atendimento"
REGISTRO = lugares.ESTADO / "atendimento.log"
REPASSAR_S = 3600  # ao subir, o que passou para você há menos que isto ainda vira aviso
SUBIDA_S = 20.0
RELIGAR_S = 30.0  # a Central caída com o WhatsApp escolhido: tenta subir de novo neste ritmo
_AMBIENTE = ("PATH", *variaveis.nomes("PERFIL", "RAIZ"), "XDG_CONFIG_HOME", "XDG_DATA_HOME",
             "XDG_STATE_HOME", "XDG_RUNTIME_DIR")  # fmt: skip


class CentralErro(RuntimeError):
    """Mensagem curta, pronta para a tela."""


def ambiente() -> dict[str, str]:
    """O que o serviço precisa herdar do Zé (o systemd não passa o ambiente de quem chama)."""
    return {k: os.environ[k] for k in _AMBIENTE if os.environ.get(k)}


def lancador() -> "tunel.Direto | tunel.Systemd":
    return tunel.Systemd(UNIDADE, ambiente()) if tunel.tem_systemd() else tunel.Direto()


class Cliente:
    def __init__(
        self,
        ao_evento: Callable[[dict[str, Any]], None],
        lancar: "tunel.Direto | tunel.Systemd | None" = None,
        estado: Path = central.ESTADO,
        token: Path = central.TOKEN,
        abrir: Callable[..., Any] = urllib.request.urlopen,
        comando: list[str] | None = None,
    ) -> None:
        self.ao_evento = ao_evento
        self.lancar = lancar or lancador()
        self.estado = estado
        self.arquivo_token = token
        self.abrir = abrir
        self.comando = comando or [sys.executable, "-m", "zervis.atendimento"]
        self.whatsapp_ativo = False  # o WhatsApp está de pé na Central (lido a cada volta)
        self._parar = threading.Event()
        self._fio: threading.Thread | None = None
        self._trava = threading.Lock()
        self._religou_em = -RELIGAR_S

    # --- a API ----------------------------------------------------------------------------

    def _porta(self) -> int:
        try:
            return int(json.loads(self.estado.read_text())["porta"])
        except (OSError, ValueError, KeyError, TypeError) as erro:
            raise CentralErro("Central de atendimento desligada.") from erro

    def _api(self, metodo: str, caminho: str, corpo: Any = None, espera: float = 10.0) -> Any:
        dados = None if corpo is None else json.dumps(corpo).encode()
        pedido = urllib.request.Request(
            f"http://127.0.0.1:{self._porta()}{caminho}",
            data=dados,
            method=metodo,
            headers={
                "X-Atendimento-Token": central.garantir_token(self.arquivo_token),
                "Content-Type": "application/json",
            },
        )
        try:
            with self.abrir(pedido, timeout=espera) as resposta:
                return json.loads(resposta.read() or b"{}")
        except urllib.error.HTTPError as erro:
            with contextlib.suppress(ValueError, OSError):
                if mensagem := json.loads(erro.read() or b"{}").get("erro"):
                    raise CentralErro(str(mensagem)) from erro
            raise CentralErro("Sem conexão com a Central de atendimento.") from erro
        except (urllib.error.URLError, OSError, ValueError) as erro:
            raise CentralErro("Sem conexão com a Central de atendimento.") from erro

    def _saude(self) -> dict[str, Any] | None:
        try:
            resposta: dict[str, Any] = self._api("GET", "/saude", espera=3.0)
            return resposta
        except CentralErro:
            return None

    # --- o serviço --------------------------------------------------------------------------

    def garantir(self) -> None:
        """A Central de pé e na versão do Zé; sobe ou reinicia se preciso."""
        with self._trava:
            central.garantir_token(self.arquivo_token)
            esperada = central.versao()
            saude = self._saude()
            if saude is not None and saude.get("versao") == esperada:
                return
            if saude is not None or self.lancar.ativo():
                log.info("atendimento: reiniciando a Central (versão nova do código)")
                self.lancar.parar()
            with contextlib.suppress(OSError):
                self.estado.unlink()
            REGISTRO.parent.mkdir(parents=True, exist_ok=True)
            self.lancar.iniciar(self.comando, REGISTRO)
            fim = time.monotonic() + SUBIDA_S
            while time.monotonic() < fim:
                saude = self._saude()
                if saude is not None and saude.get("versao") == esperada:
                    log.info("atendimento: Central de pé")
                    return
                time.sleep(0.2)
            raise CentralErro("A Central de atendimento não subiu.")

    def parar_servico(self) -> None:
        self.lancar.parar()
        self.whatsapp_ativo = False

    # --- o que o painel usa -------------------------------------------------------------------

    def para_tela(self) -> dict[str, Any]:
        try:
            tela: dict[str, Any] = self._api("GET", "/whatsapp")
        except CentralErro:
            if whatsapp.escolhido():
                tela = {"estado": "iniciando"}
                self._religar()
            else:
                pronto = whatsapp.go() is not None or whatsapp.binario() is not None
                tela = {"estado": "desligado" if pronto else "indisponivel", "falha": ""}
        self.whatsapp_ativo = tela.get("estado") not in ("desligado", "indisponivel", "iniciando")
        return tela

    def _religar(self) -> None:
        """A Central caiu (ou foi parada) com o WhatsApp ainda escolhido: sem isto, o painel
        ficava em "Iniciando" até o Zé reiniciar (caso de 03/11/2026)."""
        agora = time.monotonic()
        if agora - self._religou_em < RELIGAR_S:
            return
        self._religou_em = agora

        def religar() -> None:
            try:
                self.garantir()
            except CentralErro as erro:
                log.warning("atendimento: a Central não voltou: %s", erro)
                return
            self.iniciar_eventos()

        threading.Thread(target=religar, name="atendimento-religar", daemon=True).start()

    def conectar(self) -> None:
        self.garantir()
        self._api("POST", "/whatsapp/conectar", {})
        self.iniciar_eventos()

    def desconectar(self) -> None:
        self.garantir()
        self._api("POST", "/whatsapp/desconectar", {}, espera=30.0)
        self.parar_servico()

    def agenda(self) -> list[dict[str, str]]:
        """Os contatos da agenda do celular, pelo WhatsApp da Central (bloqueia: rede)."""
        lista = self._api("GET", "/whatsapp/agenda", espera=20.0).get("contatos", [])
        return [c for c in lista if isinstance(c, dict)]

    def grupos(self) -> list[dict[str, Any]]:
        """Os grupos do número conectado, pelo WhatsApp da Central (bloqueia: rede)."""
        lista = self._api("GET", "/whatsapp/grupos", espera=25.0).get("grupos", [])
        return [g for g in lista if isinstance(g, dict)]

    def decidir_ligacao(self, chamada: str, atender: bool) -> str:
        """Você atende ou não quem pediu para falar com você (ADR 0066). Atendendo, devolve o
        endereço da ponte de áudio; senão, vazio."""
        r = self._api("POST", "/ligacao/decidir", {"chamada": chamada, "atender": atender})
        porta = int(r.get("porta") or 0)
        return f"ws://127.0.0.1:{porta}/ponte/{chamada}" if atender and porta else ""

    def fazer_ligacao(self, ident: str, telefone: str, nome: str, recado: str) -> None:
        """O Zé liga para dar o seu recado (ADR 0067); o resultado chega pelo evento
        "ligacao_feita"."""
        corpo = {"id": ident, "telefone": telefone, "nome": nome, "recado": recado}
        self._api("POST", "/ligacao/fazer", corpo)

    def encerrar_ligacao(self, chamada: str) -> None:
        self._api("POST", "/ligacao/encerrar", {"chamada": chamada})

    # --- a conversa pela câmera (ADR 0088) ------------------------------------------------------

    def atender_camera(self) -> None:
        """Abre a conversa; o resultado chega pelo evento "camera_conversa"."""
        self._api("POST", "/camera/atender", {})

    def encerrar_camera(self) -> None:
        self._api("POST", "/camera/encerrar", {})

    def camera_em_conversa(self) -> bool:
        try:
            return bool(self._api("GET", "/camera", espera=2.0).get("em_conversa"))
        except CentralErro:
            return False

    @property
    def token(self) -> str:
        return central.garantir_token(self.arquivo_token)

    def pausados(self) -> list[dict[str, Any]]:
        try:
            lista = self._api("GET", "/pausados").get("pausados", [])
        except CentralErro:
            return []
        return [p for p in lista if isinstance(p, dict)]

    def devolver(self, telefone: str) -> None:
        self._api("POST", "/devolver", {"telefone": telefone})

    def enviar(self, texto: str, chave: str, chat: str = "", telefone: str = "") -> None:
        """Uma resposta já aprovada, pelo WhatsApp da Central, à conversa (ou ao número); a
        `chave` evita o envio em dobro."""
        self._api(
            "POST",
            "/whatsapp/enviar",
            {"telefone": telefone, "chat": chat, "texto": texto, "chave": chave},
            espera=40.0,
        )

    def enviar_ao_grupo(self, chat: str, texto: str, chave: str, responder_a: str = "") -> None:
        """Envia a resposta do Harness para um grupo ligado de uma empresa."""
        corpo = {"chat": chat, "texto": texto, "chave": chave}
        if responder_a:
            corpo["responder_a"] = responder_a
        self._api(
            "POST",
            "/whatsapp/enviar-grupo",
            corpo,
            espera=55.0,
        )

    def enviar_audio(
        self,
        chat: str,
        ogg: bytes,
        segundos: int,
        chave: str,
        *,
        responder_a: str = "",
        waveform: list[int] | None = None,
        grupo: bool = False,
    ) -> str:
        """Envia nota de voz PTT (OGG/Opus) pelo WhatsApp da Central."""
        import base64

        corpo: dict[str, Any] = {
            "chat": chat,
            "audio_b64": base64.b64encode(ogg).decode("ascii"),
            "segundos": max(1, int(segundos)),
            "chave": chave,
            "grupo": bool(grupo),
        }
        if responder_a:
            corpo["responder_a"] = responder_a
        if waveform:
            corpo["waveform"] = waveform[:64]
        res = self._api("POST", "/whatsapp/enviar-audio", corpo, espera=70.0)
        return str(res.get("id", ""))

    # --- os eventos ---------------------------------------------------------------------------

    def iniciar_eventos(self) -> None:
        if self._fio is not None and self._fio.is_alive():
            return
        self._parar.clear()
        self._fio = threading.Thread(target=self._ouvir, name="atendimento-eventos", daemon=True)
        self._fio.start()

    def _ouvir(self) -> None:
        visto: int | None = None
        while not self._parar.is_set():
            try:
                if visto is None:  # primeira leitura: só o que passou para você há pouco
                    r = self._api("GET", "/eventos?depois=0")
                    agora = time.time()
                    for e in r.get("eventos", []):
                        recente = agora - e.get("quando", 0) < REPASSAR_S
                        # "respondida": a resposta dada com o Zé fora encerra a pendência;
                        # "mensagem": vai só para a caixa de entrada, sem novo aviso;
                        # "pedido": o do seu número que chegou com o Zé reiniciando.
                        tipos = ("passou", "respondida", "mensagem", "pedido")
                        if e.get("tipo") in tipos and recente:
                            self._entregar({**e, "repassado": True})
                    visto = int(r.get("ultimo", 0))
                    self.para_tela()
                    continue
                espera = central.ESPERA_EVENTOS_S
                r = self._api("GET", f"/eventos?depois={visto}&espera={espera}", espera=espera + 10)
                for e in r.get("eventos", []):
                    self._entregar(e)
                ultimo = int(r.get("ultimo", 0))
                if ultimo < visto:  # a Central reiniciou
                    visto = None
                    continue
                visto = ultimo
                self.para_tela()
            except CentralErro:
                visto = None
                self.whatsapp_ativo = False
                self._parar.wait(5.0)

    def _entregar(self, e: dict[str, Any]) -> None:
        try:
            self.ao_evento(e)
        except Exception:
            log.exception("atendimento: evento não tratado")

    def parar(self) -> None:
        """Para de ouvir; a Central continua (o atendimento não cai com o Zé)."""
        self._parar.set()
