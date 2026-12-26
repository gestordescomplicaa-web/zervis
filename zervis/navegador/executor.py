"""Repetir um roteiro sem o modelo a cada clique (ADR 0145, ponto 6).

O `executor.mjs` faz os passos no Chromium do Zé com o playwright-core que já vem com o Playwright
MCP; este lado manda nele, passo a passo:

- **ritmo de gente:** entre um passo e outro, uma pausa de 1 a 2,5 s (nada de rajada de cliques);
- **limite por site:** no máximo `POR_HORA` e `POR_DIA` repetições no mesmo site, contadas em
  `<dados>/navegador/ritmo.json`;
- **quem usa manda:** Pausar e Assumir seguram o próximo passo; Parar encerra;
- **parar e chamar:** captcha, acesso negado, excesso de pedidos e login param o roteiro (nunca
  tenta passar), e o modelo pede para quem usa assumir; um elemento que sumiu devolve a vez ao
  modelo, que resolve com as ferramentas do navegador.

O modelo só entra para tirar os valores do pedido e conferir o fim.
"""

import json
import logging
import random
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.cerebro import navegador
from zervis.navegador import arquivos, instalacao, tela
from zervis.navegador import controle as controle_mod
from zervis.navegador.gravacao import endereco_curto, frase

log = logging.getLogger(__name__)
SCRIPT = Path(__file__).with_name("executor.mjs")
RITMO_S = (1.0, 2.5)  # a pausa entre passos, sorteada: o ritmo de quem usa o site
RITMO_RAPIDO_S = (0.08, 0.22)  # modo turbo para ações em lote e sistemas locais/internos
POR_HORA, POR_DIA = 30, 200  # repetições no mesmo site
CONTAGEM = lugares.DADOS / "navegador" / "ritmo.json"
TEMPO_PASSO_MS = 15_000
TEMPO_TOTAL_S = 15 * 60
MARCA = re.compile(r"\{([a-z][a-z0-9_]{0,31})\}")
GERUNDIO = {
    "Abrir": "Abrindo", "Clicar": "Clicando", "Digitar": "Digitando", "Apertar": "Apertando",
    "Voltar": "Voltando", "Ir": "Indo", "Escolher": "Escolhendo", "Enviar": "Enviando",
    "Esperar": "Esperando",
}  # fmt: skip
_trava = threading.Lock()


class ExecutorErro(RuntimeError):
    pass


@dataclass
class Resultado:
    ok: bool
    total: int
    feitos: int = 0
    motivo: str = ""  # nao_achou, captcha, bloqueio, login, parado, limite, erro
    n: int = 0  # o passo em que parou
    frase: str = ""
    detalhe: str = ""
    url: str = ""
    titulo: str = ""
    # Um aviso na página depois do último passo (o site recusou o dado): só para o lote e o
    # cartão, nunca para o modelo.
    alerta: str = ""
    # O que o site baixou durante os passos, já na pasta dos baixados (vai ao chat, ou à linha
    # do lote): os nomes guardados (`arquivos.guardar_do_roteiro`).
    arquivos: list[str] = field(default_factory=list)


def preencher(passos: list[dict[str, Any]], valores: dict[str, Any]) -> list[dict[str, Any]]:
    """Os passos com os valores no lugar de cada {chave}; falta de valor é erro."""
    texto = json.dumps(passos, ensure_ascii=False)
    faltam = sorted({m for m in MARCA.findall(texto) if not str(valores.get(m, "")).strip()})
    if faltam:
        raise ExecutorErro("Faltam valores: " + ", ".join(faltam) + ".")

    def trocar(valor: Any) -> Any:
        if isinstance(valor, str):
            return MARCA.sub(lambda m: str(valores[m[1]]).strip(), valor)
        if isinstance(valor, dict):
            return {k: trocar(v) for k, v in valor.items()}
        if isinstance(valor, list):
            return [trocar(v) for v in valor]
        return valor

    return [trocar(p) for p in passos]


def no_presente(texto: str) -> str:
    """'Clicar em "Rotas"' -> 'Clicando em "Rotas"': o player conta o que o Zé está fazendo."""
    primeira, _, resto = texto.partition(" ")
    return f"{GERUNDIO.get(primeira, primeira)} {resto}".strip()


def host_de(passos: list[dict[str, Any]], atual: str) -> str:
    url = next((str(p.get("url")) for p in passos if p.get("acao") == "abrir"), atual)
    return endereco_curto(url).split("/", 1)[0] or "site"


class Ritmo:
    """Quantas vezes cada site recebeu um roteiro, para o limite por hora e por dia."""

    def __init__(self, arquivo: Path = CONTAGEM) -> None:
        self.arquivo = arquivo

    def _ler(self) -> dict[str, list[float]]:
        try:
            dado = json.loads(self.arquivo.read_text())
        except (OSError, ValueError):
            return {}
        return {str(k): [float(t) for t in v] for k, v in dado.items() if isinstance(v, list)}

    def conferir(self, host: str, agora: float) -> str:
        """O motivo de não rodar agora ("" se pode)."""
        vezes = [t for t in self._ler().get(host, []) if agora - t < 86_400]
        if sum(1 for t in vezes if agora - t < 3_600) >= POR_HORA:
            return f"o limite de {POR_HORA} vezes por hora em {host}"
        if len(vezes) >= POR_DIA:
            return f"o limite de {POR_DIA} vezes por dia em {host}"
        return ""

    def contar(self, host: str, agora: float) -> None:
        with _trava:
            dado = self._ler()
            dado[host] = [t for t in dado.get(host, []) if agora - t < 86_400] + [agora]
            self.arquivo.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporario = self.arquivo.with_suffix(".tmp")
            temporario.write_text(json.dumps(dado))
            temporario.chmod(0o600)
            temporario.replace(self.arquivo)


def _abrir_processo() -> subprocess.Popen[str]:
    node = shutil.which("node")
    if node is None:
        raise ExecutorErro("Falta o Node nesta máquina.")
    return subprocess.Popen(  # noqa: S603 (o Node da máquina e o executor do Zé)
        [node, str(SCRIPT)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        bufsize=1,
    )


def repetir(
    roteiro: dict[str, Any],
    valores: dict[str, Any],
    controle: controle_mod.Controle,
    a_partir_de: int = 1,
    ritmo: Ritmo | None = None,
    dormir: Callable[[float], None] = time.sleep,
    sortear: Callable[[float, float], float] = random.uniform,
    abrir: Callable[[], subprocess.Popen[str]] = _abrir_processo,
    rapido: bool = False,
) -> Resultado:
    """Faz os passos do roteiro (a partir do passo `a_partir_de`, depois de um login ou captcha)
    com os valores, no ritmo de gente, e diz como terminou."""
    todos = preencher(list(roteiro.get("passos") or []), valores)
    for passo in todos:
        # Só vai a um site a cópia de um anexo preparada para isso (`roteiro_usar` prepara a do
        # pedido): nunca um caminho escrito no roteiro.
        if passo.get("acao") == "enviar" and not navegador.do_envio(passo.get("texto")):
            raise ExecutorErro("O arquivo do roteiro não é um anexo do pedido.")
    total = len(todos)
    passos = todos[max(0, a_partir_de - 1) :]
    if not passos:
        raise ExecutorErro("Não há passos a partir deste.")
    aba = tela.pagina()
    porta = tela.porta()
    if aba is None or porta is None:
        raise ExecutorErro(
            "O navegador está fechado: abra antes a página onde o roteiro começa "
            "(browser_navigate) e chame de novo."
        )
    host = host_de(passos, str(aba.get("url", "")))
    ritmo = ritmo or Ritmo()
    agora = time.time()
    if limite := ritmo.conferir(host, agora):
        return Resultado(False, total, motivo="limite", detalhe=limite, url=f"https://{host}/")
    ritmo.contar(host, agora)
    controle.comecar_roteiro(
        str(roteiro.get("titulo") or roteiro.get("nome") or ""),
        total,
        a_partir_de,
        [no_presente(frase(p)) for p in todos],
    )
    processo = abrir()
    if processo.stdin is None or processo.stdout is None:
        raise ExecutorErro("O executor não abriu.")
    resultado = Resultado(False, total, motivo="erro", detalhe="o executor não respondeu")
    inicio = time.monotonic()
    deslocamento = a_partir_de - 1
    baixados: list[str] = []
    try:
        entrada = {
            "cdp": f"http://127.0.0.1:{porta}",
            "playwright": str(instalacao.PASTA / "node_modules" / "playwright-core"),
            "url": str(aba.get("url", "")),
            "passos": passos,
            "tempo_ms": TEMPO_PASSO_MS,
            "saida": str(instalacao.SAIDA),  # onde o Playwright MCP põe o que o site baixa
        }
        processo.stdin.write(json.dumps(entrada, ensure_ascii=False) + "\n")
        processo.stdin.flush()
        for linha in processo.stdout:
            if time.monotonic() - inicio > TEMPO_TOTAL_S:
                resultado = Resultado(False, total, motivo="erro", detalhe="demorou demais")
                break
            try:
                msg = json.loads(linha)
            except ValueError:
                continue
            tipo, n = msg.get("tipo"), int(msg.get("n") or 0) + deslocamento
            if tipo == "vez":
                faixa = (
                    RITMO_RAPIDO_S
                    if (rapido or host.startswith(("localhost", "127.0.0.1")))
                    else RITMO_S
                )
                seguir = _esperar_a_vez(
                    controle, dormir, primeiro=n == a_partir_de, sortear=sortear, faixa=faixa
                )
                if seguir:
                    controle.passo(no_presente(frase(todos[n - 1])), n)
                processo.stdin.write("seguir\n" if seguir else "parar\n")
                processo.stdin.flush()
            elif tipo == "ok":
                resultado.feitos = n
            elif tipo == "baixou":
                if guardado := arquivos.guardar_do_roteiro(str(msg.get("arquivo") or "")):
                    baixados.append(guardado)
            elif tipo == "parou":
                motivo = str(msg.get("motivo") or "erro")
                detalhe = str(msg.get("detalhe") or "")[:200]
                if motivo in ("captcha", "bloqueio") and "://" in detalhe:
                    detalhe = endereco_curto(detalhe).split("/", 1)[0]  # só o site
                resultado = Resultado(
                    False,
                    total,
                    feitos=n - 1,
                    motivo=motivo,
                    n=n,
                    frase=frase(todos[n - 1]) if 0 < n <= total else "",
                    detalhe=detalhe,
                )
                break
            elif tipo == "fim":
                resultado = Resultado(
                    True,
                    total,
                    feitos=total,
                    url=str(msg.get("url") or ""),
                    titulo=str(msg.get("titulo") or "")[:200],
                    alerta=" ".join(str(msg.get("alerta") or "").split())[:200],
                )
                break
    finally:
        controle.fim_roteiro()
        if processo.poll() is None:
            processo.kill()
        processo.wait(timeout=5)
    resultado.arquivos = baixados
    return resultado


def _esperar_a_vez(
    controle: controle_mod.Controle,
    dormir: Callable[[float], None],
    primeiro: bool,
    sortear: Callable[[float, float], float],
    faixa: tuple[float, float] = RITMO_S,
) -> bool:
    """Antes de cada passo: Parar encerra; Pausar e Assumir seguram; depois, o ritmo."""
    esperado = 0.0
    while controle.modo != controle_mod.ZE:
        if controle.parado or esperado >= controle.espera_s:
            return False
        dormir(controle.pausa_s)
        esperado += controle.pausa_s
    if controle.parado:
        return False
    if not primeiro:
        dormir(sortear(*faixa))
    return not controle.parado


def site_seguro(url: str) -> str:
    """Só o nome do site, com letras, números, ponto e hífen: nada que a página escreveu."""
    host = endereco_curto(url).split("/", 1)[0].lower()
    return re.sub(r"[^a-z0-9.-]", "", host)[:80] or "o site"


def para_o_modelo(r: Resultado, roteiro: dict[str, Any]) -> str:
    """O resultado, numa instrução fixa ao modelo. Nada que veio da página entra aqui (o nome
    do elemento, o erro do Playwright, o título): só o número do passo, que o modelo confere no
    SKILL.md, e o nome do site. O nome e o erro ficam em `r` para o player e o registro."""
    pronto = roteiro.get("pronto") or "a última página mostra o resultado"
    if r.ok:
        return (
            f"Roteiro feito: {r.total} passos, sem o modelo a cada clique, e a página está em "
            f"{site_seguro(r.url)}. Pronto quando: {pronto}. Confira só isso (browser_find com o "
            "que o pronto quando diz) e responda com o resultado."
        )
    onde = (
        f"no passo {r.n} de {r.total} (os passos estão no SKILL.md)" if r.n else "antes de começar"
    )
    if r.motivo == "limite":
        return (
            f"O roteiro não rodou: chegou ao limite de vezes por hora ou por dia em "
            f"{site_seguro(r.url)}, que protege a conta de quem usa de um bloqueio. Diga isso e "
            "espere."
        )
    if r.motivo in ("captcha", "bloqueio", "login"):
        o_que = {
            "captcha": "um captcha",
            "bloqueio": "um bloqueio (acesso negado ou excesso de pedidos)",
            "login": "login",
        }[r.motivo]
        return (
            f"O roteiro parou {onde}: o site pediu {o_que}. Não tente passar. Peça a quem usa "
            "para clicar em Assumir, resolver e Devolver; depois chame roteiro_usar de novo com "
            f"a_partir_de={r.n} e os mesmos valores."
        )
    if r.motivo == "parado":
        return f"Quem usa parou o roteiro {onde}. Diga em uma frase até onde foi e espere."
    return (
        f"O roteiro parou {onde}: o elemento desse passo não apareceu. O site pode ter mudado. "
        "Continue a tarefa daqui com as ferramentas do navegador (leia a página antes) e, no fim, "
        "conte em uma frase o que estava diferente. Quando quem usa disser que funcionou, o "
        "roteiro é corrigido sozinho com o caminho que você fez."
    )
