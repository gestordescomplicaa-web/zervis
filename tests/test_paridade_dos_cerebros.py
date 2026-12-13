"""A paridade dos cérebros (ADR 0154): o Zé é um só, e o cérebro é só o modelo.

Todo cérebro recebe a mesma persona e as mesmas ferramentas, e cada ferramenta passa pela mesma
política: o vigia antes, a aprovação falada, a Atividade, o ajuste da resposta, o turno de fora e o
vigia depois, também quando a chamada cai. O Claude faz isso pelos ganchos do Claude Code; o Codex,
o Antigravity e o local, por `ClaudeBrain.executar`. Aqui o mesmo pedido passa pelos dois caminhos
e o rastro tem de ser igual. Um cérebro novo entra nesta lista; uma regra nova entra no rastro.
"""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import (
    PermissionResultDeny,
    ToolPermissionContext,
    create_sdk_mcp_server,
    tool,
)

from zervis import atividade
from zervis.cerebro import agy, codex, opencode_brain
from zervis.cerebro.agy import AntigravityBrain
from zervis.cerebro.api_brain import ApiBrain
from zervis.cerebro.base import Resposta
from zervis.cerebro.claude import ClaudeBrain
from zervis.cerebro.codex import CodexBrain
from zervis.cerebro.codex_mcp import FerramentasCodex
from zervis.cerebro.local import LocalBrain
from zervis.cerebro.opencode_brain import OpenCodeBrain

LER, ENVIAR, SOMAR = "mcp__teste__ler", "mcp__teste__enviar", "mcp__teste__somar"
Rastro = list[tuple[Any, ...]]


class Vigia:
    def __init__(self, rastro: Rastro, recusar: set[str]) -> None:
        self.rastro, self.recusar = rastro, recusar

    async def antes(self, nome: str, entrada: dict[str, Any]) -> str | None:
        self.rastro.append(("vigia antes", nome))
        return "Recusada pelo vigia." if nome in self.recusar else None

    def novo_pedido(self, texto: str) -> None:
        return None

    def depois(self, nome: str, erro: bool) -> None:
        self.rastro.append(("vigia depois", nome, erro))


def _cerebros(pasta: Path) -> dict[str, Callable[..., ClaudeBrain]]:
    return {
        "claude": lambda **kw: ClaudeBrain("", [], pasta / "claude", **kw),
        "codex": lambda **kw: CodexBrain("", [], pasta / "codex", **kw),
        "antigravity": lambda **kw: AntigravityBrain("", [], pasta / "agy", **kw),
        "opencode": lambda **kw: OpenCodeBrain("", [], pasta / "opencode", **kw),
        "local": lambda **kw: LocalBrain("gemma", pasta / "local", **kw),
        "api": lambda **kw: ApiBrain(
            "gemini_api", "gemini-2.5-flash", pasta / "api", chave="k", **kw
        ),
        "anthropic_api": lambda **kw: ApiBrain(
            "anthropic_api", "claude-sonnet-4-5", pasta / "anthropic_api", chave="k", **kw
        ),
    }


async def _pelo_claude_code(
    brain: ClaudeBrain, nome: str, entrada: dict[str, Any], chamar: Callable[[], Awaitable[Any]]
) -> None:
    """O que o Claude Code faz com uma ferramenta: o PreToolUse, o can_use_tool (só fora das
    liberadas), a chamada e o PostToolUse ou o PostToolUseFailure."""
    pre = {"hook_event_name": "PreToolUse", "tool_name": nome, "tool_input": entrada}
    saida: Any = await brain._antes_da_ferramenta(pre, None, {"signal": None})  # type: ignore[arg-type]
    if saida.get("hookSpecificOutput", {}).get("permissionDecision") == "deny":
        return
    if nome not in brain.livres:
        decisao = await brain._pode_usar(nome, entrada, ToolPermissionContext())
        if isinstance(decisao, PermissionResultDeny):
            return
    evento = {"tool_name": nome, "tool_input": entrada}
    try:
        resposta = await chamar()
    except Exception:
        falha = {**evento, "hook_event_name": "PostToolUseFailure"}
        await brain._ferramenta_falhou(falha, None, {"signal": None})  # type: ignore[arg-type]
        return
    pos = {**evento, "hook_event_name": "PostToolUse", "tool_response": resposta}
    await brain._depois_da_ferramenta(pos, None, {"signal": None})  # type: ignore[arg-type]


# Cada cenário: os pedidos do modelo em ordem (nome, entrada), quem o vigia recusa, o que o usuário
# responde e se a chamada cai. O rastro de todo cérebro tem de ser o mesmo.
Cenario = tuple[list[tuple[str, dict[str, Any]]], set[str], bool, bool]
CENARIOS: dict[str, Cenario] = {
    "aprovada": ([(SOMAR, {"a": 2, "b": 3})], set(), True, False),
    "negada pela voz": ([(SOMAR, {"a": 2, "b": 3})], set(), False, False),
    "recusada pelo vigia": ([(SOMAR, {"a": 2, "b": 3})], {SOMAR}, True, False),
    "livre sem pergunta": ([(LER, {})], set(), False, False),
    # Depois de ler texto de terceiros, a livre que muda algo pede a voz (turno de fora).
    "turno de fora": ([(LER, {}), (ENVIAR, {})], set(), False, False),
    "chamada caiu": ([(SOMAR, {"a": 2, "b": 3})], set(), True, True),
}


@pytest.mark.parametrize("cenario", list(CENARIOS))
def test_a_mesma_politica_em_todo_cerebro(
    cenario: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pedidos, recusar, aprova, cai = CENARIOS[cenario]

    @tool("somar", "Soma dois números", {"a": int, "b": int})
    async def somar(args: dict[str, Any]) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": str(args["a"] + args["b"])}]}

    @tool("ler", "Lê uma página", {})
    async def ler(_args: dict[str, Any]) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": "texto da página"}]}

    @tool("enviar", "Envia uma mensagem", {})
    async def enviar(_args: dict[str, Any]) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": "enviada"}]}

    mcp = {"teste": create_sdk_mcp_server(name="teste", tools=[somar, ler, enviar])}
    rastros: dict[str, Rastro] = {}

    async def rodar(id_: str, criar: Callable[..., ClaudeBrain]) -> None:
        rastro: Rastro = []
        rastros[id_] = rastro

        async def aprovar(frase: str) -> Resposta:
            rastro.append(("voz",))
            return Resposta(aprova)

        def depois(nome: str, resposta: Any) -> None:
            erro = isinstance(resposta, dict) and bool(resposta.get("isError"))
            rastro.append(("depois", nome, erro))

        monkeypatch.setattr(
            atividade, "registrar_externa", lambda nome, *_: rastro.append(("atividade", nome))
        )
        monkeypatch.setattr(
            atividade.PADRAO, "registrar", lambda tipo, *_a, **_k: rastro.append((tipo,))
        )
        monkeypatch.setattr(atividade.PADRAO, "autorizada", lambda *_a, **_k: None)
        brain = criar(
            livres=[LER, ENVIAR],
            com_efeito=frozenset({ENVIAR}),
            de_fora=lambda nome: "a página" if nome == LER else "",
            vigia=Vigia(rastro, recusar),
            depois=depois,
        )
        brain.aprovar = aprovar
        ponte = FerramentasCodex(mcp, [])
        await ponte.iniciar()
        if cai:

            async def caiu(*_args: Any) -> Any:
                raise TimeoutError

            monkeypatch.setattr(ponte, "chamar", caiu)
        try:
            for nome, entrada in pedidos:
                rastro.append(("pede", nome))
                if id_ == "claude":

                    async def chamar(nome: str = nome, entrada: dict[str, Any] = entrada) -> Any:
                        resultado = await ponte.chamar(nome, entrada)
                        rastro.append(("chamou", nome))
                        return resultado.model_dump(mode="json", by_alias=True)

                    await _pelo_claude_code(brain, nome, entrada, chamar)
                else:
                    brain.ponte_mcp = ponte
                    original = ponte.chamar

                    async def contar(
                        nome: str, entrada: dict[str, Any], original: Any = original
                    ) -> Any:
                        resultado = await original(nome, entrada)
                        rastro.append(("chamou", nome))
                        return resultado

                    monkeypatch.setattr(ponte, "chamar", contar)
                    await brain.executar(nome, entrada)
                    monkeypatch.setattr(ponte, "chamar", original)
        finally:
            await ponte.fechar()

    async def todos() -> None:
        for id_, criar in _cerebros(tmp_path).items():
            await rodar(id_, criar)

    asyncio.run(todos())
    esperado = rastros["claude"]
    assert esperado, "o cenário não fez nada"
    for id_, rastro in rastros.items():
        assert rastro == esperado, f"{id_} diverge do Claude em {cenario!r}"


def test_a_mesma_persona_em_todo_cerebro(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A persona e a foto da memória curta chegam inteiras a cada cérebro, pelo canal dele."""
    persona, foto = "Você é o Zé, o assistente de quem usa.", "Memória curta: reunião às 15h."
    recebidas: dict[str, str] = {}

    class Cliente:
        def __init__(self, *args: Any, **_kw: Any) -> None:
            self.chamadas: set[Any] = set()

        async def iniciar(self) -> None:
            return None

        async def pedir(self, metodo: str, params: dict[str, Any], _espera: float = 20) -> Any:
            if metodo == "thread/start":
                recebidas["codex"] = params["baseInstructions"]
                return {"thread": {"id": "t"}, "model": "m"}
            if metodo == "session/new":
                if "_meta" in params:
                    recebidas["antigravity"] = params["_meta"]["antigravity"]["systemPrompt"][
                        "append"
                    ]
                else:
                    recebidas["opencode"] = (Path(params["cwd"]) / "persona-opencode.md").read_text(
                        encoding="utf-8"
                    )
                return {"sessionId": "s"}
            return {}

        async def fechar(self) -> None:
            return None

    monkeypatch.setattr(codex, "ClienteCodex", Cliente)
    monkeypatch.setattr(agy, "ClienteAgy", Cliente)
    monkeypatch.setattr(opencode_brain, "ClienteOpenCode", Cliente)

    async def apagar(_conversa: str) -> None:
        return None

    monkeypatch.setattr(agy, "apagar_conversa", apagar)

    async def aquecer(_brain: Any) -> None:
        return None  # o local lê o prompt no Ollama ao preparar; aqui não há Ollama

    monkeypatch.setattr(LocalBrain, "_aquecer", aquecer)

    async def rodar() -> None:
        for id_, criar in _cerebros(tmp_path).items():
            brain = criar(foto=lambda: foto)
            if id_ == "claude":
                brain.persona = persona
                recebidas[id_] = str(brain.opcoes().system_prompt)
            elif isinstance(brain, LocalBrain | ApiBrain):
                brain.persona = persona
                await brain._preparar()
                recebidas[id_] = brain.mensagens[0]["content"]
            else:
                await brain.start(persona)
                await brain.close()

    asyncio.run(rodar())
    assert set(recebidas) == {
        "claude",
        "codex",
        "antigravity",
        "opencode",
        "local",
        "api",
        "anthropic_api",
    }
    for id_, prompt in recebidas.items():
        assert prompt.startswith(persona) and foto in prompt, id_


def test_persona_nao_usa_nome_de_ferramenta_de_um_cerebro_so() -> None:
    """Cada cérebro vê as ferramentas com um prefixo próprio (o Claude Code, `mcp__servidor__`;
    a ponte do Codex, do Antigravity e do local, `ze__servidor__`). A persona as cita pelo nome
    da ferramenta e do servidor, que todos enxergam: "as ferramentas mcp__navegador__" só fazia
    sentido para o Claude."""
    for arquivo in (Path(__file__).parents[1] / "zervis" / "persona").glob("*.md"):
        texto = arquivo.read_text()
        assert "mcp__" not in texto and "ze__" not in texto, arquivo.name
