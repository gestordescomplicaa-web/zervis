"""O navegador do Zé ao lado da conversa (ADR 0143, docs/plano-navegador.md).

- `instalacao`: o Playwright MCP com versão e integridade fixas, ligado sozinho na conversa;
- `tela`: a tela ao vivo e os cliques de quem assume, pelo CDP do Chromium do Zé;
- `controle`: quem manda agora (o Zé, pausado ou quem usa) e o passo em que ele está.

A leitura enxuta das páginas, as máscaras de segredo e a política de aprovação continuam em
`zervis/cerebro/navegador.py`, que vale também para quem liga o navegador pelo `mcp.toml`.
"""

from typing import Any

from zervis.navegador import instalacao, tela
from zervis.navegador.controle import Controle

CONTROLE = Controle()  # um só navegador do Zé, um só controle


def estado() -> dict[str, Any]:
    """O que o painel e o `navegador_estado` mostram."""
    falta = instalacao.falta()
    return {
        "disponivel": not falta,
        "falta": falta,
        **(tela.situacao() if not falta else {"aberto": False, "endereco": "", "titulo": ""}),
        **CONTROLE.estado(),
    }
