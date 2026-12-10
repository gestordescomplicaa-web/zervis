"""Entrar na conta de um agente pelo painel, sem terminal na máquina (ADR 0035).

O "Entrar" abria uma janela de terminal com o login do agente. Num servidor não há janela, e o
login da assinatura do Claude Code e do Codex ficava impossível pelo painel (teste na VPS,
16/10/2026). Agora o login roda aqui, num pseudo-terminal, e a tela recebe só o texto limpo e os
links, com um campo para colar o código:

- Claude Code: `claude auth login` mostra o link e pede o código ("Paste code here").
- Codex: `codex login --device-auth` mostra o link e o código de uso único, e espera.
- Antigravity (ADR 0151): o `agy` abre num menu de login; o Zé escolhe o Google, o link aparece, e a
  página do Google mostra o código para colar. O `agy` não fecha depois de entrar: o login vale
  quando ele mesmo passa a responder a cota (`agy usage`).

O agente grava o próprio login na pasta da conta, como faria no terminal; o Zé não vê a senha nem
guarda o código.
"""

import re
import shutil
import threading
import time
from pathlib import Path

from zervis.cerebro import contas
from zervis.oficina.terminal import Terminal

# CSI (cores, cursor), OSC (o hiperlink do Claude: ESC ] 8 ;; url ESC \) e o resto de controle.
_CONTROLE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-_]|\r")
# Em terminais largos (colunas=2000 para não quebrar o link do Google), divisórias TUI de 2000
# traços enchiam o buffer e cortavam o link antes de chegar ao painel.
_BORDA = re.compile(r"[─━═]{20,}")
_LINK = re.compile(r"https://[^\s\x1b\x07\"'<>]+")
TEXTO_MAX = 4000  # o fim do que o agente escreveu: o link e o pedido do código cabem com folga
MENU_DO_GOOGLE = "login method"  # o menu do primeiro login do agy: Enter escolhe o Google OAuth


def limpar(bruto: bytes) -> str:
    sem_controle = _CONTROLE.sub("", bruto.decode(errors="replace"))
    return _BORDA.sub("────────", sem_controle)


def links(texto: str) -> list[str]:
    vistos: dict[str, None] = {}
    for achado in _LINK.findall(texto):
        vistos.setdefault(achado.rstrip(".,;)"), None)
    return list(vistos)


def comando(conta: contas.Conta) -> list[str]:
    """O login do próprio agente, na pasta da conta."""
    comandos = {
        "antigravity": ["agy"],  # o Google pede o login dentro do próprio agy
        "claude": ["claude", "auth", "login"],
        "codex": ["codex", "login", "--device-auth"],  # link + código na tela, sem navegador
        "opencode": ["opencode", "auth", "login"],
    }
    agente = comandos.get(conta.agente)
    if agente is None:
        raise contas.ContaErro(f"Agente desconhecido: {conta.agente}.")
    if shutil.which(agente[0]) is None:
        raise contas.ContaErro(f"{contas.NOMES.get(conta.agente, conta.agente)} indisponível.")
    return list(agente)


class Logins:
    """Um login em andamento por conta; abrir de novo recomeça."""

    def __init__(self) -> None:
        self._terminais: dict[str, Terminal] = {}
        self._trava = threading.Lock()
        self._codigo_enviado: set[str] = set()  # o Antigravity: só então vale conferir o login

    def abrir(self, conta: contas.Conta) -> None:
        conta.onde.mkdir(parents=True, exist_ok=True, mode=0o700)  # o Codex recusa pasta que falta
        ambiente = {**conta.ambiente(), "BROWSER": "true", "NO_COLOR": "1"}  # nada de abrir janela
        with self._trava:
            if (antigo := self._terminais.pop(conta.id, None)) is not None:
                antigo.encerrar(espera_s=2)
            # O link do Google passa de 600 caracteres: numa linha só, para o painel achá-lo.
            largura = 2000 if conta.agente == "antigravity" else 200
            self._terminais[conta.id] = Terminal(
                comando(conta), Path.home(), ambiente, colunas=largura, linhas=40
            )
            self._codigo_enviado.discard(conta.id)
        if conta.agente == "antigravity":
            threading.Thread(
                target=self._escolher_o_google, args=(conta.id,), name="login-agy", daemon=True
            ).start()

    def _escolher_o_google(self, id_: str, prazo_s: float = 30.0) -> None:
        """O menu do agy ("Select login method"): Enter escolhe o Google, a primeira opção."""
        fim = time.monotonic() + prazo_s
        while time.monotonic() < fim:
            t = self._terminais.get(id_)
            if t is None or not t.vivo:
                return
            if MENU_DO_GOOGLE in limpar(t.ler(t.inicio, 0)[1]).lower():
                t.escrever(b"\r")
                return
            time.sleep(0.3)

    def ler(self, id_: str, espera_s: float = 2.0) -> dict[str, object]:
        t = self._terminais.get(id_)
        if t is None:
            return {"ativo": False, "texto": "", "links": [], "codigo": None}
        _, _, vivo = t.ler(t.fim, espera_s if t.vivo else 0)
        _, bruto, _ = t.ler(t.inicio, 0)
        limpo = limpar(bruto)
        texto = limpo[-TEXTO_MAX:]
        achados = links(limpo)
        codigo = t.codigo
        if vivo and id_ in self._codigo_enviado and id_.startswith("antigravity:"):
            from zervis.oficina import antigravity

            antigravity.esquecer()
            if antigravity.cota() is not None:  # entrou: o agy já responde a cota da conta
                codigo = 0
        return {"ativo": vivo, "texto": texto, "links": achados, "codigo": codigo}

    def escrever(self, id_: str, texto: str) -> None:
        t = self._terminais.get(id_)
        if t is None or not t.vivo:
            raise contas.ContaErro("O login não está em andamento.")
        if len(texto) > 2000 or "\n" in texto or "\r" in texto:
            raise contas.ContaErro("Código inválido.")
        t.escrever(texto.strip().encode() + b"\r")
        self._codigo_enviado.add(id_)

    def fechar(self, id_: str) -> None:
        with self._trava:
            t = self._terminais.pop(id_, None)
        if t is not None:
            t.encerrar(espera_s=2)


PADRAO = Logins()  # os agentes acham o programa pelo PATH que o Zé montou (agentes_nativos)
