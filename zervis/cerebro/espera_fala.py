"""Avisos de espera contextuais durante execuções demoradas do cérebro.

Até 26/12/2026, o cérebro completo falava "Só um momento." ou "Um instante." aos 3 s em quase
todo pedido (92,5% dos turnos medidos em 30 dias), inclusive em respostas e ações curtas.

Agora:
- respostas curtas e ações rápidas (volume, brilho, lembrete, foco, tema, janela, conversa) não
  interrompem aos 3 s: só avisam se realmente travarem (`PRAZO_CURTO_S = 10 s`);
- pedidos que exigem consulta ou execução mais longa (pesquisa, WhatsApp, sessões de código,
  navegador, histórico, marketing) aguardam `PRAZO_EXECUCAO_S = 5 s` antes de avisar;
- quando o aviso é realmente necessário, ele explica o que está sendo feito — usando a ferramenta
  em execução em `andamento.PADRAO` ou o assunto real do pedido — em vez de repetir "Só um momento."
"""

from __future__ import annotations

import re
import unicodedata

from zervis.cerebro.base import AVISOS_DE_ESPERA
from zervis.rosto import andamento

PRAZO_EXECUCAO_S = 5.0  # consulta/execução pesada: se sair em até 5 s, responde direto sem aviso
PRAZO_CURTO_S = 10.0  # ação curta ou conversa: quase nunca interrompe com aviso

_FALADO = re.compile(r"^\s*(?:\[[^\]]*\]\s*|\([^)]*\)\s*)*")
_BLOCO_LEMBRANCA = re.compile(r"\[Lembrança automática[\s\S]*?\[/Lembrança\]\s*", re.IGNORECASE)
_BLOCO_MEMORIA = re.compile(
    r"\[Memória e skills atualizadas agora[^\]]*\][\s\S]*?(?=\n\n(?!-|#|\s)|\Z)\s*",
    re.IGNORECASE,
)

# Ações rápidas locais/leves: costumam responder curto e rápido; não merecem aviso aos 5 s.
_ACOES_CURTAS = frozenset(
    {
        "volume",
        "brilho",
        "musica",
        "som",
        "tema",
        "papel",
        "lembrete",
        "lembra",
        "lembre",
        "foco",
        "frente",
        "pausa",
        "pause",
        "conclui",
        "janela",
        "silencioso",
        "mudo",
        "hora",
        "horas",
        "data",
        "modelo",
        "cerebro",
    }
)

# Categorias que realmente costumam executar ferramentas lentas ou raciocinar por vários segundos.
_CATEGORIAS: tuple[tuple[str, frozenset[str], tuple[str, ...]], ...] = (
    (
        "pesquisa",
        frozenset(
            {
                "pesquisa",
                "pesquise",
                "pesquisar",
                "internet",
                "noticia",
                "noticias",
                "cnpj",
                "preco",
                "dolar",
                "clima",
                "previsao",
                "tempo",
                "concorrente",
                "concorrentes",
                "compara",
                "comparar",
            }
        ),
        ("Estou pesquisando aqui, já te respondo.", "Consultando isso na internet agora."),
    ),
    (
        "whatsapp",
        frozenset(
            {
                "whatsapp",
                "zap",
                "mensagem",
                "mensagens",
                "lead",
                "leads",
                "ligacao",
                "ligacoes",
                "ligar",
                "liga",
                "responde",
                "responder",
                "grupo",
                "grupos",
            }
        ),
        ("Conferindo o WhatsApp aqui.", "Deixa eu olhar suas mensagens."),
    ),
    (
        "sessao",
        frozenset(
            {
                "sessao",
                "sessoes",
                "codigo",
                "projeto",
                "projetos",
                "pr",
                "pull",
                "branch",
                "commit",
                "testes",
                "bug",
                "erro",
                "corrigir",
                "corrige",
                "implementa",
                "revisa",
                "revisar",
                "codex",
                "claude",
                "antigravity",
                "tarefa",
                "tarefas",
            }
        ),
        ("Verificando a sessão de código aqui.", "Deixa eu conferir o projeto."),
    ),
    (
        "navegador",
        frozenset(
            {
                "navegador",
                "site",
                "pagina",
                "link",
                "nota",
                "notas",
                "planilha",
                "excel",
                "csv",
                "lote",
                "roteiro",
                "portal",
                "cadastro",
                "formulario",
                "emitir",
                "emite",
            }
        ),
        ("Acessando no navegador agora.", "Deixa eu abrir e conferir na página."),
    ),
    (
        "historico",
        frozenset(
            {
                "historico",
                "conversamos",
                "falamos",
                "ontem",
                "anteontem",
                "semana",
                "lembrar",
                "memoria",
                "anotado",
            }
        ),
        ("Puxando do histórico aqui.", "Deixa eu conferir nas nossas notas."),
    ),
    (
        "marketing",
        frozenset(
            {
                "video",
                "videos",
                "reels",
                "instagram",
                "post",
                "posts",
                "carrossel",
                "blog",
                "artigo",
                "prospeccao",
                "prospectar",
                "visitas",
                "google",
                "analytics",
            }
        ),
        ("Conferindo os dados de marketing aqui.", "Estou levantando isso para você."),
    ),
)

AVISOS_GERAIS = (
    "Estou analisando aqui, já te respondo.",
    "Estou executando aqui, já te retorno.",
)

_TODOS_AVISOS: frozenset[str] = frozenset(
    {
        *AVISOS_DE_ESPERA,
        *AVISOS_GERAIS,
        *(frase for _, _, frases in _CATEGORIAS for frase in frases),
        *(f"{rotulo}." for rotulo in andamento.ROTULOS.values()),
    }
)


def texto_do_usuario(pedido: str) -> str:
    """Extrai a fala real do usuário, sem blocos de lembrança, memória ou carimbo de hora."""
    limpo = _BLOCO_LEMBRANCA.sub("", pedido or "")
    limpo = _BLOCO_MEMORIA.sub("", limpo)
    m = _FALADO.match(limpo)
    return limpo[m.end() :].strip() if m else limpo.strip()


def _palavras(texto: str) -> list[str]:
    sem_acento = unicodedata.normalize("NFKD", texto.casefold())
    limpo = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", limpo)


def _categoria(pedido: str) -> tuple[str, tuple[str, ...]] | None:
    palavras = set(_palavras(texto_do_usuario(pedido)))
    if not palavras:
        return None
    for nome, termos, frases in _CATEGORIAS:
        if palavras & termos:
            return nome, frases
    return None


def eh_pedido_pesado(pedido: str) -> bool:
    """True quando o pedido provavelmente envolve execução ou consulta mais longa."""
    palavras = _palavras(texto_do_usuario(pedido))
    if not palavras:
        return False
    if _categoria(pedido) is not None:
        return True
    if len(palavras) <= 7 and (set(palavras) & _ACOES_CURTAS):
        return False
    return len(palavras) >= 14


def prazo_para(pedido: str, base_execucao_s: float = PRAZO_EXECUCAO_S) -> float:
    """Quanto esperar antes de dizer um aviso de espera. Ações curtas esperam bem mais."""
    if eh_pedido_pesado(pedido):
        return base_execucao_s
    return max(PRAZO_CURTO_S, base_execucao_s * 2.0)


def ferramenta_em_curso(desde_wall: float) -> str:
    """Rótulo da ferramenta realmente rodando agora em `andamento.PADRAO`, ou ""."""
    estado = andamento.PADRAO.para_tela()
    rotulo = str(estado.get("rotulo") or "").strip()
    ts = float(estado.get("ts") or 0.0)
    if not rotulo or rotulo == "Pensando na resposta" or ts < desde_wall:
        return ""
    return rotulo if rotulo.endswith((".", "!", "?")) else f"{rotulo}."


def escolher(pedido: str, indice: int, desde_wall: float = 0.0) -> str:
    """Escolhe uma frase curta e contextual para avisar que o Zé está executando/raciocinando."""
    if desde_wall > 0 and (ativa := ferramenta_em_curso(desde_wall)):
        return ativa
    if achado := _categoria(pedido):
        _, frases = achado
        return frases[indice % len(frases)]
    return AVISOS_GERAIS[indice % len(AVISOS_GERAIS)]


def eh_aviso(texto: str) -> bool:
    """Reconhece qualquer aviso de espera (contextual ou legado) para telemetria de latência."""
    limpo = texto.strip()
    return limpo in _TODOS_AVISOS
