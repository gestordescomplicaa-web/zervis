"""O navegador do Zé ao lado da conversa (ADR 0143, docs/plano-navegador.md).

- `instalacao`: o Playwright MCP com versão e integridade fixas, ligado sozinho na conversa;
- `tela`: a tela ao vivo e os cliques de quem assume, pelo CDP do Chromium do Zé;
- `controle`: quem manda agora (o Zé, pausado ou quem usa) e o passo em que ele está;
- `gravacao` e `roteiros`: quem usa faz a tarefa, o Zé grava e propõe o roteiro (ADR 0145), e
  o que deu certo vira roteiro quando quem usa responde "Funcionou?" (`aprender`, ADR 0147);
- `arquivos`: o anexo que vai para um site e o arquivo que um site gera para quem usa.

A leitura enxuta das páginas, as máscaras de segredo e a política de aprovação continuam em
`zervis/cerebro/navegador.py`, que vale também para quem liga o navegador pelo `mcp.toml`.
"""

import logging
import threading
from collections.abc import Callable
from typing import Any

from zervis.cerebro import navegador as politica
from zervis.navegador import aprender, arquivos, instalacao, janela, roteiros, tela
from zervis.navegador.controle import Controle

log = logging.getLogger(__name__)
CONTROLE = Controle()  # um só navegador do Zé, um só controle
# Põe uma mensagem do Zé no chat (o texto e o que vai junto, como o cartão do roteiro). O núcleo
# liga ao subir; sem ele (nos testes), a proposta fica guardada e nada vai ao chat.
REGISTRAR: Callable[[str, dict[str, Any]], object] | None = None
# Os lotes (uma lista, o roteiro uma vez por linha): ligados ao subir, com as skills.
RODADA: Any = None
SKILLS: Any = None  # onde os roteiros ficam (ligadas ao subir)


def ligar(conversas: Any, skills: Any) -> None:
    """Na subida: as mensagens do Zé no chat (o roteiro proposto, o lote) e a rodada dos lotes."""
    from zervis.navegador import lote

    global REGISTRAR, RODADA, SKILLS

    def registrar(texto: str, extra: dict[str, Any]) -> object:
        return conversas.registrar("", texto, None, extra)

    REGISTRAR, SKILLS = registrar, skills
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
        # A ferramenta que voltou com erro não fez nada na página: não vira passo (ADR 0147).
        erro = (isinstance(resposta, dict) and bool(resposta.get("isError"))) or any(
            t.lstrip().startswith("### Error") for t in textos
        )
        CONTROLE.depois(nome, erro)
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


def responder(
    id_: str, resultado: str, observacao: str | None = None, pular: bool = False
) -> dict[str, Any]:
    """A resposta de quem usa ao "Funcionou?" de uma tarefa (ADR 0147), pelo chat ou pela voz:
    o cartão no estado novo. O "Não" com o que deu errado também vai à Atividade como correção,
    que a revisão em segundo plano lê."""
    from zervis import atividade

    if SKILLS is None:
        raise roteiros.RoteiroErro("Os roteiros não estão ligados.")
    cartao = aprender.responder(SKILLS, id_, resultado, observacao, pular)
    if resultado == "nao" and observacao and cartao.get("estado") not in ("campo", "erro"):
        pedido = str(roteiros.ler_tarefa(id_).get("pedido", ""))
        atividade.PADRAO.registrar("correcao", f"Navegador: {observacao}", pedido=pedido)
    return cartao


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
