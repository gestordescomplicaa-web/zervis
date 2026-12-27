"""Testes e benchmark de latência do Executor Enxuto Skydive, ydotool real, teclas de atalho e
fallback sem reconexão em cooldown."""

from __future__ import annotations

import asyncio
import json
import subprocess
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import create_sdk_mcp_server, tool

from zervis.cerebro import agy, api_brain, local, rapido, reserva, roteamento, skydive
from zervis.cerebro.base import Aprovar, EventoCerebro, Fim, Texto
from zervis.config import carregar
from zervis.sistema import desktop, desktop_rapido
from zervis.sistema.desktop import ControladorDesktop, DesktopErro
from zervis.sistema.desktop_drivers import (
    CapacidadesDesktop,
    DriverErro,
    DriverLinux,
    DriverMacOS,
    DriverWindows,
    ElementoUI,
    Janela,
)


def _ok(
    stdout: str = "", returncode: int = 0, stderr: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["cmd"], returncode=returncode, stdout=stdout, stderr=stderr
    )


class _BrainSimulado:
    def __init__(
        self,
        respostas: list[tuple[str, str | None]] | None = None,
        *,
        falhar_ao_iniciar: bool = False,
    ) -> None:
        self._respostas = list(respostas or [("Feito.", None)])
        self._falhar_ao_iniciar = falhar_ao_iniciar
        self.pedidos: list[str] = []
        self.iniciado = 0
        self.resets = 0
        self.fechado = 0
        self.uso: dict[str, Any] | None = {"input_tokens": 1200, "output_tokens": 25}
        self.ferramentas_usadas: list[str] = []
        self.modelo_usado: str | None = None

    async def start(self, persona: str, aprovar: Aprovar | None = None) -> None:
        if self._falhar_ao_iniciar:
            raise RuntimeError("falhou")
        self.iniciado += 1

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.pedidos.append(texto)
        msg, erro = self._respostas.pop(0) if self._respostas else ("Pronto.", None)
        if msg:
            yield Texto(msg)
        yield Fim(erro)

    async def interrupt(self) -> None:
        pass

    async def reset(self) -> None:
        self.resets += 1

    async def close(self) -> None:
        self.fechado += 1


class _DriverMinimo:
    def __init__(self) -> None:
        self._janelas = [
            Janela("0x1", "chromium", "Docs - Chromium", 0, 0, 1280, 800, ativa=True),
            Janela("0x2", "code", "Projeto - VS Code", 0, 0, 1280, 800, ativa=False),
        ]
        self.eventos: list[tuple[str, Any]] = []

    def capacidades(self) -> CapacidadesDesktop:
        return CapacidadesDesktop("linux", "fake", True, True, True, True, True, True)

    def listar_janelas(self) -> list[Janela]:
        return list(self._janelas)

    def janela_ativa(self) -> Janela | None:
        return self._janelas[0]

    def focar_janela(self, alvo: str) -> Janela:
        self.eventos.append(("focar", alvo))
        return self._janelas[0]

    def capturar_tela(self, destino: Path) -> Path:
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b"\x89PNG\r\n\x1a\n")
        return destino

    def arvore_ativa(self, limite: int = 80) -> list[ElementoUI]:
        return []

    def clicar(self, x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None:
        self.eventos.append(("clicar", (x, y)))

    def mover(self, x: int, y: int) -> None:
        self.eventos.append(("mover", (x, y)))

    def posicao_cursor(self) -> tuple[int, int] | None:
        return (640, 360)

    def rolar(self, dx: int, dy: int, *, x: int | None = None, y: int | None = None) -> None:
        self.eventos.append(("rolar", (dx, dy)))

    def digitar(self, texto: str) -> None:
        self.eventos.append(("digitar", texto))

    def tecla(self, nome: str) -> None:
        self.eventos.append(("tecla", nome))

    def atalho(self, teclas: list[str]) -> None:
        self.eventos.append(("atalho", list(teclas)))

    def abrir_app(self, nome: str) -> None:
        self.eventos.append(("abrir_app", nome))

    def ir_workspace(self, alvo: str) -> None:
        self.eventos.append(("workspace", alvo))

    def ler_clipboard(self) -> str:
        return ""

    def escrever_clipboard(self, texto: str) -> None:
        pass


# --- 1. ydotoold socket real + teclas de pontuação em atalhos ------------------------------------


def test_driver_linux_detecta_ydotoold_morto_e_explica_uinput(tmp_path: Path) -> None:
    bins = {"hyprctl", "grim", "wtype", "ydotool", "wl-copy", "wl-paste"}
    drv = DriverLinux(
        rodar=lambda cmd, **kw: _ok(),
        achar_bin=lambda b: f"/usr/bin/{b}" if b in bins else None,
        socket_ydotool_fn=lambda: False,
    )
    assert drv.capacidades().mouse is False
    assert drv.ydotool_instalado_mas_parado() is True
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    assert "/dev/uinput" in ctrl.aviso_mouse()
    with pytest.raises(DriverErro, match="/dev/uinput"):
        drv.clicar(100, 100)


def test_atalhos_com_pontuacao_aceitos_nas_tres_plataformas() -> None:
    passos = desktop.normalizar_passos(
        [
            {"acao": "atalho", "teclas": ["ctrl", "slash"]},
            {"acao": "atalho", "teclas": ["ctrl", "minus"]},
            {"acao": "atalho", "teclas": ["ctrl", "plus"]},
            {"acao": "atalho", "teclas": ["ctrl", "period"]},
        ]
    )
    assert len(passos) == 4

    cmds_mac: list[list[str]] = []

    def _rodar_mac(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        cmds_mac.append(cmd)
        return _ok()

    DriverMacOS(
        rodar=_rodar_mac,
        achar_bin=lambda b: "/usr/bin/osascript",
    ).atalho(["cmd", "slash"])
    assert cmds_mac[-1][-1] == "/"

    envs_win: list[dict[str, str] | None] = []

    def _rodar_win(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        envs_win.append(kw.get("env"))
        return _ok()

    DriverWindows(
        rodar=_rodar_win,
        achar_bin=lambda b: "pwsh.exe" if b == "pwsh" else None,
    ).atalho(["ctrl", "plus"])
    assert (envs_win[-1] or {}).get("Z_KEY") == "^{+}"


# --- 2. Executor Enxuto Skydive (baixa latência, auto-reset e fallback) --------------------------


def test_skydive_roteamento_e_schema_enxuto(tmp_path: Path) -> None:
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    assert skydive.eh_pedido_pc("clica no botão salvar", ctrl) is False  # controle desligado

    ctrl.iniciar_controle(duracao_s=300)
    assert skydive.eh_pedido_pc("clica no botão salvar", ctrl) is True
    assert skydive.eh_pedido_pc("manda mensagem no WhatsApp pra Ana", ctrl) is False
    assert skydive.eh_pedido_pc("lembra que eu prefiro café sem açúcar", ctrl) is False
    assert skydive.eh_pedido_pc("como está a sessão de código?", ctrl) is False
    assert rapido.precisa_do_completo("[Controle do PC ATIVO — restam 5 min]\n\nclica ali") is True

    # Schema enxuto: apenas 4 ferramentas e persona curta (< 1200 chars)
    assert len(skydive.FERRAMENTAS_SKYDIVE) == 4
    assert len(skydive.PERSONA_SKYDIVE) < 1200


def test_com_skydive_usa_executor_enxuto_faz_auto_reset_e_fallback(tmp_path: Path) -> None:
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)

    completo = _BrainSimulado([("Respondido pelo completo.", None), ("Fallback ok.", None)])
    enxuto = _BrainSimulado(
        [
            ("Cliquei no botão.", None),
            ("Digitei o texto.", None),
            ("[completo]", None),
        ]
    )
    wrapper = skydive.ComSkydive(completo, lambda: enxuto, controlador=ctrl, max_turnos=2)

    async def _rodar() -> tuple[str, str, str]:
        await wrapper.start("persona longa")

        async def _pedir(t: str) -> str:
            txt = ""
            async for ev in wrapper.ask(t):
                if isinstance(ev, Texto):
                    txt += ev.texto
            return txt

        r1 = await _pedir("clica em salvar")
        r2 = await _pedir("digita ola")
        # No 3º turno, auto-reset deve disparar (max_turnos=2) e [completo] cai no completo!
        r3 = await _pedir("faz algo complexo")
        return r1, r2, r3

    r1, r2, r3 = asyncio.run(_rodar())
    assert r1 == "Cliquei no botão."
    assert r2 == "Digitei o texto."
    assert r3 == "Respondido pelo completo."
    assert enxuto.resets == 1
    assert "Janelas:" in enxuto.pedidos[0]
    assert "Cursor: (640, 360)" in enxuto.pedidos[0]


# --- 3. ComReserva pula provedores em cooldown sem reconectar MCPs -------------------------------


def test_reserva_pula_provedor_em_cooldown_sem_instanciar() -> None:
    roteamento.SAUDE.limpar()
    roteamento.SAUDE.registrar_falha("codex", "limite_de_uso")
    criados: list[str] = []

    def _criar_codex() -> _BrainSimulado:
        criados.append("codex")
        return _BrainSimulado([("", "limite_de_uso")])

    def _criar_opencode() -> _BrainSimulado:
        criados.append("opencode")
        return _BrainSimulado([("Respondido rápido pelo OpenCode.", None)])

    principal = _BrainSimulado([("", "tempo_esgotado")])
    com = reserva.ComReserva(
        principal,
        [("codex:padrao", _criar_codex), ("opencode", _criar_opencode)],
        provedor_principal="antigravity",
    )

    async def _exec() -> str:
        await com.start("persona")
        out = ""
        async for ev in com.ask("teste"):
            if isinstance(ev, Texto):
                out += ev.texto
        return out

    try:
        assert asyncio.run(_exec()) == "Respondido rápido pelo OpenCode."
        assert criados == ["opencode"]  # codex em cooldown foi pulado em 0 ms!
    finally:
        roteamento.SAUDE.limpar()


# --- 4. Benchmark automatizado de latência do caminho em tempo real ------------------------------


def test_benchmark_latencia_comandos_tempo_real(tmp_path: Path) -> None:
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    frases = [
        "muda pro navegador",
        "workspace 2",
        "próxima aba",
        "aba 3",
        "desce a página",
    ]
    inicio = time.perf_counter()
    for frase in frases:
        assert desktop_rapido.tentar(frase, ctrl) is not None
    duracao_ms = (time.perf_counter() - inicio) * 1000.0
    # 5 comandos completos em tempo real devem executar muito abaixo de 50 ms no total
    assert duracao_ms < 50.0, f"comandos locais lentos: {duracao_ms:.1f} ms"


def test_driver_linux_adapta_automaticamente_para_hyprland_057_lua() -> None:
    cmds: list[list[str]] = []

    def _rodar(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        if cmd[:2] == ["hyprctl", "dispatch"] and not cmd[2].startswith("hl.dsp."):
            return _ok(
                stdout="Note: dispatch in lua is a shorthand for hl.dispatch(...)", returncode=7
            )
        if cmd[:2] == ["hyprctl", "clients"]:
            return _ok(
                '[{"address":"0x123","class":"chromium","title":"Web","at":[0,0],"size":[1280,800]}]'
            )
        return _ok("ok")

    drv = DriverLinux(
        rodar=_rodar,
        achar_bin=lambda b: "/usr/bin/hyprctl" if b == "hyprctl" else None,
    )
    drv.mover(640, 360)
    drv.ir_workspace("2")
    drv.ir_workspace("+1")
    drv.focar_janela("chromium")
    drv.abrir_app("firefox")

    assert ["hyprctl", "dispatch", "hl.dsp.cursor.move({x=640, y=360})"] in cmds
    assert ["hyprctl", "dispatch", "hl.dsp.focus({workspace=2})"] in cmds
    assert ["hyprctl", "dispatch", 'hl.dsp.focus({workspace="r+1"})'] in cmds
    assert ["hyprctl", "dispatch", 'hl.dsp.focus({window="address:0x123"})'] in cmds
    assert ["hyprctl", "dispatch", 'hl.dsp.exec_cmd("firefox")'] in cmds


# --- 5. Etapa A (Omarchy Turbo): tecla alfanumérica, API visual rápida, filtro e agy MCP --------


def test_tecla_alfanumerica_simples_aceita_nas_tres_plataformas() -> None:
    passos = desktop.normalizar_passos(
        [
            {"acao": "tecla", "tecla": "v"},
            {"acao": "tecla", "tecla": "5"},
        ]
    )
    assert passos == [{"acao": "tecla", "tecla": "v"}, {"acao": "tecla", "tecla": "5"}]
    with pytest.raises(DesktopErro, match="não permitida"):
        desktop.normalizar_passos([{"acao": "tecla", "tecla": "comando_falso"}])

    cmds_lin: list[list[str]] = []

    def _rodar_lin(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        cmds_lin.append(cmd)
        return _ok()

    DriverLinux(
        rodar=_rodar_lin,
        achar_bin=lambda b: "/usr/bin/wtype" if b == "wtype" else None,
    ).tecla("v")
    assert cmds_lin[-1] == ["wtype", "-k", "v"]

    cmds_mac: list[list[str]] = []

    def _rodar_mac(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        cmds_mac.append(cmd)
        return _ok()

    DriverMacOS(
        rodar=_rodar_mac,
        achar_bin=lambda b: "/usr/bin/osascript",
    ).tecla("v")
    assert cmds_mac[-1][-1] == "v"

    envs_win: list[dict[str, str] | None] = []

    def _rodar_win(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        envs_win.append(kw.get("env"))
        return _ok()

    DriverWindows(
        rodar=_rodar_win,
        achar_bin=lambda b: "pwsh.exe" if b == "pwsh" else None,
    ).tecla("v")
    assert (envs_win[-1] or {}).get("Z_KEY") == "v"


def test_skydive_nao_vaza_por_prefixos_de_memoria_ou_cliques_em_ui(tmp_path: Path) -> None:
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)

    pedido_com_memoria = (
        "[Memória e skills atualizadas agora: valem no lugar da foto]\n"
        "- prefere café\n\n"
        "[Controle do PC ATIVO — restam 9 min]\n\n"
        "[16:56] clica em Atividade"
    )
    assert skydive.eh_pedido_pc(pedido_com_memoria, ctrl) is True
    assert skydive._extrair_pedido_limpo(pedido_com_memoria) == "clica em Atividade"

    pedido_com_historico = (
        "(Antes disto, na mesma conversa: pessoa: «oi whatsapp» Zé: «oi»)\n"
        "[Controle do PC ATIVO — restam 8 min]\n\n"
        "clica na aba Memória do painel"
    )
    assert skydive.eh_pedido_pc(pedido_com_historico, ctrl) is True
    assert skydive.eh_pedido_pc("abre o WhatsApp na tela", ctrl) is True

    # Pedidos reais fora do controle do PC continuam indo pro cérebro completo
    assert skydive.eh_pedido_pc("manda mensagem no WhatsApp pra Ana", ctrl) is False
    assert skydive.eh_pedido_pc("lembra que eu prefiro café", ctrl) is False
    assert skydive.eh_pedido_pc("como está a sessão de código?", ctrl) is False


def test_skydive_prefere_api_direta_sem_thinking_e_cai_para_agy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = carregar(tmp_path / "nao-existe.toml")
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    roteamento.SAUDE.limpar()
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda: False)
    monkeypatch.setattr(
        api_brain,
        "ler_chave",
        lambda pid, pasta=None: "sk-gem-test" if pid == "gemini_api" else None,
    )
    from zervis.cerebro import skydive_live

    # Padrão usa gemini-3-flash-preview com raciocínio 'low' (encadeia missões sem parar)
    ex = skydive.criar_executor_enxuto(cfg, tmp_path / "sky", ctrl)
    assert isinstance(ex, api_brain.ApiBrain)
    assert ex.provedor_api == "gemini_api"
    assert ex.modelo == "gemini-3-flash-preview"
    assert ex.raciocinio == "low"
    assert ex.max_imagens == 1

    # Quando permitir_live=True explicitamente, sobe GeminiLiveBrain WebSocket
    ex_live = skydive.criar_executor_enxuto(cfg, tmp_path / "sky-live", ctrl, permitir_live=True)
    assert isinstance(ex_live, skydive_live.GeminiLiveBrain)
    assert ex_live.provedor_api == "gemini_api"
    assert ex_live.modelo == skydive_live.MODELO_LIVE

    # Com orçamento estourado, cai limpo pro Antigravity enxuto
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda: True)
    monkeypatch.setattr(agy, "instalado", lambda: True)
    monkeypatch.setattr(agy, "modelo_da_familia", lambda fam, esf="": "gemini-4-neon-low")
    ex_fallback = skydive.criar_executor_enxuto(cfg, tmp_path / "sky2", ctrl)
    assert isinstance(ex_fallback, agy.AntigravityBrain)
    assert ex_fallback.modelo == "gemini-4-neon-low"


def test_api_brain_envia_imagem_de_ferramenta_poda_e_passa_reasoning_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _sse(*objs: dict[str, Any]) -> list[str]:
        return [*(f"data: {json.dumps(o)}" for o in objs), "data: [DONE]"]

    chamadas_tela = 0

    @tool("pc_tela", "Captura tela", {})
    async def pc_tela(_args: dict[str, Any]) -> dict[str, Any]:
        nonlocal chamadas_tela
        chamadas_tela += 1
        return {
            "content": [
                {"type": "text", "text": f'{{"quadro": {chamadas_tela}}}'},
                {"type": "image", "data": f"BASE64IMG{chamadas_tela}", "mimeType": "image/jpeg"},
            ]
        }

    mcp = {"jarvis": create_sdk_mcp_server(name="jarvis", tools=[pc_tela])}
    brain = api_brain.ApiBrain(
        "gemini_api",
        "gemini-3-flash-preview",
        tmp_path,
        chave="sk-gem",
        raciocinio="minimal",
        max_imagens=1,
        mcp=mcp,
        livres=["mcp__jarvis__pc_tela"],
    )

    corpos: list[dict[str, Any]] = []
    respostas = [
        _sse(
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "c1",
                                    "extra_content": {
                                        "google": {"thought_signature": "SIG_ROUND_1"}
                                    },
                                    "function": {"name": "pc_tela", "arguments": "{}"},
                                }
                            ]
                        }
                    }
                ]
            }
        ),
        _sse(
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "c2",
                                    "function": {"name": "pc_tela", "arguments": "{}"},
                                }
                            ]
                        }
                    }
                ]
            }
        ),
        _sse({"choices": [{"delta": {"content": "Vi a segunda tela."}}]}),
    ]

    async def fake_linhas(
        _caminho: str, corpo: dict[str, Any], _cab: dict[str, str]
    ) -> AsyncIterator[str]:
        corpos.append(json.loads(json.dumps(corpo)))
        for linha in respostas[len(corpos) - 1]:
            yield linha

    monkeypatch.setattr(brain.http, "linhas", fake_linhas)

    async def rodar() -> str:
        await brain.start("Persona Skydive")
        txt = ""
        async for ev in brain.ask("veja a tela duas vezes"):
            if isinstance(ev, Texto):
                txt += ev.texto
        await brain.close()
        return txt

    assert asyncio.run(rodar()) == "Vi a segunda tela."
    assert corpos[0]["reasoning_effort"] == "minimal"
    # Na 2ª rodada preservou extra_content.google.thought_signature (obrigatório no Gemini 3)
    msgs_r2 = corpos[1]["messages"]
    assert any(
        m.get("role") == "assistant"
        and any(
            tc.get("extra_content") == {"google": {"thought_signature": "SIG_ROUND_1"}}
            for tc in m.get("tool_calls") or []
        )
        for m in msgs_r2
    )
    # Na 2ª rodada recebeu a 1ª imagem como image_url
    assert any(
        isinstance(m.get("content"), list)
        and any(
            b.get("type") == "image_url"
            and b["image_url"]["url"] == "data:image/jpeg;base64,BASE64IMG1"
            for b in m["content"]
        )
        for m in msgs_r2
    )
    # Na 3ª rodada (max_imagens=1): a 1ª imagem foi podada e só a 2ª permaneceu!
    msgs_r3 = corpos[2]["messages"]
    serial_r3 = json.dumps(msgs_r3)
    assert "BASE64IMG2" in serial_r3
    assert "BASE64IMG1" not in serial_r3
    assert "captura anterior omitida" in serial_r3

    # Formato Anthropic: converte _imagens em bloco image dentro de tool_result e poda antigas
    msgs_ant: list[dict[str, Any]] = [
        {"role": "system", "content": "sys"},
        {"role": "tool", "tool_call_id": "t1", "content": "q1", "_imagens": [("image/jpeg", "A1")]},
        {"role": "tool", "tool_call_id": "t2", "content": "q2", "_imagens": [("image/jpeg", "A2")]},
    ]
    podadas = local.podar_imagens(msgs_ant, manter=1)
    _, traduzidas = api_brain._mensagens_anthropic(podadas)
    blocos_t = traduzidas[0]["content"]
    assert isinstance(blocos_t[0]["content"], str) and "omitida" in blocos_t[0]["content"]
    assert isinstance(blocos_t[1]["content"], list)
    assert blocos_t[1]["content"][1]["source"]["data"] == "A2"


def test_com_skydive_forca_reset_em_cli_com_muitas_ferramentas_e_preserva_plugin_agy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)

    completo = _BrainSimulado([("Completo.", None)])
    enxuto = _BrainSimulado([("Passo 1.", None), ("Passo 2.", None)])
    enxuto.ferramentas_usadas = [
        "mcp__jarvis__pc_tela",
        "mcp__jarvis__pc_agir",
        "mcp__jarvis__pc_agir",
    ]
    enxuto.modelo_usado = "gemini-4-neon-low"
    wrapper = skydive.ComSkydive(completo, lambda: enxuto, controlador=ctrl, max_turnos=4)

    async def _rodar() -> None:
        await wrapper.start("persona")
        async for _ in wrapper.ask("clica 3 vezes"):
            pass
        assert wrapper.modelo_usado == "gemini-4-neon-low"
        # Turno com 3+ ferramentas em executor CLI força reset antes do próximo turno
        async for _ in wrapper.ask("agora clica ali"):
            pass

    asyncio.run(_rodar())
    assert enxuto.resets == 1

    # AntigravityBrain com MCP + enxuto=True não passa --include-default-customizations=false
    flags_visto: list[bool] = []

    class _FakeCliente:
        def __init__(self, _c: Any, _amb: Any, *, enxuto: bool = False) -> None:
            flags_visto.append(enxuto)

        async def iniciar(self) -> None:
            raise RuntimeError("pare")

        async def fechar(self) -> None:
            pass

    monkeypatch.setattr(agy, "ClienteAgy", _FakeCliente)
    monkeypatch.setattr(agy, "instalar_plugin", lambda *_a, **_k: None)

    @tool("pc_tela", "Tela", {})
    async def _t(_a: dict[str, Any]) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": "ok"}]}

    brain_agy = agy.AntigravityBrain(
        "gemini-4-neon-low",
        [],
        tmp_path,
        mcp={"jarvis": create_sdk_mcp_server(name="jarvis", tools=[_t])},
        enxuto=True,
    )
    with pytest.raises(RuntimeError, match="pare"):
        asyncio.run(brain_agy._conectar_codex())
    assert flags_visto == [False]


def test_escala_normalizada_0_a_1000_e_hidpi_hyprland(tmp_path: Path) -> None:
    from PIL import Image

    from zervis.sistema import desktop_visao

    img_path = tmp_path / "fullhd.png"
    Image.new("RGB", (1920, 1080), color=(10, 20, 30)).save(img_path, format="PNG")
    quadro = desktop_visao.preparar_quadro(img_path, cursor=(960, 540))
    assert quadro.escala.para_real_norm(74, 673) == (142, 727)
    assert quadro.escala.para_real_norm(74, 836) == (142, 903)
    assert quadro.escala.para_real_norm(956, 65) == (1836, 70)
    assert quadro.escala.para_norm(960, 540) == (500, 500)

    # Controlador com escala='norm' e rede de segurança em 'auto' para y > altura_modelo
    class _DriverFullHD(_DriverMinimo):
        def capturar_tela(self, destino: Path) -> Path:
            destino.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (1920, 1080), color=(10, 20, 30)).save(destino, format="PNG")
            return destino

    drv = _DriverFullHD()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    meta, _ = ctrl.tela_com_visao("norm")
    assert meta["cursor_norm"] == [333, 333]
    ctrl.executar_lote([{"acao": "clicar", "x": 74, "y": 836}], escala="norm")
    assert ("clicar", (142, 903)) in drv.eventos
    drv.eventos.clear()
    # Mesmo se o modelo esquecer escala='norm' e mandar y=836 (> 576) em 'auto', converte 0..1000
    ctrl.executar_lote([{"acao": "clicar", "x": 74, "y": 836}], escala="auto")
    assert ("clicar", (142, 903)) in drv.eventos

    # Hyprland com escala fracionada HiDPI (2560x1440 com scale=1.5 -> 1707x960 lógico)
    drv_hidpi = DriverLinux(
        rodar=lambda cmd, **kw: _ok(
            '[{"width":2560,"height":1440,"scale":1.5,"transform":0,"focused":true,"disabled":false}]'
            if cmd[:2] == ["hyprctl", "monitors"]
            else ""
        ),
        achar_bin=lambda b: "/usr/bin/hyprctl" if b == "hyprctl" else None,
    )
    assert drv_hidpi.dimensoes_logicas() == (1707, 960)
    quadro_hidpi = desktop_visao.preparar_quadro(img_path, tamanho_logico=(1707, 960))
    assert quadro_hidpi.escala.para_real_norm(500, 500) == (854, 480)


# --- 6. Histórico completo no Início + contabilidade real + 429 resiliente no Skydive ------------


def test_skydive_429_pos_acao_confirma_coloca_cooldown_e_troca_para_flash_lite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roteamento.SAUDE.limpar()
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)

    class _BrainApi429(_BrainSimulado):
        provedor_api = "gemini_api"
        modelo = "gemini-3-flash-preview"

    completo = _BrainSimulado([("Completo.", None)])
    ex429 = _BrainApi429([("", "limite_de_uso")])
    ex429.ferramentas_usadas = ["mcp__jarvis__pc_tela", "mcp__jarvis__pc_agir"]
    ex429.modelo_usado = "gemini-3-flash-preview"
    wrapper = skydive.ComSkydive(completo, lambda: ex429, controlador=ctrl)

    async def _rodar() -> list[EventoCerebro]:
        await wrapper.start("persona")
        return [ev async for ev in wrapper.ask("clica em Memória")]

    eventos = asyncio.run(_rodar())
    textos = "".join(ev.texto for ev in eventos if isinstance(ev, Texto))
    assert "Ação executada no PC" in textos
    assert eventos[-1] == Fim(None)
    assert wrapper.provedor_usado == "gemini_api"
    assert wrapper.via_skydive is True
    assert ex429.fechado == 1
    assert roteamento.SAUDE.em_cooldown("skydive:gemini_api:gemini-3-flash-preview") is not None

    # Próximo executor já pula Live e gemini-3-flash-preview (em cooldown) e escolhe flash-lite
    cfg = carregar(tmp_path / "nao-existe.toml")
    roteamento.SAUDE.registrar_falha(
        "skydive:gemini_api:gemini-3.1-flash-live-preview", "limite_de_uso"
    )
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda: False)
    monkeypatch.setattr(
        api_brain,
        "ler_chave",
        lambda pid, pasta=None: "sk-gem-test" if pid == "gemini_api" else None,
    )
    proximo = skydive.criar_executor_enxuto(cfg, tmp_path / "sky-next", ctrl)
    assert isinstance(proximo, api_brain.ApiBrain)
    assert proximo.modelo == "gemini-3.5-flash-lite"
    roteamento.SAUDE.limpar()


def test_historico_registra_erros_desktop_rapido_e_atribui_provedor_skydive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import queue
    from types import SimpleNamespace

    from zervis.cerebro.consumo import Consumo
    from zervis.nucleo import efeitos
    from zervis.nucleo import estados as e
    from zervis.nucleo.servicos.cerebro import ServicoCerebro

    # 1. Turno com erro + provedor Skydive (gemini_api) ainda grava no Início e soma em gemini_api
    registrados: list[tuple[dict[str, str], dict[str, Any] | None]] = []
    consumo = Consumo(tmp_path / "consumo.db")
    cerebro_fake = SimpleNamespace(
        uso={"input_tokens": 3985, "output_tokens": 66},
        provedor_usado="gemini_api",
        modelo_usado="gemini-3-flash-preview",
        modelo="gemini-4-hydrogen-low",
        via_skydive=True,
        via="skydive",
        gastos=[],
        ferramentas_usadas=["mcp__jarvis__pc_tela", "mcp__jarvis__pc_agir"],
    )
    ctx: Any = SimpleNamespace(
        cerebro=cerebro_fake,
        provedor="antigravity",
        consumo=consumo,
        uso_ferramentas=SimpleNamespace(somar=lambda *_a, **_k: None),
        evidencias=SimpleNamespace(registrar=lambda *_a, **_k: None),
        latencias=SimpleNamespace(
            marcar=lambda *_a, **_k: None,
            contexto=lambda *_a, **_k: None,
        ),
        marca=1,
        _turno_cerebro=(1, "t1"),
        _latencia_do_cerebro=lambda _m: "t1",
        turnos=[{"pessoa": "clica em Memória", "jarvis": ""}],
        _fontes=(0, []),
        _gastos_extras=[],
        _gasto_do_turno=None,
        _erro=lambda *_a, **_k: None,
        eventos=queue.Queue(),
    )
    ctx._registrar_turno = lambda t: registrados.append((dict(t), ctx._gasto_do_turno))
    svc = ServicoCerebro(ctx)
    svc._fim_do_cerebro(1, "limite_de_uso")

    assert len(registrados) == 1
    turno_salvo, gasto_salvo = registrados[0]
    assert turno_salvo["pessoa"] == "clica em Memória"
    assert "Limite de uso" in turno_salvo["jarvis"]
    assert gasto_salvo is not None
    assert gasto_salvo["provedor"] == "gemini_api"
    assert gasto_salvo["partes"][0]["rotulo"] == "skydive"
    assert gasto_salvo["ferramentas"] == ["pc_tela", "pc_agir"]
    assert "gemini_api" in consumo.hoje["origens"]
    assert "antigravity" not in consumo.hoje["origens"]

    # 2. Comando instantâneo desktop_rapido (0 tokens) grava no histórico do Início
    registrados.clear()
    drv = _DriverMinimo()
    ctrl = ControladorDesktop(drv, pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    monkeypatch.setattr(desktop_rapido, "tentar", lambda txt: "Focado em chromium.")
    n_fake: Any = SimpleNamespace(
        consumo=SimpleNamespace(somar_local=lambda: None),
        marca=0,
        turnos=[],
        _origem=lambda: "voz",
        _gasto_do_turno=None,
        eventos=queue.Queue(),
    )
    n_fake._registrar_turno = lambda t: registrados.append((dict(t), n_fake._gasto_do_turno))
    efeitos._executar(n_fake, e.EnviarAoCerebro("muda pro navegador"))
    assert len(registrados) == 1
    assert registrados[0][0] == {"pessoa": "muda pro navegador", "jarvis": "Focado em chromium."}
    assert registrados[0][1] == {
        "provedor": "local",
        "partes": [],
        "ferramentas": ["pc_rapido"],
        "local": True,
    }


# --- 7. Disciplina do Skydive: fallback inteligente, deriva, auditoria e reset -------------------


def test_vigia_deriva_para_ao_sair_do_contexto_e_permite_missao_longa() -> None:
    def _chamada(x: int, y: int) -> list[dict[str, Any]]:
        return [
            {
                "id": f"c_{x}_{y}",
                "type": "function",
                "function": {
                    "name": "pc_agir",
                    "arguments": json.dumps({"passos": [{"acao": "clicar", "x": x, "y": y}]}),
                },
            }
        ]

    def _resp(janela: str) -> list[dict[str, Any]]:
        return [
            {
                "role": "tool",
                "content": json.dumps({"ok": True, "feitos": 1, "janela_final": janela}),
            }
        ]

    # 1. Caso real: pediu e-mail no Gmail; passos dentro do Gmail seguem livres (mesmo vários).
    vigia = skydive.VigiaDeriva(
        "abre minha caixa de e-mail e manda uma mensagem para Gabriel",
        "chromium: Inbox (1055) - Gmail",
    )
    for passo in range(6):
        assert (
            vigia.verificar(passo, _chamada(100 + passo * 20, 200), _resp("chromium: Gmail"))
            is None
        )

    # Ao clicar num e-mail/aba do GitHub Actions sem o usuário pedir, pausa imediatamente!
    aviso = vigia.verificar(
        6,
        _chamada(300, 250),
        _resp("chromium: nucleo: histórico · Actions · GitHub"),
    )
    assert aviso is not None
    assert "GitHub" in aviso

    # 2. Se o usuário pediu explicitamente abrir o link, não dá falso positivo.
    vigia_link = skydive.VigiaDeriva("abre o primeiro link da tela", "chromium: Inbox - Gmail")
    assert vigia_link.verificar(0, _chamada(300, 250), _resp("chromium: Actions · GitHub")) is None

    # 3. Missão longa legítima no Kdenlive (8 passos distintos) flui sem interrupção.
    vigia_kden = skydive.VigiaDeriva("corta todos os silêncios do vídeo", "org.kde.kdenlive: Clip")
    for passo in range(8):
        assert (
            vigia_kden.verificar(
                passo, _chamada(100 + passo * 10, 400), _resp("org.kde.kdenlive: Clip")
            )
            is None
        )

    # 4. Loop repetitivo sem progresso (4 rodadas iguais) pausa e pergunta.
    vigia_loop = skydive.VigiaDeriva("clica em salvar", "chromium: Editor")
    assert vigia_loop.verificar(0, _chamada(500, 500), _resp("chromium: Editor")) is None
    assert vigia_loop.verificar(1, _chamada(500, 500), _resp("chromium: Editor")) is None
    assert vigia_loop.verificar(2, _chamada(500, 500), _resp("chromium: Editor")) is None
    aviso_loop = vigia_loop.verificar(3, _chamada(500, 500), _resp("chromium: Editor"))
    assert aviso_loop is not None
    assert "Repeti a mesma ação" in aviso_loop


def test_skydive_fallback_prefere_antigravity_antes_do_flash_lite_e_limita_rodadas_lite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    cfg = carregar(tmp_path / "nao-existe.toml")
    roteamento.SAUDE.limpar()
    roteamento.SAUDE.registrar_falha(
        "skydive:gemini_api:gemini-3.1-flash-live-preview", "limite_de_uso"
    )
    roteamento.SAUDE.registrar_falha("skydive:gemini_api:gemini-3-flash-preview", "limite_de_uso")
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda: False)
    monkeypatch.setattr(
        api_brain,
        "ler_chave",
        lambda pid, pasta=None: "sk-gem-test" if pid == "gemini_api" else None,
    )

    from zervis.cerebro import agy

    # Com Antigravity disponível, prefere Antigravity enxuto ao invés do flash-lite.
    monkeypatch.setattr(agy, "instalado", lambda: True)
    ex_agy = skydive.criar_executor_enxuto(cfg, tmp_path / "sky-agy", ctrl)
    assert isinstance(ex_agy, agy.AntigravityBrain)
    assert ex_agy.enxuto is True

    # Sem Antigravity, cai no flash-lite mas com freio curto (MAX_RODADAS_LITE).
    monkeypatch.setattr(agy, "instalado", lambda: False)
    ex_lite = skydive.criar_executor_enxuto(cfg, tmp_path / "sky-lite", ctrl)
    assert isinstance(ex_lite, api_brain.ApiBrain)
    assert ex_lite.modelo == "gemini-3.5-flash-lite"
    assert ex_lite.max_rodadas == skydive.MAX_RODADAS_LITE
    roteamento.SAUDE.limpar()


def test_skydive_audita_ferramentas_e_reseta_ao_interromper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zervis import atividade
    from zervis.cerebro.codex_mcp import FerramentasCodex

    reg_ativ = atividade.Atividade(tmp_path / "atividade.db")
    monkeypatch.setattr(atividade, "PADRAO", reg_ativ)
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)

    extras = skydive.extras_skydive(ctrl)
    ponte = FerramentasCodex(extras.mcp, [])

    async def _chamar_pc_agir() -> None:
        await ponte.iniciar()
        try:
            await ponte.chamar(
                "mcp__jarvis__pc_agir",
                {"passos": [{"acao": "clicar", "x": 500, "y": 500}], "ver_depois": False},
            )
        finally:
            await ponte.fechar()

    asyncio.run(_chamar_pc_agir())
    recentes = reg_ativ.listar(5)
    assert any(r.get("ferramenta") == "pc_agir" and r.get("tipo") == "execucao" for r in recentes)

    # Interromper o ComSkydive força reset do executor no próximo turno.
    completo = _BrainSimulado([("ok", None)])
    enxuto = _BrainSimulado([("Feito 1.", None), ("Feito 2.", None)])
    wrapper = skydive.ComSkydive(completo, lambda: enxuto, controlador=ctrl, max_turnos=4)

    async def _rodar_interrupcao() -> None:
        await wrapper.start("persona")
        _ = [ev async for ev in wrapper.ask("clica no botão")]
        assert enxuto.resets == 0
        await wrapper.interrupt()
        _ = [ev async for ev in wrapper.ask("clica em outro lugar")]
        assert enxuto.resets == 1

    asyncio.run(_rodar_interrupcao())


def test_api_brain_apos_rodada_pausa_por_deriva_e_interrupcao_limpa_historico(
    tmp_path: Path,
) -> None:
    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    extras = skydive.extras_skydive(ctrl)

    chamadas_api = 0

    async def _rodada_fake(self: Any) -> AsyncIterator[dict[str, Any]]:
        nonlocal chamadas_api
        chamadas_api += 1
        yield {
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": f"call_{chamadas_api}",
                                "function": {
                                    "name": "pc_agir",
                                    "arguments": json.dumps(
                                        {
                                            "passos": [{"acao": "clicar", "x": 100, "y": 100}],
                                            "ver_depois": False,
                                        }
                                    ),
                                },
                            }
                        ]
                    }
                }
            ]
        }

    brain = api_brain.ApiBrain(
        "gemini_api",
        "gemini-3-flash-preview",
        tmp_path / "api",
        chave="sk-teste",
        mcp=extras.mcp,
        livres=list(extras.livres),
        autoaprovar=extras.autoaprovar,
        autoaprovar_de_fora=extras.autoaprovar_de_fora,
        apos_rodada=lambda _r, _c, _res: "A tela mudou para GitHub. Parei aqui.",
    )
    brain._rodada = _rodada_fake.__get__(brain, api_brain.ApiBrain)  # type: ignore[method-assign]

    async def _rodar() -> list[EventoCerebro]:
        await brain.start("persona")
        try:
            return [ev async for ev in brain.ask("manda e-mail")]
        finally:
            await brain.close()

    eventos = asyncio.run(_rodar())
    assert chamadas_api == 1  # parou logo após a 1ª rodada por causa da deriva
    assert any(isinstance(ev, Texto) and "GitHub" in ev.texto for ev in eventos)
    assert eventos[-1] == Fim(None)

    # Interrupção no meio de um turno remove a entrada incompleta sem deixar tool_calls órfãos.
    brain_int = api_brain.ApiBrain(
        "gemini_api",
        "gemini-3-flash-preview",
        tmp_path / "api-int",
        chave="sk-teste",
        mcp=extras.mcp,
        livres=list(extras.livres),
        autoaprovar=extras.autoaprovar,
        autoaprovar_de_fora=extras.autoaprovar_de_fora,
    )

    async def _rodada_interrompida(self: Any) -> AsyncIterator[dict[str, Any]]:
        self._parar = True
        yield {"choices": [{"delta": {"content": "parcial"}}]}

    brain_int._rodada = _rodada_interrompida.__get__(brain_int, api_brain.ApiBrain)  # type: ignore[method-assign]

    async def _rodar_int() -> list[dict[str, Any]]:
        await brain_int.start("persona")
        try:
            _ = [ev async for ev in brain_int.ask("clica no botão")]
            return list(brain_int.mensagens)
        finally:
            await brain_int.close()

    msgs = asyncio.run(_rodar_int())
    assert len(msgs) == 1 and msgs[0]["role"] == "system"


def test_skydive_nao_duplica_agy_e_descarta_agy_sem_ferramentas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zervis.cerebro import agy

    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    cfg = carregar(tmp_path / "nao-existe.toml")
    roteamento.SAUDE.limpar()
    roteamento.SAUDE.registrar_falha(
        "skydive:gemini_api:gemini-3.1-flash-live-preview", "limite_de_uso"
    )
    roteamento.SAUDE.registrar_falha("skydive:gemini_api:gemini-3-flash-preview", "limite_de_uso")
    monkeypatch.setattr(roteamento, "_orcamento_api_atingido", lambda: False)
    monkeypatch.setattr(
        api_brain,
        "ler_chave",
        lambda pid, pasta=None: "sk-gem-test" if pid == "gemini_api" else None,
    )
    monkeypatch.setattr(agy, "instalado", lambda: True)

    # 1. Se o cérebro principal já é AntigravityBrain, envolver() não abre 2º agy acp (evita disputa
    # pelo plugin global zervis) e vai direto para a API HTTP reserva com folga de 6 rodadas.
    principal_agy = agy.AntigravityBrain("gemini-4-hydrogen-low", [], tmp_path / "main-agy")
    envolvido = skydive.envolver(principal_agy, cfg, tmp_path / "sky-no-dup", controlador=ctrl)
    assert isinstance(envolvido, skydive.ComSkydive)
    ex = envolvido._criar_executor()
    assert isinstance(ex, api_brain.ApiBrain)
    assert ex.modelo == "gemini-3.5-flash-lite"
    assert ex.max_rodadas == 6

    # 2. Se um AntigravityBrain no Skydive subir sem ler as ferramentas do Zé (`listou` falso),
    # _garantir_executor descarta na hora, coloca em cooldown e usa o próximo executor.
    agy_quebrado = agy.AntigravityBrain("gemini-4-neon-low", [], tmp_path / "agy-broken")
    agy_quebrado.servidor = object()  # type: ignore[assignment]
    agy_quebrado.listou.clear()

    async def _start_quebrado(_persona: str, _aprovar: Any = None) -> None:
        pass

    async def _close_quebrado() -> None:
        pass

    monkeypatch.setattr(agy_quebrado, "start", _start_quebrado)
    monkeypatch.setattr(agy_quebrado, "close", _close_quebrado)

    reserva = _BrainSimulado([("Feito pelo reserva.", None)])
    fila: list[Any] = [agy_quebrado, reserva]
    wrapper = skydive.ComSkydive(
        _BrainSimulado([("ok", None)]),
        lambda: fila.pop(0) if fila else None,
        controlador=ctrl,
    )

    async def _garantir() -> Any:
        await wrapper.start("persona")
        return await wrapper._garantir_executor()

    escolhido = asyncio.run(_garantir())
    assert escolhido is reserva
    assert roteamento.SAUDE.em_cooldown("skydive:antigravity:gemini-4-neon-low") is not None
    roteamento.SAUDE.limpar()


def test_pc_agir_forca_conferencia_visual_em_envio_e_preserva_passo_simples(
    tmp_path: Path,
) -> None:
    from zervis.cerebro.codex_mcp import FerramentasCodex

    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    extras = skydive.extras_skydive(ctrl)
    ponte = FerramentasCodex(extras.mcp, [])

    async def _rodar() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        await ponte.iniciar()
        try:
            # Lote com digitar + Return (envio): força print mesmo com ver_depois=False!
            res_envio = await ponte.chamar(
                "mcp__jarvis__pc_agir",
                {
                    "passos": [
                        {"acao": "clicar", "x": 160, "y": 160},
                        {"acao": "digitar", "texto": "Olá para todo mundo!"},
                        {"acao": "tecla", "tecla": "Return"},
                    ],
                    "ver_depois": False,
                },
            )
            # Passo único simples com ver_depois=False continua sem print (rápido).
            res_simples = await ponte.chamar(
                "mcp__jarvis__pc_agir",
                {
                    "passos": [{"acao": "clicar", "x": 500, "y": 500}],
                    "ver_depois": False,
                },
            )
            return (
                list(res_envio.model_dump(mode="json", by_alias=True).get("content", [])),
                list(res_simples.model_dump(mode="json", by_alias=True).get("content", [])),
            )
        finally:
            await ponte.fechar()

    blocos_envio, blocos_simples = asyncio.run(_rodar())
    assert any(b.get("type") == "image" for b in blocos_envio)
    assert not any(b.get("type") == "image" for b in blocos_simples)


def test_sem_carimbo_preserva_diretivas_e_skydive_repassa_429_pos_leitura_e_vazio(
    tmp_path: Path,
) -> None:
    from zervis.cerebro.local import sem_carimbo

    # 1. sem_carimbo remove data/hora mas preserva [completo] e tags de emoção.
    assert sem_carimbo("[domingo, 27/12/2026, 12:19] Olá") == "Olá"
    assert sem_carimbo("[27/12 12:19] Pronto.") == "Pronto."
    assert sem_carimbo("[completo]") == "[completo]"
    assert sem_carimbo("[alegria] Deu certo!") == "[alegria] Deu certo!"

    ctrl = ControladorDesktop(_DriverMinimo(), pasta_prints=tmp_path, dormir=lambda _s: None)
    ctrl.iniciar_controle(duracao_s=300)
    roteamento.SAUDE.limpar()

    # 2. 429 após leitura pura (só pc_tela, sem pc_agir) repassa ao completo no mesmo turno.
    class _Ex429Leitura(_BrainSimulado):
        provedor_api = "gemini_api"
        modelo = "gemini-3-flash-preview"

    completo = _BrainSimulado(
        [("Cliquei pelo completo.", None), ("Respondido pelo completo.", None)]
    )
    ex_leitura = _Ex429Leitura([("", "limite_de_uso")])
    ex_leitura.ferramentas_usadas = ["mcp__jarvis__pc_tela"]
    ex_vazio = _BrainSimulado([("", None)])
    fila: list[Any] = [ex_leitura, ex_vazio]
    wrapper = skydive.ComSkydive(completo, lambda: fila.pop(0) if fila else None, controlador=ctrl)

    async def _rodar() -> tuple[list[EventoCerebro], list[EventoCerebro]]:
        await wrapper.start("persona")
        ev1 = [ev async for ev in wrapper.ask("clique em autodesenvolvimento")]
        ev2 = [ev async for ev in wrapper.ask("clique em modelos")]
        return ev1, ev2

    ev1, ev2 = asyncio.run(_rodar())
    assert any(isinstance(ev, Texto) and "Cliquei pelo completo." in ev.texto for ev in ev1)
    assert ev1[-1] == Fim(None)
    assert roteamento.SAUDE.em_cooldown("skydive:gemini_api:gemini-3-flash-preview") is not None
    # 3. Resposta vazia sem ação também repassa ao completo (nunca fica mudo).
    assert any(isinstance(ev, Texto) and "Respondido pelo completo." in ev.texto for ev in ev2)
    assert ev2[-1] == Fim(None)
    roteamento.SAUDE.limpar()
