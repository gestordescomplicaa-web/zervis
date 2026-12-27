"""Operador de PC estilo Skydive: controle rápido em lote com permissão explícita e fail-closed.

Diferente do modelo lento de "print → LLM → 1 clique → print", o controlador combina:
1. **Concessão explícita e temporária (`PermissaoPC`)**: desligada por padrão; ativar exige
   aprovação falada do usuário (`pc_controle_iniciar`), com tempo limite (TTL, padrão 10 min) e
   botão/comando de parada instantânea (`pc_controle_parar`, kill switch).
2. **Leitura estruturada ultrarrápida**: janelas abertas (`pc_janelas`), árvore de acessibilidade
   (`pc_arvore`) e print sob demanda (`pc_tela`, salvo em `0600`).
3. **Execução em lote (`pc_agir`)**: até 12 passos encadeados executados localmente em
   milissegundos (`40 ms` entre passos) via drivers multiplataforma (Linux, macOS e Windows).

Segurança fail-closed:
- nenhuma ação de controle executa sem sessão ativa e dentro do TTL;
- janelas/apps sensíveis (cofres de senha, polkit/sudo, autenticação, banco/pagamento) são
  bloqueados;
- nenhum texto contendo segredo, senha ou cartão (`navegador.mascarar`) é digitado ou copiado;
- atalhos destrutivos de sistema (`ctrl+alt+delete`, `alt+f4`, etc.) são bloqueados.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.cerebro import navegador
from zervis.sistema import desktop_visao
from zervis.sistema.desktop_drivers import (
    APP_NOME,
    DriverDesktop,
    DriverErro,
    ElementoUI,
    Janela,
    _achar_janela,
    detectar_driver,
)
from zervis.sistema.desktop_visao import EscalaTela, QuadroTela

PASTA_PRINTS = lugares.ESTADO / "desktop" / "prints"
MAX_PASSOS = 12
TTL_MIN_S = 60
TTL_PADRAO_S = 600
TTL_MAX_S = 1800
PAUSA_PASSO_S = 0.04
MAX_ESPERA_MS = 5000
MAX_COORD = 16384

FERRAMENTA_AGIR = "mcp__jarvis__pc_agir"
FERRAMENTA_INICIAR = "mcp__jarvis__pc_controle_iniciar"

ACOES_PERMITIDAS = frozenset(
    {
        "abrir_app",
        "focar",
        "workspace",
        "clicar",
        "mover",
        "rolar",
        "digitar",
        "tecla",
        "atalho",
        "esperar",
        "clipboard_ler",
        "clipboard_escrever",
    }
)
TECLAS_SEGURAS = frozenset(
    {
        "Enter",
        "Return",
        "Tab",
        "Escape",
        "Backspace",
        "Delete",
        "Space",
        "PageUp",
        "PageDown",
        "Home",
        "End",
        "Up",
        "Down",
        "Left",
        "Right",
        *(f"F{i}" for i in range(1, 13)),
        "slash",
        "backslash",
        "minus",
        "plus",
        "equal",
        "period",
        "comma",
        "semicolon",
        "apostrophe",
        "bracketleft",
        "bracketright",
        "grave",
        "/",
        "\\",
        "-",
        "+",
        "=",
        ".",
        ",",
        ";",
        "'",
        "[",
        "]",
        "`",
    }
)
MODIFICADORES = frozenset({"ctrl", "control", "alt", "shift", "super", "meta", "cmd"})
ATALHOS_PROIBIDOS = frozenset(
    {
        ("ctrl", "alt", "delete"),
        ("ctrl", "alt", "backspace"),
        ("alt", "f4"),
        ("super", "shift", "q"),
        ("cmd", "opt", "esc"),
        ("cmd", "q"),
    }
)
APPS_SENSIVEIS = re.compile(
    r"\b(1password|bitwarden|keepass|keepassxc|kwallet|polkit|pkexec|pinentry|"
    r"gnome-keyring|keychain|gpg-agent|sudo|passwd|ssh-askpass)\b",
    re.IGNORECASE,
)
TITULOS_SENSIVEIS = re.compile(
    r"\b(senha|password|autentica[çc][ãa]o|pinentry|internet banking|cofre|"
    r"chave pix|cart[ãa]o de cr[ée]dito|autorizar pagamento)\b",
    re.IGNORECASE,
)


class DesktopErro(ValueError):
    """Erro seguro de validação ou política do controle de desktop."""


@dataclass
class PermissaoPC:
    """Concessão temporária e revogável para o Zé operar o computador (kill switch integrado)."""

    ativa: bool = False
    expira_em: float = 0.0
    motivo: str = ""
    apps_permitidos: tuple[str, ...] = ()
    parar_evento: threading.Event = field(default_factory=threading.Event)

    def conceder(
        self,
        duracao_s: int = TTL_PADRAO_S,
        *,
        apps: list[str] | None = None,
        motivo: str = "",
        agora: float | None = None,
    ) -> None:
        ttl = max(TTL_MIN_S, min(int(duracao_s), TTL_MAX_S))
        base = time.monotonic() if agora is None else agora
        self.ativa = True
        self.expira_em = base + ttl
        self.motivo = " ".join(motivo.split())[:160]
        self.apps_permitidos = tuple(a.strip().lower() for a in (apps or []) if a.strip())
        self.parar_evento.clear()

    def revogar(self, motivo: str = "") -> None:
        self.ativa = False
        self.expira_em = 0.0
        self.apps_permitidos = ()
        if motivo:
            self.motivo = motivo[:160]
        self.parar_evento.set()

    def valida(self, agora: float | None = None) -> bool:
        if not self.ativa or self.parar_evento.is_set():
            return False
        base = time.monotonic() if agora is None else agora
        if base >= self.expira_em:
            self.ativa = False
            return False
        return True

    def segundos_restantes(self, agora: float | None = None) -> int:
        if not self.valida(agora):
            return 0
        base = time.monotonic() if agora is None else agora
        return max(0, int(self.expira_em - base))

    def app_autorizado(self, app: str, titulo: str = "") -> bool:
        if APPS_SENSIVEIS.search(app) or TITULOS_SENSIVEIS.search(titulo):
            return False
        if not self.apps_permitidos:
            return True
        alvo = f"{app} {titulo}".casefold()
        return any(permitido in alvo for permitido in self.apps_permitidos)


@dataclass(frozen=True)
class ResultadoDesktop:
    ok: bool
    feitos: int
    total: int
    duracao_ms: int
    janela_final: str = ""
    saidas: tuple[str, ...] = ()
    motivo_parada: str = ""

    def para_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "feitos": self.feitos,
            "total": self.total,
            "duracao_ms": self.duracao_ms,
            "janela_final": self.janela_final,
            "saidas": list(self.saidas),
            "motivo_parada": self.motivo_parada,
        }


ESCALAS_PERMITIDAS = frozenset({"norm", "auto", "imagem", "real"})


def _escala_passo(item: dict[str, Any]) -> str | None:
    bruta = str(item.get("escala") or "").strip().lower()
    return bruta if bruta in ESCALAS_PERMITIDAS else None


def _coord(valor: Any, nome: str, idx: int) -> int:
    try:
        num = int(valor)
    except (TypeError, ValueError):
        raise DesktopErro(f"Passo {idx}: coordenada '{nome}' inválida.") from None
    if not (0 <= num <= MAX_COORD):
        raise DesktopErro(f"Passo {idx}: coordenada '{nome}' fora da faixa (0..{MAX_COORD}).")
    return num


def _normalizar_atalho(bruto: Any, idx: int) -> list[str]:
    if isinstance(bruto, str):
        teclas = [p.strip() for p in bruto.split("+") if p.strip()]
    elif isinstance(bruto, list):
        teclas = [str(p).strip() for p in bruto if str(p).strip()]
    else:
        teclas = []
    if not teclas or len(teclas) > 4:
        raise DesktopErro(f"Passo {idx}: informe de 1 a 4 teclas no atalho.")
    chave = tuple(t.lower() for t in teclas)
    if chave in ATALHOS_PROIBIDOS:
        raise DesktopErro(f"Passo {idx}: atalho '{'+'.join(teclas)}' bloqueado por segurança.")
    for mod in teclas[:-1]:
        if mod.lower() not in MODIFICADORES:
            raise DesktopErro(f"Passo {idx}: modificador '{mod}' inválido no atalho.")
    final = teclas[-1]
    if final not in TECLAS_SEGURAS and not (len(final) == 1 and final.isalnum()):
        raise DesktopErro(f"Passo {idx}: tecla final '{final}' não permitida no atalho.")
    return teclas


def normalizar_passos(brutos: Any) -> list[dict[str, Any]]:
    """Valida e normaliza até `MAX_PASSOS` passos para execução em lote no PC."""
    if not isinstance(brutos, list) or not brutos:
        raise DesktopErro("Envie uma lista com pelo menos 1 passo.")
    if len(brutos) > MAX_PASSOS:
        raise DesktopErro(f"No máximo {MAX_PASSOS} passos por chamada.")
    saida: list[dict[str, Any]] = []
    for idx, item in enumerate(brutos, 1):
        if not isinstance(item, dict):
            raise DesktopErro(f"Passo {idx} inválido.")
        acao = str(item.get("acao") or "").strip().lower()
        if acao not in ACOES_PERMITIDAS:
            raise DesktopErro(f"Passo {idx}: ação '{acao}' não permitida.")
        if acao == "abrir_app":
            app = str(item.get("app") or item.get("alvo") or "").strip()
            if not APP_NOME.fullmatch(app):
                raise DesktopErro(f"Passo {idx}: nome de app inválido '{app}'.")
            if APPS_SENSIVEIS.search(app):
                raise DesktopErro(f"Passo {idx}: aplicativo sensível '{app}' bloqueado.")
            saida.append({"acao": "abrir_app", "app": app})
        elif acao == "focar":
            alvo = str(item.get("alvo") or item.get("app") or "").strip()
            if not alvo:
                raise DesktopErro(f"Passo {idx}: informe 'alvo' (título ou app) para focar.")
            if APPS_SENSIVEIS.search(alvo) or TITULOS_SENSIVEIS.search(alvo):
                raise DesktopErro(f"Passo {idx}: janela sensível '{alvo}' bloqueada.")
            saida.append({"acao": "focar", "alvo": alvo})
        elif acao == "workspace":
            alvo = str(item.get("alvo") or item.get("numero") or "").strip()
            if not re.fullmatch(r"([1-9]\d?|\+1|-1|previous)", alvo):
                raise DesktopErro(f"Passo {idx}: workspace deve ser número (1..9), '+1' ou '-1'.")
            saida.append({"acao": "workspace", "alvo": alvo})
        elif acao == "clicar":
            x = _coord(item.get("x"), "x", idx)
            y = _coord(item.get("y"), "y", idx)
            botao = str(item.get("botao") or "esquerdo").strip().lower()
            if botao not in ("esquerdo", "direito", "meio"):
                raise DesktopErro(f"Passo {idx}: botão deve ser esquerdo, direito ou meio.")
            passo_c: dict[str, Any] = {
                "acao": "clicar",
                "x": x,
                "y": y,
                "botao": botao,
                "duplo": bool(item.get("duplo")),
            }
            if esc_p := _escala_passo(item):
                passo_c["escala"] = esc_p
            saida.append(passo_c)
        elif acao == "mover":
            passo_m: dict[str, Any] = {
                "acao": "mover",
                "x": _coord(item.get("x"), "x", idx),
                "y": _coord(item.get("y"), "y", idx),
            }
            if esc_p := _escala_passo(item):
                passo_m["escala"] = esc_p
            saida.append(passo_m)
        elif acao == "rolar":
            dx = max(-20, min(int(item.get("dx") or 0), 20))
            dy = max(-20, min(int(item.get("dy") or -3), 20))
            passo: dict[str, Any] = {"acao": "rolar", "dx": dx, "dy": dy}
            if "x" in item and "y" in item:
                passo["x"] = _coord(item.get("x"), "x", idx)
                passo["y"] = _coord(item.get("y"), "y", idx)
                if esc_p := _escala_passo(item):
                    passo["escala"] = esc_p
            saida.append(passo)
        elif acao in ("digitar", "clipboard_escrever"):
            texto = str(item.get("texto") or "")
            if not texto:
                raise DesktopErro(f"Passo {idx}: informe 'texto'.")
            if len(texto) > 2000:
                raise DesktopErro(f"Passo {idx}: texto longo demais (máximo 2000 caracteres).")
            if navegador.mascarar(texto) != texto:
                raise DesktopErro(f"Passo {idx}: segredo, senha ou cartão bloqueado por segurança.")
            saida.append({"acao": acao, "texto": texto})
        elif acao == "tecla":
            tecla = str(item.get("tecla") or "").strip()
            if tecla not in TECLAS_SEGURAS and not (len(tecla) == 1 and tecla.isalnum()):
                raise DesktopErro(f"Passo {idx}: tecla '{tecla}' não permitida.")
            saida.append({"acao": "tecla", "tecla": tecla})
        elif acao == "atalho":
            saida.append({"acao": "atalho", "teclas": _normalizar_atalho(item.get("teclas"), idx)})
        elif acao == "esperar":
            try:
                ms = int(item.get("ms") or 200)
            except (TypeError, ValueError):
                raise DesktopErro(f"Passo {idx}: 'ms' inválido.") from None
            saida.append({"acao": "esperar", "ms": max(10, min(ms, MAX_ESPERA_MS))})
        elif acao == "clipboard_ler":
            saida.append({"acao": "clipboard_ler"})
    return saida


class ControladorDesktop:
    """Orquestra leitura da tela/árvore e execução em lote com permissão explícita."""

    def __init__(
        self,
        driver: DriverDesktop | None = None,
        *,
        pasta_prints: Path = PASTA_PRINTS,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self._driver = driver
        self.permissao = PermissaoPC()
        self.pasta_prints = pasta_prints
        self._dormir = dormir
        self._trava = threading.Lock()
        self.historico: list[dict[str, Any]] = []
        self._ultima_escala: EscalaTela | None = None

    @property
    def driver(self) -> DriverDesktop:
        if self._driver is None:
            self._driver = detectar_driver()
        return self._driver

    def aviso_mouse(self) -> str:
        caps = self.driver.capacidades()
        if caps.plataforma == "linux" and not caps.mouse:
            parado = getattr(self.driver, "ydotool_instalado_mas_parado", None)
            if callable(parado) and parado():
                return (
                    "ydotool instalado, mas ydotoold não abriu /dev/uinput (permissão negada). "
                    "Rode: sudo chmod 0666 /dev/uinput && systemctl --user reset-failed "
                    "ydotool.service && systemctl --user restart ydotool.service"
                )
            return (
                "Movimento do cursor, janelas, teclado, atalhos e print prontos. "
                "Para cliques de mouse no Wayland, instale ydotool: "
                "sudo pacman -S ydotool && systemctl --user enable --now ydotool.service"
            )
        if caps.plataforma == "macos" and not caps.mouse:
            return "Para cliques de mouse no macOS, instale cliclick (brew install cliclick)."
        return ""

    def contexto_para_cerebro(self) -> str:
        """Bloco enxuto injetado nos pedidos quando o Controle do PC está ATIVO."""
        if not self.permissao.valida():
            return ""
        restam = max(1, round(self.permissao.segundos_restantes() / 60))
        escopo = (
            f" | apps permitidos: {', '.join(self.permissao.apps_permitidos)}"
            if self.permissao.apps_permitidos
            else ""
        )
        ativa = self.driver.janela_ativa()
        foco = (
            f" | janela em foco: {ativa.app} ({navegador.mascarar(ativa.titulo)[:60]})"
            if ativa
            else ""
        )
        return (
            f"[Controle do PC ATIVO — restam ~{restam} min{escopo}{foco}. "
            "Quem usa já autorizou operar o computador: use pc_janelas, pc_tela e pc_agir em lote "
            "diretamente, sem chamar pc_controle_iniciar de novo.]"
        )

    def estado(self) -> dict[str, Any]:
        caps = self.driver.capacidades().para_dict()
        ativa = self.driver.janela_ativa()
        return {
            "controle_ativo": self.permissao.valida(),
            "segundos_restantes": self.permissao.segundos_restantes(),
            "apps_permitidos": list(self.permissao.apps_permitidos),
            "janela_ativa": (
                {
                    "app": ativa.app,
                    "titulo": navegador.mascarar(ativa.titulo)[:160],
                }
                if ativa
                else None
            ),
            "capacidades": caps,
            "aviso_mouse": self.aviso_mouse(),
        }

    def janelas(self) -> list[dict[str, Any]]:
        return [
            {
                **j.para_dict(),
                "titulo": navegador.mascarar(j.titulo)[:160],
                "sensivel": not self.permissao.app_autorizado(j.app, j.titulo),
            }
            for j in self.driver.listar_janelas()
        ]

    def arvore(self, limite: int = 80) -> dict[str, Any]:
        ativa = self.driver.janela_ativa()
        if ativa and (APPS_SENSIVEIS.search(ativa.app) or TITULOS_SENSIVEIS.search(ativa.titulo)):
            raise DesktopErro("Janela ativa é sensível; leitura da árvore bloqueada.")
        elementos: list[ElementoUI] = self.driver.arvore_ativa(max(1, min(int(limite), 150)))
        saida: dict[str, Any] = {
            "janela": ativa.para_dict() if ativa else None,
            "elementos": [
                {**e.para_dict(), "nome": navegador.mascarar(e.nome)[:140]} for e in elementos
            ],
        }
        if not elementos:
            saida["dica"] = (
                "Árvore de acessibilidade vazia neste aplicativo/SO: chame pc_tela para enxergar "
                "visualmente toda a tela e clicar usando as coordenadas da imagem."
            )
            try:
                saida["janelas"] = self.janelas()
            except (DesktopErro, DriverErro):
                saida["janelas"] = []
        return saida

    def tela(self, rotulo: str = "pc") -> dict[str, Any]:
        slug = re.sub(r"[^a-z0-9_-]+", "-", rotulo.lower()).strip("-")[:24] or "pc"
        destino = self.pasta_prints / f"{slug}-{int(time.time() * 1000)}.png"
        salvo = self.driver.capturar_tela(destino)
        ativa = self.driver.janela_ativa()
        return {
            "print": str(salvo),
            "janela_ativa": (
                {"app": ativa.app, "titulo": navegador.mascarar(ativa.titulo)[:160]}
                if ativa
                else None
            ),
        }

    def _montar_meta_visao(
        self,
        base: dict[str, Any],
        quadro: QuadroTela,
        cursor: tuple[int, int] | None,
        *,
        com_janelas: bool = True,
    ) -> tuple[dict[str, Any], QuadroTela]:
        self._ultima_escala = quadro.escala
        escala = quadro.escala
        cursor_modelo = list(escala.para_modelo(*cursor)) if cursor is not None else None
        cursor_norm = list(escala.para_norm(*cursor)) if cursor is not None else None
        janelas_meta: list[dict[str, Any]] = []
        if com_janelas:
            try:
                for j in self.driver.listar_janelas()[:12]:
                    mx, my = escala.para_modelo(j.x, j.y)
                    mw, mh = escala.para_modelo(j.largura, j.altura)
                    janelas_meta.append(
                        {
                            "id": j.id,
                            "app": j.app,
                            "titulo": navegador.mascarar(j.titulo)[:100],
                            "ativa": j.ativa,
                            "caixa_imagem": [mx, my, mw, mh],
                            "sensivel": not self.permissao.app_autorizado(j.app, j.titulo),
                        }
                    )
            except (DesktopErro, DriverErro):
                pass
        meta: dict[str, Any] = {
            **base,
            "escala": escala.para_dict(),
            "cursor_imagem": cursor_modelo,
            "cursor_norm": cursor_norm,
            "janelas": janelas_meta,
            "instrucao_coordenadas": (
                "Em pc_agir, prefira escala='norm' com coordenadas normalizadas 0..1000 "
                "(x: 0 esquerda até 1000 direita; y: 0 topo até 1000 base da imagem) para máxima "
                f"precisão, ou escala='imagem' em pixels ({escala.largura_modelo}x"
                f"{escala.altura_modelo})."
            ),
        }
        return meta, quadro

    def tela_com_visao(self, rotulo: str = "pc") -> tuple[dict[str, Any], QuadroTela]:
        """Captura a tela, prepara imagem leve para a visão do cérebro e registra a escala."""
        base = self.tela(rotulo)
        cursor = self.driver.posicao_cursor()
        dim_fn = getattr(self.driver, "dimensoes_logicas", None)
        logico = dim_fn() if callable(dim_fn) else None
        quadro = desktop_visao.preparar_quadro(
            Path(base["print"]), cursor=cursor, tamanho_logico=logico
        )
        return self._montar_meta_visao(base, quadro, cursor)

    def tela_rapida_em_memoria(
        self,
        *,
        qualidade: int = desktop_visao.QUALIDADE_JPEG,
        com_janelas: bool = False,
    ) -> tuple[dict[str, Any], QuadroTela]:
        """Captura a tela em memória (sem arquivo PNG em disco) para visão instantânea no Skydive.

        Sincroniza `_ultima_escala` para `pc_agir` funcionar já na 1ª rodada em `escala='norm'`.
        Quando o driver não suporta captura direta em bytes (X11/macOS/Windows), cai em
        `tela_com_visao`.
        """
        capturar_mem = getattr(self.driver, "capturar_tela_bytes", None)
        bruto = capturar_mem() if callable(capturar_mem) else None
        if isinstance(bruto, (bytes, bytearray)) and bruto:
            cursor = self.driver.posicao_cursor()
            dim_fn = getattr(self.driver, "dimensoes_logicas", None)
            logico = dim_fn() if callable(dim_fn) else None
            quadro = desktop_visao.preparar_quadro_bytes(
                bytes(bruto),
                caminho="<mem>",
                qualidade=qualidade,
                cursor=cursor,
                tamanho_logico=logico,
                otimizar=False,
            )
            base: dict[str, Any] = {"print": "", "em_memoria": True}
            return self._montar_meta_visao(base, quadro, cursor, com_janelas=com_janelas)
        return self.tela_com_visao("skydive")

    def _resolver_coord(self, x: int, y: int, escala_modo: str) -> tuple[int, int]:
        if escala_modo == "real" or self._ultima_escala is None:
            return x, y
        esc = self._ultima_escala
        if esc.largura_modelo <= 0 or esc.largura_real <= 0:
            return x, y
        if escala_modo == "norm":
            return esc.para_real_norm(x, y)
        if escala_modo == "imagem" or (
            0 <= x <= esc.largura_modelo and 0 <= y <= esc.altura_modelo
        ):
            return esc.para_real(x, y)
        # Rede de segurança: se o modelo devolveu y normalizado (altura_modelo < y <= 1000) em
        # modo auto (ex.: Gemini 0..1000 numa tela 1024x576), converte como 0..1000.
        if (
            0 <= x <= desktop_visao.ESCALA_NORM
            and esc.altura_modelo < y <= desktop_visao.ESCALA_NORM
        ):
            return esc.para_real_norm(x, y)
        return x, y

    def _deslizar_cursor(self, x: int, y: int) -> None:
        """Move o ponteiro suavemente até (x, y) para quem usa acompanhar ao vivo."""
        origem = self.driver.posicao_cursor()
        if origem is None:
            self.driver.mover(x, y)
            return
        pontos = desktop_visao.trajetoria_suave(origem, (x, y))
        for idx, (px, py) in enumerate(pontos):
            if not self.permissao.valida():
                break
            self.driver.mover(px, py)
            if idx + 1 < len(pontos):
                self._dormir(desktop_visao.INTERVALO_DESLIZE_S)

    def iniciar_controle(
        self,
        duracao_s: int = TTL_PADRAO_S,
        *,
        apps: list[str] | None = None,
        motivo: str = "",
    ) -> dict[str, Any]:
        for app in apps or []:
            if APPS_SENSIVEIS.search(app):
                raise DesktopErro(f"Aplicativo sensível '{app}' não pode ser liberado.")
        self.permissao.conceder(duracao_s, apps=apps, motivo=motivo)
        return self.estado()

    def parar_controle(self, motivo: str = "parado pelo usuário") -> dict[str, Any]:
        self.permissao.revogar(motivo)
        return self.estado()

    def _checar_janela_ativa(self) -> Janela | None:
        ativa = self.driver.janela_ativa()
        if ativa is not None and not self.permissao.app_autorizado(ativa.app, ativa.titulo):
            raise DesktopErro(
                f"Ação bloqueada: janela '{ativa.app}' ('{ativa.titulo[:60]}') "
                "é sensível ou está fora do escopo permitido."
            )
        return ativa

    def executar_lote(self, brutos: Any, *, escala: str = "auto") -> ResultadoDesktop:
        if not self.permissao.valida():
            raise DesktopErro(
                "Controle do PC não está ativo. Peça permissão ao usuário com pc_controle_iniciar."
            )
        passos = normalizar_passos(brutos)
        inicio = time.monotonic()
        saidas: list[str] = []
        feitos = 0
        motivo_parada = ""
        with self._trava:
            for idx, p in enumerate(passos, 1):
                if not self.permissao.valida():
                    motivo_parada = "controle interrompido ou expirado"
                    break
                acao = p["acao"]
                try:
                    if acao == "abrir_app":
                        if self.permissao.apps_permitidos and not self.permissao.app_autorizado(
                            p["app"]
                        ):
                            raise DesktopErro(f"App '{p['app']}' fora do escopo permitido.")
                        self.driver.abrir_app(p["app"])
                    elif acao == "focar":
                        janela = _achar_janela(self.driver.listar_janelas(), p["alvo"])
                        if not self.permissao.app_autorizado(janela.app, janela.titulo):
                            raise DesktopErro(
                                f"Janela '{janela.app}' sensível ou fora do escopo permitido."
                            )
                        self.driver.focar_janela(janela.id or p["alvo"])
                    elif acao == "workspace":
                        self.driver.ir_workspace(p["alvo"])
                    elif acao == "esperar":
                        self._dormir(p["ms"] / 1000.0)
                    else:
                        self._checar_janela_ativa()
                        esc_p = str(p.get("escala") or escala)
                        if acao == "clicar":
                            rx, ry = self._resolver_coord(p["x"], p["y"], esc_p)
                            self._deslizar_cursor(rx, ry)
                            self._dormir(desktop_visao.PAUSA_ANTES_CLIQUE_S)
                            self.driver.clicar(rx, ry, botao=p["botao"], duplo=bool(p.get("duplo")))
                        elif acao == "mover":
                            rx, ry = self._resolver_coord(p["x"], p["y"], esc_p)
                            self._deslizar_cursor(rx, ry)
                        elif acao == "rolar":
                            rx_opt, ry_opt = p.get("x"), p.get("y")
                            if rx_opt is not None and ry_opt is not None:
                                rx, ry = self._resolver_coord(rx_opt, ry_opt, esc_p)
                                self._deslizar_cursor(rx, ry)
                                self.driver.rolar(p["dx"], p["dy"], x=rx, y=ry)
                            else:
                                self.driver.rolar(p["dx"], p["dy"])
                        elif acao == "digitar":
                            self.driver.digitar(p["texto"])
                        elif acao == "tecla":
                            self.driver.tecla(p["tecla"])
                        elif acao == "atalho":
                            self.driver.atalho(p["teclas"])
                        elif acao == "clipboard_ler":
                            lido = navegador.mascarar(self.driver.ler_clipboard())[:1000]
                            saidas.append(f"clipboard: {lido}")
                        elif acao == "clipboard_escrever":
                            self.driver.escrever_clipboard(p["texto"])
                except (DesktopErro, DriverErro) as erro:
                    motivo_parada = f"passo {idx} ({acao}): {erro}"
                    break
                feitos = idx
                self.historico.append({"acao": acao, "em": time.time()})
                del self.historico[:-50]
                if idx < len(passos) and acao != "esperar":
                    self._dormir(PAUSA_PASSO_S)
        ativa = self.driver.janela_ativa()
        duracao_ms = round((time.monotonic() - inicio) * 1000)
        return ResultadoDesktop(
            ok=feitos == len(passos) and not motivo_parada,
            feitos=feitos,
            total=len(passos),
            duracao_ms=duracao_ms,
            janela_final=f"{ativa.app}: {navegador.mascarar(ativa.titulo)[:80]}" if ativa else "",
            saidas=tuple(saidas),
            motivo_parada=motivo_parada,
        )

    # --- ganchos do ClaudeBrain -----------------------------------------------------------------

    def prechecar(self, nome: str, entrada: dict[str, Any]) -> str | None:
        if nome == FERRAMENTA_INICIAR:
            apps = entrada.get("apps_permitidos") or []
            if isinstance(apps, list):
                for app in apps:
                    if APPS_SENSIVEIS.search(str(app)):
                        return f"Aplicativo sensível '{app}' não pode receber controle automático."
            return None
        if nome != FERRAMENTA_AGIR:
            return None
        try:
            normalizar_passos(entrada.get("passos"))
        except DesktopErro as erro:
            return str(erro)
        if not self.permissao.valida():
            return (
                "O controle do PC não está ativo. Chame pc_controle_iniciar primeiro para pedir "
                "a permissão do usuário."
            )
        return None

    def autoaprovar(self, nome: str, entrada: dict[str, Any]) -> bool:
        """Autoaprova lotes rápidos de `pc_agir` apenas quando o usuário já concedeu o controle
        explícito (`permissao.valida()`) e o lote não abre novos aplicativos."""
        if nome != FERRAMENTA_AGIR or not self.permissao.valida():
            return False
        try:
            passos = normalizar_passos(entrada.get("passos"))
        except DesktopErro:
            return False
        return all(p["acao"] != "abrir_app" for p in passos)

    def descrever(self, nome: str, entrada: dict[str, Any]) -> str | None:
        if nome == FERRAMENTA_INICIAR:
            duracao = max(TTL_MIN_S, min(int(entrada.get("duracao_s") or TTL_PADRAO_S), TTL_MAX_S))
            mins = max(1, round(duracao / 60))
            apps = [str(a) for a in entrada.get("apps_permitidos") or [] if str(a).strip()]
            escopo = f" apenas em {', '.join(apps[:4])}" if apps else ""
            return (
                f"Vou ativar o controle do computador por {mins} minuto(s){escopo}. "
                "Você pode parar a qualquer momento."
            )
        if nome == FERRAMENTA_AGIR:
            try:
                passos = normalizar_passos(entrada.get("passos"))
            except DesktopErro:
                return "Vou executar ações no computador."
            acoes = ", ".join(list(dict.fromkeys(p["acao"] for p in passos))[:4])
            return f"Vou executar {len(passos)} passo(s) no computador ({acoes})."
        return None


PADRAO = ControladorDesktop()
