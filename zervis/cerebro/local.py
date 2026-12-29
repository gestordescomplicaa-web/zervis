"""O cérebro local (ADR 0063): um modelo no Ollama desta máquina, sem gastar os planos.

As mesmas ferramentas do Zé (o servidor `jarvis` e os conectores, pelo cliente MCP do Codex), a
mesma aprovação falada (`ClaudeBrain._pode_usar`) e o mesmo registro na Atividade; só quem
pensa muda. O laço é o do Ollama (`/api/chat`, em fluxo): o modelo fala, ou pede ferramentas; o
Zé roda cada uma e devolve o resultado, até a resposta final.

Medido nesta máquina (03/11/2026, Ryzen 5 8500G com a Radeon 740M): o Gemma 4 E4B acertou 10 de
10 pedidos com as 55 ferramentas do Zé, em 2,2 s (mediana), porque o Ollama reaproveita a leitura
do começo do prompt (a persona e as ferramentas) entre pedidos. Ler isso do zero leva ~95 s:
por isso o começo do prompt nunca muda numa conversa, o modelo fica carregado (`manter`) e o
cérebro já o lê em segundo plano ao subir (`aquecer`).
"""

import asyncio
import json
import logging
import re
import urllib.error
import urllib.request
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from zervis.cerebro import code_mode_ponte
from zervis.cerebro.base import Aprovar, EventoCerebro, Fim, Texto
from zervis.cerebro.claude import ClaudeBrain, carimbo
from zervis.cerebro.codex_mcp import FerramentasCodex
from zervis.cerebro.rapido import Http, MotorErro

log = logging.getLogger(__name__)

ENDERECO = "http://127.0.0.1:11434"
MODELO = "gemma4:e4b"
CONTEXTO = 32768  # a persona e as ferramentas passam de 19 mil tokens
MANTER = "4h"  # carregado entre pedidos: descarregar custa reler o prompt inteiro
RODADAS = 8  # rodadas de ferramentas num pedido
HISTORICO = 30  # mensagens da conversa guardadas (além da persona)
LEITURA_S = 300.0  # a primeira leitura do prompt, a frio, leva minutos na GPU integrada
# O que uma ferramenta devolve, no máximo, para o modelo local: ler o resultado de uma pesquisa
# inteira (~4 mil tokens) a ~80 tokens/s deixava a primeira palavra em 50 a 67 s (04/11/2026).
RESULTADO_MAX = 2500
REGRAS = """

## Neste modelo (local): regras que valem acima de tudo
- Dado que você não tem (CNPJ, mensagens, pesquisa, agenda, sessões, o que está na internet):
  chame a ferramenta certa ANTES de responder, no mesmo passo. Nunca diga "vou consultar" sem
  chamar a ferramenta, e nunca invente nomes, números, datas ou resultados.
- Se a ferramenta falhar ou não trouxer o dado, diga isso em uma frase ("não consegui ver o
  dólar agora") e ofereça tentar de outro jeito. Nunca responda com um valor de cabeça.
- Use o nome exato da ferramenta e os argumentos do esquema.
- Cada pedido começa com a data e a hora entre colchetes: é só para você saber. Nunca repita.
- Responda curto, em português, como fala, sem Markdown.
- Programar ou mexer num projeto: use as ferramentas de sessão (quem programa são os agentes)."""


# Os que funcionam como cérebro, medidos nesta máquina com as 55 ferramentas do Zé (03/11/2026,
# docs/adr/0063): só estes aparecem para escolher. Fora da lista, por quê:
# - qwen3:8b: acerta, mas com o contexto do Zé ocupa 9,8 GB (não cabe na RAM livre desta máquina)
#   e leu a persona e as ferramentas a ~70 tokens/s, mais de 5 minutos de GPU em 99% (04/11/2026);
# - qwen3.5:4b: acerta, mas relê tudo a cada pedido (~17 s por pedido);
# - functiongemma:270m: 1 de 5 ferramentas, 0 de 16 rotas, responde em inglês (é feito para ser
#   ajustado a um conjunto fixo de funções);
# - gemma4:e2b e granite4: escolhem a ferramenta, mas erram argumentos (o e2b pôs "Zé" como
#   destinatário de um WhatsApp);
# - gemma2 e outros sem ferramentas no Ollama: conversam, mas não pesquisam nem agem.
FUNCIONAM = {
    "gemma4:e4b": "recomendado",  # 10/10 com as ferramentas, 2,2 s por pedido, ~6 GB
}
# Só as ferramentas do próprio Zé: o navegador completo (dezenas de ferramentas) e os conectores
# externos ficam para os cérebros da nuvem. Menos texto para ler: menos minutos de GPU ao ligar.
SERVIDORES = ("jarvis", "tempo", "foco")


class LocalErro(RuntimeError):
    """O Ollama não respondeu ou recusou; a mensagem é falável."""


def _get(endereco: str, caminho: str, espera: float = 5.0) -> Any:
    pedido = urllib.request.Request(endereco.rstrip("/") + caminho)  # noqa: S310 (loopback, validado)
    with urllib.request.urlopen(pedido, timeout=espera) as r:  # noqa: S310
        return json.loads(r.read())


def modelos(endereco: str = ENDERECO) -> list[str]:
    """Os modelos instalados no Ollama; vazio fora do ar."""
    try:
        dados = _get(endereco, "/api/tags")
    except (urllib.error.URLError, OSError, ValueError):
        return []
    return sorted(str(m.get("name", "")) for m in dados.get("models", []) if m.get("name"))


def que_funcionam(endereco: str = ENDERECO) -> list[dict[str, str]]:
    """Os modelos instalados que funcionam como cérebro, o recomendado primeiro."""
    instalados = set(modelos(endereco))
    return [{"id": m, "nome": f"{m} · {nota}"} for m, nota in FUNCIONAM.items() if m in instalados]


def conferir(endereco: str, modelo: str) -> None:
    """LocalErro (falável) se o Ollama está fora do ar ou sem o modelo."""
    try:
        instalados = {str(m.get("name")) for m in _get(endereco, "/api/tags").get("models", [])}
    except (urllib.error.URLError, OSError, ValueError):
        raise LocalErro("o Ollama está fora do ar") from None
    if modelo not in instalados and f"{modelo}:latest" not in instalados:
        raise LocalErro(f"o modelo {modelo} não está instalado no Ollama")


def encurtar(texto: str, maximo: int = RESULTADO_MAX) -> str:
    """O resultado de uma ferramenta no tamanho que o modelo local lê rápido. A pesquisa
    (fontes com trechos) vira uma linha por fonte, com o trecho principal; o resto é cortado."""
    if len(texto) <= maximo:
        return texto
    try:
        dados = json.loads(texto)
    except ValueError:
        dados = None
    if isinstance(dados, dict) and isinstance(dados.get("fontes"), list):
        linhas = []
        for f in dados["fontes"]:
            if not isinstance(f, dict):
                continue
            trecho = " ".join(str(t) for t in (f.get("trechos") or [])[:1])[:400]
            onde = ", ".join(x for x in (str(f.get("site") or ""), str(f.get("data") or "")) if x)
            linhas.append(f"- {f.get('titulo') or f.get('site')} ({onde}): {trecho}")
        compacto = "Fontes lidas:\n" + "\n".join(linhas)
        if dados.get("dica"):
            compacto += f"\n{dados['dica']}"
        return compacto[: maximo * 2]
    return texto[:maximo] + "\n[… resultado cortado: o essencial está acima; se faltar algo, peça]"


def nome_curto(chave: str) -> str:
    """`mcp__jarvis__whatsapp_enviar` -> `whatsapp_enviar`; de um conector, com o nome dele."""
    _, servidor, ferramenta = chave.split("__", 2)
    return ferramenta if servidor == "jarvis" else f"{servidor}__{ferramenta}"


def para_ollama(definicoes: list[dict[str, Any]], curtos: dict[str, str]) -> list[dict[str, Any]]:
    """As ferramentas MCP no formato do Ollama, com o nome curto (`curtos`: apelido -> curto)."""
    saida = []
    for d in definicoes:
        nome = curtos.get(d["name"], d["name"])
        saida.append(
            {
                "type": "function",
                "function": {
                    "name": nome,
                    "description": d.get("description") or nome,
                    "parameters": d.get("inputSchema") or {"type": "object", "properties": {}},
                },
            }
        )
    return saida


MAX_IMAGENS_HISTORICO = 2


def podar_imagens(
    mensagens: list[dict[str, Any]], manter: int = MAX_IMAGENS_HISTORICO
) -> list[dict[str, Any]]:
    """Mantém imagens apenas nas últimas `manter` mensagens que contêm captura de tela,
    evitando crescimento exponencial de tokens em sessões longas de Controle do PC."""
    vistas = 0
    saida: list[dict[str, Any]] = []
    for msg in reversed(mensagens):
        tem_imgs = bool(msg.get("images"))
        tem_imgs_api = bool(msg.get("_imagens"))
        conteudo = msg.get("content")
        tem_blocos = isinstance(conteudo, list) and any(
            isinstance(b, dict) and b.get("type") in ("image", "image_url") for b in conteudo
        )
        if not tem_imgs and not tem_imgs_api and not tem_blocos:
            saida.append(msg)
            continue
        vistas += 1
        if vistas <= manter:
            saida.append(msg)
            continue
        copia = {k: v for k, v in msg.items() if k not in ("images", "_imagens")}
        if tem_blocos and isinstance(conteudo, list):
            copia["content"] = [
                {"type": "text", "text": "[captura anterior omitida]"}
                if isinstance(b, dict) and b.get("type") in ("image", "image_url")
                else b
                for b in conteudo
            ]
        elif tem_imgs or tem_imgs_api:
            txt = str(copia.get("content") or "").strip()
            copia["content"] = f"{txt} [captura anterior omitida]".strip()
        saida.append(copia)
    saida.reverse()
    return saida


def aparar(
    mensagens: list[dict[str, Any]],
    maximo: int = HISTORICO,
    *,
    max_imagens: int = MAX_IMAGENS_HISTORICO,
) -> list[dict[str, Any]]:
    """A persona e as últimas mensagens, cortando sempre num pedido do usuário (nunca entre um
    pedido de ferramenta e o resultado dela) e podando imagens antigas."""
    sistema, resto = mensagens[:1], mensagens[1:]
    while len(resto) > maximo:
        proximo = next((i for i, m in enumerate(resto) if i > 0 and m.get("role") == "user"), None)
        if proximo is None:
            break
        resto = resto[proximo:]
    return sistema + podar_imagens(resto, manter=max_imagens)


# Remove apenas carimbos de data/hora (com dígitos `HH:MM` ou `DD/MM`), sem engolir diretivas
# como `[completo]` ou tags de emoção como `[alegria]`.
CARIMBO = re.compile(r"^\s*\[[^\]]{0,80}\d{1,2}[:/]\d{2}[^\]]{0,40}\]\s*")


def sem_carimbo(inicio: str) -> str | None:
    """O começo da resposta sem a data entre colchetes que abre cada pedido (o modelo às vezes
    copia); None enquanto não dá para saber (um "[" ainda sem o "]")."""
    aberto = inicio.lstrip()
    if aberto.startswith("[") and "]" not in aberto and len(aberto) < 80:
        return None
    return CARIMBO.sub("", inicio, count=1)


class LocalBrain(ClaudeBrain):
    """O cérebro no Ollama; a política de aprovação é a do `ClaudeBrain`."""

    def __init__(
        self,
        modelo: str,
        pasta: Path,
        endereco: str = ENDERECO,
        contexto: int = CONTEXTO,
        manter: str = MANTER,
        **kwargs: Any,
    ) -> None:
        super().__init__(modelo, [], pasta, assinatura=False, **kwargs)
        self.endereco = endereco.rstrip("/")
        self.contexto = contexto
        self.manter = manter
        self.http = Http(self.endereco, tempo_limite_s=LEITURA_S)
        self.ponte_mcp: FerramentasCodex | None = None
        self.nomes: dict[str, str] = {}  # o nome curto que o modelo vê -> mcp__servidor__nome
        self.ferramentas_ollama: list[dict[str, Any]] = []
        self.mensagens: list[dict[str, Any]] = []
        self.aquecimento: asyncio.Task[None] | None = None
        self._parar = False

    @property
    def pronto(self) -> bool:
        """Já leu a persona e as ferramentas (a leitura inicial, de minutos, terminou)."""
        return self.aquecimento is not None and self.aquecimento.done()

    async def start(self, persona: str, aprovar: Aprovar | None = None) -> None:
        self.persona, self.aprovar = persona, aprovar
        self.modelo_usado = self.modelo
        try:
            await self._preparar()
        except Exception as erro:
            log.warning("cérebro local não preparou ao subir: %s", type(erro).__name__)

    async def _preparar(self) -> None:
        if self.ponte_mcp is None and self.mcp:
            self.ponte_mcp = FerramentasCodex(self.mcp, self.bloqueadas)
            await self.ponte_mcp.iniciar()
            curtos = {a: nome_curto(c) for a, c in self.ponte_mcp.apelidos.items()}
            self.nomes = {nome_curto(c): c for c in self.ponte_mcp.apelidos.values()}
            self.ponte_codigo = code_mode_ponte.PonteCodeModeApi.montar_da_ponte_mcp(
                self.ponte_mcp, self.executar, modo=self.modo_codigo, limiar=self.limiar_codigo
            )
            self.ferramentas_ollama = (
                self.ponte_codigo.definicoes_openai()
                if self.ponte_codigo is not None
                else para_ollama(self.ponte_mcp.definicoes, curtos)
            )
        if not self.mensagens:
            foto = ("\n\n" + self.foto()) if self.foto else ""
            extra = code_mode_ponte.REGRAS_CODE_MODE if self.ponte_codigo is not None else ""
            self.mensagens = [{"role": "system", "content": self.persona + foto + REGRAS + extra}]
            if self.aquecimento is None or self.aquecimento.done():
                self.aquecimento = asyncio.create_task(self._aquecer())

    def _corpo(self, mensagens: list[dict[str, Any]], prever: int | None = None) -> dict[str, Any]:
        opcoes: dict[str, Any] = {"num_ctx": self.contexto, "temperature": 0.2}
        if prever is not None:
            opcoes["num_predict"] = prever
        return {
            "model": self.modelo,
            "messages": mensagens,
            "tools": self.ferramentas_ollama,
            "stream": True,
            "think": False,
            "keep_alive": self.manter,
            "options": opcoes,
        }

    async def _aquecer(self) -> None:
        """Lê a persona e as ferramentas em segundo plano: o primeiro pedido já vem rápido."""
        try:
            corpo = self._corpo([*self.mensagens[:1], {"role": "user", "content": "ok"}], 1)
            async for _ in self.http.linhas("/api/chat", corpo, {}):
                pass
            log.info("cérebro local: %s aquecido", self.modelo)
        except Exception as erro:
            log.warning("cérebro local: aquecimento falhou (%s)", erro)

    async def _rodada(self) -> AsyncIterator[dict[str, Any]]:
        async for linha in self.http.linhas("/api/chat", self._corpo(self.mensagens), {}):
            if self._parar:
                return
            try:
                dados = json.loads(linha)
            except ValueError:
                continue
            if isinstance(dados, dict):
                if dados.get("error"):
                    raise MotorErro(str(dados["error"])[:200])
                yield dados

    async def _executar(self, chamada: dict[str, Any]) -> dict[str, Any]:
        """Uma ferramenta pedida pelo modelo, pela mesma aprovação do Zé; volta a mensagem
        `tool` para o modelo."""
        funcao = chamada.get("function") or {}
        curto = str(funcao.get("name", ""))
        argumentos = funcao.get("arguments") or {}
        if isinstance(argumentos, str):
            try:
                argumentos = json.loads(argumentos)
            except ValueError:
                argumentos = {}
        resposta: dict[str, Any] = {"role": "tool", "tool_name": curto}
        if self.ponte_mcp is None or not isinstance(argumentos, dict):
            return {**resposta, "content": f"Ferramenta {curto!r} não existe. Use as da lista."}
        if self.ponte_codigo is not None and self.ponte_codigo.eh_meta(curto):
            ok, blocos = await self.ponte_codigo.executar_blocos(curto, argumentos)
        else:
            nome = self.nomes.get(curto, "")
            if not nome:
                return {**resposta, "content": f"Ferramenta {curto!r} não existe. Use as da lista."}
            ok, blocos = await self.executar(nome, argumentos)
        textos, imagens = [], []
        for bloco in blocos:
            if bloco.get("type") == "text":
                textos.append(str(bloco.get("text", "")))
            elif bloco.get("type") == "image" and bloco.get("data"):
                imagens.append(str(bloco["data"]))  # o Gemma 4 vê imagens
        conteudo = encurtar("\n".join(textos)) or ("Feito." if ok else "Falhou.")
        if not ok:
            conteudo = f"[erro] {conteudo}"
        return {**resposta, "content": conteudo, **({"images": imagens} if imagens else {})}

    async def ask(self, texto: str) -> AsyncIterator[EventoCerebro]:
        self.uso, self.ferramentas_usadas, self._parar = None, [], False
        self.fonte_de_fora = ""  # um pedido novo do usuário começa limpo
        entrada = saida = 0
        try:
            await self._preparar()
            if self.aquecimento is not None and not self.aquecimento.done():
                await asyncio.shield(self.aquecimento)  # o mesmo prefixo: espera e reaproveita
            self.mensagens = aparar(
                [*self.mensagens, {"role": "user", "content": f"{carimbo()} {texto}"}]
            )
            for _ in range(RODADAS):
                falado = inicio = ""
                falou = False
                chamadas: list[dict[str, Any]] = []
                async for dados in self._rodada():
                    mensagem = dados.get("message") or {}
                    if pedaco := str(mensagem.get("content") or ""):
                        falado += pedaco
                        if not falou:  # o começo: a data entre colchetes, se o modelo repetir
                            inicio += pedaco
                            limpo = sem_carimbo(inicio)
                            if limpo is None:
                                continue
                            pedaco, falou = limpo, True
                        yield Texto(pedaco)
                    chamadas.extend(mensagem.get("tool_calls") or [])
                    if dados.get("done"):
                        entrada += int(dados.get("prompt_eval_count") or 0)
                        saida += int(dados.get("eval_count") or 0)
                if self._parar:
                    return
                self.mensagens.append(
                    {
                        "role": "assistant",
                        "content": falado,
                        **({"tool_calls": chamadas} if chamadas else {}),
                    }
                )
                self.uso = {"input_tokens": entrada, "output_tokens": saida}
                if not chamadas:
                    yield Fim(None)
                    return
                for chamada in chamadas:
                    self.mensagens.append(await self._executar(chamada))
            yield Fim("ferramentas_demais")
        except asyncio.CancelledError:
            self._parar = True
            raise
        except (MotorErro, OSError) as erro:
            log.warning("cérebro local falhou: %s", erro)
            yield Fim("falha_local")

    async def interrupt(self) -> None:
        self._parar = True
        self.http.abortar()  # o Ollama para de gerar (ou de ler o prompt) na hora

    async def reset(self) -> None:
        self.mensagens = []
        self._parar = False

    async def close(self) -> None:
        await self.reset()
        self.http.abortar()  # a leitura em curso não fica ocupando a GPU para um cérebro morto
        if self.aquecimento is not None:
            self.aquecimento.cancel()
        if self.ponte_mcp is not None:
            await self.ponte_mcp.fechar()
            self.ponte_mcp = None
        self.ponte_codigo = None
        self.http.fechar()
        # Saiu do local (ou trocou de modelo): a memória do modelo volta para a máquina na hora,
        # em vez de ficar presa pelas horas do `keep_alive` (o qwen3:8b segurava 9,8 GB).
        await asyncio.to_thread(descarregar, self.endereco, self.modelo)


def descarregar(endereco: str, modelo: str) -> None:
    """Tira o modelo da memória do Ollama (sem erro se ele já saiu ou o Ollama caiu)."""
    corpo = json.dumps({"model": modelo, "keep_alive": 0}).encode()
    pedido = urllib.request.Request(  # noqa: S310 (loopback, validado)
        endereco.rstrip("/") + "/api/generate", corpo, {"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(pedido, timeout=10) as r:  # noqa: S310
            r.read()
    except (urllib.error.URLError, OSError):
        pass


async def testar(endereco: str, modelo: str) -> tuple[bool, str]:
    """O Ollama no ar e o modelo carregado, sem fazer pergunta: uma pergunta entraria na fila
    atrás da leitura do prompt do cérebro (minutos) e apagaria o que ele já leu."""
    try:
        await asyncio.to_thread(conferir, endereco, modelo)
    except LocalErro as erro:
        return False, f"{str(erro)[:1].upper()}{str(erro)[1:]}."

    def carregar() -> Any:
        corpo = json.dumps({"model": modelo, "keep_alive": MANTER}).encode()
        pedido = urllib.request.Request(  # noqa: S310 (loopback, validado)
            endereco.rstrip("/") + "/api/generate", corpo, {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(pedido, timeout=120) as r:  # noqa: S310
            return json.loads(r.read())

    try:
        dados = await asyncio.to_thread(carregar)
    except (urllib.error.URLError, OSError, ValueError):
        return False, "O Ollama não carregou o modelo."
    if not dados.get("done"):
        return False, "O Ollama não carregou o modelo."
    return True, f"Conectado: {modelo} carregado."
