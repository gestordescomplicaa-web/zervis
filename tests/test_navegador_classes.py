"""As classes do player do navegador e dos cartões dele no chat (ADR 0143, 0145) são só dele.

Duas vezes uma classe genérica de outra página desmontou o player, porque a folha dela vale para o
painel inteiro: a `.barra` da barrinha de progresso (80 px) deixou a barra do celular cortada
(#279), e o `.mais` do botão "+" das Sessões (32 px) espremeu o "e mais N" do cartão "Navegador"
no chat (01/12/2026). Este teste lê as classes que o player põe na tela e falha se alguma outra
folha do painel tiver uma regra de fora para ela (que valha sem estar dentro de outra coisa).
"""

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "zervis" / "portal" / "web"
PLAYER = WEB / "modulos" / "navegador-player.js"
# Componentes do painel usados de propósito no cartão, com o estilo de lá; e os valores de um
# roteiro, iguais no chat e em Skills, por isso no painel.css (ADR 0145).
DO_PAINEL = {"acao", "discreta", "i", "valores-rot", "valor-rot", "var-rot"}
# Os tamanhos e estados, montados com ${...} no player.
MONTADAS = {
    "player-mini", "player-lado", "player-cheia", "barra-celular", "com-voce", "com-gravacao",
    "ze", "voce", "pausado", "parado", "pronto", "gravando", "feito", "agora", "curto",
}  # fmt: skip


def _classes_do_player() -> set[str]:
    marcacao = PLAYER.read_text().split("document.head.appendChild")[0]
    classes = set(MONTADAS)
    for achado in re.finditer(r'class=\\?"([^"]*)"', marcacao):
        classes |= {c for c in achado[1].split() if "$" not in c and "{" not in c}
    for achado in re.finditer(r'botao\("[^"]*", "[^"]*", "[^"]*", "([^"]*)"', marcacao):
        classes |= set(achado[1].split())
    return classes - DO_PAINEL


def _folhas() -> dict[str, str]:
    """As folhas do painel inteiro: os .css e os estilos que as páginas põem pelo JavaScript."""
    folhas = {str(p.relative_to(WEB)): p.read_text() for p in WEB.rglob("*.css")}
    for p in WEB.rglob("*.js"):
        if p == PLAYER:
            continue
        for n, bloco in enumerate(re.findall(r"textContent:\s*`([^`]*)`", p.read_text())):
            folhas[f"{p.relative_to(WEB)}#{n}"] = bloco
    return folhas


def _de_fora(css: str) -> list[tuple[str, set[str]]]:
    """Cada seletor e as classes do primeiro pedaço dele: a regra vale para quem tem todas elas,
    esteja onde estiver."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    regras = []
    for cabeca in re.findall(r"([^{}]+)\{", css):
        for seletor in cabeca.split(","):
            seletor = seletor.strip()
            if not seletor or seletor.startswith("@") or seletor[0].isdigit():
                continue
            primeiro = re.split(r"\s+|>|\+|~", seletor, maxsplit=1)[0]
            classes = set(re.findall(r"\.([A-Za-z][\w-]*)", primeiro))
            if classes:
                regras.append((seletor, classes))
    return regras


def test_nenhuma_folha_do_painel_mexe_nas_classes_do_player() -> None:
    minhas = _classes_do_player()
    assert {"cartao-nav", "mais-nav", "barra-celular", "botao-nav", "cartao-roteiro"} <= minhas
    colisoes = [
        f"{folha}: {seletor}"
        for folha, css in _folhas().items()
        for seletor, classes in _de_fora(css)
        if classes <= minhas | DO_PAINEL and classes & minhas and not classes & DO_PAINEL
    ]
    assert not colisoes, "regras de outras folhas que valem para o player:\n" + "\n".join(colisoes)


def test_o_teste_acharia_as_colisoes_que_ja_aconteceram() -> None:
    minhas = {"barra", "mais", "cartao-nav"}
    regras = _de_fora(".barra { width: 80px } .conversa-topo .mais { width: 30px } .mais { x: 1 }")
    achadas = [s for s, c in regras if c <= minhas and c & minhas]
    assert achadas == [".barra", ".mais"]
