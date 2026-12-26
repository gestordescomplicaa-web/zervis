"""O navegador do Zé (08/10/2026): o Playwright MCP num Chromium próprio, em segundo plano.

Como o `browser` do Hermes Agent (Chromium headless lido pela árvore de acessibilidade, janela só
quando pedem), mas pelo servidor MCP oficial da Microsoft (Apache-2.0), ligado em
`~/.config/zervis/mcp.toml` como `[servidores.navegador]`; nenhum código copiado.

Regras desta camada, por cima da aprovação falada de todo MCP externo:
- livre (`livres`): abrir endereço, voltar, ler a página, procurar texto, print, esperar, abas,
  passar o mouse, fechar;
- sem pergunta, os passos de uma tarefa que não têm efeito fora da tela (ADR 0143,
  `autoaprovar`): clicar num link, aba ou botão comum, digitar sem enviar, preencher, escolher
  uma opção, rolar, enviar uma busca. Vale também no turno "de fora": o que uma página consegue
  fazer o Zé fazer sem o "sim" é o mesmo que ele faria navegando;
- **o pedido autoriza a tarefa** (ADR 0143, ponto 12): quando quem usa manda fazer algo ("tira
  a nota", "cadastra", "preenche e envia", "invente os dados até dar certo"), os passos da tarefa
  rodam sem perguntar, inclusive digitar o que o Zé inventou, o Enter, os avisos da página e o
  clique que é o objetivo (Emitir, Enviar, Salvar). Continua pedindo o "sim": pagar, comprar,
  transferir, assinar, apagar, cancelar e sair quando o pedido não diz isso; a senha (nunca é
  digitada); um alvo que a última leitura não conhece (falhar fechado);
- pergunta falada, num pedido que só olha ("vê", "mostra", "procura"): o que tem efeito (o nome
  do botão ou do campo diz: enviar, comprar, pagar, publicar, emitir, salvar, apagar...), o
  Enter fora de uma busca, digitar o que não veio do pedido, responder avisos, arrastar;
- recusado antes de perguntar: rodar código na página, enviar ou soltar arquivos.
A decisão é pelo que o elemento é na página (o papel e o nome na última leitura, `lembrar_alvos`),
não pela descrição que o modelo escreveu. O perfil é separado do Chromium do usuário.

O que volta do navegador passa por `ajustar` antes do modelo (gancho PostToolUse do ClaudeBrain),
como o `browser_tool_snapshot` do Hermes, com três melhorias:
- enxuga a árvore de acessibilidade (sem `[cursor=pointer]`, sem embrulhos `generic` vazios,
  `[ref=…]` só no que se clica ou preenche, endereços curtos): a mesma página, bem menos texto;
- mascara segredos (campos de senha, chaves de API, tokens, cartões que passam no Luhn);
- corta em LIMITE caracteres numa quebra de linha, grava a leitura inteira e avisa como seguir
  com `navegador_continuar`, junto com o índice das seções que ficaram de fora (o Hermes só dá
  o número da linha). Abrir uma página já devolve o esboço dela (títulos e o que dá para clicar
  ou preencher), sem precisar de outro passo para saber o que tem lá.
"""

import hashlib
import logging
import re
import unicodedata
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.memoria import anexos

log = logging.getLogger(__name__)
SERVIDOR = "navegador"
PREFIXO = f"mcp__{SERVIDOR}__"
PROIBIDAS = {
    "browser_run_code_unsafe": "rodar código na página",
    "browser_evaluate": "rodar código na página",
    "browser_drop": "soltar arquivos na página",
}
ROLAGEM = {"PageDown", "PageUp", "Home", "End", "ArrowDown", "ArrowUp"}
LIMITE = 15_000  # o mesmo teto do Hermes (browser.snapshot_threshold): uns 4 mil tokens
ESBOCO = 4_000  # o esboço que acompanha a página aberta
SAIDA = lugares.ESTADO / "navegador"  # --output-dir do mcp.toml
LEITURAS = SAIDA / "leituras"
# As cópias dos anexos que quem usa mandou para um site (`navegador/arquivos.py`): o único lugar
# de onde o navegador envia um arquivo.
ENVIOS = SAIDA / "envios"
CONTINUAR = "navegador_continuar"

# Papéis da árvore em que se clica ou escreve: só estes guardam o [ref=…] (é o que as
# ferramentas usam como alvo); nos demais ele só ocupa espaço.
INTERATIVOS = {
    "link", "button", "textbox", "searchbox", "combobox", "checkbox", "radio", "option",
    "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "switch", "slider", "spinbutton",
    "listbox", "treeitem", "iframe",
}  # fmt: skip
EMBRULHOS = {"generic", "group", "none", "presentation"}
_LINHA = re.compile(r"^(\s*)- ([a-zA-Z]+)\b(.*)$")
_REF = re.compile(r" \[ref=[^\]]+\]")
_NOTA = re.compile(r'\s*"\[?\d{1,3}\]?"')
_SNAPSHOT_ARQUIVO = re.compile(r"\[Snapshot\]\(([^)]+\.yml)\)")

_SEGREDOS = [
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]
_CAMPO_SECRETO = re.compile(
    r'^(\s*- (?:textbox|searchbox) "[^"]*(?:senha|password|passe|pin|cvv|cvc|token|secret)[^"]*"'
    r"[^:]*:\s*)(.+)$",
    re.IGNORECASE,
)
_CARTAO = re.compile(r"\b(?:\d[ -]?){13,19}\b")

# O que tem efeito fora da tela, pelo nome do botão, link ou campo (ADR 0143): pergunta antes.
# Os verbos como aparecem num botão (o infinitivo e o imperativo); na dúvida, pergunta.
EFEITO = re.compile(
    r"(?i)\b(?:"
    r"enviar|envie|mandar|mande|comprar|compre|pagar|pague|finalizar|finalize|confirmar|"
    r"confirme|publicar|publique|postar|poste|emitir|emita|gerar|gere|criar|crie|salvar|"
    r"salve|gravar|grave|excluir|exclua|apagar|apague|deletar|remover|remova|transferir|"
    r"transfira|assinar|assine|concluir|conclua|cadastrar|cadastre|registrar|registre|"
    r"agendar|agende|reservar|reserve|contratar|contrate|cancelar|cancele|aceitar|aceite|"
    r"autorizar|autorize|aprovar|aprove|doar|inscrever|inscreva|sair|desconectar|instalar|"
    r"instale|baixar|baixe|anexar|anexe|responder|responda|encaminhar|encaminhe|solicitar|"
    r"solicite|pix|boleto|send|submit|buy|purchase|checkout|pay|publish|post|save|delete|"
    r"remove|transfer|sign|confirm|finish|complete|register|book|reserve|cancel|accept|"
    r"authorize|approve|donate|subscribe|logout|install|download|upload|attach|reply|"
    r"forward|order"
    r")\b"
)
# Enviar o que se digitou só vale sem pergunta numa busca (a caixa de busca, o campo de
# endereço ou cidade de um mapa): no resto, o Enter pode mandar uma mensagem.
BUSCAS = {"searchbox", "combobox"}
BUSCA = re.compile(
    r"(?i)busca|pesquis|procur|search|origem|destino|partida|chegada|endere[cç]o|cidade|local"
)
NAVEGAR = {"Tab", "Escape", "ArrowLeft", "ArrowRight"}
_ALVO = re.compile(r'^\s*- ([a-zA-Z]+)(?: "((?:[^"\\]|\\.)*)")?[^\n]*\[ref=([^\]]+)\]')
MAXIMO_ALVOS = 5000
_ALVOS: dict[str, tuple[str, str]] = {}  # ref -> (papel, nome), das leituras da página
# ref -> a posição entre os elementos de mesmo papel e nome na leitura inteira da página: o
# Convertio tem dois "Converter" (o menu e o botão), e o roteiro precisa clicar no certo.
_ORDEM: dict[str, int] = {}
# O clique também chega por seletor do Playwright, no lugar da referência: o texto que a página
# mostra sem referência (o "Selecionar arquivos" do Convertio é um <span>) só se alcança assim.
# Pelo texto ou pelo papel e nome, o seletor diz em que clica, e vale a mesma regra; com
# `>> nth=N` no fim (o primeiro de dois iguais) também. CSS, XPath, regex, uma cadeia e o texto
# com barra invertida (um escape esconderia a palavra) não dizem: o clique pergunta.
_NTH = re.compile(r"\s*>>\s*nth=-?\d+\s*$")
_SELETOR_TEXTO = re.compile(
    r"""(?:internal:)?text=(?:"([^"\\]+)"[is]?|'([^'\\]+)'[is]?|([^"'/>\\][^>\\]*))"""
)
_SELETOR_PAPEL = re.compile(
    r"""(?:internal:)?role=([a-z]+)\s*\[\s*name\s*=\s*(?:"([^"\\]+)"|'([^'\\]+)')\s*[is]?\s*\]"""
)
_DIGITADO = [""]  # o papel do último campo em que o Zé digitou (decide o Enter depois dele)
# Os últimos pedidos de quem usa (o de agora e os dois antes, para "pronto, continua"). Digitar
# sem perguntar só vale para o que veio deles: uma página consegue ler um campo enquanto ele é
# preenchido, então um dado que ninguém pediu para digitar (o CPF da memória, um texto que a
# própria página sugeriu) pede o "sim" antes.
_PEDIDOS: deque[set[str]] = deque(maxlen=3)
_PALAVRA = re.compile(r"\w+")
_ANEXOS: deque[set[str]] = deque(maxlen=3)  # os anexos dos últimos pedidos (os nomes guardados)
# O pedido que vale para a tarefa, sem acento (ponto 12), e quantas mensagens de continuação
# vieram depois dele ("pronto, entrei", "continua"): elas herdam a tarefa, até MAXIMO_HERDA.
_TAREFA: list[Any] = ["", 0]
MAXIMO_HERDA = 2
# Um pedido que manda fazer (não só olhar): os verbos de ação no imperativo e no infinitivo, sem
# acento; o substantivo ("cadastro", "agenda pública", "comprovante") não conta.
ACAO = re.compile(
    r"\b(?:"
    r"tir[ae]|tirar|emit[ae]|emitir|ger[ae]|gerar|fa[cz]a|faz|fazer|preench[ae]|preencher|"
    r"envi[ae]|enviar|mand[ae]|mandar|cadastr[ae]|cadastrar|cri[ae]|criar|salv[ae]|salvar|"
    r"registr[ae]|registrar|lanc[ae]|lancar|publiqu?e|publicar|post[ae]|postar|agend[ae]|"
    r"agendar|marque|marcar|reserv[ae]|reservar|respond[ae]|responder|solicit[ae]|solicitar|"
    r"finaliz[ae]|finalizar|conclu[ai]|concluir|confirm[ae]|confirmar|aprov[ae]|aprovar|"
    r"atualiz[ae]|atualizar|alter[ae]|alterar|mud[ae]|mudar|troqu?e|trocar|ativ[ae]|ativar|"
    r"desativ[ae]|desativar|configur[ae]|configurar|inscrev[ae]|inscrever|complet[ae]|"
    r"completar|resolv[ae]|resolver|submet[ae]|submeter|invent[ae]|inventar|inventando|"
    r"baix[ae]|baixar|compr[ae]|comprar|pag[ua]e?|pagar|transfir[ae]|transferir|assin[ae]|"
    r"assinar|exclu[ai]|excluir|apagu?[ae]|apagar|delet[ae]|deletar|remov[ae]|remover|"
    r"cancel[ae]|cancelar|instal[ae]|instalar|anex[ae]|anexar|sobe|suba|subir|carreg[ue]e?|"
    r"carregar|upload"
    r")\b"
)
# Um pedido que só olha: troca a tarefa por uma sem autorização.
OLHAR = re.compile(
    r"\b(?:v[eê]|veja|ver|mostr[ae]|mostrar|procur[ae]|procurar|pesquis[ae]|pesquisar|"
    r"busc[ae]|buscar|consult[ae]|consultar|confir[ae]|conferir|olh[ae]|olhar|l[eê]|leia|ler|"
    r"qual|quais|quanto|quantos|quantas|compar[ae]|comparar|abr[ae]|abrir)\b"
)
# O que não volta e não é o objetivo comum de uma tarefa: só com a palavra no pedido. Cada par:
# o que o botão diz, e o que o pedido precisa dizer. Vale para o clique (o botão), não para o
# campo: preencher "Forma de pagamento" numa nota não é pagar.
_PEDIDO_APAGAR = (
    r"\bexclu(?:a|i|ir|sao)\b|\bapagu?(?:e|a|ar)\b|\bdelet(?:a|e|ar)\b|\bremov(?:a|e|er)\b"
)
GRAVES = [
    (
        re.compile(r"(?i)\bpag(?:ar|ue|amento)|\bpix\b|boleto|\bpay\b|checkout"),
        re.compile(r"\bpag(?:a|ue|ar|amento|amentos)\b|\bpix\b|boleto"),
    ),
    (
        re.compile(r"(?i)\bcompr(?:ar|e|a)\b|\bbuy\b|purchase|\border\b"),
        re.compile(r"\bcompr(?:a|e|ar|ando)\b"),
    ),
    (re.compile(r"(?i)transfer"), re.compile(r"\btransf(?:ira|ere|erir|erencia)\b")),
    (re.compile(r"(?i)\bdoar|donate"), re.compile(r"\bdo(?:a|e|ar)\b|\bdoacao\b")),
    (
        re.compile(r"(?i)\bcontrat(?:ar|e|a)\b|subscribe"),
        re.compile(r"\bcontrat(?:a|e|ar)\b|\bassin(?:a|e|ar)\b"),
    ),
    (re.compile(r"(?i)\bassin(?:ar|e)\b|\bsign\b"), re.compile(r"\bassin\w*")),
    (re.compile(r"(?i)exclu|apag|delet|remov|\bdelete\b|\bremove\b"), re.compile(_PEDIDO_APAGAR)),
    (re.compile(r"(?i)cancel"), re.compile(r"\bcancel\w*")),
    (
        re.compile(r"(?i)\bsair\b|desconect|logout|log out"),
        re.compile(r"\bsai(?:a|r)?\b|\bdesconect\w*"),
    ),
    (re.compile(r"(?i)instal"), re.compile(r"\binstal\w*")),
]
SENHA = re.compile(
    r"(?i)senha|password|passcode|c[oó]digo de (?:verifica|seguran)|\bpin\b|\btoken\b"
)


def _palavras(texto: str) -> set[str]:
    sem_acento = unicodedata.normalize("NFKD", texto.casefold())
    return set(_PALAVRA.findall("".join(c for c in sem_acento if not unicodedata.combining(c))))


def lembrar_pedido(texto: str) -> None:
    """Um pedido novo de quem usa: as palavras dele podem ir para os campos sem pergunta, e um
    pedido que manda fazer autoriza a tarefa (ponto 12)."""
    if texto.strip():
        _PEDIDOS.append(_palavras(texto))
        _ANEXOS.append(set(anexos.separar(texto)[1]))
        sem_acento = unicodedata.normalize("NFKD", texto.casefold())
        limpo = "".join(c for c in sem_acento if not unicodedata.combining(c))
        if ACAO.search(limpo) or OLHAR.search(limpo):
            _TAREFA[:] = [limpo, 0]  # uma tarefa nova (que manda fazer, ou só olha)
        elif _TAREFA[1] < MAXIMO_HERDA:
            _TAREFA[1] += 1  # "pronto, entrei", "continua": segue a mesma tarefa
        else:
            _TAREFA[:] = ["", 0]


def esquecer_pedidos() -> None:
    """Sem pedido nenhum (os testes, e um Zé que acabou de subir)."""
    _PEDIDOS.clear()
    _ANEXOS.clear()
    _TAREFA[:] = ["", 0]


def anexos_do_pedido() -> set[str]:
    """Os anexos que quem usa mandou nos últimos pedidos: os únicos que podem ir para um site."""
    return set().union(*_ANEXOS)


def do_envio(caminho: Any, pasta: Path | None = None) -> bool:
    """O caminho é uma cópia preparada por `navegador_anexar` (dentro de ENVIOS)."""
    raiz = (pasta or ENVIOS).resolve()
    try:
        alvo = Path(str(caminho or "")).resolve()
    except (OSError, ValueError):
        return False
    return Path(str(caminho or "")).is_absolute() and alvo.is_relative_to(raiz) and alvo.is_file()


def pedido_manda_fazer() -> bool:
    """O pedido da tarefa manda fazer algo (não só olhar): a tarefa está autorizada."""
    return bool(ACAO.search(_TAREFA[0]))


def grave_sem_pedido(nome_alvo: str) -> bool:
    """O botão faz algo que não volta (pagar, apagar, cancelar...) e o pedido não disse isso."""
    return any(
        no_botao.search(nome_alvo) and not no_pedido.search(_TAREFA[0])
        for no_botao, no_pedido in GRAVES
    )


def do_pedido(texto: Any) -> bool:
    """Todas as palavras do texto estão num pedido recente de quem usa."""
    palavras = _palavras(str(texto or ""))
    return bool(palavras) and any(palavras <= pedido for pedido in _PEDIDOS)


def _elemento(entrada: dict[str, Any]) -> str:
    return str(entrada.get("element") or "o elemento marcado").strip()


def prechecar(nome: str, entrada: dict[str, Any]) -> str | None:
    """Recusa o que nunca vai por voz; o cérebro recebe o motivo e conta ao usuário."""
    if not nome.startswith(PREFIXO):
        return None
    motivo = PROIBIDAS.get(nome.removeprefix(PREFIXO))
    if motivo:
        return f"Recusado: o navegador do Zé não pode {motivo}. Faça de outro jeito ou diga."
    caminhos = entrada.get("paths") or []
    if nome == PREFIXO + "browser_file_upload" and not all(do_envio(c) for c in caminhos):
        return (
            "Recusado: o navegador do Zé só envia a um site um anexo que quem usa mandou no "
            "chat para isso, preparado antes por navegador_anexar."
        )
    return None


def lembrar_alvos(arvore: str, inteira: bool = False) -> None:
    """Guarda o papel e o nome de cada elemento com [ref=…] de uma leitura da página; da leitura
    `inteira` (não de um trecho do browser_find), também a posição entre os iguais."""
    if len(_ALVOS) > MAXIMO_ALVOS:
        _ALVOS.clear()
        _ORDEM.clear()
    vistos: dict[tuple[str, str], int] = {}
    for linha in arvore.split("\n"):
        if m := _ALVO.match(linha):
            chave = (m[1], m[2] or "")
            _ALVOS[m[3]] = chave
            if inteira:
                _ORDEM[m[3]] = vistos.get(chave, 0)
                vistos[chave] = _ORDEM[m[3]] + 1


def alvo(ref: Any) -> tuple[str, str] | None:
    """O papel e o nome do elemento de uma referência da última leitura (para guardar a tarefa
    feita como roteiro, ADR 0145)."""
    return _ALVOS.get(str(ref or ""))


def pelo_seletor(seletor: Any) -> tuple[str, str] | None:
    """O papel e o nome que um seletor de clique diz: `text=Selecionar arquivos` (papel "text"),
    `role=button[name="Converter"]`, com ou sem `>> nth=0`. Outro seletor: None."""
    sem_nth = _NTH.sub("", str(seletor or "").strip())
    if m := _SELETOR_TEXTO.fullmatch(sem_nth):
        nome = next(g for g in m.groups() if g is not None).strip()
        return ("text", nome) if nome else None
    if m := _SELETOR_PAPEL.fullmatch(sem_nth):
        nome = (m[2] if m[2] is not None else m[3]).strip()
        return (m[1], nome) if nome else None
    return None


def _alvo_do_passo(ferramenta: str, ref: Any) -> tuple[str, str] | None:
    """O elemento de um passo: a referência da leitura e, só no clique, o seletor que diz o nome.
    Digitar segue só pela referência: o seletor não diz se o campo é de senha."""
    achado = _ALVOS.get(str(ref or ""))
    if achado is None and ferramenta == "browser_click":
        return pelo_seletor(ref)
    return achado


def alvo_do_clique(ref: Any) -> tuple[str, str] | None:
    """O elemento de um clique, para guardar a tarefa como roteiro (ADR 0147): a referência da
    leitura, ou o seletor que diz o texto (papel "text") ou o papel e o nome."""
    return _alvo_do_passo("browser_click", ref)


def posicao(ref: Any) -> int:
    """Entre os elementos de mesmo papel e nome, qual é o do passo (0: o primeiro): pela leitura
    inteira da página, ou pelo `>> nth=N` do seletor."""
    texto = str(ref or "")
    if (m := _NTH.search(texto)) and (n := re.search(r"-?\d+", m[0])):
        return max(0, int(n[0]))
    return _ORDEM.get(texto, 0)


def sem_efeito(nome: str, entrada: dict[str, Any]) -> bool:
    """O passo não muda nada fora da tela: roda sem perguntar (ADR 0143)."""
    ferramenta = nome.removeprefix(PREFIXO)
    alvo = _alvo_do_passo(ferramenta, entrada.get("target"))
    papel, nome_alvo = alvo or ("", "")
    if EFEITO.search(f"{nome_alvo} {entrada.get('element', '')}"):
        return False
    if ferramenta == "browser_click":
        return alvo is not None and not entrada.get("modifiers")
    if ferramenta == "browser_type":
        _DIGITADO[0] = papel if alvo else ""
        if alvo is None or not do_pedido(entrada.get("text")):
            return False
        return not entrada.get("submit") or papel in BUSCAS or bool(BUSCA.search(nome_alvo))
    if ferramenta == "browser_fill_form":
        campos = [c for c in entrada.get("fields") or [] if isinstance(c, dict)]
        return bool(campos) and all(
            str(c.get("target", "")) in _ALVOS
            and do_pedido(c.get("value"))
            and not EFEITO.search(str(c.get("name", "")))
            for c in campos
        )
    if ferramenta == "browser_select_option":
        return True
    if ferramenta == "browser_file_upload":
        return not entrada.get("paths")  # só fecha a janela de escolher arquivo
    if ferramenta == "browser_press_key":
        tecla = str(entrada.get("key"))
        if tecla == "Enter":
            return _DIGITADO[0] in BUSCAS
        return tecla in ROLAGEM | NAVEGAR
    return False


# Repetir um roteiro (ADR 0145): a mesma regra, para o roteiro inteiro. As ferramentas, que
# conhecem as skills, ligam a leitura dos roteiros salvos.
ROTEIRO_USAR = "mcp__jarvis__roteiro_usar"
COFRE_PREENCHER = "mcp__jarvis__navegador_cofre_preencher"
LER_ROTEIRO: Callable[[str], dict[str, Any] | None] | None = None
LOTE_RODAR = ("mcp__jarvis__roteiro_lote_rodar", "mcp__jarvis__roteiro_lote_refazer")
LER_LOTE: Callable[[str], dict[str, Any] | None] | None = None


def descrever_lote(entrada: dict[str, Any]) -> str:
    """O sim de um lote inteiro: quantas linhas, de qual roteiro, e o que cada uma faz."""
    lote = LER_LOTE(str(entrada.get("id", ""))) if LER_LOTE else None
    if lote is None:
        return "Vou rodar um lote."
    roteiro = (LER_ROTEIRO(str(lote.get("roteiro", ""))) if LER_ROTEIRO else None) or {}
    linhas = entrada.get("linhas") or [x["n"] for x in lote.get("linhas") or []]
    efeitos = [
        str((p.get("alvo") or {}).get("nome", ""))
        for p in roteiro.get("passos") or []
        if EFEITO.search(str((p.get("alvo") or {}).get("nome", "")))
    ]
    frase = f"Vou rodar o roteiro {lote.get('titulo')} em {len(linhas)} linhas"
    if efeitos:
        frase += "; cada uma clica em " + ", ".join(f'"{e}"' for e in dict.fromkeys(efeitos))
    return frase + "."


def roteiro_sem_efeito(passos: list[dict[str, Any]]) -> bool:
    """Nenhum passo do roteiro tem efeito fora da tela: nenhum elemento com nome de enviar,
    emitir, pagar e afins, nenhum arquivo enviado e o Enter só depois de digitar numa busca."""
    papel, nome_campo = "", ""
    for passo in passos:
        alvo = passo.get("alvo") or {}
        if passo.get("acao") == "enviar" or EFEITO.search(str(alvo.get("nome", ""))):
            return False  # mandar um arquivo a um site é efeito (ADR 0147)
        enter = passo.get("acao") == "tecla" and passo.get("tecla") == "Enter"
        if enter and papel not in BUSCAS and not BUSCA.search(nome_campo):
            return False
        if passo.get("acao") == "digitar":
            papel, nome_campo = str(alvo.get("papel", "")), str(alvo.get("nome", ""))
    return True


def _roteiro(entrada: dict[str, Any]) -> dict[str, Any] | None:
    return LER_ROTEIRO(str(entrada.get("nome", ""))) if LER_ROTEIRO else None


def roteiro_livre(entrada: dict[str, Any]) -> bool:
    """Roda sem perguntar: o roteiro não tem efeito fora da tela e cada valor veio do pedido
    (uma página lê o campo enquanto ele é preenchido: o ponto 5 do ADR 0143)."""
    roteiro = _roteiro(entrada)
    valores = entrada.get("valores") or {}
    if roteiro is None or not isinstance(valores, dict):
        return False
    passos = list(roteiro.get("passos") or [])
    if pedido_manda_fazer():  # o pedido autoriza a tarefa, menos o que é grave sem ele dizer

        def nome(passo: dict[str, Any]) -> str:
            return str((passo.get("alvo") or {}).get("nome", ""))

        cliques = " ".join(nome(p) for p in passos if p.get("acao") in ("clicar", "enviar"))
        digitados = [nome(p) for p in passos if p.get("acao") == "digitar"]
        return not grave_sem_pedido(cliques) and not any(SENHA.search(n) for n in digitados)
    return roteiro_sem_efeito(passos) and all(do_pedido(v) for v in valores.values())


def descrever_roteiro(entrada: dict[str, Any]) -> str:
    """A frase da aprovação: o roteiro, os valores e o que ele faz que tem efeito."""
    roteiro = _roteiro(entrada) or {}
    titulo = roteiro.get("titulo") or entrada.get("nome", "")
    rotulos = {v.get("chave"): v.get("rotulo") for v in roteiro.get("valores") or []}
    valores = entrada.get("valores") or {}
    ditos = (
        ", ".join(f"{rotulos.get(k) or k} {v}" for k, v in valores.items() if str(v).strip())
        if isinstance(valores, dict)
        else ""
    )
    efeitos = [
        str((p.get("alvo") or {}).get("nome", ""))
        for p in roteiro.get("passos") or []
        if EFEITO.search(str((p.get("alvo") or {}).get("nome", "")))
    ]
    frase = f"Vou rodar o roteiro {titulo}" + (f" com {ditos}" if ditos else "")
    if efeitos:
        frase += "; ele clica em " + ", ".join(f'"{e}"' for e in dict.fromkeys(efeitos))
    return frase + "."


def autorizado_pelo_pedido(nome: str, entrada: dict[str, Any]) -> bool:
    """Ponto 12 do ADR 0143: num pedido que manda fazer, os passos da tarefa rodam sem perguntar,
    menos o que é grave sem o pedido dizer, a senha e o alvo que a leitura não conhece."""
    if not pedido_manda_fazer():
        return False
    ferramenta = nome.removeprefix(PREFIXO)
    if ferramenta in ("browser_handle_dialog", "browser_drag", "browser_press_key"):
        return True
    if ferramenta == "browser_file_upload":
        return all(do_envio(c) for c in entrada.get("paths") or [])
    alvos: list[tuple[Any, Any]]
    if ferramenta == "browser_fill_form":
        campos = [c for c in entrada.get("fields") or [] if isinstance(c, dict)]
        alvos = [(c.get("target"), c.get("value")) for c in campos]
    elif ferramenta in ("browser_click", "browser_type", "browser_select_option", "browser_hover"):
        alvos = [(entrada.get("target"), entrada.get("text"))]
    else:
        return False
    if not alvos:
        return False
    for ref, texto in alvos:
        achado = _alvo_do_passo(ferramenta, ref)
        if achado is None:
            return False  # o alvo que a leitura não conhece: falhar fechado
        _papel, nome_alvo = achado
        clique = ferramenta == "browser_click"
        if clique and grave_sem_pedido(f"{nome_alvo} {entrada.get('element', '')}"):
            return False
        if texto is not None and (SENHA.search(nome_alvo) or mascarar(str(texto)) != str(texto)):
            return False  # senha, chave ou cartão: nunca sem quem usa
    return True


def autoaprovar(nome: str, entrada: dict[str, Any]) -> bool:
    """Os passos sem efeito fora da tela rodam sem pergunta (`sem_efeito`); num pedido que manda
    fazer, os passos da tarefa também (`autorizado_pelo_pedido`); um roteiro inteiro, quando não
    tem efeito e os valores vieram do pedido, ou o pedido manda fazer (`roteiro_livre`)."""
    if nome == ROTEIRO_USAR:
        return roteiro_livre(entrada)
    if nome == "mcp__jarvis__navegador_passos":
        from zervis.navegador import turbo

        return turbo.lote_livre(entrada)
    if not nome.startswith(PREFIXO):
        return False
    return sem_efeito(nome, entrada) or autorizado_pelo_pedido(nome, entrada)


def descrever(nome: str, entrada: dict[str, Any]) -> str | None:
    """A frase falada da aprovação, dizendo exatamente o que vai para a página."""
    if nome == ROTEIRO_USAR:
        return descrever_roteiro(entrada)
    if nome == "mcp__jarvis__navegador_passos":
        from zervis.navegador import turbo

        return turbo.descrever(entrada)
    if nome == COFRE_PREENCHER:
        return (
            f"Vou preencher {entrada.get('campo', 'o campo')} de "
            f"{entrada.get('chave', 'o cofre')} pelo Cofre no site aberto."
        )
    if nome in LOTE_RODAR:
        return descrever_lote(entrada)
    if not nome.startswith(PREFIXO):
        return None
    ferramenta = nome.removeprefix(PREFIXO)
    if ferramenta == "browser_click":
        return f"Vou clicar em {_elemento(entrada)}."
    if ferramenta == "browser_type":
        enviar = " e enviar" if entrada.get("submit") else ""
        return f'Vou digitar "{entrada.get("text", "")}" em {_elemento(entrada)}{enviar}.'
    if ferramenta == "browser_fill_form":
        campos = []
        for campo in entrada.get("fields") or []:
            if not isinstance(campo, dict):
                continue
            secreto = "senha" in str(campo.get("name", "")).casefold() or campo.get("type") in (
                "password",
            )
            valor = "uma senha" if secreto else f'"{campo.get("value", "")}"'
            campos.append(f"{campo.get('name', 'campo')} com {valor}")
        return "Vou preencher " + ("; ".join(campos) or "o formulário") + "."
    if ferramenta == "browser_select_option":
        valores = ", ".join(str(v) for v in entrada.get("values") or [])
        return f"Vou escolher {valores} em {_elemento(entrada)}."
    if ferramenta == "browser_press_key":
        return f"Vou apertar a tecla {entrada.get('key', '')} na página."
    if ferramenta == "browser_handle_dialog":
        return (
            "Vou aceitar o aviso da página."
            if entrada.get("accept")
            else "Vou recusar o aviso da página."
        )
    if ferramenta == "browser_file_upload":
        nomes = ", ".join(Path(str(c)).name for c in entrada.get("paths") or [])
        return f"Vou enviar ao site o arquivo {nomes}." if nomes else None
    if ferramenta == "browser_drag":
        return (
            f"Vou arrastar {entrada.get('startElement', 'um elemento')} "
            f"até {entrada.get('endElement', 'outro')}."
        )
    return None


def _luhn(digitos: str) -> bool:
    soma = 0
    for i, d in enumerate(reversed(digitos)):
        n = int(d) * (2 if i % 2 else 1)
        soma += n - 9 if n > 9 else n
    return soma % 10 == 0


def mascarar(texto: str) -> str:
    """Senhas, chaves, tokens e cartões viram [oculto] antes do modelo e do disco."""
    for padrao in _SEGREDOS:
        texto = padrao.sub("[oculto]", texto)

    def cartao(m: re.Match[str]) -> str:
        digitos = re.sub(r"\D", "", m[0])
        return "[cartão oculto]" if 13 <= len(digitos) <= 19 and _luhn(digitos) else m[0]

    texto = _CARTAO.sub(cartao, texto)
    from zervis.navegador import cofre

    texto = cofre.PADRAO.mascarar_texto(texto)
    return "\n".join(
        _CAMPO_SECRETO.sub(lambda m: m[1] + "[oculto]", linha) for linha in texto.split("\n")
    )


def enxugar(texto: str) -> str:
    """A árvore de acessibilidade sem o que não informa nada ao modelo."""
    saida: list[str] = []
    pular = -1  # recuo da subárvore descartada (nota de rodapé), -1 = nenhuma
    for linha in texto.split("\n"):
        linha = linha.replace(" [cursor=pointer]", "")
        recuo_atual = len(linha) - len(linha.lstrip())
        if pular >= 0:
            if recuo_atual > pular and linha.strip():
                continue
            pular = -1
        m = _LINHA.match(linha)
        if m:
            recuo, papel, resto = m.groups()
            if papel == "link" and _NOTA.match(resto):
                pular = len(recuo)  # "[3]" e o endereço dela: só ruído para quem lê em voz
                continue
            if papel not in INTERATIVOS:
                resto = _REF.sub("", resto)
            if papel in EMBRULHOS | {"superscript"} and resto.strip() in ("", ":"):
                continue  # embrulho vazio: os filhos continuam, um nível mais fundo
            linha = f"{recuo}- {papel}{resto}"
        elif linha.lstrip().startswith("- /url:"):
            endereco = linha.split(":", 1)[1].strip().strip('"')
            if endereco.startswith("#"):
                continue  # âncora da própria página
            if len(endereco) > 90:
                endereco = endereco[:87] + "…"
            linha = " " * recuo_atual + "- /url: " + endereco
        saida.append(linha)
    return "\n".join(saida)


def _titulos(linhas: list[str], inicio: int) -> list[str]:
    achados = []
    for n, linha in enumerate(linhas[inicio:], start=inicio + 1):
        m = re.match(r'\s*- heading "([^"]+)"', linha)
        if m:
            achados.append(f"linha {n}: {m[1][:60]}")
    return achados


def cortar(
    texto: str, pasta: Path = LEITURAS, dica: str = ". Ou use browser_find para um trecho"
) -> str:
    """Até LIMITE caracteres, numa quebra de linha; o resto fica gravado para continuar."""
    if len(texto) <= LIMITE:
        return texto
    linhas = texto.split("\n")
    guardado = guardar(texto, pasta)
    mantidas, total = [], 0
    for linha in linhas:
        if total + len(linha) + 1 > LIMITE - 1500:  # reserva para o aviso e o índice
            break
        mantidas.append(linha)
        total += len(linha) + 1
    seguinte = len(mantidas) + 1
    indice = _titulos(linhas, len(mantidas))
    aviso = (
        f"\n[… cortei aqui: faltam {len(linhas) - len(mantidas)} de {len(linhas)} linhas. "
        f'Para continuar: {CONTINUAR} com leitura "{guardado}" e linha {seguinte}'
    )
    if indice:
        mostrar = indice[:15] + ([f"e mais {len(indice) - 15}"] if len(indice) > 15 else [])
        aviso += ". Seções que ficaram de fora: " + "; ".join(mostrar)
    return "\n".join(mantidas) + aviso + dica + ".]"


def guardar(texto: str, pasta: Path = LEITURAS) -> str:
    """Grava a leitura inteira (já mascarada) e devolve o nome curto dela."""
    nome = hashlib.sha256(texto.encode()).hexdigest()[:10]
    try:
        pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
        (pasta / f"{nome}.txt").write_text(texto)
    except OSError:
        pass
    return nome


def continuar(leitura: str, linha: int, pasta: Path = LEITURAS) -> str:
    """O trecho seguinte de uma leitura cortada, com o mesmo teto."""
    if not re.fullmatch(r"[0-9a-f]{10}", leitura):
        raise ValueError("leitura inválida: use o nome que veio no aviso de corte")
    try:
        linhas = (pasta / f"{leitura}.txt").read_text().split("\n")
    except OSError:
        raise ValueError("essa leitura não existe mais; leia a página de novo") from None
    inicio = max(1, linha) - 1
    if inicio >= len(linhas):
        return f"A leitura tem {len(linhas)} linhas; não há nada a partir da {linha}."
    trecho, total = [], 0
    for linha_ in linhas[inicio:]:
        if total + len(linha_) + 1 > LIMITE - 300:
            break
        trecho.append(linha_)
        total += len(linha_) + 1
    fim = inicio + len(trecho)
    resto = (
        f"\n[… faltam {len(linhas) - fim} linhas: {CONTINUAR} com linha {fim + 1}.]"
        if fim < len(linhas)
        else "\n[fim da leitura]"
    )
    return f"[linhas {inicio + 1} a {fim} de {len(linhas)}]\n" + "\n".join(trecho) + resto


def esboco(arvore: str, links: int = 30) -> str:
    """Títulos, campos e botões, e os primeiros links (sem as notas "[1]"), até ESBOCO."""
    linhas, total, vistos = [], 0, 0
    for linha in enxugar(arvore).split("\n"):
        m = _LINHA.match(linha)
        if not m or m[2] not in INTERATIVOS | {"heading"}:
            continue
        if m[2] == "link":
            if vistos >= links:
                continue
            vistos += 1
        curta = linha.strip().removesuffix(":")[:140]
        if total + len(curta) > ESBOCO:
            linhas.append("… (mais itens: browser_find ou browser_snapshot)")
            break
        linhas.append(curta)
        total += len(curta) + 1
    return "\n".join(linhas)


def _snapshot_gravado(texto: str, saida: Path) -> str | None:
    m = _SNAPSHOT_ARQUIVO.search(texto)
    if not m:
        return None
    arquivo = saida / Path(m[1]).name  # o MCP grava em --output-dir; o link é relativo ao cwd
    try:
        arvore = arquivo.read_text()
        arquivo.unlink()  # cru, sem máscara: não fica no disco depois de virar esboço
    except OSError:
        return None
    return arvore


# O que um site baixou, como o Playwright MCP conta (`navegador/arquivos.recolher` lê o mesmo).
# Às vezes a seção seguinte vem colada no fim da linha ("...pdf"### Result).
BAIXOU = re.compile(r'^- Downloaded file (.+?) to "([^"\n]+)"', re.MULTILINE)


def ajustar_texto(nome: str, texto: str, saida: Path = SAIDA) -> str:
    cru = len(texto)
    texto = BAIXOU.sub(r"- Arquivo baixado: \1 (já está na conversa, para quem usa baixar)", texto)
    lembrar_alvos(texto)
    texto = mascarar(enxugar(texto))
    # Toda ação grava a leitura nova num arquivo (cru, sem máscara) e manda só o link, que o
    # cérebro não abre: ela serve à política (os alvos) e sai do disco.
    arvore = _snapshot_gravado(texto, saida)
    if arvore is not None:
        lembrar_alvos(arvore, inteira=True)
    if nome == PREFIXO + "browser_navigate" and arvore:
        texto = _SNAPSHOT_ARQUIVO.sub("(esboço abaixo)", texto)
        texto += "\n### Esboço da página (títulos e o que dá para clicar ou preencher)\n"
        texto += mascarar(esboco(arvore))
        texto += "\n(Para o texto: browser_find com o assunto, ou browser_snapshot.)"
    elif arvore is not None:
        texto = _SNAPSHOT_ARQUIVO.sub("(a página mudou: browser_snapshot para ler)", texto)
    final = cortar(texto, saida / "leituras")
    log.info(
        "navegador: %s devolveu %d caracteres, o modelo vê %d",
        nome.removeprefix(PREFIXO),
        cru,
        len(final),
    )
    return final


def ajustar(nome: str, resposta: Any, saida: Path = SAIDA) -> Any | None:
    """Gancho PostToolUse: a resposta do navegador como o modelo deve ver; None = sem mudança."""
    if not nome.startswith(PREFIXO):
        return None
    if isinstance(resposta, str):
        return ajustar_texto(nome, resposta, saida)
    blocos = resposta.get("content") if isinstance(resposta, dict) else resposta
    if not isinstance(blocos, list):
        return None
    novos = [
        {**b, "text": ajustar_texto(nome, str(b.get("text", "")), saida)}
        if isinstance(b, dict) and b.get("type") == "text"
        else b
        for b in blocos
    ]
    return {**resposta, "content": novos} if isinstance(resposta, dict) else novos
