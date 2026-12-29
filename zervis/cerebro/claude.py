"""Cérebro Claude pelo Agent SDK, com o login de assinatura do Claude Code (ADR 0002, Prova 1).

Sessão contínua (um `ClaudeSDKClient` conectado), texto em pedaços para falar por frase e
aprovação falada pelo `can_use_tool`. Lições da Fase 0 que valem aqui:
- `permission_mode="default"` sempre explícito: sem ele, via OmniRoute, uma ferramenta que
  exigia aprovação rodou sem perguntar (ADR 0008);
- `strict_mcp_config=True`: sem ele os conectores do claude.ai entram na sessão;
- `setting_sources=[]` e uma pasta vazia: nada de CLAUDE.md ou configurações de projeto.

O OmniRoute é este mesmo cérebro com outro `env` (zervis/cerebro/omniroute.py). Para os dois
vale o tempo limite: sem nenhuma mensagem do modelo em `tempo_limite_s`, o pedido falha e a
sessão é refeita. Depois da primeira mensagem não há prazo (a aprovação falada pode levar 40 s).
"""

import asyncio
import contextlib
import logging
import warnings
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookContext,
    HookMatcher,
    PermissionResultAllow,
    PermissionResultDeny,
    RateLimitEvent,
    ResultMessage,
    StreamEvent,
    ToolPermissionContext,
    ToolUseBlock,
)
from claude_agent_sdk.types import CanUseToolShadowedWarning, HookInput, SyncHookJSONOutput

from zervis import atividade, fuso
from zervis.cerebro import carga, code_mode, code_mode_ponte
from zervis.cerebro.base import Aprovar, EventoCerebro, Fim, Texto
from zervis.cerebro.codex_mcp import FerramentasCodex
from zervis.sistema.politica import frase_confere

log = logging.getLogger(__name__)
# As ferramentas só de leitura (`livres`) passam sem o `can_use_tool` de propósito.
warnings.filterwarnings("ignore", category=CanUseToolShadowedWarning)
FUSO = fuso.local()
# O gancho de antes de cada ferramenta pode esperar o navegador voltar de quem usa (até 10 min,
# `navegador/controle.py`). Vencido o prazo do SDK (60 s por padrão), a ferramenta rodaria com
# quem usa ainda no controle: o prazo aqui é maior que a espera.
ESPERA_ANTES_S = 660.0
DIAS = [
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
    "domingo",
]


class Vigia(Protocol):
    """Quem segura as ferramentas antes de rodarem (o navegador pausado ou com quem usa, ADR
    0143): `antes` devolve None para deixar rodar, ou o motivo da recusa, que vai ao modelo."""

    async def antes(self, nome: str, entrada: dict[str, Any]) -> str | None: ...

    def novo_pedido(self, texto: str) -> None: ...

    def depois(self, nome: str, erro: bool) -> None: ...


def carimbo(agora: datetime | None = None) -> str:
    """Data e hora no começo de cada pedido: o cérebro não tem relógio próprio."""
    agora = agora or datetime.now(FUSO)
    return f"[{DIAS[agora.weekday()]}, {agora:%d/%m/%Y, %H:%M}]"


def _quem_publica(entrada: dict[str, Any]) -> str:
    """Publicar sozinho é a aprovação dada uma vez (ADR 0126): a frase diz isso com todas as
    letras."""
    if entrada.get("publicar") is True:
        return "e cada um vai ao ar sozinho, assim que ficar pronto, sem te perguntar."
    return "publicar fica com você."


def _edicao(entrada: dict[str, Any]) -> str:
    """A edição de uma automação (ADR 0141), com o "publicar sozinho" dito com todas as letras."""
    partes = []
    if entrada.get("quando"):
        partes.append(f"para rodar {entrada['quando']}")
    if entrada.get("temas"):
        partes.append(f"com os temas {', '.join(str(t) for t in entrada['temas'][:3])}")
    if entrada.get("tema"):
        partes.append(f"com o tema {entrada['tema']}")
    if entrada.get("duracao"):
        partes.append(f"com {entrada['duracao']} segundos")
    if entrada.get("texto"):
        partes.append(f"com o texto: {entrada['texto']}")
    if entrada.get("nome"):
        partes.append(f"com o nome {entrada['nome']}")
    if entrada.get("publicar") is True:
        partes.append("e cada um vai ao ar sozinho, assim que ficar pronto, sem te perguntar")
    elif entrada.get("publicar") is False:
        partes.append("e publicar volta a esperar a sua aprovação")
    mudar = " ".join(partes) or "como você pediu"
    return f"Vou mudar a automação {entrada.get('id', '')} {mudar}."


def descrever(nome: str, entrada: dict[str, Any]) -> str:
    """O que vai ser feito, numa frase falável, para o usuário aprovar ou negar."""
    if nome == "WebSearch":
        return f"Vou pesquisar na internet: {entrada.get('query', '')}."
    if nome == "WebFetch":
        endereco = urlsplit(str(entrada.get("url", ""))).hostname or "um endereço"
        return f"Vou abrir a página {endereco.removeprefix('www.')}."
    if nome == "mcp__jarvis__sessao_criar":
        onde = entrada.get("projeto_novo") or entrada.get("pasta", "")
        tarefa = entrada.get("tarefa", "")
        return f"Vou criar a sessão {entrada.get('nome', '')} em {onde}" + (
            f", com a tarefa: {tarefa}" if tarefa else "."
        )
    if nome == "mcp__jarvis__projeto3d_criar":
        tipo = "a peça" if entrada.get("tipo") == "peca" else "a arte"
        return f"Vou criar o projeto 3D {entrada.get('nome', '')} e uma sessão para modelar {tipo}."
    if nome == "mcp__jarvis__projeto3d_imprimir":
        return f"Vou mandar {entrada.get('projeto', 'a peça')} para a impressora."
    if nome == "mcp__jarvis__impressora_comando":
        acoes = {"pausar": "pausar", "retomar": "retomar", "parar": "cancelar"}
        return f"Vou {acoes.get(str(entrada.get('comando')), 'mexer na')} a impressão."
    if nome == "mcp__jarvis__sessao_enviar":
        return f"Vou mandar para a sessão: {entrada.get('texto', '')}"
    if nome == "mcp__jarvis__sessao_trocar":
        conta = f", conta {entrada['conta']}" if entrada.get("conta") else ""
        return f"Vou passar a sessão para o {str(entrada.get('agente', '')).capitalize()}{conta}."
    if nome == "mcp__jarvis__sessao_parar":
        return "Vou parar a sessão."
    if nome == "mcp__jarvis__sessao_continuar":
        return "Vou mandar a sessão continuar de onde parou."
    if nome == "mcp__jarvis__skill_criar":
        return f"Vou criar a skill {entrada.get('nome', '')}. O texto está no Barehands."
    if nome == "mcp__jarvis__skill_corrigir":
        return f"Vou corrigir a skill {entrada.get('nome', '')}. A mudança está no Barehands."
    if nome == "mcp__jarvis__memoria":
        texto, antigo = entrada.get("texto", ""), entrada.get("antigo", "")
        dono = "sobre você" if entrada.get("alvo") == "usuario" else "nas minhas notas"
        if entrada.get("acao") == "trocar":
            return f"Vou trocar na memória {dono} o trecho {antigo} por: {texto}"
        if entrada.get("acao") == "remover":
            return f"Vou tirar da memória {dono}: {antigo}"
        return f"Vou guardar na memória {dono}: {texto}"
    if nome == "mcp__jarvis__automacao_pergunta":
        return f"Vou agendar ({entrada.get('quando', '')}) a pergunta: {entrada.get('texto', '')}"
    if nome == "mcp__jarvis__automacao_mudar":
        acao = {"pausar": "pausar", "retomar": "retomar", "remover": "remover"}.get(
            str(entrada.get("acao")), "mudar"
        )
        return f"Vou {acao} a automação {entrada.get('id', '')}."
    if nome == "mcp__jarvis__automacao_editar":
        return _edicao(entrada)
    if nome == "mcp__jarvis__marketing_video_criar":
        assunto = entrada.get("tema") or f"o artigo {entrada.get('artigo', '')}"
        return f"Vou criar um vídeo de {entrada.get('duracao') or 30} segundos sobre {assunto}."
    if nome in ("mcp__jarvis__marketing_video_agendar", "mcp__jarvis__marketing_post_agendar"):
        o_que = "vídeos" if nome.endswith("video_agendar") else "carrosséis"
        temas = [str(t) for t in entrada.get("temas") or []]
        sobre = f"sobre {', '.join(temas[:3])}" if temas else "com o tema escolhido pelo site"
        return (
            f"Vou agendar {o_que} ({entrada.get('quando', '')}) {sobre}; {_quem_publica(entrada)}"
        )
    if nome == "mcp__jarvis__marketing_agendar":
        return (
            f"Vou agendar artigos do blog ({entrada.get('quando', '')}); {_quem_publica(entrada)}"
        )
    if nome == "mcp__jarvis__marketing_video_publicar":
        return (
            f"Vou publicar no Instagram o vídeo {_titulo_do_video(str(entrada.get('video', '')))}."
        )
    if nome == "mcp__jarvis__janela_abrir":
        return "Vou abrir a minha janela; a câmera acende."
    if nome == "mcp__jarvis__conector_cadastrar":
        if entrada.get("tipo") == "http":
            onde = urlsplit(str(entrada.get("url", ""))).hostname or "um endereço"
            alvo = f"ligado a {onde}"
        else:
            partes = [str(entrada.get("comando", "")), *map(str, entrada.get("argumentos") or [])]
            alvo = f"rodando {' '.join(p for p in partes if p)[:120]}"
        return f"Vou cadastrar o conector {entrada.get('nome', '')}, {alvo}."
    if nome == "mcp__jarvis__sistema_executar":
        argumentos = " ".join(str(a) for a in entrada.get("argumentos") or [])
        return (
            f"Vou executar {str(entrada.get('acao', '')).replace('-', ' ')} {argumentos}".strip()
            + "."
        )
    if nome.startswith("mcp__"):
        _, servidor, ferramenta = [*nome.split("__", 2), "", ""][:3]
        argumentos = ", ".join(f"{k} {v}" for k, v in entrada.items() if isinstance(v, str | int))
        resumo = f": {argumentos[:120]}" if argumentos else ""
        return f"Vou usar {ferramenta.replace('_', ' ')} do {servidor}{resumo}."
    return f"Vou usar a ferramenta {nome}."


def _titulo_do_video(ident: str) -> str:
    """O título do vídeo, para a pergunta de aprovação dizer qual é (ADR 0109)."""
    from zervis.video import videos

    try:
        v = videos.PADRAO.ler(ident)
    except videos.VideoErro:
        return ident
    return f"“{v.titulo or v.tema}”"


def _negado(motivo: str) -> SyncHookJSONOutput:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": motivo,
        }
    }


class ClaudeBrain:
    def __init__(
        self,
        modelo: str,
        ferramentas: list[str],
        pasta: Path,
        env: dict[str, str] | None = None,
        tempo_limite_s: float = 30.0,
        assinatura: bool = True,
        mcp: dict[str, Any] | None = None,
        livres: list[str] | None = None,
        bloqueadas: list[str] | None = None,
        foto: Callable[[], str] | None = None,
        prechecar: Callable[[str, dict[str, Any]], str | None] | None = None,
        mostrar: Callable[[str, dict[str, Any]], None] | None = None,
        descrever_extra: Callable[[str, dict[str, Any]], str | None] | None = None,
        autoaprovar: Callable[[str, dict[str, Any]], bool] | None = None,
        frase_exata: Callable[[str, dict[str, Any]], str | None] | None = None,
        depois: Callable[[str, Any], Any | None] | None = None,
        de_fora: Callable[[str], str] | None = None,
        com_efeito: frozenset[str] = frozenset(),
        autoaprovar_de_fora: Callable[[str, dict[str, Any]], bool] | None = None,
        essenciais: Callable[[], set[str]] = carga.do_uso_registrado,
        vigia: Vigia | None = None,
        enxuto: bool = False,
        modo_codigo: bool | str = "auto",
        limiar_codigo: int = code_mode.LIMIAR_AUTO_ATIVACAO,
    ) -> None:
        self.modelo = modelo
        self.ferramentas = ferramentas
        self.pasta = pasta
        self.env = env or {}
        self.tempo_limite_s = tempo_limite_s
        self.enxuto = enxuto
        self.mcp = mcp or {}  # servidores MCP do Zé (o pacote ferramentas)
        self.livres = livres or []  # ferramentas só de leitura: sem pergunta falada
        # Ferramentas MCP fora da lista: o cérebro nem as vê (cada descrição custa tokens em
        # todo turno; o navegador tem 25 e o Zé usa umas 15).
        self.bloqueadas = bloqueadas or []
        # As sempre à mão; as outras o modelo acha pela busca (zervis/cerebro/carga.py).
        self.essenciais = essenciais
        self.foto = foto  # memória curta, lida a cada sessão nova (foto congelada)
        self.prechecar = prechecar  # recusa antes da pergunta falada o que já vai falhar
        self.mostrar = mostrar  # põe na tela o que a fala resume (o diff de uma skill)
        self.descrever_extra = descrever_extra  # frase que depende de estado (uma sugestão)
        self.autoaprovar = (
            autoaprovar  # risco baixo pela política (volume, abrir app): sem pergunta
        )
        self.frase_exata = frase_exata  # risco 3: "sim" não basta, só a frase exata
        # O que uma ferramenta devolveu, como o modelo deve ver (o navegador corta e mascara);
        # None = sem mudança. Roda também nas livres, que não passam pelo can_use_tool.
        self.depois = depois
        # Entrada de fora (plano de maturidade, Frente 2): depois de uma ferramenta que traz texto
        # de terceiros (`de_fora` diz de onde; "" = não traz), o turno é "de fora". Nele, a
        # política de risco só libera o que `autoaprovar_de_fora` liberar, e as livres que mudam
        # algo (`com_efeito`) pedem a aprovação falada como as outras: uma mensagem, uma página
        # ou um conector não executam nada sem o usuário, pela voz dele.
        self.de_fora = de_fora
        self.com_efeito = com_efeito
        self.autoaprovar_de_fora = autoaprovar_de_fora
        self.vigia = vigia  # segura as ferramentas antes de rodarem (o navegador, ADR 0143)
        self.fonte_de_fora = ""  # de onde veio o texto de terceiros deste turno ("": nenhum)
        self.assinatura = assinatura  # False pelo OmniRoute: o RateLimitEvent não é da assinatura
        self.cliente: ClaudeSDKClient | None = None
        self.persona = ""
        self.aprovar: Aprovar | None = None
        self.limite: dict[str, Any] = {}  # último RateLimitEvent (janela de 5 horas etc.)
        self.ferramentas_usadas: list[str] = []  # as desta resposta (o mapa do cérebro conta)
        self.uso: dict[str, Any] | None = None
        self._erro_resposta: str | None = None
        self.modelo_usado: str | None = None  # o que respondeu de fato (o OmniRoute escolhe)
        # As ferramentas do Zé nos cérebros que não são o Claude Code (Codex, Antigravity, local):
        # a ponte as abre, e `executar` passa cada chamada pela mesma política dos ganchos daqui.
        self.ponte_mcp: FerramentasCodex | None = None
        self.modo_codigo: bool | str = modo_codigo
        self.limiar_codigo: int = int(limiar_codigo)
        self.ponte_codigo: code_mode_ponte.PonteCodeModeApi | None = None

    async def start(self, persona: str, aprovar: Aprovar | None = None) -> None:
        self.persona, self.aprovar = persona, aprovar
        self.pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            await self._conectar()  # aquece: a primeira pergunta não paga a conexão
        except Exception as erro:
            log.warning("cérebro não conectou ao subir: %s", type(erro).__name__)
            self.cliente = None

    def opcoes(self) -> ClaudeAgentOptions:
        prompt = self.persona
        if self.foto is not None:
            prompt += "\n\n" + self.foto()
        nativas, livres = list(self.ferramentas), list(self.livres)
        servidores_mcp: dict[str, Any] = self.mcp
        if self.ponte_codigo is not None:
            prompt += code_mode_ponte.REGRAS_CODE_MODE
            servidores_mcp = {code_mode_ponte.SERVIDOR_SDK: self.ponte_codigo.servidor_sdk()}
            livres.extend(
                [
                    f"{code_mode_ponte.PREFIXO_SDK}{code_mode.NOME_BUSCAR}",
                    f"{code_mode_ponte.PREFIXO_SDK}{code_mode.NOME_EXECUTAR}",
                ]
            )
        elif self.mcp:
            # Ferramentas sob demanda: sem o ToolSearch na lista, o Claude Code punha a
            # descrição de todas em cada chamada (~42 mil tokens, carga.py).
            if carga.BUSCA not in nativas:
                nativas.append(carga.BUSCA)
            livres.append(carga.BUSCA)  # achar uma ferramenta não muda nada: sem pergunta
            carga.marcar(self.mcp, self.essenciais())
        extras: dict[str, Any] = {}
        if self.enxuto:
            # Em grupos corporativos e respostas rápidas, desliga skills/plugins/slash commands
            # pessoais do CLI para cortar overhead de tokens sem afetar MCP/Apps do escopo.
            extras["skills"] = []
            extras["plugins"] = []
            extras["extra_args"] = {"disable-slash-commands": None}
        return ClaudeAgentOptions(
            system_prompt=prompt,
            tools=nativas,
            allowed_tools=livres,
            disallowed_tools=list(self.bloqueadas),
            mcp_servers=servidores_mcp,
            can_use_tool=self._pode_usar,
            hooks={
                "PreToolUse": [
                    HookMatcher(hooks=[self._antes_da_ferramenta], timeout=ESPERA_ANTES_S)
                ],
                "PostToolUse": [HookMatcher(hooks=[self._depois_da_ferramenta])],
                "PostToolUseFailure": [HookMatcher(hooks=[self._ferramenta_falhou])],
            },
            permission_mode="default",
            setting_sources=[],
            strict_mcp_config=True,
            include_partial_messages=True,
            model=self.modelo,
            cwd=str(self.pasta),
            env=self.env,
            **extras,
        )

    async def _preparar_code_mode(self) -> None:
        if (
            not self.mcp
            or self.ponte_codigo is not None
            or not code_mode_ponte.pode_ativar(self.modo_codigo)
        ):
            return
        ponte = FerramentasCodex(self.mcp, self.bloqueadas)
        try:
            await ponte.iniciar()
        except Exception:
            await ponte.fechar()
            raise
        ponte_codigo = code_mode_ponte.PonteCodeModeApi.montar_da_ponte_mcp(
            ponte, self.executar, modo=self.modo_codigo, limiar=self.limiar_codigo
        )
        if ponte_codigo is None:
            await ponte.fechar()
            return
        self.ponte_mcp = ponte
        self.ponte_codigo = ponte_codigo

    async def _conectar(self) -> ClaudeSDKClient:
        if self.cliente is None:
            await self._preparar_code_mode()
            cliente = ClaudeSDKClient(options=self.opcoes())
            try:
                await cliente.connect()
            except BaseException:
                await self.reset()
                raise
            self.cliente = cliente
        return self.cliente

    def precisa_perguntar(self, nome: str) -> bool:
        """A ferramenta passa pela aprovação: as que não são livres, e, num turno de fora, as
        livres que mudam alguma coisa."""
        return nome not in self.livres or (bool(self.fonte_de_fora) and nome in self.com_efeito)

    def viu(self, nome: str) -> None:
        """Depois de cada ferramenta: se ela trouxe texto de terceiros, o turno passa a ser de
        fora até o fim (o próximo pedido do usuário recomeça limpo)."""
        if self.fonte_de_fora or self.de_fora is None:
            return
        if fonte := self.de_fora(nome):
            from zervis.memoria import protecao

            self.fonte_de_fora = fonte
            protecao.PADRAO.marcar_externo(fonte)
            log.info("turno de fora: leu %s (%s)", fonte, nome)

    async def _antes_da_ferramenta(
        self, entrada: HookInput, _id: str | None, _contexto: HookContext
    ) -> SyncHookJSONOutput:
        """As livres não passam pelo `can_use_tool`: num turno de fora, as que mudam algo
        passam pela mesma aprovação aqui."""
        if entrada["hook_event_name"] != "PreToolUse":
            return {}
        nome = entrada["tool_name"]
        if code_mode_ponte.eh_meta_qualquer(nome):
            return {}
        dados = entrada.get("tool_input") or {}
        if motivo := await self.segurar(nome, dados):
            return _negado(motivo)
        if nome not in self.livres:
            return {}
        if not self.precisa_perguntar(nome):
            if motivo := self._prechecar(nome, dados):
                return _negado(motivo)
            return {}
        decisao = await self._pode_usar(nome, dados, ToolPermissionContext())
        if isinstance(decisao, PermissionResultDeny):
            return _negado(decisao.message)
        return {}

    def _prechecar(self, nome: str, entrada: dict[str, Any]) -> str | None:
        """Aplica `prechecar` também em ferramentas livres (freio de loop e travas de setor)."""
        if self.prechecar is None:
            return None
        erro = self.prechecar(nome, entrada)
        if not erro:
            return None
        curto = nome.removeprefix("mcp__jarvis__")
        titulo = atividade.titulo_da_ferramenta(nome, entrada)
        log.info("ferramenta %s: recusada antes de perguntar (%s)", nome, erro[:80])
        atividade.PADRAO.registrar("negada", titulo, ferramenta=curto, entrada=entrada, motivo=erro)
        return erro

    async def segurar(self, nome: str, entrada: dict[str, Any]) -> str | None:
        """A vez do vigia (vale também para as livres): o motivo da recusa, já registrado."""
        if self.vigia is None:
            return None
        motivo = await self.vigia.antes(nome, entrada)
        if motivo:
            atividade.PADRAO.registrar(
                "negada",
                atividade.titulo_da_ferramenta(nome, entrada),
                ferramenta=nome.removeprefix("mcp__jarvis__"),
                entrada=entrada,
                motivo=motivo,
            )
        return motivo

    async def _depois_da_ferramenta(
        self, entrada: HookInput, _id: str | None, _contexto: HookContext
    ) -> SyncHookJSONOutput:
        if entrada["hook_event_name"] != "PostToolUse":
            return {}
        if code_mode_ponte.eh_meta_qualquer(entrada["tool_name"]):
            return {}
        self.viu(entrada["tool_name"])
        try:
            atividade.registrar_externa(
                entrada["tool_name"], entrada.get("tool_input"), entrada["tool_response"]
            )
        except Exception:
            log.exception("registro de %s na atividade falhou", entrada["tool_name"])
        if self.depois is None:
            return {}
        try:
            novo = self.depois(entrada["tool_name"], entrada["tool_response"])
        except Exception:
            log.exception("ajuste da resposta de %s falhou; vai a original", entrada["tool_name"])
            return {}
        if novo is None:
            return {}
        return {
            "hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedMCPToolOutput": novo}
        }

    async def _ferramenta_falhou(
        self, entrada: HookInput, _id: str | None, _contexto: HookContext
    ) -> SyncHookJSONOutput:
        """A ferramenta voltou com erro (o PostToolUse não vem): para o vigia, ela não fez nada
        (o clique do navegador em dois elementos iguais não vira passo de roteiro, ADR 0147)."""
        if entrada["hook_event_name"] == "PostToolUseFailure" and self.vigia is not None:
            self.vigia.depois(entrada["tool_name"], True)
        return {}

    async def executar(
        self, nome: str, argumentos: dict[str, Any]
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Uma ferramenta do Zé que o modelo pediu (`mcp__servidor__ferramenta`), nos cérebros
        que não são o Claude Code: o mesmo caminho dos ganchos dele (`_antes_da_ferramenta`,
        `_pode_usar`, `_depois_da_ferramenta`, `_ferramenta_falhou`), na mesma ordem. Devolve
        se deu certo e os blocos do MCP. `tests/test_paridade_dos_cerebros.py` vigia os dois."""
        if self.ponte_mcp is None:
            return False, [{"type": "text", "text": "Ferramenta indisponível."}]
        # Marca antes de aprovar/executar: uma falha posterior não pode repetir uma ação na reserva.
        self.ferramentas_usadas.append(nome)
        if motivo := await self.segurar(nome, argumentos):
            return False, [{"type": "text", "text": motivo}]
        if self.precisa_perguntar(nome):
            decisao = await self._pode_usar(nome, argumentos, ToolPermissionContext())
            if isinstance(decisao, PermissionResultDeny):
                return False, [{"type": "text", "text": decisao.message}]
        elif motivo := self._prechecar(nome, argumentos):
            return False, [{"type": "text", "text": motivo}]
        try:
            resultado = await self.ponte_mcp.chamar(nome, argumentos)
        except Exception as erro:
            # A chamada caiu (tempo, servidor fechado): para o vigia, a ferramenta não fez nada,
            # como no PostToolUseFailure do Claude Code (ADR 0147).
            log.warning("ferramenta %s caiu: %s", nome, type(erro).__name__)
            if self.vigia is not None:
                self.vigia.depois(nome, True)
            return False, [{"type": "text", "text": f"Falhou: {type(erro).__name__}"}]
        bruto = resultado.model_dump(mode="json", by_alias=True)
        self.viu(nome)
        try:
            atividade.registrar_externa(nome, argumentos, bruto)
        except Exception:
            log.exception("registro de %s na atividade falhou", nome)
        if self.depois is not None:
            try:
                novo = self.depois(nome, bruto)
            except Exception:
                log.exception("ajuste da resposta de %s falhou; vai a original", nome)
                novo = None
            if novo is not None:
                bruto = (
                    novo
                    if isinstance(novo, dict)
                    else {"content": [{"type": "text", "text": str(novo)}]}
                )
        return not bool(bruto.get("isError", False)), list(bruto.get("content", []))

    async def _pode_usar(
        self, nome: str, entrada: dict[str, Any], _ctx: ToolPermissionContext
    ) -> PermissionResultAllow | PermissionResultDeny:
        # Falhar fechado: sem quem aprove, ou na dúvida, nega.
        curto = nome.removeprefix("mcp__jarvis__")
        titulo = atividade.titulo_da_ferramenta(nome, entrada)
        if erro := self._prechecar(nome, entrada):
            return PermissionResultDeny(message=erro)
        liberar = self.autoaprovar_de_fora if self.fonte_de_fora else self.autoaprovar
        if liberar is not None and liberar(nome, entrada):
            log.info("ferramenta %s: liberada pela política de risco", nome)
            atividade.PADRAO.autorizada(curto, "livre (risco baixo)")
            return PermissionResultAllow()
        exigida = self.frase_exata(nome, entrada) if self.frase_exata else None
        if self.mostrar is not None:
            try:
                self.mostrar(nome, entrada)
            except Exception:
                log.exception("falha ao mostrar o pedido na tela")
        aprovado, fala = False, ""
        if self.aprovar is not None:
            try:
                frase = self.descrever_extra(nome, entrada) if self.descrever_extra else None
                resposta = await self.aprovar(frase or descrever(nome, entrada))
                aprovado, fala = bool(resposta), getattr(resposta, "fala", "")
            except Exception:
                log.exception("falha ao pedir aprovação")
        if exigida and aprovado and not frase_confere(fala, exigida):
            log.info("ferramenta %s: faltou a frase exata", nome)
            atividade.PADRAO.registrar(
                "negada", titulo, ferramenta=curto, entrada=entrada, motivo="sem a frase exata"
            )
            return PermissionResultDeny(
                message=f'Não executado: o usuário não disse a frase exata "{exigida}".'
            )
        log.info("ferramenta %s: %s", nome, "aprovada" if aprovado else "negada")
        if aprovado:
            atividade.PADRAO.autorizada(curto, "frase exata" if exigida else "aprovada")
            return PermissionResultAllow()
        atividade.PADRAO.registrar(
            "negada", titulo, ferramenta=curto, entrada=entrada, motivo="não aprovada", fala=fala
        )
        motivo = "O usuário não aprovou."
        if fala:
            # Uma correção ("sim, mas no projeto Y") chega aqui: o cérebro ajusta e pergunta.
            motivo += f' Ele respondeu: "{fala}". Siga o que ele disse; se corrigiu, ajuste.'
        return PermissionResultDeny(message=motivo + " Não use a ferramenta agora.")

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.uso = None  # o desta resposta; o núcleo soma no consumo do dia
        self._erro_resposta = None
        self.ferramentas_usadas = []
        self.fonte_de_fora = ""  # um pedido novo do usuário começa limpo
        if self.vigia is not None:
            self.vigia.novo_pedido(texto)
        try:
            async with asyncio.timeout(self.tempo_limite_s) as prazo:
                cliente = await self._conectar()
                await cliente.query(f"{carimbo()} {texto}")
                mensagens = aiter(cliente.receive_response())
                primeira = await anext(mensagens, None)
                prazo.reschedule(None)
        except TimeoutError:
            log.warning("cérebro sem resposta em %.0f s; refazendo a sessão", self.tempo_limite_s)
            await self.reset()
            yield Fim(erro="tempo_esgotado")
            return
        if primeira is None:
            yield Fim(erro="sem_resposta")
            return
        if (evento := self._traduzir(primeira)) is not None:
            yield evento
        async for msg in mensagens:
            if (evento := self._traduzir(msg)) is not None:
                yield evento

    def _traduzir(self, msg: object) -> EventoCerebro | None:
        if isinstance(msg, StreamEvent):
            evento = msg.event
            delta = evento.get("delta", {})
            if evento.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                return Texto(delta["text"])
            if evento.get("type") == "content_block_stop":
                # Fim de um bloco de texto (antes de uma ferramenta): fecha a frase pendente.
                return Texto(" ")
        elif isinstance(msg, AssistantMessage):
            if msg.error:
                self._erro_resposta = (
                    "limite_de_uso"
                    if msg.error == "rate_limit"
                    else "acesso_invalido"
                    if msg.error == "authentication_failed"
                    else "falha_claude"
                )
            self.modelo_usado = msg.model or self.modelo_usado
            self.ferramentas_usadas += [
                b.name
                for b in msg.content
                if isinstance(b, ToolUseBlock)
                and b.name != carga.BUSCA  # a busca não é uso
                and not code_mode_ponte.eh_meta_qualquer(b.name)
            ]
        elif isinstance(msg, RateLimitEvent):
            self.limite = msg.rate_limit_info.raw or {}
        elif isinstance(msg, ResultMessage):
            self.uso = msg.usage
            if msg.is_error:
                resultado = (msg.result or "").lower()
                erro = self._erro_resposta
                if any(
                    x in resultado
                    for x in ("usage limit", "session limit", "rate limit", "credit balance")
                ):
                    erro = "limite_de_uso"
                return Fim(erro or (msg.subtype if msg.subtype != "success" else "falha_claude"))
            return Fim()
        return None

    async def interrupt(self) -> None:
        if self.cliente is None:
            return
        try:
            await self.cliente.interrupt()
            # Esvazia o que sobrou do turno interrompido, para não vazar na próxima resposta.
            async with asyncio.timeout(5):
                async for msg in self.cliente.receive_response():
                    if isinstance(msg, ResultMessage):
                        break
        except Exception as erro:
            log.warning("interrupção falhou (%s); reconectando", type(erro).__name__)
            await self.reset()

    async def reset(self) -> None:
        cliente, self.cliente = self.cliente, None
        if cliente is not None:
            with contextlib.suppress(Exception):
                await cliente.disconnect()
        ponte, self.ponte_mcp = self.ponte_mcp, None
        self.ponte_codigo = None
        if ponte is not None:
            with contextlib.suppress(Exception):
                await ponte.fechar()

    async def close(self) -> None:
        await self.reset()
