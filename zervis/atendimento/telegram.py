"""Bot oficial do Telegram para o Harness Corporativo e conversa pessoal (ADR 0166).

Usa apenas a Bot API oficial (`https://api.telegram.org/bot<TOKEN>/...`) via stdlib `urllib` com
long polling (`getUpdates`): zero risco de ban, zero dependência externa e funcionamento idêntico
em PC Linux ou VPS.

Segurança fail-closed:
- Token do `@BotFather` guardado em `<config>/telegram-bot.token` (`0600`), nunca no SQLite nem em
  `empresas.json`.
- Grupos (`tg:-100...`) passam exatamente pelo mesmo `EmpresasHarness` (escopo de conectores/apps,
  Code Mode, aprovação no painel, cotas e `autorizados`).
- Conversa privada (`private`) só aceita IDs de usuário explicitamente autorizados no painel;
  remetentes desconhecidos são ignorados e registrados como pendentes para aprovação manual.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zervis import empresas as empresas_mod
from zervis import lugares

log = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"
ARQUIVO_TOKEN = lugares.CONFIG / "telegram-bot.token"
ARQUIVO_CONFIG = lugares.CONFIG / "telegram.json"
ARQUIVO_GRUPOS = lugares.DADOS / "telegram-grupos.json"
GRUPO_TG = re.compile(r"^tg:-\d{5,20}$")
CHAT_TG = re.compile(r"^tg:-?\d{5,20}$")
MAX_MENSAGEM = 4000
MAX_ARQUIVO_BYTES = 15 * 1024 * 1024
EXTENSOES_DOCS = frozenset({".xlsx", ".xls", ".csv", ".pdf", ".txt", ".md"})
CHAMADO_RE = re.compile(r"^\s*(ei\s+)?z[eé](rvis)?\b[,:!\s]*", re.I)

CallbackGrupo = Callable[[dict[str, Any]], None]
CallbackPrivado = Callable[[str, str, str], None]
ChamadorApi = Callable[[str, str, dict[str, Any] | None, float], dict[str, Any]]


class TelegramErro(RuntimeError):
    """Erro de configuração ou comunicação com a Bot API do Telegram."""


def eh_chat_telegram(chat: str) -> bool:
    return bool(CHAT_TG.fullmatch(str(chat or "").strip()))


def eh_grupo_telegram(chat: str) -> bool:
    return bool(GRUPO_TG.fullmatch(str(chat or "").strip()))


def chat_id_bruto(chat: str) -> str:
    return str(chat or "").strip().removeprefix("tg:")


def _chamar_api_padrao(
    token: str, metodo: str, dados: dict[str, Any] | None = None, timeout: float = 30.0
) -> dict[str, Any]:
    url = f"{API_BASE}/bot{token}/{metodo}"
    corpo = json.dumps(dados or {}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310 (URL fixa da Bot API oficial HTTPS)
        url,
        data=corpo,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            bruto = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as erro:
        raise TelegramErro(f"Falha ao chamar Telegram ({metodo}): {type(erro).__name__}") from None
    if not isinstance(bruto, dict) or not bruto.get("ok"):
        desc = bruto.get("description") if isinstance(bruto, dict) else "resposta inválida"
        raise TelegramErro(f"Telegram recusou {metodo}: {desc}")
    return bruto


def _dividir_texto(texto: str, limite: int = MAX_MENSAGEM) -> list[str]:
    limpo = texto.strip()
    if len(limpo) <= limite:
        return [limpo] if limpo else []
    partes: list[str] = []
    atual = limpo
    while len(atual) > limite:
        corte = atual.rfind("\n", 0, limite)
        if corte < limite // 2:
            corte = atual.rfind(" ", 0, limite)
        if corte < limite // 2:
            corte = limite
        partes.append(atual[:corte].rstrip())
        atual = atual[corte:].lstrip()
    if atual:
        partes.append(atual)
    return partes


def _limpar_ids(valores: Any) -> list[str]:
    if valores is None:
        return []
    itens = re.split(r"[\n,;]+", valores) if isinstance(valores, str) else list(valores)
    saida: list[str] = []
    vistos: set[str] = set()
    for item in itens:
        limpo = str(item or "").strip().removeprefix("tg:")
        if re.fullmatch(r"\d{5,20}", limpo) and limpo not in vistos:
            vistos.add(limpo)
            saida.append(limpo)
    return saida


class TelegramBot:
    """Gerencia configuração, envio e loop de long polling do bot oficial do Telegram."""

    def __init__(
        self,
        arquivo_token: Path = ARQUIVO_TOKEN,
        arquivo_config: Path = ARQUIVO_CONFIG,
        arquivo_grupos: Path = ARQUIVO_GRUPOS,
        *,
        chamar_api: ChamadorApi | None = None,
        cadastro: empresas_mod.Empresas | None = None,
    ) -> None:
        self.arquivo_token = arquivo_token
        self.arquivo_config = arquivo_config
        self.arquivo_grupos = arquivo_grupos
        self._chamar = chamar_api or _chamar_api_padrao
        self._cadastro = cadastro
        self._trava = threading.Lock()
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        self._pendentes: dict[str, dict[str, Any]] = {}
        self.on_grupo_chamado: CallbackGrupo | None = None
        self.on_privado: CallbackPrivado | None = None

    def _ler_token(self) -> str:
        try:
            return self.arquivo_token.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _gravar_token(self, token: str) -> None:
        self.arquivo_token.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.arquivo_token.with_suffix(".next")
        tmp.touch(mode=0o600)
        tmp.chmod(0o600)
        tmp.write_text(token.strip(), encoding="utf-8")
        tmp.replace(self.arquivo_token)

    def _ler_config(self) -> dict[str, Any]:
        try:
            dados = json.loads(self.arquivo_config.read_text(encoding="utf-8"))
            return dados if isinstance(dados, dict) else {}
        except (OSError, ValueError):
            return {}

    def _gravar_config(self, cfg: dict[str, Any]) -> None:
        self.arquivo_config.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.arquivo_config.with_suffix(".next")
        tmp.touch(mode=0o600)
        tmp.chmod(0o600)
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.arquivo_config)

    def grupos_vistos(self) -> list[dict[str, Any]]:
        try:
            dados = json.loads(self.arquivo_grupos.read_text(encoding="utf-8"))
            if isinstance(dados, list):
                return [g for g in dados if isinstance(g, dict) and g.get("chat")]
        except (OSError, ValueError):
            pass
        return []

    def _registrar_grupo_visto(self, chat: str, nome: str) -> None:
        with self._trava:
            atuais = {str(g["chat"]): g for g in self.grupos_vistos()}
            atuais[chat] = {"chat": chat, "nome": nome or chat, "canal": "telegram"}
            self.arquivo_grupos.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.arquivo_grupos.with_suffix(".next")
            tmp.write_text(json.dumps(list(atuais.values()), ensure_ascii=False, indent=1))
            tmp.replace(self.arquivo_grupos)

    def estado(self) -> dict[str, Any]:
        cfg = self._ler_config()
        tem_token = bool(self._ler_token())
        return {
            "configurado": tem_token,
            "ativo": bool(cfg.get("ativo")) and tem_token,
            "rodando": self._thread is not None and self._thread.is_alive(),
            "bot_username": str(cfg.get("bot_username") or ""),
            "bot_nome": str(cfg.get("bot_nome") or ""),
            "chats_pessoais": list(cfg.get("chats_pessoais") or []),
            "grupos_vistos": self.grupos_vistos(),
            "pendentes": list(self._pendentes.values())[:20],
        }

    def salvar(
        self,
        *,
        token: str = "",
        ativo: bool = True,
        chats_pessoais: Any = None,
    ) -> dict[str, Any]:
        cfg = self._ler_config()
        token_limpo = str(token or "").strip()
        if token_limpo:
            if ":" not in token_limpo or len(token_limpo) < 20:
                raise TelegramErro("Token do Telegram inválido (cole o token do @BotFather).")
            me = self._chamar(token_limpo, "getMe", {}, 15.0).get("result") or {}
            self._gravar_token(token_limpo)
            cfg["bot_username"] = str(me.get("username") or "")
            cfg["bot_nome"] = str(me.get("first_name") or "")
            cfg["bot_id"] = int(me.get("id") or 0)
        elif not self._ler_token():
            raise TelegramErro("Informe o token do bot gerado pelo @BotFather.")

        cfg["ativo"] = bool(ativo)
        if chats_pessoais is not None:
            cfg["chats_pessoais"] = _limpar_ids(chats_pessoais)
            for uid in cfg["chats_pessoais"]:
                self._pendentes.pop(uid, None)
        self._gravar_config(cfg)
        if cfg["ativo"]:
            self.iniciar()
        else:
            self.parar()
        return self.estado()

    def desconectar(self) -> dict[str, Any]:
        self.parar()
        with contextlib.suppress(OSError):
            self.arquivo_token.unlink()
        self._gravar_config({"ativo": False, "chats_pessoais": []})
        self._pendentes.clear()
        return self.estado()

    def enviar(self, chat: str, texto: str, *, responder_a: str = "") -> dict[str, Any]:
        token = self._ler_token()
        if not token:
            raise TelegramErro("Bot do Telegram não configurado.")
        destino = chat_id_bruto(chat)
        ultimo: dict[str, Any] = {}
        reply_id = int(responder_a) if str(responder_a or "").isdigit() else None
        for idx, pedaco in enumerate(_dividir_texto(texto)):
            corpo: dict[str, Any] = {"chat_id": destino, "text": pedaco}
            if idx == 0 and reply_id is not None:
                corpo["reply_to_message_id"] = reply_id
            ultimo = self._chamar(token, "sendMessage", corpo, 20.0)
        return ultimo

    def baixar_arquivo(self, file_id: str, destino: Path) -> Path | None:
        token = self._ler_token()
        if not token or not file_id:
            return None
        info = self._chamar(token, "getFile", {"file_id": file_id}, 15.0).get("result") or {}
        if int(info.get("file_size") or 0) > MAX_ARQUIVO_BYTES:
            return None
        file_path = str(info.get("file_path") or "").lstrip("/")
        if not file_path:
            return None
        url = f"{API_BASE}/file/bot{token}/{urllib.parse.quote(file_path)}"
        try:
            with urllib.request.urlopen(url, timeout=30.0) as resp:  # noqa: S310
                conteudo = resp.read(MAX_ARQUIVO_BYTES + 1)
        except (urllib.error.URLError, OSError):
            return None
        if len(conteudo) > MAX_ARQUIVO_BYTES:
            return None
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(conteudo)
        return destino

    def _foi_chamado(
        self,
        texto: str,
        msg: dict[str, Any],
        bot_username: str,
        bot_id: int,
        responder_sem_chamar: bool,
    ) -> tuple[bool, str]:
        if responder_sem_chamar:
            return True, texto.strip()
        if bot_username and f"@{bot_username.lower()}" in texto.lower():
            limpo = re.sub(rf"@{re.escape(bot_username)}\b", "", texto, flags=re.I).strip()
            return True, limpo or texto.strip()
        reply_from = (msg.get("reply_to_message") or {}).get("from") or {}
        if bot_id and int(reply_from.get("id") or 0) == bot_id:
            return True, texto.strip()
        if CHAMADO_RE.match(texto):
            return True, CHAMADO_RE.sub("", texto, count=1).strip() or texto.strip()
        return False, ""

    def tratar_update(self, update: dict[str, Any]) -> str:
        """Processa um update do Telegram. Retorna ação tomada (`grupo`, `privado`, `ignorado`)."""
        msg = update.get("message")
        if not isinstance(msg, dict):
            return "ignorado"
        chat_obj = msg.get("chat") or {}
        remetente_obj = msg.get("from") or {}
        if remetente_obj.get("is_bot"):
            return "ignorado"
        chat_id = chat_obj.get("id")
        if chat_id is None:
            return "ignorado"
        chat_tipo = str(chat_obj.get("type") or "")
        chat_chave = f"tg:{chat_id}"
        user_id = str(remetente_obj.get("id") or "")
        nome_quem = " ".join(
            p
            for p in (
                str(remetente_obj.get("first_name") or "").strip(),
                str(remetente_obj.get("last_name") or "").strip(),
            )
            if p
        ) or str(remetente_obj.get("username") or user_id)
        texto = str(msg.get("text") or msg.get("caption") or "").strip()
        msg_id = str(msg.get("message_id") or "")
        cfg = self._ler_config()

        if chat_tipo == "private":
            autorizados = set(cfg.get("chats_pessoais") or [])
            if user_id not in autorizados:
                self._pendentes[user_id] = {
                    "id": user_id,
                    "nome": nome_quem,
                    "em": time.time(),
                }
                return "nao_autorizado"
            if texto and self.on_privado is not None:
                self.on_privado(chat_chave, texto, msg_id)
                return "privado"
            return "ignorado"

        if chat_tipo not in ("group", "supergroup"):
            return "ignorado"

        self._registrar_grupo_visto(chat_chave, str(chat_obj.get("title") or chat_chave))
        cadastro = self._cadastro or empresas_mod.PADRAO
        achado = cadastro.grupo_ativo(chat_chave)
        if achado is None:
            return "ignorado"
        empresa, grupo = achado

        chamado, texto_limpo = self._foi_chamado(
            texto,
            msg,
            str(cfg.get("bot_username") or ""),
            int(cfg.get("bot_id") or 0),
            bool(grupo.responder_sem_chamar),
        )
        doc = msg.get("document")
        arquivo_salvo = ""
        if isinstance(doc, dict) and doc.get("file_id"):
            nome_arq = Path(str(doc.get("file_name") or "documento")).name
            if Path(nome_arq).suffix.lower() in EXTENSOES_DOCS:
                destino = cadastro.pasta / empresa.id / "arquivos" / f"tg-{msg_id}-{nome_arq}"
                if salvo := self.baixar_arquivo(str(doc["file_id"]), destino):
                    arquivo_salvo = str(salvo)
                    if not chamado and grupo.responder_sem_chamar:
                        chamado = True

        if not chamado or (not texto_limpo and not arquivo_salvo):
            return "ignorado"

        evento: dict[str, Any] = {
            "tipo": "grupo_chamado",
            "canal": "telegram",
            "chat": chat_chave,
            "evento": f"tg-{chat_id}-{msg_id}",
            "responder_a": msg_id,
            "quem": nome_quem,
            "remetente": user_id,
            "texto": texto_limpo or f"Analise o arquivo enviado: {Path(arquivo_salvo).name}",
            "hora": int(msg.get("date") or time.time()),
            **({"arquivo": arquivo_salvo} if arquivo_salvo else {}),
        }
        if self.on_grupo_chamado is not None:
            self.on_grupo_chamado(evento)
            return "grupo"
        return "ignorado"

    def iniciar(self) -> bool:
        cfg = self._ler_config()
        if not self._ler_token() or not cfg.get("ativo"):
            return False
        with self._trava:
            if self._thread is not None and self._thread.is_alive():
                return True
            self._parar.clear()
            self._thread = threading.Thread(
                target=self._loop_polling, name="telegram-polling", daemon=True
            )
            self._thread.start()
            return True

    def parar(self) -> None:
        self._parar.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=2.0)
        self._thread = None

    def _loop_polling(self) -> None:
        backoff = 2.0
        while not self._parar.is_set():
            token = self._ler_token()
            cfg = self._ler_config()
            if not token or not cfg.get("ativo"):
                return
            offset = int(cfg.get("ultimo_update_id") or 0) + 1 if cfg.get("ultimo_update_id") else 0
            params: dict[str, Any] = {"timeout": 25, "allowed_updates": ["message"]}
            if offset > 0:
                params["offset"] = offset
            try:
                resp = self._chamar(token, "getUpdates", params, 35.0)
                backoff = 2.0
                updates = resp.get("result") or []
                ultimo_id = int(cfg.get("ultimo_update_id") or 0)
                for upd in updates:
                    if not isinstance(upd, dict):
                        continue
                    uid = int(upd.get("update_id") or 0)
                    if uid > ultimo_id:
                        ultimo_id = uid
                    try:
                        self.tratar_update(upd)
                    except Exception:
                        log.exception("telegram: erro ao tratar update %s", uid)
                if ultimo_id > int(cfg.get("ultimo_update_id") or 0):
                    cfg["ultimo_update_id"] = ultimo_id
                    self._gravar_config(cfg)
            except TelegramErro as erro:
                log.warning("telegram polling: %s (tentando em %.0fs)", erro, backoff)
                self._parar.wait(backoff)
                backoff = min(backoff * 2.0, 60.0)


PADRAO = TelegramBot()
