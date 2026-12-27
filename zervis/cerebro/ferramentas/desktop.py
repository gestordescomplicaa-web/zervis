"""Ferramentas MCP do operador de PC estilo Skydive (Linux, macOS e Windows)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from zervis.cerebro.ferramentas.comum import _erro, _texto
from zervis.sistema import desktop as desktop_mod
from zervis.sistema.desktop import ControladorDesktop, DesktopErro
from zervis.sistema.desktop_drivers import DriverErro


def _precisa_conferencia(passos_raw: Any) -> bool:
    """Lotes com envio (digitar + Return/clicar) ou 4+ passos visuais exigem print de conferência
    depois, para o modelo não afirmar que enviou/concluiu às cegas."""
    if not isinstance(passos_raw, list) or not passos_raw:
        return False
    acoes = [str(p.get("acao", "")).lower() for p in passos_raw if isinstance(p, dict)]
    tem_digitar = "digitar" in acoes
    tem_envio = any(
        isinstance(p, dict)
        and str(p.get("acao", "")).lower() == "tecla"
        and str(p.get("tecla", "")).lower() in ("return", "enter")
        for p in passos_raw
    )
    if tem_digitar and (tem_envio or "clicar" in acoes):
        return True
    return len(acoes) >= 4 and any(
        a in ("clicar", "arrastar", "digitar", "abrir_app") for a in acoes
    )


def ferramentas(controlador: ControladorDesktop | None = None) -> list[SdkMcpTool[Any]]:
    ctrl = controlador or desktop_mod.PADRAO

    @tool(
        "pc_estado",
        "Mostra se o controle do computador está ativo, quanto tempo resta, os apps permitidos, "
        "a janela em foco e as capacidades do driver desta máquina (Linux, macOS ou Windows).",
        {},
    )
    async def pc_estado(_args: dict[str, Any]) -> dict[str, Any]:
        return _texto(await asyncio.to_thread(ctrl.estado))

    @tool(
        "pc_janelas",
        "Lista rapidamente as janelas abertas do computador (id, app, título, posição, tamanho e "
        "foco). Muito mais leve que tirar print; use antes de focar ou agir.",
        {},
    )
    async def pc_janelas(_args: dict[str, Any]) -> dict[str, Any]:
        try:
            return _texto(await asyncio.to_thread(ctrl.janelas))
        except (DesktopErro, DriverErro) as erro:
            return _erro(erro)

    @tool(
        "pc_arvore",
        "Lê a árvore de elementos interativos (acessibilidade) da janela em foco (papel, nome e "
        "coordenadas). Quando disponível no SO, evita precisar de print.",
        {
            "type": "object",
            "properties": {"limite": {"type": "integer"}},
        },
    )
    async def pc_arvore(args: dict[str, Any]) -> dict[str, Any]:
        limite = int(args.get("limite") or 80)
        try:
            return _texto(await asyncio.to_thread(ctrl.arvore, limite))
        except (DesktopErro, DriverErro) as erro:
            return _erro(erro)

    @tool(
        "pc_tela",
        "Captura a tela atual e envia a IMAGEM real (visão) já otimizada junto com a escala, a "
        "mira vermelha indicando onde o ponteiro do mouse está e a lista de janelas abertas. Em "
        "pc_agir, prefira escala='norm' com coordenadas normalizadas 0..1000 (x: 0 esquerda até "
        "1000 direita; y: 0 topo até 1000 base) para precisão máxima em qualquer monitor.",
        {
            "type": "object",
            "properties": {"rotulo": {"type": "string"}},
        },
    )
    async def pc_tela(args: dict[str, Any]) -> dict[str, Any]:
        rotulo = str(args.get("rotulo") or "pc")
        try:
            meta, quadro = await asyncio.to_thread(ctrl.tela_com_visao, rotulo)
        except (DesktopErro, DriverErro) as erro:
            return _erro(erro)
        return {
            "content": [
                {"type": "text", "text": json.dumps(meta, ensure_ascii=False)},
                {"type": "image", "data": quadro.base64_dados, "mimeType": quadro.mime},
            ]
        }

    @tool(
        "pc_controle_iniciar",
        "Ativa a sessão temporária de controle do computador após a aprovação explícita de quem "
        "usa (padrão 10 min, máximo 30 min). apps_permitidos (opcional) limita o controle apenas "
        "aos apps informados. Sem isso ativo, pc_agir não executa nada.",
        {
            "type": "object",
            "properties": {
                "duracao_s": {"type": "integer"},
                "apps_permitidos": {"type": "array", "items": {"type": "string"}},
                "motivo": {"type": "string"},
            },
        },
    )
    async def pc_controle_iniciar(args: dict[str, Any]) -> dict[str, Any]:
        duracao = int(args.get("duracao_s") or desktop_mod.TTL_PADRAO_S)
        apps = [str(a) for a in args.get("apps_permitidos") or [] if str(a).strip()]
        motivo = str(args.get("motivo") or "")
        try:
            return _texto(
                await asyncio.to_thread(
                    ctrl.iniciar_controle, duracao, apps=apps or None, motivo=motivo
                )
            )
        except (DesktopErro, DriverErro) as erro:
            return _erro(erro)

    @tool(
        "pc_controle_parar",
        "Interrompe imediatamente o controle do computador (kill switch) e revoga a sessão ativa. "
        "Use sempre que o usuário pedir para parar ou ao terminar a tarefa.",
        {
            "type": "object",
            "properties": {"motivo": {"type": "string"}},
        },
    )
    async def pc_controle_parar(args: dict[str, Any]) -> dict[str, Any]:
        motivo = str(args.get("motivo") or "parado pelo usuário")
        return _texto(await asyncio.to_thread(ctrl.parar_controle, motivo))

    @tool(
        "pc_agir",
        "Executa até 12 passos encadeados no computador (estilo Skydive): abrir_app, focar, "
        "maximizar, redimensionar (largura/altura em px, padrão 1280x800), workspace, clicar "
        "(x/y opcionais após mover), arrastar (x/y -> destino_x/destino_y), mover, rolar, "
        "digitar, tecla, atalho, esperar, clipboard_ler e clipboard_escrever. Prefira "
        "escala='norm' (0..1000). Se uma janela ou diálogo abrir pequeno escondendo arquivos, "
        "use maximizar ou redimensionar. Continue encadeando rodadas com ver_depois=true em "
        "silêncio até concluir toda a tarefa na tela.",
        {
            "type": "object",
            "properties": {
                "escala": {"type": "string", "enum": ["norm", "auto", "imagem", "real"]},
                "ver_depois": {"type": "boolean"},
                "passos": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "acao": {"type": "string"},
                            "escala": {
                                "type": "string",
                                "enum": ["norm", "auto", "imagem", "real"],
                            },
                            "app": {"type": "string"},
                            "alvo": {"type": "string"},
                            "x": {"type": "integer"},
                            "y": {"type": "integer"},
                            "destino_x": {"type": "integer"},
                            "destino_y": {"type": "integer"},
                            "largura": {"type": "integer"},
                            "altura": {"type": "integer"},
                            "dx": {"type": "integer"},
                            "dy": {"type": "integer"},
                            "botao": {"type": "string"},
                            "duplo": {"type": "boolean"},
                            "texto": {"type": "string"},
                            "tecla": {"type": "string"},
                            "teclas": {"type": "array", "items": {"type": "string"}},
                            "ms": {"type": "integer"},
                        },
                        "required": ["acao"],
                    },
                },
            },
            "required": ["passos"],
        },
    )
    async def pc_agir(args: dict[str, Any]) -> dict[str, Any]:
        escala = str(args.get("escala") or "auto").strip().lower()
        if escala not in ("norm", "auto", "imagem", "real"):
            escala = "auto"
        passos_raw = args.get("passos")
        if "ver_depois" in args:
            ver_depois = bool(args.get("ver_depois")) or _precisa_conferencia(passos_raw)
        else:
            acoes_visuais = {
                "clicar",
                "arrastar",
                "maximizar",
                "redimensionar",
                "digitar",
                "abrir_app",
            }
            ver_depois = isinstance(passos_raw, list) and any(
                isinstance(p, dict) and str(p.get("acao", "")).lower() in acoes_visuais
                for p in passos_raw
            )
        try:
            res = await asyncio.to_thread(ctrl.executar_lote, passos_raw, escala=escala)
        except (DesktopErro, DriverErro) as erro:
            return _erro(erro)
        saida = res.para_dict()
        blocos: list[dict[str, Any]] = []
        if ver_depois and res.feitos > 0:
            await asyncio.sleep(0.12)
            try:
                meta, quadro = await asyncio.to_thread(ctrl.tela_com_visao, "apos-acao")
                saida["tela_depois"] = {
                    "print": meta.get("print"),
                    "escala": meta.get("escala"),
                    "cursor_norm": meta.get("cursor_norm"),
                    "cursor_imagem": meta.get("cursor_imagem"),
                    "janela_ativa": meta.get("janela_ativa"),
                }
                blocos.append({"type": "text", "text": json.dumps(saida, ensure_ascii=False)})
                blocos.append(
                    {"type": "image", "data": quadro.base64_dados, "mimeType": quadro.mime}
                )
                return {"content": blocos}
            except (DesktopErro, DriverErro, OSError):
                pass
        return _texto(saida)

    return [
        pc_estado,
        pc_janelas,
        pc_arvore,
        pc_tela,
        pc_controle_iniciar,
        pc_controle_parar,
        pc_agir,
    ]
