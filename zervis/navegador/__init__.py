"""O navegador do Zé ao lado da conversa (ADR 0143, docs/plano-navegador.md).

- `instalacao`: o Playwright MCP com versão e integridade fixas, ligado sozinho na conversa;
- `tela`: a tela ao vivo e os cliques de quem assume, pelo CDP do Chromium do Zé;
- `controle`: quem manda agora (o Zé, pausado ou quem usa) e o passo em que ele está;
- `gravacao` e `roteiros`: quem usa faz a tarefa, o Zé grava e propõe o roteiro (ADR 0145).

A leitura enxuta das páginas, as máscaras de segredo e a política de aprovação continuam em
`zervis/cerebro/navegador.py`, que vale também para quem liga o navegador pelo `mcp.toml`.
"""

import logging
import threading
from collections.abc import Callable
from typing import Any

from zervis.navegador import instalacao, roteiros, tela
from zervis.navegador.controle import Controle

log = logging.getLogger(__name__)
CONTROLE = Controle()  # um só navegador do Zé, um só controle
# Põe uma mensagem do Zé no chat (o texto e o que vai junto, como o cartão do roteiro). O núcleo
# liga ao subir; sem ele (nos testes), a proposta fica guardada e nada vai ao chat.
REGISTRAR: Callable[[str, dict[str, Any]], object] | None = None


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
    CONTROLE.propondo = True

    def montar() -> None:
        try:
            proposta = roteiros.propor(passos, gravacao.pedido)
            texto = f"Gravei {len(proposta['passos'])} passos. Confira o roteiro antes de salvar."
            if REGISTRAR is not None:
                REGISTRAR(texto, {"roteiro": proposta["id"]})
        except Exception:
            log.exception("roteiro: a proposta não saiu")
            if REGISTRAR is not None:
                REGISTRAR("Não consegui montar o roteiro desta gravação.", {})
        finally:
            CONTROLE.propondo = False

    threading.Thread(target=montar, name="roteiro-propor", daemon=True).start()
    return len(passos)


def estado() -> dict[str, Any]:
    """O que o painel e o `navegador_estado` mostram."""
    falta = instalacao.falta()
    return {
        "disponivel": not falta,
        "falta": falta,
        **(tela.situacao() if not falta else {"aberto": False, "endereco": "", "titulo": ""}),
        **CONTROLE.estado(),
    }
