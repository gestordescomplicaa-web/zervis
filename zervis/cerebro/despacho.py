"""Despacho universal de modelos com Switch Auto (fila ordenável + cooldown inteligente).

Camada única consumida por todas as funcionalidades do Zérvis que precisam de LLM:
- `candidatos(papel, ...)`: resolve a ordem exata de provedores prontos seguindo `roteamento.py`.
- `consultar_texto(papel, prompt, ...)`: consulta em 1 turno em qualquer um dos 10 provedores
  (Claude, Codex, Antigravity, OpenCode, Gemini API, Anthropic API, OpenAI, OpenRouter,
  OmniRoute e Local/Ollama), com troca automática em cascata se o provedor falhar.
- `criar_motor(papel, pasta, ...)`: cria um `MotorComSwitch` para fluxos conversacionais
  (Via Rápida, Atendimento, Empresas/Grupos, Leads), trocando de provedor antes da primeira
  palavra caso o atual bata limite ou falhe.
- `opcoes_universais(...)`: catálogo agrupado e consistente para seletores da UI.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.cerebro import (
    acesso,
    agy,
    api_brain,
    codex,
    contas,
    local,
    modelos,
    omniroute,
    opencode_brain,
    orcamento,
    rapido,
    roteamento,
)
from zervis.cerebro.motores import (
    ENDERECOS,
    Motor,
    MotorAnthropic,
    MotorAntigravity,
    MotorCodex,
    MotorErro,
    MotorLocal,
    MotorOpenAI,
    MotorPlano,
)

log = logging.getLogger(__name__)


class DespachoErro(RuntimeError):
    """Nenhum provedor disponível respondeu à consulta."""


@dataclass(frozen=True)
class Candidato:
    provedor: str
    modelo: str = ""


def parsear_override(spec: str) -> tuple[str, str]:
    """Interpreta `'auto'`, `'provedor|modelo'`, `'provedor'` ou ID legado."""
    bruto = str(spec or "").strip()
    if not bruto or bruto.lower() == "auto":
        return "", ""
    if "|" in bruto:
        prov, _, mod = bruto.partition("|")
        return roteamento.canonico(prov), mod.strip()
    cand = roteamento.canonico(bruto)
    if cand in roteamento.PROVEDORES_SET:
        return cand, ""
    if bruto.startswith("claude-"):
        return "claude", bruto
    return "", ""


def classificar_erro(erro: Exception, provedor: str) -> str:
    """Normaliza exceções de qualquer provedor em um código padrão de cooldown."""
    texto = str(erro).lower()
    if any(
        s in texto
        for s in (
            "limite_de_uso",
            "rate limit",
            "quota",
            "exhausted",
            "429",
            "too many requests",
            "credit",
        )
    ):
        return "limite_de_uso"
    if any(
        s in texto
        for s in (
            "temporary failure in name resolution",
            "name or service not known",
            "nodename nor servname",
            "network is unreachable",
            "connection refused",
            "connection reset",
            "eai_again",
            "enotfound",
        )
    ):
        return f"falha_{roteamento.canonico(provedor)}"
    if any(
        s in texto
        for s in (
            "acesso_invalido",
            "401",
            "403",
            "api_key_invalid",
            "invalid api key",
            "unauthorized",
            "unauthenticated",
            "disabled claude subscription",
            "not logged",
            "auth",
        )
    ):
        return "acesso_invalido"
    if any(s in texto for s in ("tempo_esgotado", "timeout", "timed out")):
        return "tempo_esgotado"
    if "transporte_encerrado" in texto:
        return "transporte_encerrado"
    return f"falha_{roteamento.canonico(provedor)}"


def candidatos(
    papel: str,
    *,
    override: str = "",
    permitir_fallback: bool | None = None,
    apenas_clis: bool = False,
    isolar_api: bool = False,
    cfg: Any | None = None,
    arquivo: Path | None = None,
    saude: roteamento.SaudeProvedores | None = None,
    checar_rede: bool = False,
    primeiro_padrao: str = "",
) -> list[Candidato]:
    """Resolve a lista ordenada de `(provedor, modelo)` prontos para atender `papel`."""
    rot = roteamento.ler(arquivo, primeiro=primeiro_padrao)
    painel_saude = saude or roteamento.SAUDE
    modelos_fila = {str(item["id"]): str(item.get("modelo") or "") for item in rot["fila"]}
    fila_ativa = [
        Candidato(str(item["id"]), str(item.get("modelo") or ""))
        for item in rot["fila"]
        if item.get("ativo", True)
    ]

    prov_ov, mod_ov = parsear_override(override)
    papel_cfg = rot["papeis"].get(papel) or {
        "modo": "auto",
        "provedor": "",
        "modelo": "",
        "fallback": True,
    }

    primario: Candidato | None = None
    usar_fallback: bool
    if prov_ov:
        primario = Candidato(prov_ov, mod_ov or modelos_fila.get(prov_ov, ""))
        usar_fallback = rot["switch_auto"] if permitir_fallback is None else bool(permitir_fallback)
    elif papel_cfg.get("modo") == "fixo" and papel_cfg.get("provedor"):
        p_fixo = str(papel_cfg["provedor"])
        m_fixo = str(papel_cfg.get("modelo") or modelos_fila.get(p_fixo, ""))
        primario = Candidato(p_fixo, m_fixo)
        padrao_fb = bool(papel_cfg.get("fallback", True)) and bool(rot["switch_auto"])
        usar_fallback = padrao_fb if permitir_fallback is None else bool(permitir_fallback)
    else:
        usar_fallback = rot["switch_auto"] if permitir_fallback is None else bool(permitir_fallback)

    brutos: list[Candidato] = []
    if primario is not None:
        brutos.append(primario)
        if usar_fallback:
            for item in fila_ativa:
                if item.provedor != primario.provedor:
                    brutos.append(item)
    else:
        brutos = list(fila_ativa) if usar_fallback else fila_ativa[:1]

    if apenas_clis:
        brutos = [c for c in brutos if c.provedor in roteamento.CLIS_SESSAO]

    if (
        isolar_api
        and rot.get("empresas_isolam_api", True)
        and primario is not None
        and orcamento.usa_chave_api(primario.provedor)
    ):
        brutos = [
            c
            for c in brutos
            if c.provedor == primario.provedor or orcamento.usa_chave_api(c.provedor)
        ]

    prontos: list[Candidato] = []
    em_cooldown: list[Candidato] = []
    for cand in brutos:
        disp = roteamento.disponibilidade(
            cand.provedor,
            cfg=cfg,
            saude=painel_saude,
            checar_rede=checar_rede,
        )
        if disp["pronto"]:
            prontos.append(cand)
        elif disp["configurado"] and disp["cooldown"] is not None:
            em_cooldown.append(cand)
    if prontos or em_cooldown:
        return prontos or em_cooldown
    # Sem nenhum provedor ativo pronto (ex.: instalação só com chave de API salva): tenta
    # provedores configurados na fila quando em modo automático com Switch Auto ligado.
    if primario is None and usar_fallback and not apenas_clis:
        for item in rot["fila"]:
            if item.get("ativo", True):
                continue
            cand = Candidato(str(item["id"]), str(item.get("modelo") or ""))
            disp = roteamento.disponibilidade(
                cand.provedor, cfg=cfg, saude=painel_saude, checar_rede=checar_rede
            )
            if disp["pronto"]:
                prontos.append(cand)
    return prontos


def _modelo_padrao_motor(provedor: str, modelo: str) -> str:
    if modelo.strip():
        return modelo.strip()
    return roteamento.MODELO_PADRAO_PROVEDOR.get(provedor, "")


def _criar_motor_unico(
    cand: Candidato,
    pasta: Path,
    *,
    foto: Callable[[], str] | None = None,
    cfg: Any | None = None,
    max_tokens: int = 1200,
) -> Motor:
    pid = roteamento.canonico(cand.provedor)
    mod = _modelo_padrao_motor(pid, cand.modelo)
    if pid == "claude":
        return MotorPlano(mod or "claude-sonnet-5-5", pasta / "claude", foto)
    if pid == "codex":
        return MotorCodex(cand.modelo, pasta / "codex", foto)
    if pid == "antigravity":
        if not agy.instalado():
            raise MotorErro("O Antigravity não está instalado.")
        return MotorAntigravity(cand.modelo, pasta / "antigravity", foto)
    if pid == "opencode":
        if not opencode_brain.instalado():
            raise MotorErro("O OpenCode não está instalado.")
        return opencode_brain.MotorOpenCode(cand.modelo, pasta / "opencode")
    if pid == "anthropic_api":
        chave = api_brain.ler_chave("anthropic_api")
        if not chave:
            raise MotorErro("falta a chave de API da Anthropic")
        return MotorAnthropic(chave, mod or "claude-sonnet-4-5", ENDERECOS["anthropic"], max_tokens)
    if pid in ("gemini_api", "openai", "openrouter"):
        chave = api_brain.ler_chave(pid)
        if not chave:
            raise MotorErro(f"falta a chave de API do {roteamento.NOME_PROVEDOR.get(pid, pid)}")
        info = api_brain.PROVEDORES[pid]
        return MotorOpenAI(
            info.chave_motor, info.endereco, chave, mod or info.modelo_padrao, "", max_tokens
        )
    if pid == "omniroute":
        arq = lugares.CONFIG / "omniroute.key"
        base = omniroute.ler_endereco() or "http://127.0.0.1:20128"
        if cfg is not None:
            with contextlib.suppress(Exception):
                arq = cfg.caminho("cerebro", "omniroute_arquivo_chave")
                base = str(cfg["cerebro"]["omniroute_endereco"])
        chave = omniroute.ler_chave(arq)
        if not chave:
            raise MotorErro("falta a chave do OmniRoute")
        return MotorOpenAI(
            "omniroute", f"{base.rstrip('/')}/v1", chave, mod or "auto/subscription", "", max_tokens
        )
    if pid == "local":
        endereco = local.ENDERECO
        if cfg is not None:
            with contextlib.suppress(Exception):
                endereco = str(cfg["cerebro"]["local_endereco"])
        return MotorLocal(mod or local.MODELO, endereco)
    raise MotorErro(f"provedor desconhecido: {pid}")


async def _consultar_claude_sdk(
    prompt: str,
    sistema: str,
    pasta: Path,
    modelo: str,
    pensamento_tokens: int,
) -> tuple[str, dict[str, Any] | None]:
    from claude_agent_sdk import (
        AssistantMessage,
        ClaudeAgentOptions,
        ResultMessage,
        TextBlock,
        query,
    )

    async def rodar(ambiente: dict[str, str]) -> tuple[str, dict[str, Any] | None]:
        opcoes = ClaudeAgentOptions(
            system_prompt=sistema,
            tools=[],
            allowed_tools=[],
            permission_mode="default",
            setting_sources=[],
            strict_mcp_config=True,
            model=modelo or "claude-haiku-4-5-20251001",
            cwd=str(pasta),
            max_turns=1,
            env=ambiente,
            thinking={"type": "enabled", "budget_tokens": pensamento_tokens}
            if pensamento_tokens
            else {"type": "disabled"},
        )
        texto, uso = "", None
        async for msg in query(prompt=prompt, options=opcoes):
            acesso.conferir(msg)
            if isinstance(msg, AssistantMessage):
                texto += "".join(b.text for b in msg.content if isinstance(b, TextBlock))
            elif isinstance(msg, ResultMessage):
                uso = msg.usage
        return texto, uso

    cs = contas.Contas()
    atual = cs.em_uso("claude")
    contas_claude = sorted(cs.listar("claude"), key=lambda c: c.id != atual.id)
    ultimo_erro: Exception | None = None
    for conta in contas_claude:
        ambiente = {"CLAUDE_CONFIG_DIR": str(conta.onde)}
        if conta.login.is_file():
            ambiente["ANTHROPIC_API_KEY"] = ""
        try:
            return await rodar(ambiente)
        except Exception as erro:
            ultimo_erro = erro
            log.warning("despacho claude (%s) falhou: %s", conta.id, erro)
    if ultimo_erro is not None:
        raise ultimo_erro
    return await rodar({})


async def _consultar_candidato(
    cand: Candidato,
    prompt: str,
    *,
    sistema: str,
    pasta: Path,
    busca: bool,
    tempo_limite_s: float,
    pensamento_tokens: int,
    cfg: Any | None = None,
) -> tuple[str, dict[str, Any] | None]:
    pid = roteamento.canonico(cand.provedor)
    await asyncio.to_thread(pasta.mkdir, parents=True, exist_ok=True, mode=0o700)
    if pid == "claude":
        return await _consultar_claude_sdk(prompt, sistema, pasta, cand.modelo, pensamento_tokens)
    if pid == "antigravity":
        return await agy.consultar(
            prompt, sistema, pasta / "antigravity", modelo=cand.modelo, busca=busca
        )
    if pid == "codex":
        return await codex.consultar(prompt, sistema, pasta / "codex", modelo=cand.modelo)
    if pid == "opencode":
        return await opencode_brain.consultar(
            prompt, sistema, pasta / "opencode", modelo=cand.modelo, tempo_limite_s=tempo_limite_s
        )
    motor = _criar_motor_unico(cand, pasta, cfg=cfg, max_tokens=2048)
    partes: list[str] = []
    try:
        await motor.iniciar(sistema)
        async for pedaco in motor.gerar(sistema, [{"role": "user", "content": prompt}]):
            partes.append(pedaco)
        texto = "".join(partes).strip()
        if not texto:
            raise MotorErro("sem_resposta")
        return texto, motor.uso
    finally:
        await motor.fechar()


async def consultar_texto(
    papel: str,
    prompt: str,
    *,
    sistema: str = "",
    override: str = "",
    permitir_fallback: bool | None = None,
    busca: bool = False,
    pasta: Path | None = None,
    tempo_limite_s: float = 120.0,
    pensamento_tokens: int = 0,
    cfg: Any | None = None,
    arquivo: Path | None = None,
    saude: roteamento.SaudeProvedores | None = None,
) -> tuple[str, dict[str, Any] | None]:
    """Executa consulta em 1 turno respeitando o papel e a Fila de Switch Auto."""
    painel_saude = saude or roteamento.SAUDE
    lista = candidatos(
        papel,
        override=override,
        permitir_fallback=permitir_fallback,
        cfg=cfg,
        arquivo=arquivo,
        saude=painel_saude,
    )
    if not lista:
        raise DespachoErro("Nenhum modelo configurado ou disponível na fila de Switch Auto.")
    raiz = pasta or (lugares.DADOS / "cerebro")
    ultimo_erro: Exception | None = None
    for idx, cand in enumerate(lista):
        try:
            return await _consultar_candidato(
                cand,
                prompt,
                sistema=sistema,
                pasta=raiz,
                busca=busca,
                tempo_limite_s=tempo_limite_s,
                pensamento_tokens=pensamento_tokens,
                cfg=cfg,
            )
        except Exception as erro:
            ultimo_erro = erro
            codigo = classificar_erro(erro, cand.provedor)
            painel_saude.registrar_falha(cand.provedor, codigo)
            if idx + 1 < len(lista):
                proximo = lista[idx + 1]
                painel_saude.registrar_troca(papel, cand.provedor, proximo.provedor, codigo)
                log.warning(
                    "despacho (%s): %s falhou (%s); trocando para %s",
                    papel,
                    cand.provedor,
                    codigo,
                    proximo.provedor,
                )
    raise DespachoErro(f"Todos os modelos falharam ({ultimo_erro}).") from ultimo_erro


class MotorComSwitch:
    """Motor conversacional que segue a fila de Switch Auto e troca antes da primeira palavra."""

    com_estado = True

    def __init__(
        self,
        papel: str,
        lista: list[Candidato],
        pasta: Path,
        *,
        foto: Callable[[], str] | None = None,
        cfg: Any | None = None,
        saude: roteamento.SaudeProvedores | None = None,
    ) -> None:
        if not lista:
            raise MotorErro("Nenhum motor disponível na fila.")
        self.papel = papel
        self.lista = lista
        self.pasta = pasta
        self.foto = foto
        self.cfg = cfg
        self.saude = saude or roteamento.SAUDE
        self.posicao = 0
        self.nome: str = lista[0].provedor
        self._motor: Motor | None = None
        self.sistema = ""
        self.turnos: list[tuple[str, str]] = []

    @property
    def provedor_ativo(self) -> str:
        return self.lista[self.posicao].provedor

    @property
    def modelo(self) -> str:
        if self._motor is not None:
            return self._motor.modelo
        return self.lista[self.posicao].modelo

    @property
    def uso(self) -> dict[str, Any] | None:
        return self._motor.uso if self._motor is not None else None

    async def _abrir_atual(self) -> Motor:
        while self.posicao < len(self.lista):
            cand = self.lista[self.posicao]
            try:
                motor = _criar_motor_unico(cand, self.pasta, foto=self.foto, cfg=self.cfg)
                await motor.iniciar(self.sistema)
                self._motor = motor
                self.nome = motor.nome
                return motor
            except Exception as erro:
                codigo = classificar_erro(erro, cand.provedor)
                self.saude.registrar_falha(cand.provedor, codigo)
                if self.posicao + 1 >= len(self.lista):
                    raise MotorErro(codigo) from erro
                proximo = self.lista[self.posicao + 1]
                self.saude.registrar_troca(self.papel, cand.provedor, proximo.provedor, codigo)
                self.posicao += 1
        raise MotorErro("sem_motor_disponivel")

    async def iniciar(self, sistema: str) -> None:
        self.sistema = sistema
        await self._abrir_atual()

    async def gerar(self, sistema: str, mensagens: list[dict[str, str]]) -> AsyncIterator[str]:
        if sistema:
            self.sistema = sistema
        pedido = str(mensagens[-1].get("content") or "") if mensagens else ""
        msgs_envio = list(mensagens)
        while True:
            motor = self._motor or await self._abrir_atual()
            resposta = ""
            try:
                async for pedaco in motor.gerar(self.sistema, msgs_envio):
                    resposta += pedaco
                    yield pedaco
                if pedido:
                    self.turnos = [*self.turnos, (pedido, resposta)][-6:]
                return
            except Exception as erro:
                cand_atual = self.lista[self.posicao]
                codigo = classificar_erro(erro, cand_atual.provedor)
                self.saude.registrar_falha(cand_atual.provedor, codigo)
                if resposta.strip() or self.posicao + 1 >= len(self.lista):
                    raise MotorErro(str(erro)) from erro
                with contextlib.suppress(Exception):
                    await motor.fechar()
                self._motor = None
                proximo = self.lista[self.posicao + 1]
                self.saude.registrar_troca(
                    self.papel, cand_atual.provedor, proximo.provedor, codigo
                )
                self.posicao += 1
                await self._abrir_atual()
                if self.turnos:
                    contexto = "\n".join(f"Usuário: {p}\nZérvis: {r}" for p, r in self.turnos)
                    conteudo = (
                        f"Conversa anterior (contexto):\n{contexto}\n\nPedido atual:\n{pedido}"
                    )
                    msgs_envio = [{"role": "user", "content": conteudo}]

    async def interromper(self) -> None:
        if self._motor is not None:
            await self._motor.interromper()

    async def reiniciar(self) -> None:
        await self.fechar()
        self.posicao, self.turnos = 0, []
        await self._abrir_atual()

    async def fechar(self) -> None:
        motor, self._motor = self._motor, None
        if motor is not None:
            with contextlib.suppress(Exception):
                await motor.fechar()


def criar_motor(
    papel: str,
    pasta: Path,
    *,
    override: str = "",
    permitir_fallback: bool | None = None,
    isolar_api: bool = False,
    foto: Callable[[], str] | None = None,
    cfg: Any | None = None,
    arquivo: Path | None = None,
    saude: roteamento.SaudeProvedores | None = None,
) -> MotorComSwitch:
    """Cria `MotorComSwitch` respeitando `papel`, override opcional e a Fila de Switch Auto."""
    lista = candidatos(
        papel,
        override=override,
        permitir_fallback=permitir_fallback,
        isolar_api=isolar_api,
        cfg=cfg,
        arquivo=arquivo,
        saude=saude,
    )
    if not lista:
        raise MotorErro("Nenhum provedor configurado ou disponível.")
    return MotorComSwitch(papel, lista, pasta, foto=foto, cfg=cfg, saude=saude)


def modelos_do_provedor(provedor: str, cfg: Any | None = None) -> list[dict[str, str]]:
    """Lista os modelos conhecidos para um provedor (para seletores da UI)."""
    pid = roteamento.canonico(provedor)
    if pid in ("claude", "codex", "antigravity", "opencode"):
        return [{"id": m["id"], "nome": m["nome"]} for m in modelos.do_cerebro(pid)]
    if pid in api_brain.PROVEDORES:
        return api_brain.modelos_padrao(pid)
    if pid == "local":
        endereco = local.ENDERECO
        if cfg is not None:
            with contextlib.suppress(Exception):
                endereco = str(cfg["cerebro"]["local_endereco"])
        return local.que_funcionam(endereco)
    if pid == "omniroute":
        arq = lugares.CONFIG / "omniroute.key"
        endereco = omniroute.ler_endereco() or "http://127.0.0.1:20128"
        if cfg is not None:
            with contextlib.suppress(Exception):
                arq = cfg.caminho("cerebro", "omniroute_arquivo_chave")
                endereco = str(cfg["cerebro"]["omniroute_endereco"])
        chave = omniroute.ler_chave(arq)
        if not chave:
            return []
        try:
            return [{"id": r, "nome": r} for r in omniroute.modelos(endereco, chave)]
        except omniroute.OmniErro:
            return []
    return []


def opcoes_universais(
    *,
    cfg: Any | None = None,
    arquivo: Path | None = None,
    saude: roteamento.SaudeProvedores | None = None,
    incluir_auto: bool = True,
) -> list[dict[str, Any]]:
    """Opções agrupadas para seletores da UI (Switch Auto + Assinaturas + APIs + Gateway/Local)."""
    rot = roteamento.ler(arquivo)
    modelos_fila = {str(item["id"]): str(item.get("modelo") or "") for item in rot["fila"]}
    grupos: list[dict[str, Any]] = []
    if incluir_auto:
        ativos = [
            roteamento.NOME_PROVEDOR.get(str(i["id"]), str(i["id"]))
            for i in rot["fila"]
            if i.get("ativo", True)
        ][:3]
        detalhe = " → ".join(ativos) if ativos else "Fila configurada em Modelos"
        grupos.append(
            {
                "titulo": "Automático",
                "itens": [
                    {
                        "valor": "auto",
                        "provedor": "auto",
                        "modelo": "",
                        "nome": "Switch Auto (Fila)",
                        "tipo": "auto",
                        "detalhe": detalhe,
                        "pronto": True,
                    }
                ],
            }
        )
    secoes = (
        ("Assinaturas", ("antigravity", "codex", "claude", "opencode")),
        ("Chave de API", ("anthropic_api", "gemini_api", "openai", "openrouter")),
        ("Gateway / Local", ("omniroute", "local")),
    )
    for titulo, ids in secoes:
        itens = []
        for pid in ids:
            disp = roteamento.disponibilidade(pid, cfg=cfg, saude=saude)
            mod = modelos_fila.get(pid, "")
            itens.append(
                {
                    "valor": f"{pid}|{mod}" if mod else pid,
                    "provedor": pid,
                    "modelo": mod,
                    "nome": disp["nome"],
                    "tipo": disp["tipo"],
                    "detalhe": disp["motivo"],
                    "pronto": disp["pronto"],
                }
            )
        grupos.append({"titulo": titulo, "itens": itens})
    return grupos


def motor_via_rapida_disponivel(via: dict[str, Any], pasta: Path) -> Motor | None:
    """Auxiliar para `rapido.py`: tenta via rápida configurada, caindo para `criar_motor`."""
    try:
        if (motor := rapido.criar_motor(via, pasta)) is not None:
            return motor
    except MotorErro:
        pass
    try:
        return criar_motor("via_rapida", pasta)
    except MotorErro:
        return None


def modelo_valido(spec: str) -> bool:
    """True para `'auto'`, vazio, ID legado Claude ou `'provedor'`/`'provedor|modelo'` válidos."""
    bruto = str(spec or "").strip()
    if not bruto or bruto.lower() == "auto":
        return True
    if len(bruto) > 160 or any(c.isspace() for c in bruto):
        return False
    prov, mod = parsear_override(bruto)
    return prov in roteamento.PROVEDORES_SET and len(mod) <= 120


def opcoes_select_simples(cfg: Any | None = None) -> list[dict[str, str]]:
    """Lista `{id, nome}` para `<select>` (ex.: Vídeos): Switch Auto + todos os provedores."""
    saida: list[dict[str, str]] = [{"id": "auto", "nome": "Padrão de Modelos (Switch Auto)"}]
    for grupo in opcoes_universais(cfg=cfg, incluir_auto=False):
        for item in grupo["itens"]:
            sufixo = " · pronto" if item["pronto"] else ""
            saida.append({"id": item["valor"], "nome": f"{item['nome']}{sufixo}"})
    return saida


def motor_para_mensagens(cfg: Any, pasta: Path) -> Motor:
    """Motor para julgamento de leads/mensagens: via rápida se ligada, senão Switch Auto."""
    via = rapido.efetiva(cfg["via_rapida"])
    if via["ligada"]:
        with contextlib.suppress(MotorErro):
            if (motor := rapido.criar_motor(via, pasta)) is not None:
                return motor
    with contextlib.suppress(MotorErro):
        return criar_motor("atendimento", pasta, cfg=cfg)
    return MotorPlano("haiku", pasta)
