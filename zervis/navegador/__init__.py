"""O navegador do Zé ao lado da conversa (ADR 0143, docs/plano-navegador.md).

- `instalacao`: o Playwright MCP com versão e integridade fixas, ligado sozinho na conversa;
- `tela`: a tela ao vivo e os cliques de quem assume, pelo CDP do Chromium do Zé;
- `controle`: quem manda agora (o Zé, pausado ou quem usa) e o passo em que ele está;
- `gravacao` e `roteiros`: quem usa faz a tarefa, o Zé grava e propõe o roteiro (ADR 0145);
- `arquivos`: o anexo que vai para um site e o arquivo que um site gera para quem usa.

A leitura enxuta das páginas, as máscaras de segredo e a política de aprovação continuam em
`zervis/cerebro/navegador.py`, que vale também para quem liga o navegador pelo `mcp.toml`.
"""

import logging
import threading
from collections.abc import Callable
from typing import Any

from zervis.cerebro import navegador as politica
from zervis.navegador import arquivos, instalacao, janela, roteiros, tela
from zervis.navegador.controle import Controle

log = logging.getLogger(__name__)
CONTROLE = Controle()  # um só navegador do Zé, um só controle
# Põe uma mensagem do Zé no chat (o texto e o que vai junto, como o cartão do roteiro). O núcleo
# liga ao subir; sem ele (nos testes), a proposta fica guardada e nada vai ao chat.
REGISTRAR: Callable[[str, dict[str, Any]], object] | None = None
# Os lotes (uma lista, o roteiro uma vez por linha): ligados ao subir, com as skills.
RODADA: Any = None


def ligar(conversas: Any, skills: Any) -> None:
    """Na subida: as mensagens do Zé no chat (o roteiro proposto, o lote) e a rodada dos lotes."""
    from zervis.navegador import lote

    global REGISTRAR, RODADA

    def registrar(texto: str, extra: dict[str, Any]) -> object:
        return conversas.registrar("", texto, None, extra)

    REGISTRAR = registrar
    RODADA = lote.Rodada(lambda nome: roteiros.ler(skills, nome), CONTROLE, registrar)
    janela.regras()  # a janela do navegador nasce na área do Zé, nunca por cima (ADR 0143, 14)


def depois(nome: str, resposta: Any) -> Any | None:
    """Gancho PostToolUse do cérebro: o que o site baixou vai para o chat (os arquivos da
    resposta de agora), e a resposta, enxuta, vai ao modelo (`cerebro/navegador.ajustar`)."""
    if nome.startswith(politica.PREFIXO):
        blocos = resposta.get("content") if isinstance(resposta, dict) else resposta
        textos = (
            [resposta]
            if isinstance(resposta, str)
            else [str(b.get("text", "")) for b in blocos or [] if isinstance(b, dict)]
            if isinstance(blocos, list)
            else []
        )
        for texto in textos:
            try:
                CONTROLE.baixados.extend(arquivos.recolher(texto))
            except OSError as erro:
                log.warning("navegador: arquivo baixado não recolhido: %s", erro)
    return politica.ajustar(nome, resposta)


def gravar(pedido: str = "") -> str | None:
    """Começa a gravar um roteiro na página aberta. None se deu; senão, o motivo."""
    if falta := instalacao.falta():
        return falta
    aba = tela.pagina()
    if aba is None:
        return "O navegador está fechado: abra antes a página onde a tarefa começa."
    CONTROLE.gravar(pedido, str(aba.get("url", "")), str(aba.get("id", "")))
    tela.quem("voce")
    return None


def concluir(descartar: bool = False) -> int | None:
    """Acaba a gravação e, se não for descartada, monta a proposta em segundo plano; pronta, a
    mensagem do Zé com o cartão vai ao chat. Devolve quantos passos foram gravados (None se não
    havia gravação)."""
    gravacao = CONTROLE.concluir(descartar)
    tela.quem("ze")
    if gravacao is None:
        return None
    passos = gravacao.lista()
    if descartar:
        return len(passos)
    if not any(p.get("acao") != "abrir" for p in passos):
        return 0  # só a página do começo: nada a propor
    _propor(passos, gravacao.pedido, "Gravei {n} passos. Confira o roteiro antes de salvar.")
    return len(passos)


def guardar_tarefa(id_: str) -> int:
    """Guardar como roteiro uma tarefa que o Zé fez: a proposta vem ao chat, como a da gravação.
    Devolve quantos passos a tarefa tem."""
    tarefa = roteiros.ler_tarefa(id_)
    passos = list(tarefa["passos"])
    _propor(
        passos,
        str(tarefa.get("pedido", "")),
        "Montei o roteiro desta tarefa, com {n} passos. Confira antes de salvar.",
    )
    return len(passos)


def _propor(passos: list[dict[str, Any]], pedido: str, frase: str) -> None:
    """A proposta em segundo plano (uma consulta ao modelo); pronta, a mensagem do Zé com o
    cartão vai ao chat."""
    CONTROLE.propondo = True

    def montar() -> None:
        try:
            proposta = roteiros.propor(passos, pedido)
            if REGISTRAR is not None:
                REGISTRAR(frase.format(n=len(proposta["passos"])), {"roteiro": proposta["id"]})
        except Exception:
            log.exception("roteiro: a proposta não saiu")
            if REGISTRAR is not None:
                REGISTRAR("Não consegui montar o roteiro desta tarefa.", {})
        finally:
            CONTROLE.propondo = False

    threading.Thread(target=montar, name="roteiro-propor", daemon=True).start()


def estado() -> dict[str, Any]:
    """O que o painel e o `navegador_estado` mostram."""
    falta = instalacao.falta()
    return {
        "disponivel": not falta,
        "falta": falta,
        **(tela.situacao() if not falta else {"aberto": False, "endereco": "", "titulo": ""}),
        **CONTROLE.estado(),
    }
