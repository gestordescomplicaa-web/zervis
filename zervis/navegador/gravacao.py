"""A gravação de um roteiro (ADR 0145): quem usa faz a tarefa no navegador do Zé, e cada gesto vira
um passo pelo papel e pelo nome do elemento, não pela posição na tela.

Os gestos chegam por `tela.entrada` (o clique, o texto, as teclas, o endereço, voltar), que acha
o elemento pelo CDP antes de repassar o gesto. Aqui fica só a regra de como os gestos viram
passos, sem CDP, para dar para provar sem navegador:

- o texto de um campo é o valor final dele (o que ficou depois do Backspace), não as teclas;
- clicar num campo e logo digitar nele é um passo só ("Digitar ... em ...");
- senha (e código de verificação) nunca é gravada: o passo fica marcado como de login;
- rolar, setas e Home/End não viram passo: na repetição, o elemento é procurado pelo nome.
"""

import re
import threading
import time
from typing import Any, NamedTuple

_GUARDADO = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}-(.+)")
LIMITE = 200  # passos numa gravação: mais que isso, a tarefa é outra
CAMPOS = {"textbox", "searchbox", "combobox", "spinbutton"}  # papéis em que se digita
TECLAS = {"Enter", "Tab", "Escape"}  # as que viram passo; Backspace e Delete mudam o valor


class Alvo(NamedTuple):
    """O elemento de um passo, como a árvore de acessibilidade o vê."""

    papel: str
    nome: str
    segredo: bool = False  # senha ou código de verificação: o texto nunca é guardado


def endereco_curto(url: str) -> str:
    texto = str(url or "").split("://", 1)[-1].removeprefix("www.")
    return texto[:-1] if texto.endswith("/") else texto


def _nome(alvo: dict[str, Any]) -> str:
    nome = str(alvo.get("nome") or "")
    if nome:
        return f'"{nome}"'
    return {"button": "um botão sem nome", "link": "um link sem nome"}.get(
        str(alvo.get("papel")), "um elemento sem nome"
    )


def frase(passo: dict[str, Any]) -> str:
    """O passo como quem usa lê, no infinitivo (é uma receita)."""
    acao = passo.get("acao")
    alvo = passo.get("alvo") or {}
    match acao:
        case "abrir":
            return f"Abrir {endereco_curto(passo.get('url', ''))}"
        case "clicar":
            return f"Clicar em {_nome(alvo)}"
        case "digitar":
            if alvo.get("segredo"):
                return f"Digitar a senha em {_nome(alvo)} · não gravada"
            return f'Digitar "{passo.get("texto", "")}" em {_nome(alvo)}'
        case "escolher":
            return f'Escolher "{passo.get("texto", "")}" em {_nome(alvo)}'
        case "tecla":
            return f"Apertar {passo.get('tecla')}"
        case "voltar":
            return "Voltar à página anterior"
        case "aba":
            return f"Ir para a aba de {endereco_curto(passo.get('url', '')).split('/', 1)[0]}"
        case "enviar":
            return f'Enviar "{nome_do_anexo(str(passo.get("texto", "")))}"'
        case "esperar":
            sumir = " sumir" if passo.get("sumir") else ""
            return f'Esperar "{passo.get("texto", "")}"{sumir}'
    return "Passo"


def nome_do_anexo(texto: str) -> str:
    """O anexo guardado (AAAAMMDD-HHMMSS-xxxxxx-nome.ext) pelo nome com que quem usa o mandou; o
    caminho de uma cópia, pelo nome do arquivo."""
    base = texto.replace("\\", "/").rsplit("/", 1)[-1]
    achado = _GUARDADO.fullmatch(base)
    return achado[1] if achado else base


class Gravacao:
    """Os passos de uma gravação em andamento. Os gestos chegam da linha do painel; o estado é
    lido pela do Zé: tudo passa pela trava."""

    def __init__(self, pedido: str = "", endereco: str = "", aba: str = "") -> None:
        self._trava = threading.Lock()
        self.pedido = pedido  # o que quem usa disse ao começar ("vou te mostrar como...")
        self.inicio = time.time()
        self.passos: list[dict[str, Any]] = []
        self._aba = aba
        if endereco and endereco.startswith(("http://", "https://")):
            self.passos.append({"acao": "abrir", "url": endereco})

    def _por(self, passo: dict[str, Any]) -> None:
        if len(self.passos) < LIMITE:
            self.passos.append(passo)

    def na_aba(self, aba: str, url: str) -> None:
        """Antes de cada gesto: se a aba em uso mudou (o site abriu outra), vira um passo."""
        with self._trava:
            if aba and self._aba and aba != self._aba:
                self._por({"acao": "aba", "url": url})
            self._aba = aba or self._aba

    def abrir(self, url: str) -> None:
        with self._trava:
            self._por({"acao": "abrir", "url": url})

    def voltar(self) -> None:
        with self._trava:
            self._por({"acao": "voltar"})

    def clicar(self, alvo: Alvo | None) -> None:
        if alvo is None:
            return
        with self._trava:
            self._por({"acao": "clicar", "alvo": alvo._asdict()})

    def digitar(self, alvo: Alvo | None, valor: str | None) -> None:
        """O valor de agora do campo: o mesmo campo seguido troca o valor; o clique que o abriu
        some (digitar já é ir até o campo)."""
        if alvo is None:
            return
        dado = alvo._asdict()
        with self._trava:
            ultimo = self.passos[-1] if self.passos else None
            antes = (ultimo or {}).get("alvo") or {}
            mesmo = (antes.get("papel"), antes.get("nome")) == (alvo.papel, alvo.nome)
            if ultimo and mesmo and ultimo["acao"] in ("clicar", "digitar"):
                self.passos.pop()
            passo: dict[str, Any] = {"acao": "digitar", "alvo": dado}
            if not alvo.segredo:
                passo["texto"] = str(valor or "")
            self._por(passo)

    def tecla(self, tecla: str) -> None:
        if tecla in TECLAS:
            with self._trava:
                self._por({"acao": "tecla", "tecla": tecla})

    def foto(self) -> dict[str, Any]:
        """O que o painel mostra: os passos em frase e o começo (para o relógio)."""
        with self._trava:
            return {"inicio": self.inicio, "passos": [frase(p) for p in self.passos]}

    def lista(self) -> list[dict[str, Any]]:
        with self._trava:
            return [dict(p) for p in self.passos]
