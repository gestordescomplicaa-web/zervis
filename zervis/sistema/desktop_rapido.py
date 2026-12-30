"""Comandos de voz em tempo real para o Controle do PC (zero LLM, ~20-40 ms, 0 tokens).

Quando o usuário já ativou o Controle do PC (na caixa do painel ou por aprovação falada), frases
curtas e inequívocas de navegação (trocar janela/programa, workspace/área de trabalho, aba ou
rolagem) executam direto no driver local sem gastar turno de LLM.

Regras fail-closed:
- só atua se `ctrl.permissao.valida()` for `True`;
- ignora qualquer frase longa ou composta ("muda pro navegador e pesquisa...") deixando o cérebro
  completo resolver;
- respeita `ctrl.permissao.app_autorizado` (nunca foca cofres de senha ou apps fora do escopo).
"""

from __future__ import annotations

import re
import unicodedata

from zervis.sistema import desktop
from zervis.sistema.desktop import ControladorDesktop, DesktopErro
from zervis.sistema.desktop_drivers import DriverErro, Janela

_CONECTIVOS_COMPOSTOS = re.compile(
    r"\b(e|depois|entao|para|pra|pesquisa|procura|busca|digita|escreve|clica|envia|manda|abre)\b"
)
_NUMEROS = {
    "um": "1",
    "uma": "1",
    "primeiro": "1",
    "primeira": "1",
    "dois": "2",
    "duas": "2",
    "segundo": "2",
    "segunda": "2",
    "tres": "3",
    "terceiro": "3",
    "terceira": "3",
    "quatro": "4",
    "quarto": "4",
    "quarta": "4",
    "cinco": "5",
    "quinto": "5",
    "quinta": "5",
    "seis": "6",
    "sete": "7",
    "oito": "8",
    "nove": "9",
}
_APELIDOS_APP: dict[str, tuple[str, ...]] = {
    "navegador": ("chromium", "chrome", "firefox", "brave", "zen", "vivaldi", "edge", "safari"),
    "browser": ("chromium", "chrome", "firefox", "brave", "zen", "vivaldi", "edge", "safari"),
    "chrome": ("chrome", "chromium"),
    "chromium": ("chromium", "chrome"),
    "firefox": ("firefox",),
    "zervis": ("zervis", "127.0.0.1__", "127.0.0.1:8796", "painel", "ze"),
    "ze": ("zervis", "127.0.0.1__", "127.0.0.1:8796", "painel"),
    "painel": ("zervis", "127.0.0.1__", "127.0.0.1:8796"),
    "vscode": ("code", "vscodium", "cursor"),
    "vs code": ("code", "vscodium", "cursor"),
    "codigo": ("code", "vscodium", "cursor"),
    "editor": ("code", "vscodium", "cursor", "nvim", "neovim"),
    "terminal": ("alacritty", "kitty", "ghostty", "foot", "wezterm", "konsole", "terminal"),
    "planilha": ("libreoffice", "calc", "excel"),
    "whatsapp": ("whatsapp",),
    "discord": ("discord",),
    "spotify": ("spotify",),
}


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.casefold())
    limpo = "".join(c for c in sem_acento if not unicodedata.combining(c))
    limpo = re.sub(r"[^\w\s+-]", " ", limpo)
    limpo = re.sub(r"^(?:ei |oi |ola )?(?:ze|zervis|jarvis)\b[\s,]*", "", limpo.strip())
    return " ".join(limpo.split())


def _numero(token: str) -> str:
    if token.isdigit() and 1 <= int(token) <= 9:
        return token
    return _NUMEROS.get(token, "")


def _achar_por_apelido(janelas: list[Janela], alvo: str) -> Janela | None:
    candidatos = _APELIDOS_APP.get(alvo, (alvo,))
    for termo in candidatos:
        for j in janelas:
            if termo in j.app.casefold() or termo in j.titulo.casefold():
                return j
    return None


def _eh_composta(frase: str, resto: str = "") -> bool:
    if len(frase.split()) > 7:
        return True
    alvo = resto or frase
    return bool(_CONECTIVOS_COMPOSTOS.search(alvo))


def tentar(texto: str, controlador: ControladorDesktop | None = None) -> str | None:
    """Se `texto` for um comando instantâneo de PC (e o Controle estiver ativo), executa e devolve
    a resposta curta em português; caso contrário devolve `None` para seguir ao cérebro."""
    ctrl = controlador or desktop.PADRAO
    if not ctrl.permissao.valida():
        return None
    frase = _normalizar(texto)
    if not frase or "?" in texto:
        return None

    # 1. Kill switch instantâneo
    if frase in (
        "para o controle",
        "para o controle do pc",
        "para o controle do computador",
        "parar controle",
        "parar controle do pc",
        "desliga o controle",
        "desliga o controle do pc",
        "desativar controle do pc",
    ):
        ctrl.parar_controle("parado pela voz em tempo real")
        return "Controle do PC desativado."

    # 2. Troca de workspace / área de trabalho (Omarchy/Hyprland, macOS, Windows)
    if frase in ("proximo workspace", "proxima area", "proxima tela", "avanca workspace"):
        return _ir_workspace(ctrl, "+1", "Próximo workspace.")
    if frase in ("workspace anterior", "area anterior", "tela anterior", "volta workspace"):
        return _ir_workspace(ctrl, "-1", "Workspace anterior.")
    if (
        m := re.fullmatch(
            r"(?:(?:beleza|ok|entao|agora)\s+)*"
            r"(?:(?:vai|va|ir|muda|mude|troca|troque|volta|volte|clica|clique|clicar)\s+"
            r"(?:agora\s+)?"
            r"(?:para\s+(?:o|a)\s+|para\s+|pro\s+|pra\s+|no\s+|na\s+|em\s+)?)?"
            r"(?:workspace|area de trabalho|area|tela)\s+(?:numero\s+)?(\w+)",
            frase,
        )
    ) and (num := _numero(m.group(1))):
        return _ir_workspace(ctrl, num, f"Workspace {num}.")

    # 3. Abas (navegador / editor / terminal)
    if frase in ("proxima aba", "muda de aba", "troca de aba", "avanca aba", "avanca a aba"):
        return _atalho(ctrl, ["ctrl", "Tab"], "Próxima aba.")
    if frase in ("aba anterior", "volta a aba", "volta aba", "aba de tras"):
        return _atalho(ctrl, ["ctrl", "shift", "Tab"], "Aba anterior.")
    if frase in ("nova aba", "abre uma nova aba", "abrir nova aba"):
        return _atalho(ctrl, ["ctrl", "t"], "Nova aba.")
    if (
        m := re.fullmatch(r"(?:vai para a |vai pra |muda para a |muda pra )?aba\s+(\w+)", frase)
    ) and (num := _numero(m.group(1))):
        return _atalho(ctrl, ["ctrl", num], f"Aba {num}.")

    # 4. Rolagem e recarga rápidas
    if frase in ("desce a pagina", "rola para baixo", "rola pra baixo", "desce a tela"):
        return _tecla(ctrl, "PageDown", "Descendo.")
    if frase in ("sobe a pagina", "rola para cima", "rola pra cima", "sobe a tela"):
        return _tecla(ctrl, "PageUp", "Subindo.")
    if frase in ("atualiza a pagina", "recarrega a pagina", "recarrega"):
        return _atalho(ctrl, ["ctrl", "r"], "Atualizando.")

    # 5. Troca instantânea de janela / programa ("muda pro navegador", "volta pro zervis")
    if m := re.fullmatch(
        r"(?:vai para o |vai para a |vai pro |vai pra |muda para o |muda para a |"
        r"muda pro |muda pra |troca para o |troca para a |troca pro |troca pra |"
        r"volta para o |volta para a |volta pro |volta pra |foca no |foca na )(.+)",
        frase,
    ):
        alvo = m.group(1).strip()
        if not alvo or _eh_composta(frase, alvo):
            return None
        return _focar(ctrl, alvo)

    return None


def _ir_workspace(ctrl: ControladorDesktop, alvo: str, fala: str) -> str:
    try:
        ctrl.driver.ir_workspace(alvo)
    except (DesktopErro, DriverErro) as erro:
        return f"Não consegui trocar de workspace: {erro}"
    return fala


def _atalho(ctrl: ControladorDesktop, teclas: list[str], fala: str) -> str:
    try:
        ctrl._checar_janela_ativa()
        ctrl.driver.atalho(teclas)
    except (DesktopErro, DriverErro) as erro:
        return f"Bloqueado: {erro}"
    return fala


def _tecla(ctrl: ControladorDesktop, tecla: str, fala: str) -> str:
    try:
        ctrl._checar_janela_ativa()
        ctrl.driver.tecla(tecla)
    except (DesktopErro, DriverErro) as erro:
        return f"Bloqueado: {erro}"
    return fala


def _focar(ctrl: ControladorDesktop, alvo: str) -> str:
    try:
        janelas = ctrl.driver.listar_janelas()
    except DriverErro as erro:
        return f"Não consegui listar as janelas: {erro}"
    escolhida = _achar_por_apelido(janelas, alvo)
    if escolhida is None:
        return f"Não encontrei nenhuma janela aberta de {alvo}."
    if not ctrl.permissao.app_autorizado(escolhida.app, escolhida.titulo):
        return f"A janela {escolhida.app} está protegida ou fora do escopo permitido."
    try:
        ctrl.driver.focar_janela(escolhida.id or escolhida.app)
    except DriverErro as erro:
        return f"Não consegui focar {escolhida.app}: {erro}"
    return f"{escolhida.app} em foco."
