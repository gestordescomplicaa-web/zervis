"""O cérebro do agente de atendimento e dos grupos: o modelo que responde no texto e nas ligações.

Suporta todos os provedores configurados no Zérvis (Switch Auto pela fila, Antigravity, Claude,
Codex, OpenCode, Anthropic, OpenAI, Gemini API, OpenRouter, OmniRoute e Local/Ollama).
"""

import shutil
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.cerebro import (
    agy,
    despacho,
    local,
    modelos,
    omniroute,
    opencode_brain,
    rapido,
    roteamento,
)

PADRAO = {"motor": "plano", "modelo": "claude-haiku-4-5-20251001"}
ASSINATURAS = ("auto", "plano", "codex", "antigravity", "opencode")
EXTRAS = ("omniroute", "local")
# Os modelos rápidos de cada chave de API (o primeiro é o sugerido para ligações).
API = {
    "anthropic": [
        ("claude-haiku-4-5-20251001", "Haiku 4.5"),
        ("claude-sonnet-4-5", "Sonnet 4.5"),
        ("claude-sonnet-5-5", "Sonnet 5.5"),
    ],
    "openai": [("gpt-5.4-mini", "GPT-5.4 mini"), ("gpt-4o-mini", "GPT-4o mini")],
    "gemini": [
        ("gemini-3-flash-preview", "Gemini 3 Flash"),
        ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite"),
        ("gemini-3.1-pro-preview", "Gemini 3.1 Pro"),
    ],
    "openrouter": [
        ("openai/gpt-5.4-mini", "GPT-5.4 mini"),
        ("google/gemini-2.5-flash", "Gemini 2.5 Flash"),
    ],
}
NOMES_API = {
    "anthropic": "Anthropic",
    "openai": "OpenAI",
    "gemini": "Gemini API",
    "openrouter": "OpenRouter",
}
SEM_MODELO_OBRIGATORIO = frozenset(
    {"auto", "antigravity", "codex", "opencode", "local", "omniroute"}
)
MAX_TOKENS = 400


def tem_chave(motor: str) -> bool:
    return rapido.ler_chave(motor, "") is not None


def opcoes() -> list[dict[str, Any]]:
    """Os grupos da escolha na página: valor `"motor|modelo"`, nome e detalhe."""
    rot = roteamento.ler()
    ativos = [
        roteamento.NOME_PROVEDOR.get(str(i["id"]), str(i["id"]))
        for i in rot["fila"]
        if i.get("ativo", True)
    ][:3]
    grupos: list[dict[str, Any]] = [
        {
            "titulo": "Automático · Switch Auto",
            "itens": [
                {
                    "valor": "auto|",
                    "nome": "Switch Auto (Fila de Modelos)",
                    "detalhe": " → ".join(ativos) if ativos else "Segue a fila em Modelos.",
                }
            ],
        }
    ]
    if agy.instalado():
        modelos_agy = modelos.do_cerebro("antigravity", aguardar=False)
        itens_agy = [
            {"valor": "antigravity|", "nome": "Automático (Sonnet)", "detalhe": "Conta Google."}
        ] + [
            {"valor": f"antigravity|{m['id']}", "nome": m["nome"], "detalhe": "Conta Google."}
            for m in modelos_agy
        ]
        grupos.append({"titulo": "Antigravity · conta Google", "itens": itens_agy})
    grupos.append(
        {
            "titulo": "Claude · assinatura",
            "itens": [
                {
                    "valor": f"plano|{m['id']}",
                    "nome": m["nome"],
                    "detalhe": "Sem chave. 2 a 3 s nas ligações.",
                }
                for m in modelos.CLAUDE
            ],
        }
    )
    if shutil.which("codex"):
        codex_lista = modelos.do_cerebro("codex", aguardar=False)
        itens_codex = [{"valor": "codex|", "nome": "Padrão da conta", "detalhe": "Sem chave."}] + [
            {"valor": f"codex|{m['id']}", "nome": m["nome"], "detalhe": "Sem chave."}
            for m in codex_lista
        ]
        grupos.append({"titulo": "Codex · assinatura", "itens": itens_codex})
    if shutil.which("opencode"):
        oc_lista = modelos.do_cerebro("opencode", aguardar=False)[:15]
        itens_oc = [
            {"valor": "opencode|", "nome": "Padrão do OpenCode", "detalhe": "75+ provedores."}
        ] + [
            {"valor": f"opencode|{m['id']}", "nome": m["nome"], "detalhe": "OpenCode."}
            for m in oc_lista
        ]
        grupos.append({"titulo": "OpenCode · 75+ provedores", "itens": itens_oc})
    for motor, lista in API.items():
        if tem_chave(motor):
            grupos.append(
                {
                    "titulo": f"{NOMES_API[motor]} · chave de API",
                    "itens": [
                        {
                            "valor": f"{motor}|{mid}",
                            "nome": nome,
                            "detalhe": "Mais rápido e ideal para grupos corporativos.",
                        }
                        for mid, nome in lista
                    ],
                }
            )
    if omniroute.ler_chave(lugares.CONFIG / "omniroute.key"):
        grupos.append(
            {
                "titulo": "OmniRoute · gateway",
                "itens": [
                    {
                        "valor": "omniroute|auto/subscription",
                        "nome": "Auto Subscription",
                        "detalhe": "Gateway OmniRoute configurado em Modelos.",
                    }
                ],
            }
        )
    if modelos_locais := local.que_funcionam(local.ENDERECO):
        grupos.append(
            {
                "titulo": "Local · Ollama",
                "itens": [
                    {
                        "valor": f"local|{m['id']}",
                        "nome": m["nome"],
                        "detalhe": "Roda nesta máquina, sem custo por token.",
                    }
                    for m in modelos_locais
                ],
            }
        )
    return grupos


def validar(valor: Any) -> dict[str, str]:
    """`"motor|modelo"` (da página) ou o dicionário gravado -> a escolha conferida."""
    if isinstance(valor, dict):
        motor, modelo = str(valor.get("motor", "")), str(valor.get("modelo", ""))
    else:
        motor, _, modelo = str(valor or "").partition("|")
    aliases = {"gemini_api": "gemini", "anthropic_api": "anthropic", "claude": "plano"}
    motor = aliases.get(motor.strip().lower(), motor.strip().lower())
    modelo = modelo.strip()
    if motor not in (*ASSINATURAS, *API, *EXTRAS) or len(modelo) > 120:
        raise ValueError("Modelo inválido.")
    if motor not in SEM_MODELO_OBRIGATORIO and not modelo:
        raise ValueError("Modelo inválido.")
    return {"motor": motor, "modelo": modelo}


def nome(escolha: dict[str, str]) -> str:
    """Como a página mostra a escolha: `"Haiku 4.5 · Claude (assinatura)"`."""
    motor, modelo = escolha.get("motor", ""), escolha.get("modelo", "")
    if motor == "auto":
        return "Switch Auto (Fila de Modelos)"
    if motor == "antigravity":
        return f"{modelo or 'Automático'} · Antigravity (Google)"
    if motor == "opencode":
        return f"{modelo or 'Padrão'} · OpenCode"
    if motor == "plano":
        rotulo = next((m["nome"] for m in modelos.CLAUDE if m["id"] == modelo), modelo)
        return f"{rotulo} · Claude (assinatura)"
    if motor == "codex":
        return f"{modelo or 'Padrão'} · Codex (assinatura)"
    if motor == "omniroute":
        return f"{modelo or 'auto/subscription'} · OmniRoute"
    if motor == "local":
        return f"{modelo or local.MODELO} · Local (Ollama)"
    rotulo = next((n for mid, n in API.get(motor, []) if mid == modelo), modelo)
    return f"{rotulo} · {NOMES_API.get(motor, motor)} (API)"


def rapido_nas_ligacoes(escolha: dict[str, str]) -> bool:
    return escolha.get("motor") in (*API, "omniroute")


def criar(
    escolha: dict[str, str],
    pasta: Path,
    *,
    papel: str = "atendimento",
    isolar_api: bool = False,
) -> Any:
    """O motor da escolha, com Switch Auto automático quando ligado em Modelos."""
    motor, modelo = escolha.get("motor", ""), escolha.get("modelo", "")
    if motor == "auto":
        try:
            return despacho.criar_motor(papel, pasta, isolar_api=isolar_api)
        except rapido.MotorErro:
            return rapido.MotorPlano(PADRAO["modelo"], pasta)
    override = f"{motor}|{modelo}" if modelo else motor
    if motor in API:
        via = {"motor": motor, "modelo": modelo, "endereco": "", "arquivo_chave": "",
               "raciocinio": "minimal", "max_tokens": MAX_TOKENS}  # fmt: skip
        if (feito := rapido.criar_motor(via, pasta)) is not None:
            return feito
        return rapido.MotorPlano(PADRAO["modelo"], pasta)
    if motor == "opencode" and opencode_brain.instalado():
        return opencode_brain.MotorOpenCode(modelo, pasta / "opencode")
    if motor == "local":
        return rapido.MotorLocal(modelo or local.MODELO, local.ENDERECO)
    if motor == "omniroute":
        via = {"motor": "omniroute", "modelo": modelo or "auto/subscription", "endereco": "",
               "arquivo_chave": "", "raciocinio": "minimal", "max_tokens": MAX_TOKENS}  # fmt: skip
        if (feito := rapido.criar_motor(via, pasta)) is not None:
            return feito
    try:
        return despacho.criar_motor(papel, pasta, override=override, isolar_api=isolar_api)
    except rapido.MotorErro:
        pass
    if motor == "antigravity":
        return rapido.MotorAntigravity(modelo, pasta / "antigravity")
    if motor == "codex":
        return rapido.MotorCodex(modelo, pasta / "codex")
    return rapido.MotorPlano(modelo or PADRAO["modelo"], pasta)


def chaves() -> list[dict[str, Any]]:
    """As chaves de API que o agente pode usar (as mesmas da via rápida), para a página."""
    saida = []
    for motor in API:
        situacao = rapido.situacao_da_chave(motor)
        saida.append(
            {
                "motor": motor,
                "nome": NOMES_API[motor],
                "tem": bool(situacao.get("tem")),
                "fim": situacao.get("fim", ""),
                "origem": situacao.get("origem", ""),
                "modelo": API[motor][0][0],
            }
        )
    return saida
