"""Formatação nativa para WhatsApp, avisos de execução em andamento e jitter de relatórios.

Modelos de linguagem costumam devolver Markdown completo (`### Título`, `**negrito**`, tabelas
`| a | b |`, links `[texto](url)`) que quebra no WhatsApp. Este módulo normaliza qualquer resposta
corporativa para texto limpo que o WhatsApp renderiza nativamente (`*negrito*`, bullets `•`,
blocos sem tabelas quebradas), mantendo trechos de código intactos.
"""

from __future__ import annotations

import hashlib
import re

_BLOCO_CODIGO = re.compile(r"```[\s\S]*?```")
_SEPARADOR_TABELA = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")
_CABECALHO_MD = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_LINK_MD = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_NEGRITO_AST = re.compile(r"\*\*(.+?)\*\*")
_NEGRITO_UND = re.compile(r"__(.+?)__")
_LISTA_MD = re.compile(r"^(\s*)[-*]\s+(.+)$")
_LINHAS_VAZIAS = re.compile(r"\n{3,}")


def _celulas_tabela(linha: str) -> list[str]:
    bruta = linha.strip()
    if bruta.startswith("|"):
        bruta = bruta[1:]
    if bruta.endswith("|"):
        bruta = bruta[:-1]
    return [c.strip() for c in bruta.split("|")]


def _converter_tabelas(texto: str) -> str:
    """Transforma tabelas Markdown (`| col | val |`) em itens legíveis para WhatsApp."""
    linhas = texto.splitlines()
    saida: list[str] = []
    i = 0
    while i < len(linhas):
        if i + 1 < len(linhas) and "|" in linhas[i] and _SEPARADOR_TABELA.match(linhas[i + 1]):
            cab = _celulas_tabela(linhas[i])
            i += 2
            while i < len(linhas) and "|" in linhas[i] and linhas[i].strip():
                vals = _celulas_tabela(linhas[i])
                pares = [
                    (cab[idx] if idx < len(cab) else "", vals[idx])
                    for idx in range(len(vals))
                    if vals[idx]
                ]
                if len(pares) == 2:
                    saida.append(f"• *{pares[0][1]}* — {pares[1][1]}")
                elif pares:
                    partes = [f"*{k}:* {v}" if k else v for k, v in pares]
                    saida.append("• " + " · ".join(partes))
                i += 1
            continue
        saida.append(linhas[i])
        i += 1
    return "\n".join(saida)


def _formatar_trecho(trecho: str) -> str:
    texto = _converter_tabelas(trecho)
    texto = _LINK_MD.sub(r"\1 (\2)", texto)
    texto = _NEGRITO_AST.sub(r"*\1*", texto)
    texto = _NEGRITO_UND.sub(r"*\1*", texto)
    linhas_finais: list[str] = []
    for linha in texto.splitlines():
        if m_cab := _CABECALHO_MD.match(linha):
            titulo = m_cab.group(1).strip().strip("*")
            linhas_finais.append(f"*{titulo}*" if titulo else "")
            continue
        if m_lst := _LISTA_MD.match(linha):
            linhas_finais.append(f"{m_lst.group(1)}• {m_lst.group(2)}")
            continue
        linhas_finais.append(linha.rstrip())
    return "\n".join(linhas_finais)


def formatar_whatsapp(texto: str) -> str:
    """Converte Markdown comum em texto limpo para leitura no WhatsApp."""
    bruto = (texto or "").strip()
    if not bruto:
        return ""
    partes: list[str] = []
    pos = 0
    for bloco in _BLOCO_CODIGO.finditer(bruto):
        if bloco.start() > pos:
            partes.append(_formatar_trecho(bruto[pos : bloco.start()]))
        partes.append(bloco.group(0))
        pos = bloco.end()
    if pos < len(bruto):
        partes.append(_formatar_trecho(bruto[pos:]))
    junto = "".join(partes)
    return _LINHAS_VAZIAS.sub("\n\n", junto).strip()


def aviso_em_andamento(quem: str, modo_execucao: bool = False) -> str:
    """Aviso curto enviado ao grupo quando uma consulta/execução MCP ou App demora."""
    nome = " ".join((quem or "").split())[:40]
    saud = f"Recebi seu pedido, {nome}" if nome else "Recebi seu pedido"
    if modo_execucao:
        return (
            f"{saud} — estou consultando e processando nos sistemas da empresa. "
            "Assim que finalizar, envio o resultado aqui."
        )
    return f"{saud} — estou consultando os sistemas da empresa e já te retorno aqui."


def aviso_na_fila(quem: str, posicao: int = 1) -> str:
    """Aviso imediato quando outro pedido do mesmo grupo já está em andamento (FIFO)."""
    nome = " ".join((quem or "").split())[:40]
    saud = f"Recebi seu pedido, {nome}" if nome else "Recebi seu pedido"
    if posicao <= 1:
        return (
            f"{saud} — estou finalizando a solicitação anterior deste grupo e você já é o "
            "próximo da fila."
        )
    return (
        f"{saud} — estou finalizando as solicitações anteriores deste grupo "
        f"(posição {posicao} na fila) e já te respondo."
    )


AVISO_LIMITE_HORA = (
    "Este grupo atingiu o limite de respostas desta hora. "
    "Aguarde alguns minutos ou fale com o gestor."
)
AVISO_TEMPO_ESGOTADO = (
    "A consulta demorou mais do que o limite e foi interrompida. "
    "Tente detalhar melhor o pedido ou peça ajuda ao gestor."
)
_BANNERS_PROVEDOR = (
    "individual quota reached",
    "quota reached",
    "quota exceeded",
    "please upgrade your subscription",
    "usage limit reached",
    "rate limit exceeded",
    "exhausted your capacity",
    "out of extra usage",
    "not signed in",
    "please sign in",
    "authentication required",
    "not logged in",
)


def eh_erro_provedor_cru(texto: str) -> bool:
    """True quando a resposta é um banner cru de cota/login do provedor (nunca enviar ao grupo)."""
    limpo = (texto or "").strip()
    if not limpo or len(limpo) > 400:
        return False
    baixo = limpo.lstrip("⚠\ufe0f! \t\n").lower()
    if any(b in baixo for b in _BANNERS_PROVEDOR):
        return True
    return "quota" in baixo and "resets in" in baixo


def jitter_relatorio_s(empresa_id: str, grupo_id: str, maximo_s: float = 12.0) -> float:
    """Atraso determinístico por `(empresa, grupo)` para espalhar relatórios agendados no mesmo
    minuto e evitar rajada de envios simultâneos no WhatsApp."""
    if maximo_s <= 0:
        return 0.0
    h = int(hashlib.sha256(f"{empresa_id}:{grupo_id}".encode()).hexdigest()[:8], 16)
    return round((h % 1000) / 1000.0 * maximo_s, 2)
