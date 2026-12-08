"""Cofre do navegador do Zé: credenciais preenchidas pelo servidor, sem passar pelo modelo.

Os segredos ficam em `~/.config/zervis/cofre.json` (permissão `0600`). O cérebro só enxerga o
índice (`chave`, `rotulo`, `dominios` e nomes dos campos — nunca os valores). Ao preencher um
campo, o servidor confere o domínio real da aba aberta no Chromium (via CDP), gera o código TOTP
na hora se o campo for `totp`, e injeta o valor diretamente no elemento focado sem registrar no
histórico do modelo, nos roteiros ou nos logs.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import struct
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from zervis import lugares

ARQUIVO = lugares.CONFIG / "cofre.json"
CHAVE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
CAMPO_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
DOMINIO_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$"
)
LOCAIS = frozenset({"localhost", "127.0.0.1", "::1"})
PUBLICOS = frozenset({"usuario", "email", "login"})


class CofreErro(ValueError):
    """Erro do cofre (mensagem segura, nunca contém segredos)."""


def normalizar_chave(texto: str) -> str:
    chave = re.sub(r"[^a-z0-9_-]+", "-", texto.strip().lower()).strip("-_")[:40]
    if not CHAVE_RE.fullmatch(chave):
        raise CofreErro("Chave do cofre inválida (use letras, números, hífen ou sublinhado).")
    return chave


def normalizar_campo(texto: str) -> str:
    campo = re.sub(r"[^a-z0-9_-]+", "_", texto.strip().lower()).strip("-_")[:32]
    if not CAMPO_RE.fullmatch(campo):
        raise CofreErro("Nome de campo inválido no cofre.")
    return campo


def normalizar_dominios(itens: list[str] | str) -> list[str]:
    brutos = re.split(r"[\s,;]+", itens) if isinstance(itens, str) else list(itens)
    saida: list[str] = []
    for bruto in brutos:
        texto = str(bruto or "").strip().lower()
        if not texto:
            continue
        if "://" in texto:
            texto = (urlsplit(texto).hostname or "").lower()
        else:
            texto = texto.split("/", 1)[0].split(":", 1)[0]
        texto = texto.rstrip(".")
        if not texto or "*" in texto or not DOMINIO_RE.fullmatch(texto):
            raise CofreErro(f"Domínio inválido no cofre: {bruto!r}.")
        if texto not in saida:
            saida.append(texto)
    if not saida:
        raise CofreErro("Informe pelo menos um domínio autorizado para a entrada do cofre.")
    return saida


def dominio_permitido(url: str, dominios: list[str]) -> str | None:
    """Devolve o host real da aba se autorizado para `dominios`, ou None caso contrário."""
    partes = urlsplit(str(url or "").strip())
    host = (partes.hostname or "").lower().rstrip(".")
    if not host:
        return None
    if partes.scheme != "https" and not (partes.scheme == "http" and host in LOCAIS):
        return None
    for permitido in dominios:
        d = permitido.lower().rstrip(".")
        if host == d or host.endswith("." + d):
            return host
    return None


def codigo_totp(segredo: str, agora: float | None = None, passo_s: int = 30) -> str:
    """Código TOTP de 6 dígitos (RFC 6238, SHA-1) em biblioteca padrão."""
    limpo = re.sub(r"[\s-]+", "", segredo).upper()
    if not limpo:
        raise CofreErro("Segredo TOTP vazio.")
    faltando = (-len(limpo)) % 8
    try:
        chave = base64.b32decode(limpo + ("=" * faltando), casefold=True)
    except ValueError:
        raise CofreErro("Segredo TOTP inválido (esperado Base32).") from None
    contador = int((time.time() if agora is None else agora) // passo_s)
    digesto = hmac.new(chave, struct.pack(">Q", contador), hashlib.sha1).digest()
    deslocamento = digesto[-1] & 0x0F
    numero = (struct.unpack(">I", digesto[deslocamento : deslocamento + 4])[0] & 0x7FFFFFFF) % 10**6
    return f"{numero:06d}"


class Cofre:
    """Armazenamento local `0600` das credenciais do navegador."""

    def __init__(self, arquivo: Path | None = None) -> None:
        self.arquivo = arquivo or ARQUIVO
        self._trava = threading.Lock()

    def _ler_bruto(self) -> dict[str, dict[str, Any]]:
        try:
            dados = json.loads(self.arquivo.read_text())
        except (OSError, ValueError):
            return {}
        if not isinstance(dados, dict):
            return {}
        return {str(k): v for k, v in dados.items() if isinstance(v, dict)}

    def _gravar_bruto(self, dados: dict[str, dict[str, Any]]) -> None:
        self.arquivo.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporario = self.arquivo.with_suffix(".tmp")
        temporario.touch(mode=0o600)
        os.chmod(temporario, 0o600)
        temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2))
        os.chmod(temporario, 0o600)
        temporario.replace(self.arquivo)

    def _resumo(self, chave: str, item: dict[str, Any]) -> dict[str, Any]:
        bruto = item.get("campos")
        campos: dict[str, Any] = bruto if isinstance(bruto, dict) else {}
        return {
            "chave": chave,
            "rotulo": str(item.get("rotulo") or chave),
            "dominios": list(item.get("dominios") or []),
            "campos": sorted(str(k) for k, v in campos.items() if str(v or "")),
            "atualizado": float(item.get("atualizado") or 0),
        }

    def listar_seguro(self) -> list[dict[str, Any]]:
        """Apenas metadados (chave, rótulo, domínios e nomes dos campos) — nunca os segredos."""
        with self._trava:
            bruto = self._ler_bruto()
        return [self._resumo(k, bruto[k]) for k in sorted(bruto)]

    def salvar(
        self,
        chave: str,
        rotulo: str,
        dominios: list[str] | str,
        campos: dict[str, str],
    ) -> dict[str, Any]:
        slug = normalizar_chave(chave or rotulo)
        nome = " ".join(str(rotulo or slug).split())[:80] or slug
        lista_dominios = normalizar_dominios(dominios)
        if not isinstance(campos, dict):
            raise CofreErro("Campos inválidos no cofre.")
        with self._trava:
            bruto = self._ler_bruto()
            anteriores = bruto.get(slug, {}).get("campos")
            novos: dict[str, str] = dict(anteriores) if isinstance(anteriores, dict) else {}
            for k, v in campos.items():
                campo = normalizar_campo(k)
                valor = str(v or "")
                if not valor:
                    continue
                if campo == "totp":
                    codigo_totp(valor)  # valida Base32 antes de salvar
                novos[campo] = valor
            if not novos:
                raise CofreErro("Preencha pelo menos um campo para salvar no cofre.")
            bruto[slug] = {
                "rotulo": nome,
                "dominios": lista_dominios,
                "campos": novos,
                "atualizado": round(time.time(), 2),
            }
            self._gravar_bruto(bruto)
            return self._resumo(slug, bruto[slug])

    def remover(self, chave: str) -> None:
        slug = normalizar_chave(chave)
        with self._trava:
            bruto = self._ler_bruto()
            if slug not in bruto:
                raise CofreErro(f"Entrada '{slug}' não encontrada no cofre.")
            del bruto[slug]
            self._gravar_bruto(bruto)

    def resolver_valor(self, chave: str, campo: str, url_atual: str) -> tuple[str, str, str]:
        """Devolve `(valor, rotulo, host)` apenas se a aba aberta está num domínio autorizado."""
        slug = normalizar_chave(chave)
        nome_campo = normalizar_campo(campo)
        with self._trava:
            bruto = self._ler_bruto()
        entrada = bruto.get(slug)
        if entrada is None:
            raise CofreErro(f"Entrada '{slug}' não existe no cofre.")
        dominios = [str(d) for d in entrada.get("dominios") or []]
        host = dominio_permitido(url_atual, dominios)
        if host is None:
            raise CofreErro(
                f"Recusado: o site aberto não está nos domínios autorizados de '{slug}' "
                f"({', '.join(dominios)})."
            )
        bruto_campos = entrada.get("campos")
        campos: dict[str, Any] = bruto_campos if isinstance(bruto_campos, dict) else {}
        bruto_valor = str(campos.get(nome_campo) or "")
        if not bruto_valor:
            raise CofreErro(f"Campo '{nome_campo}' não está salvo em '{slug}'.")
        valor = codigo_totp(bruto_valor) if nome_campo == "totp" else bruto_valor
        return valor, str(entrada.get("rotulo") or slug), host

    def mascarar_texto(self, texto: str) -> str:
        """Segunda barreira: oculta qualquer segredo ativo do cofre caso apareça na página."""
        if not texto:
            return texto
        with self._trava:
            bruto = self._ler_bruto()
        segredos: list[str] = []
        for entrada in bruto.values():
            campos = entrada.get("campos")
            if not isinstance(campos, dict):
                continue
            for nome, valor in campos.items():
                if nome in PUBLICOS:
                    continue
                s = str(valor or "")
                if len(s) >= 6:
                    segredos.append(s)
        for segredo in sorted(set(segredos), key=len, reverse=True):
            if segredo in texto:
                texto = texto.replace(segredo, "[cofre oculto]")
        return texto


PADRAO = Cofre()
