"""Ponte Central ↔ Estação para o Skydive remoto (ADR 0162).

Permite que o Zérvis rodando numa VPS (Central) controle um computador local (Estação) sem
instalar o Zérvis inteiro no PC: a Estação abre uma conexão WebSocket de saída até `/estacao/ws`
usando uma chave emitida no pareamento por código único (`/estacao/parear`), no mesmo padrão de
segurança do app de voz (`zervis/portal/voz_app.py`).

Segurança fail-closed:
- código único de 8 letras, válido por 10 min; 5 erros seguidos invalidam o código;
- a chave nunca é gravada em claro (apenas hash SHA-256 em arquivo `0600`);
- modo `temporaria=True` guarda a estação apenas em memória (some ao desconectar);
- catálogo fechado (`ACOES_ESTACAO`): nunca aceita nem envia comandos fora da lista;
- revogar a estação no painel derruba o WebSocket imediatamente e cancela chamadas em voo;
- frames de tela têm teto estrito de `MAX_FRAME_BYTES` (2 MiB).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.transporte import websocket

log = logging.getLogger(__name__)

ARQUIVO = lugares.CONFIG / "estacoes.json"
VALIDADE_S = 600.0
TENTATIVAS = 5
LETRAS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # sem 0/O e 1/I/L, fácil de ler e digitar
TAMANHO = 8
MAXIMO_ESTACOES = 10
MAX_FRAME_BYTES = 2 * 1024 * 1024  # 2 MiB por print JPEG/PNG em RAM
MAX_WS_MENSAGEM = 3 * 1024 * 1024  # teto de quadro WS (acomoda base64 ou binário até 2 MiB)
TIMEOUT_OLA_S = 10.0
TIMEOUT_CHAMADA_S = 8.0
VERSAO_PROTOCOLO = "1"

# Catálogo fechado de ações RPC aceitas pela ponte (ADR 0034 / ADR 0162).
ACOES_ESTACAO: frozenset[str] = frozenset(
    {
        "capacidades",
        "listar_janelas",
        "janela_ativa",
        "focar_janela",
        "capturar_tela_bytes",
        "arvore_ativa",
        "posicao_cursor",
        "mover",
        "clicar",
        "arrastar",
        "rolar",
        "digitar",
        "tecla",
        "atalho",
        "abrir_app",
        "ir_workspace",
        "maximizar",
        "redimensionar",
        "ler_clipboard",
        "escrever_clipboard",
        "arquivos_recentes",
    }
)


class PareamentoEstacaoErro(ValueError):
    """Código inválido, vencido ou já utilizado."""


class EstacaoErro(RuntimeError):
    """Erro operacional na comunicação com a estação remota."""


def _resumo(segredo: str) -> str:
    return hashlib.sha256(segredo.encode()).hexdigest()


def normalizar_codigo(codigo: str) -> str:
    return "".join(c for c in codigo.upper() if c.isalnum())


def _ler(arquivo: Path) -> dict[str, Any]:
    try:
        dados = json.loads(arquivo.read_text())
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _gravar(arquivo: Path, dados: dict[str, Any]) -> None:
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    temporario = arquivo.with_suffix(".next")
    temporario.touch(mode=0o600)
    temporario.chmod(0o600)
    temporario.write_text(json.dumps(dados, ensure_ascii=False))
    temporario.replace(arquivo)


class RegistroEstacoes:
    """Cadastro seguro de estações pareadas (persistentes em 0600 e efêmeras só em RAM)."""

    def __init__(self, arquivo: Path = ARQUIVO, agora: Callable[[], float] = time.time) -> None:
        self.arquivo = arquivo
        self.agora = agora
        self._codigo: tuple[str, float] | None = None
        self._erros = 0
        self._efemeras: dict[str, dict[str, Any]] = {}
        self._trava = threading.Lock()

    def novo_codigo(self) -> tuple[str, float]:
        """Gera um código de uso único e devolve `(codigo, expira_em)`."""
        codigo = "".join(secrets.choice(LETRAS) for _ in range(TAMANHO))
        expira = self.agora() + VALIDADE_S
        with self._trava:
            self._codigo = (_resumo(codigo), expira)
            self._erros = 0
        return codigo, expira

    def parear(self, codigo: str, nome: str, *, temporaria: bool = False) -> dict[str, Any]:
        """Troca o código único por uma chave de estação (devolvida uma única vez)."""
        with self._trava:
            pendente = self._codigo
            if pendente is None or self.agora() > pendente[1]:
                self._codigo = None
                raise PareamentoEstacaoErro("Código vencido. Gere outro na tela Controle do PC.")
            if not hmac.compare_digest(_resumo(normalizar_codigo(codigo)), pendente[0]):
                self._erros += 1
                if self._erros >= TENTATIVAS:
                    self._codigo = None
                raise PareamentoEstacaoErro("Código inválido.")
            self._codigo = None
            chave = secrets.token_urlsafe(32)
            id_ = secrets.token_hex(4)
            rotulo = (nome.strip() or "Computador")[:60]
            agora = self.agora()
            registro: dict[str, Any] = {
                "id": id_,
                "nome": rotulo,
                "resumo": _resumo(chave),
                "desde": agora,
                "uso": 0.0,
                "temporaria": bool(temporaria),
            }
            if temporaria:
                self._efemeras[id_] = registro
            else:
                dados = _ler(self.arquivo)
                estacoes = list(dados.get("estacoes", []))[-(MAXIMO_ESTACOES - 1) :]
                estacoes.append(registro)
                ativa = str(dados.get("ativa_id") or "") or id_
                _gravar(self.arquivo, {**dados, "estacoes": estacoes, "ativa_id": ativa})
            return {"id": id_, "nome": rotulo, "chave": chave, "temporaria": bool(temporaria)}

    def autenticar(self, chave: str) -> dict[str, Any] | None:
        """Valida a chave Bearer e devolve os metadados da estação (sem o hash)."""
        if not chave:
            return None
        resumo = _resumo(chave)
        with self._trava:
            for item in self._efemeras.values():
                if hmac.compare_digest(str(item.get("resumo", "")), resumo):
                    item["uso"] = self.agora()
                    return {k: v for k, v in item.items() if k != "resumo"}
            dados = _ler(self.arquivo)
            for item in dados.get("estacoes", []):
                if hmac.compare_digest(str(item.get("resumo", "")), resumo):
                    item["uso"] = self.agora()
                    _gravar(self.arquivo, dados)
                    return {k: v for k, v in item.items() if k != "resumo"}
        return None

    def ativa_id(self) -> str:
        with self._trava:
            dados = _ler(self.arquivo)
            return str(dados.get("ativa_id") or "")

    def selecionar(self, id_: str) -> bool:
        alvo = id_.strip()
        if not alvo:
            return False
        with self._trava:
            dados = _ler(self.arquivo)
            conhecidas = {str(e.get("id", "")) for e in dados.get("estacoes", [])} | set(
                self._efemeras
            )
            if alvo not in conhecidas:
                return False
            _gravar(self.arquivo, {**dados, "ativa_id": alvo})
            return True

    def lista(self) -> list[dict[str, Any]]:
        with self._trava:
            dados = _ler(self.arquivo)
            itens = [
                {k: v for k, v in e.items() if k != "resumo"} for e in dados.get("estacoes", [])
            ]
            itens.extend(
                {k: v for k, v in e.items() if k != "resumo"} for e in self._efemeras.values()
            )
            return itens

    def remover(self, id_: str) -> bool:
        alvo = id_.strip()
        if not alvo:
            return False
        with self._trava:
            removida = self._efemeras.pop(alvo, None) is not None
            dados = _ler(self.arquivo)
            antes = list(dados.get("estacoes", []))
            depois = [e for e in antes if str(e.get("id", "")) != alvo]
            if len(depois) != len(antes):
                removida = True
                ativa = str(dados.get("ativa_id") or "")
                if ativa == alvo:
                    ativa = str(depois[0].get("id", "")) if depois else ""
                _gravar(self.arquivo, {**dados, "estacoes": depois, "ativa_id": ativa})
            elif str(dados.get("ativa_id") or "") == alvo:
                nova = str(depois[0].get("id", "")) if depois else ""
                _gravar(self.arquivo, {**dados, "ativa_id": nova})
            return removida


@dataclass
class _ChamadaPendente:
    evento: threading.Event = field(default_factory=threading.Event)
    resultado: Any = None
    erro: str = ""


@dataclass
class _SessaoEstacao:
    id: str
    nome: str
    so: str
    backend: str
    capacidades: dict[str, Any]
    conexao: websocket.Conexao
    conectada_em: float
    ultimo_sinal: float
    temporaria: bool = False
    pendentes: dict[str, _ChamadaPendente] = field(default_factory=dict)


class EstacaoHub:
    """Hub em memória das estações conectadas por WebSocket e despacho RPC síncrono."""

    def __init__(
        self,
        registro: RegistroEstacoes | None = None,
        agora: Callable[[], float] = time.time,
    ) -> None:
        self.registro = registro or RegistroEstacoes(agora=agora)
        self.agora = agora
        self._online: dict[str, _SessaoEstacao] = {}
        self._trava = threading.Lock()

    def _falhar_pendentes(self, sessao: _SessaoEstacao, motivo: str) -> None:
        for pend in list(sessao.pendentes.values()):
            pend.erro = motivo
            pend.evento.set()
        sessao.pendentes.clear()

    def desconectar(self, id_: str, codigo: int = 4001) -> bool:
        """Derruba a conexão WebSocket da estação e cancela todas as chamadas em voo."""
        with self._trava:
            sessao = self._online.pop(id_, None)
        if sessao is None:
            return False
        self._falhar_pendentes(sessao, "Estação desconectada.")
        sessao.conexao.fechar(codigo)
        return True

    def remover(self, id_: str) -> bool:
        """Revoga a estação no cadastro e encerra a conexão ativa no ato."""
        ok = self.registro.remover(id_)
        self.desconectar(id_, codigo=4003)
        return ok

    def atender_ws(
        self,
        conexao: websocket.Conexao,
        estacao: dict[str, Any],
        *,
        definir_timeout: Callable[[float | None], None] | None = None,
    ) -> None:
        """Ciclo de vida completo de uma conexão WebSocket autenticada de estação."""
        id_ = str(estacao["id"])
        nome = str(estacao.get("nome") or "Computador")
        temporaria = bool(estacao.get("temporaria"))
        try:
            if definir_timeout is not None:
                definir_timeout(TIMEOUT_OLA_S)
            tipo, bruto = conexao.receber()
            if definir_timeout is not None:
                definir_timeout(None)
            if tipo != websocket.TEXTO:
                conexao.fechar(4002)
                return
            ola = json.loads(bruto)
            if not isinstance(ola, dict) or ola.get("tipo") != "ola":
                conexao.fechar(4002)
                return
        except (OSError, ValueError, websocket.FechouErro):
            conexao.fechar(4002)
            return

        caps = ola.get("capacidades")
        agora = self.agora()
        sessao = _SessaoEstacao(
            id=id_,
            nome=str(ola.get("nome") or nome)[:60],
            so=str(ola.get("so") or "desconhecido")[:32],
            backend=str(ola.get("backend") or "remoto")[:40],
            capacidades=caps if isinstance(caps, dict) else {},
            conexao=conexao,
            conectada_em=agora,
            ultimo_sinal=agora,
            temporaria=temporaria,
        )
        antiga: _SessaoEstacao | None = None
        with self._trava:
            antiga = self._online.get(id_)
            self._online[id_] = sessao
        if antiga is not None:
            self._falhar_pendentes(antiga, "Estação reconectada em outra sessão.")
            antiga.conexao.fechar(4000)

        with contextlib.suppress(websocket.FechouErro):
            conexao.texto(
                json.dumps(
                    {
                        "tipo": "bem_vindo",
                        "versao": VERSAO_PROTOCOLO,
                        "id": id_,
                        "nome": sessao.nome,
                    },
                    ensure_ascii=False,
                )
            )
        log.info("estacao online: id=%s nome=%s so=%s", id_, sessao.nome, sessao.so)

        try:
            while conexao.aberta:
                tipo, carga = conexao.receber()
                sessao.ultimo_sinal = self.agora()
                if tipo == websocket.BINARIO:
                    self._processar_binario(sessao, carga)
                elif tipo == websocket.TEXTO:
                    self._processar_texto(sessao, carga)
        except (OSError, websocket.FechouErro):
            pass
        finally:
            with self._trava:
                if self._online.get(id_) is sessao:
                    del self._online[id_]
                self._falhar_pendentes(sessao, "Estação desconectada.")
            if temporaria:
                self.registro.remover(id_)
            conexao.fechar()
            log.info("estacao offline: id=%s nome=%s", id_, sessao.nome)

    def _processar_texto(self, sessao: _SessaoEstacao, bruto: bytes) -> None:
        try:
            msg = json.loads(bruto)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        tipo = str(msg.get("tipo") or "")
        if tipo == "ping":
            with contextlib.suppress(websocket.FechouErro):
                sessao.conexao.texto('{"tipo":"pong"}')
            return
        if tipo == "pong":
            return
        req_id = str(msg.get("id") or "")
        if not req_id:
            return
        with self._trava:
            pend = sessao.pendentes.pop(req_id, None)
        if pend is None:
            return
        if tipo == "ok":
            pend.resultado = msg.get("resultado")
            pend.evento.set()
            return
        if tipo == "erro":
            pend.erro = str(msg.get("mensagem") or "Erro na estação remota.")
            pend.evento.set()
            return
        if tipo == "tela":
            b64 = msg.get("dados_b64")
            if not isinstance(b64, str):
                pend.erro = "Quadro de tela inválido."
                pend.evento.set()
                return
            try:
                imagem = base64.b64decode(b64, validate=True)
            except ValueError:
                pend.erro = "Base64 de tela inválido."
                pend.evento.set()
                return
            if len(imagem) > MAX_FRAME_BYTES:
                pend.erro = "Quadro de tela excedeu o limite de 2 MiB."
                pend.evento.set()
                return
            pend.resultado = {
                "bytes": imagem,
                "formato": str(msg.get("formato") or "jpeg"),
                "largura": int(msg.get("largura") or 0),
                "altura": int(msg.get("altura") or 0),
            }
            pend.evento.set()

    def _processar_binario(self, sessao: _SessaoEstacao, carga: bytes) -> None:
        """Quadro binário no formato `<req_id>\\n<bytes da imagem>` (evita overhead de base64)."""
        sep = carga.find(b"\n")
        if sep <= 0 or sep > 64:
            return
        req_id = carga[:sep].decode("ascii", errors="ignore")
        imagem = carga[sep + 1 :]
        with self._trava:
            pend = sessao.pendentes.pop(req_id, None)
        if pend is None:
            return
        if len(imagem) > MAX_FRAME_BYTES:
            pend.erro = "Quadro de tela excedeu o limite de 2 MiB."
            pend.evento.set()
            return
        pend.resultado = {"bytes": imagem, "formato": "jpeg"}
        pend.evento.set()

    def _escolher(self, estacao_id: str | None = None) -> _SessaoEstacao:
        ativa = estacao_id or self.registro.ativa_id()
        with self._trava:
            if ativa and ativa in self._online:
                return self._online[ativa]
            if not estacao_id and len(self._online) == 1:
                return next(iter(self._online.values()))
        if estacao_id:
            raise EstacaoErro("A estação escolhida está desconectada.")
        raise EstacaoErro("Nenhum computador pareado está conectado agora.")

    def online_ids(self) -> list[str]:
        with self._trava:
            return list(self._online)

    def sessao_ativa(self, estacao_id: str | None = None) -> dict[str, Any] | None:
        try:
            s = self._escolher(estacao_id)
        except EstacaoErro:
            return None
        return {
            "id": s.id,
            "nome": s.nome,
            "so": s.so,
            "backend": s.backend,
            "capacidades": dict(s.capacidades),
            "conectada_em": s.conectada_em,
            "ultimo_sinal": s.ultimo_sinal,
            "temporaria": s.temporaria,
        }

    def chamar(
        self,
        acao: str,
        args: dict[str, Any] | None = None,
        *,
        estacao_id: str | None = None,
        timeout: float = TIMEOUT_CHAMADA_S,
    ) -> Any:
        """Envia uma ação do catálogo fechado para a estação e aguarda o retorno."""
        if acao not in ACOES_ESTACAO:
            raise EstacaoErro(f"Ação '{acao}' fora do catálogo permitido para estações.")
        sessao = self._escolher(estacao_id)
        req_id = secrets.token_hex(6)
        pend = _ChamadaPendente()
        with self._trava:
            if self._online.get(sessao.id) is not sessao:
                raise EstacaoErro("Estação desconectada.")
            sessao.pendentes[req_id] = pend
        pacote = json.dumps(
            {"tipo": "chamada", "id": req_id, "acao": acao, "args": args or {}},
            ensure_ascii=False,
        )
        try:
            sessao.conexao.texto(pacote)
        except websocket.FechouErro as erro:
            with self._trava:
                sessao.pendentes.pop(req_id, None)
            raise EstacaoErro("Conexão com a estação caiu ao enviar o comando.") from erro
        if not pend.evento.wait(timeout):
            with self._trava:
                sessao.pendentes.pop(req_id, None)
            raise EstacaoErro(f"Estação não respondeu à ação '{acao}' dentro de {timeout:.0f} s.")
        if pend.erro:
            raise EstacaoErro(pend.erro)
        return pend.resultado

    def estado(self) -> dict[str, Any]:
        """Resumo seguro para o painel Controle do PC (sem hashes nem segredos)."""
        ativa = self.registro.ativa_id()
        cadastradas = self.registro.lista()
        with self._trava:
            online = dict(self._online)
        lista: list[dict[str, Any]] = []
        for item in cadastradas:
            id_ = str(item["id"])
            sessao = online.get(id_)
            lista.append(
                {
                    "id": id_,
                    "nome": sessao.nome if sessao else str(item.get("nome") or "Computador"),
                    "temporaria": bool(item.get("temporaria")),
                    "online": sessao is not None,
                    "ativa": id_ == ativa
                    or (not ativa and len(online) == 1 and sessao is not None),
                    "so": sessao.so if sessao else "",
                    "backend": sessao.backend if sessao else "",
                    "capacidades": dict(sessao.capacidades) if sessao else {},
                    "desde": item.get("desde", 0.0),
                    "uso": sessao.ultimo_sinal if sessao else item.get("uso", 0.0),
                }
            )
        return {
            "estacoes": lista,
            "ativa_id": ativa,
            "online": len(online),
        }


PADRAO = EstacaoHub()
