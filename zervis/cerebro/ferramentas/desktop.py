"""Ferramentas MCP do operador de PC estilo Skydive (Linux, macOS e Windows)."""

from __future__ import annotations

import asyncio
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from zervis.cerebro.ferramentas.comum import _erro, _texto
from zervis.sistema import desktop as desktop_mod
from zervis.sistema.desktop import ControladorDesktop, DesktopErro
from zervis.sistema.desktop_drivers import DriverErro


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
        "Captura um print PNG rápido da tela atual (salvo com permissão 0600) junto com a janela "
        "em foco. Use quando precisar enxergar coordenadas ou confirmar o resultado visual.",
        {
            "type": "object",
            "properties": {"rotulo": {"type": "string"}},
        },
    )
    async def pc_tela(args: dict[str, Any]) -> dict[str, Any]:
        rotulo = str(args.get("rotulo") or "pc")
        try:
            return _texto(await asyncio.to_thread(ctrl.tela, rotulo))
        except (DesktopErro, DriverErro) as erro:
            return _erro(erro)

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
        "Executa até 12 passos encadeados no computador em velocidade de lote (~40 ms por passo): "
        "abrir_app, focar, clicar, mover, rolar, digitar, tecla, atalho, esperar, clipboard_ler e "
        "clipboard_escrever. Exige sessão ativa via pc_controle_iniciar. Bloqueia senhas, "
        "segredos, janelas sensíveis e atalhos destrutivos.",
        {
            "type": "object",
            "properties": {
                "passos": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "acao": {"type": "string"},
                            "app": {"type": "string"},
                            "alvo": {"type": "string"},
                            "x": {"type": "integer"},
                            "y": {"type": "integer"},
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
                }
            },
            "required": ["passos"],
        },
    )
    async def pc_agir(args: dict[str, Any]) -> dict[str, Any]:
        try:
            res = await asyncio.to_thread(ctrl.executar_lote, args.get("passos"))
            return _texto(res.para_dict())
        except (DesktopErro, DriverErro) as erro:
            return _erro(erro)

    return [
        pc_estado,
        pc_janelas,
        pc_arvore,
        pc_tela,
        pc_controle_iniciar,
        pc_controle_parar,
        pc_agir,
    ]
