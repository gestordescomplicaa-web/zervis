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
    ex = skydive.criar_executor_enxuto(cfg, tmp_path / "sky", ctrl)
    assert isinstance(ex, api_brain.ApiBrain)
    assert ex.provedor_api == "gemini_api"
    assert ex.modelo == "gemini-3-flash-preview"
    assert ex.raciocinio == "minimal"
    assert ex.max_imagens == 1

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
