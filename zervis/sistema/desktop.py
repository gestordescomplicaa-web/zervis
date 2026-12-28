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
from datetime import datetime
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.cerebro import navegador
from zervis.sistema import desktop_visao
from zervis.sistema.desktop_drivers import (
    DriverDesktop,
    DriverErro,
    ElementoUI,
    Janela,
    _achar_janela,
    detectar_driver,
)
from zervis.sistema.desktop_passos import (
    ACOES_PERMITIDAS as ACOES_PERMITIDAS,
)
from zervis.sistema.desktop_passos import (
    APPS_SENSIVEIS as APPS_SENSIVEIS,
)
from zervis.sistema.desktop_passos import (
    ATALHOS_PROIBIDOS as ATALHOS_PROIBIDOS,
)
from zervis.sistema.desktop_passos import (
    ESCALAS_PERMITIDAS as ESCALAS_PERMITIDAS,
)
from zervis.sistema.desktop_passos import (
    MAX_COORD as MAX_COORD,
)
from zervis.sistema.desktop_passos import (
    MAX_ESPERA_MS as MAX_ESPERA_MS,
)
from zervis.sistema.desktop_passos import (
    MAX_PASSOS as MAX_PASSOS,
)
from zervis.sistema.desktop_passos import (
    MODIFICADORES as MODIFICADORES,
)
from zervis.sistema.desktop_passos import (
    TECLAS_SEGURAS as TECLAS_SEGURAS,
)
from zervis.sistema.desktop_passos import (
    TITULOS_SENSIVEIS as TITULOS_SENSIVEIS,
)
from zervis.sistema.desktop_passos import (
    DesktopErro as DesktopErro,
)
from zervis.sistema.desktop_passos import (
    normalizar_passos as normalizar_passos,
)
from zervis.sistema.desktop_visao import EscalaTela, QuadroTela

PASTA_PRINTS = lugares.ESTADO / "desktop" / "prints"
TTL_MIN_S = 60
TTL_PADRAO_S = 600
TTL_MAX_S = 1800
PAUSA_PASSO_S = 0.04

FERRAMENTA_AGIR = "mcp__jarvis__pc_agir"
FERRAMENTA_INICIAR = "mcp__jarvis__pc_controle_iniciar"

_PASTAS_RECENTES: dict[str, tuple[str, ...]] = {
    "videos": ("Videos", "Vídeos"),
    "downloads": ("Downloads",),
    "imagens": ("Pictures", "Imagens"),
    "fotos": ("Pictures", "Imagens"),
    "prints": ("Pictures", "Imagens"),
    "desktop": ("Desktop", "Área de trabalho"),
    "documentos": ("Documents", "Documentos"),
}
_EXTS_GRUPO: dict[str, tuple[str, ...]] = {
    "video": (".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"),
    "videos": (".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"),
    "imagem": (".png", ".jpg", ".jpeg", ".webp", ".gif"),
    "foto": (".png", ".jpg", ".jpeg", ".webp", ".gif"),
    "audio": (".mp3", ".wav", ".m4a", ".ogg", ".flac"),
    "documento": (".pdf", ".docx", ".xlsx", ".csv", ".txt", ".md", ".odt"),
}
_EXTS_BLOQUEADAS = frozenset({".key", ".pem", ".p12", ".pfx", ".kdbx", ".env", ".gpg"})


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

    def arquivos_recentes(
        self,
        pasta: str = "",
        extensao: str = "",
        limite: int = 10,
        *,
        base_home: Path | None = None,
    ) -> dict[str, Any]:
        """Lista os arquivos mais recentes nas pastas padrão do usuário (fail-closed, <5 ms)."""
        home = (base_home or Path.home()).resolve()
        chave_pasta = pasta.strip().casefold()
        if chave_pasta:
            nomes_dir = _PASTAS_RECENTES.get(chave_pasta)
            if nomes_dir is None:
                validas = ", ".join(sorted(_PASTAS_RECENTES))
                raise DesktopErro(f"Pasta '{pasta}' não permitida. Use: {validas} (ou vazio).")
        else:
            nomes_dir = (
                "Videos",
                "Vídeos",
                "Downloads",
                "Pictures",
                "Imagens",
                "Desktop",
                "Área de trabalho",
                "Documents",
                "Documentos",
            )
        ext_limpa = extensao.strip().casefold()
        if ext_limpa in _EXTS_GRUPO:
            exts_filtro: tuple[str, ...] = _EXTS_GRUPO[ext_limpa]
        elif ext_limpa:
            exts_filtro = (ext_limpa if ext_limpa.startswith(".") else f".{ext_limpa}",)
        else:
            exts_filtro = ()

        candidatos: list[tuple[float, Path, str]] = []
        vistos: set[Path] = set()
        varridos = 0
        for nome_dir in nomes_dir:
            raiz = (home / nome_dir).resolve()
            if raiz in vistos or not raiz.is_dir():
                continue
            vistos.add(raiz)
            try:
                entradas = list(raiz.iterdir())
            except OSError:
                continue
            fila: list[tuple[Path, int]] = [(e, 0) for e in entradas]
            while fila and varridos < 2000:
                item, prof = fila.pop()
                varridos += 1
                if item.name.startswith("."):
                    continue
                try:
                    if item.is_symlink():
                        continue
                    if item.is_dir():
                        if prof == 0:
                            fila.extend((sub, 1) for sub in item.iterdir())
                        continue
                    if not item.is_file():
                        continue
                    suf = item.suffix.casefold()
                    if suf in _EXTS_BLOQUEADAS:
                        continue
                    nome_chk = item.name.replace("_", " ").replace("-", " ")
                    if APPS_SENSIVEIS.search(nome_chk) or TITULOS_SENSIVEIS.search(nome_chk):
                        continue
                    if exts_filtro and suf not in exts_filtro:
                        continue
                    st = item.stat()
                except OSError:
                    continue
                candidatos.append((st.st_mtime, item, nome_dir))
        candidatos.sort(key=lambda t: t[0], reverse=True)
        lim = max(1, min(int(limite), 25))
        saida = [
            {
                "nome": navegador.mascarar(arq.name)[:120],
                "caminho": str(arq),
                "pasta": nome_d,
                "tamanho_kb": max(1, round(arq.stat().st_size / 1024)),
                "modificado_em": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M"),
            }
            for mtime, arq, nome_d in candidatos[:lim]
        ]
        return {
            "arquivos": saida,
            "total": len(saida),
            "dica": (
                "Para abrir ou importar num diálogo de arquivo, use Ctrl+L (ou clique no campo "
                "Nome/Local), digite o caminho completo e pressione Return."
            ),
        }

    def tela_zoom(
        self,
        x_norm: int,
        y_norm: int,
        *,
        largura: int = 512,
        altura: int = 288,
    ) -> tuple[dict[str, Any], QuadroTela]:
        """Captura um zoom 1:1 em resolução nativa ao redor de `(x_norm, y_norm)` (0..1000)."""
        capturar_mem = getattr(self.driver, "capturar_tela_bytes", None)
        bruto = capturar_mem() if callable(capturar_mem) else None
        caminho_str = "<zoom>"
        if not (isinstance(bruto, (bytes, bytearray)) and bruto):
            base = self.tela("zoom")
            caminho_str = str(base["print"])
            bruto = Path(caminho_str).read_bytes()
        cursor = self.driver.posicao_cursor()
        dim_fn = getattr(self.driver, "dimensoes_logicas", None)
        logico = dim_fn() if callable(dim_fn) else None
        quadro, recorte_norm = desktop_visao.preparar_zoom_bytes(
            bytes(bruto),
            (x_norm, y_norm),
            largura_crop=largura,
            altura_crop=altura,
            cursor=cursor,
            tamanho_logico=logico,
            caminho=caminho_str,
        )
        self._ultima_escala = quadro.escala
        meta: dict[str, Any] = {
            "print": "" if caminho_str == "<zoom>" else caminho_str,
            "zoom": True,
            "recorte_norm": recorte_norm,
            "escala": quadro.escala.para_dict(),
            "cursor_norm": list(quadro.escala.para_norm(*cursor)) if cursor is not None else None,
            "instrucao_coordenadas": (
                f"Zoom 1:1 da região x={recorte_norm['x_min']}..{recorte_norm['x_max']}, "
                f"y={recorte_norm['y_min']}..{recorte_norm['y_max']} (régua nas bordas em "
                "coordenadas norm 0..1000 da tela inteira). Em pc_agir, use escala='norm' "
                "com as coordenadas lidas diretamente dessa régua."
            ),
        }
        return meta, quadro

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

    def _deslizar_arraste(self, origem: tuple[int, int], destino: tuple[int, int]) -> None:
        """Arrasta suavemente usando EV_REL (ydotool) quando disponível para Qt/Wayland."""
        rel_fn = getattr(self.driver, "mover_relativo", None)
        pontos = desktop_visao.trajetoria_suave(origem, destino)
        prev_x, prev_y = origem
        for idx, (px, py) in enumerate(pontos):
            if not self.permissao.valida():
                break
            if not (callable(rel_fn) and rel_fn(px - prev_x, py - prev_y)):
                self.driver.mover(px, py)
            prev_x, prev_y = px, py
            if idx + 1 < len(pontos):
                self._dormir(desktop_visao.INTERVALO_DESLIZE_S)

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
        ultimo_cursor: tuple[int, int] | None = None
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
                            if "x" in p and "y" in p:
                                rx, ry = self._resolver_coord(p["x"], p["y"], esc_p)
                                self._deslizar_cursor(rx, ry)
                            else:
                                pos = ultimo_cursor or self.driver.posicao_cursor()
                                if pos is None:
                                    raise DesktopErro("Não foi possível ler a posição do cursor.")
                                rx, ry = pos
                            self._dormir(desktop_visao.PAUSA_ANTES_CLIQUE_S)
                            self.driver.clicar(rx, ry, botao=p["botao"], duplo=bool(p.get("duplo")))
                            ultimo_cursor = (rx, ry)
                        elif acao == "arrastar":
                            if "x" in p and "y" in p:
                                ox, oy = self._resolver_coord(p["x"], p["y"], esc_p)
                                self._deslizar_cursor(ox, oy)
                                ultimo_cursor = (ox, oy)
                            else:
                                pos_a = ultimo_cursor or self.driver.posicao_cursor()
                                if pos_a is None:
                                    raise DesktopErro("Não foi possível ler a posição do cursor.")
                                ox, oy = pos_a
                            dx, dy = self._resolver_coord(p["destino_x"], p["destino_y"], esc_p)
                            btn_fn = getattr(self.driver, "botao_mouse", None)
                            if not callable(btn_fn):
                                raise DesktopErro("Driver desta máquina não suporta arrastar.")
                            btn_fn(p["botao"], pressionar=True)
                            try:
                                self._dormir(desktop_visao.PAUSA_ANTES_CLIQUE_S)
                                self._deslizar_arraste((ox, oy), (dx, dy))
                                self._dormir(desktop_visao.PAUSA_ANTES_CLIQUE_S)
                            finally:
                                btn_fn(p["botao"], pressionar=False)
                            ultimo_cursor = (dx, dy)
                        elif acao == "maximizar":
                            fn_max = getattr(self.driver, "maximizar_janela", None)
                            if not callable(fn_max):
                                raise DesktopErro("Driver desta máquina não suporta maximizar.")
                            fn_max()
                        elif acao == "redimensionar":
                            fn_red = getattr(self.driver, "redimensionar_janela", None)
                            if not callable(fn_red):
                                raise DesktopErro("Driver desta máquina não suporta redimensionar.")
                            fn_red(p["largura"], p["altura"])
                        elif acao == "mover":
                            rx, ry = self._resolver_coord(p["x"], p["y"], esc_p)
                            self._deslizar_cursor(rx, ry)
                            ultimo_cursor = (rx, ry)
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
