"""Quem manda no navegador do Zé agora, e o passo em que ele está (ADR 0143).

Três modos: o Zé executa; pausado (ninguém mexe); quem usa assumiu (os cliques e teclas dela vão
para a página, `tela.entrada`). Fora do modo do Zé, cada ferramenta do navegador espera aqui,
antes de rodar, até quem usa devolver ou continuar (no máximo `ESPERA_S`). Parar vale até o
próximo pedido: as ferramentas do navegador são recusadas e o turno é interrompido pelo painel.

Cada ferramenta que passa vira um passo ("Digitando "Centro" em Destino"), que o painel mostra
acima da tela e o `navegador_estado` conta pela voz. A tarefa feita pelo Zé fica guardada pelo
papel e pelo nome de cada elemento, para virar roteiro quando quem usa disser que funcionou
(ADR 0145 e 0147); a ferramenta que voltou com erro sai dela (`depois`).
"""

import asyncio
import re
import threading
import time
from collections import deque
from typing import Any

from zervis.cerebro import navegador
from zervis.cerebro.navegador import PREFIXO
from zervis.navegador import arquivos, janela
from zervis.navegador.gravacao import Gravacao, nome_do_anexo

ZE, PAUSADO, VOCE = "ze", "pausado", "voce"
SENHA = re.compile(r"senha|password|passcode|c[oó]digo de (verifica|seguran)", re.IGNORECASE)
TECLAS_DO_ROTEIRO = {"Enter", "Tab", "Escape"}
ESPERA_S = 600.0
PASSOS = 30
LIMITE_ESPERA = 120  # o texto de um passo "Esperar"
PARADO = (
    "Parado por quem usa: não use mais o navegador neste pedido. Diga em uma frase o que fez até "
    "aqui e espere."
)
SEM_DEVOLVER = (
    "Quem usa está com o navegador há {minutos} minutos e não devolveu. Não continue a tarefa; "
    "diga onde parou."
)


def _curto(valor: Any, limite: int = 40) -> str:
    texto = " ".join(str(valor or "").split())
    return texto if len(texto) <= limite else texto[: limite - 1] + "…"


def _host(url: Any) -> str:
    texto = str(url or "")
    texto = texto.split("://", 1)[-1]
    return texto.split("/", 1)[0].removeprefix("www.") or "a página"


def _alvo(ref: Any, clique: bool = False) -> dict[str, Any] | None:
    """O papel e o nome do elemento da leitura; no clique, também o do seletor que diz o texto ou
    o papel e o nome (`text=Selecionar arquivos`, ADR 0147)."""
    achado = navegador.alvo_do_clique(ref) if clique else navegador.alvo(ref)
    if achado is None:
        return None
    papel, nome = achado
    alvo: dict[str, Any] = {"papel": papel, "nome": nome, "segredo": bool(SENHA.search(nome))}
    if n := navegador.posicao(ref):
        alvo["n"] = n  # o segundo "Converter" da página, não o primeiro
    return alvo


def _digitar(alvo: dict[str, Any], texto: Any) -> dict[str, Any]:
    passo: dict[str, Any] = {"acao": "digitar", "alvo": alvo}
    if not alvo["segredo"]:
        passo["texto"] = str(texto or "")
    return passo


def como_passos(nome: str, entrada: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Uma ferramenta do navegador como passos de roteiro (ADR 0145): [] para as que só leem;
    None se o elemento não está na última leitura (a tarefa não dá para guardar)."""
    ferramenta = nome.removeprefix(PREFIXO)
    match ferramenta:
        case "browser_navigate":
            return [{"acao": "abrir", "url": str(entrada.get("url", ""))}]
        case "browser_navigate_back":
            return [{"acao": "voltar"}]
        case "browser_click":
            alvo = _alvo(entrada.get("target"), clique=True)
            return [{"acao": "clicar", "alvo": alvo}] if alvo else None
        case "browser_file_upload":
            # O anexo do pedido, pelo nome guardado (vira o valor {arquivo} do roteiro), nunca o
            # caminho da cópia; um arquivo por envio.
            enviados = [arquivos.anexo_da_copia(c) for c in entrada.get("paths") or []]
            if len(enviados) != 1 or enviados[0] is None:
                return None
            return [{"acao": "enviar", "texto": enviados[0]}]
        case "browser_wait_for":
            if texto := " ".join(str(entrada.get("text") or "").split())[:LIMITE_ESPERA]:
                return [{"acao": "esperar", "texto": texto}]
            if texto := " ".join(str(entrada.get("textGone") or "").split())[:LIMITE_ESPERA]:
                return [{"acao": "esperar", "texto": texto, "sumir": True}]
            return []  # esperar um tempo fixo não vira passo
        case "browser_type":
            alvo = _alvo(entrada.get("target"))
            if alvo is None:
                return None
            passos = [_digitar(alvo, entrada.get("text"))]
            return passos + ([{"acao": "tecla", "tecla": "Enter"}] if entrada.get("submit") else [])
        case "browser_fill_form":
            passos = []
            for campo in entrada.get("fields") or []:
                alvo = _alvo((campo or {}).get("target"))
                if alvo is None:
                    return None
                passos.append(_digitar(alvo, campo.get("value")))
            return passos
        case "browser_select_option":
            alvo = _alvo(entrada.get("target"))
            valores = [str(v) for v in entrada.get("values") or []]
            if alvo is None or len(valores) != 1:
                return None
            return [{"acao": "escolher", "alvo": alvo, "texto": valores[0]}]
        case "browser_press_key":
            tecla = str(entrada.get("key", ""))
            return [{"acao": "tecla", "tecla": tecla}] if tecla in TECLAS_DO_ROTEIRO else []
    return []  # ler, procurar, olhar: não viram passo


def rotulo(nome: str, entrada: dict[str, Any]) -> str:
    """O passo como quem assiste lê, no presente."""
    ferramenta = nome.removeprefix(PREFIXO)
    elemento = _curto(entrada.get("element") or "o elemento")
    match ferramenta:
        case "browser_navigate":
            return f"Abrindo {_host(entrada.get('url'))}"
        case "browser_navigate_back":
            return "Voltando à página anterior"
        case "browser_snapshot":
            return "Lendo a página"
        case "browser_find":
            return f'Procurando "{_curto(entrada.get("text") or entrada.get("regex"))}"'
        case "browser_take_screenshot":
            return "Olhando a tela"
        case "browser_click":
            return f"Clicando em {elemento}"
        case "browser_hover":
            return f"Apontando para {elemento}"
        case "browser_type":
            return f'Digitando "{_curto(entrada.get("text"), 30)}" em {elemento}'
        case "browser_fill_form":
            return "Preenchendo o formulário"
        case "browser_select_option":
            valores = ", ".join(str(v) for v in entrada.get("values") or [])
            return f"Escolhendo {_curto(valores, 30)} em {elemento}"
        case "browser_press_key":
            return f"Apertando {_curto(entrada.get('key'), 20)}"
        case "browser_tabs":
            return "Trocando de aba"
        case "browser_wait_for":
            texto = entrada.get("text") or entrada.get("textGone")
            return f'Esperando "{_curto(texto, 30)}"' if texto else "Esperando a página"
        case "browser_file_upload":
            nomes = ", ".join(nome_do_anexo(str(c)) for c in entrada.get("paths") or [])
            return f"Enviando {_curto(nomes, 40)}" if nomes else "Enviando o arquivo"
        case "browser_handle_dialog":
            return "Respondendo ao aviso da página"
        case "browser_drag":
            return "Arrastando um elemento"
        case "browser_close":
            return "Fechando o navegador"
    return "Usando o navegador"


class Controle:
    def __init__(self, espera_s: float = ESPERA_S, pausa_s: float = 0.5) -> None:
        self._trava = threading.Lock()
        self.espera_s, self.pausa_s = espera_s, pausa_s
        self.modo = ZE
        self.parado = False
        self._novo = True  # o próximo passo começa uma tarefa nova (os passos zeram)
        self.passos: deque[dict[str, Any]] = deque(maxlen=PASSOS)
        self.numero = 0
        # Gravando um roteiro (ADR 0145): quem usa está no controle e cada gesto vira passo.
        self.gravacao: Gravacao | None = None
        self.gravado: dict[str, Any] | None = None  # a última gravação, até o Zé usar de novo
        self.propondo = False  # a gravação acabou e o roteiro está sendo montado
        # Um roteiro rodando sem o modelo (ADR 0145): o nome e quantos passos tem, para o player.
        self.roteiro: dict[str, Any] | None = None
        self.roteiro_do_pedido = ""  # o roteiro usado no pedido de agora (o gasto vai para ele)
        self._titulo_do_pedido = ""  # o nome dele, para o cartão do chat
        # Os passos da tarefa de agora pelo papel e pelo nome, para guardar como roteiro; None
        # quando algum elemento não estava na leitura (não dá para guardar).
        self.feitos: list[dict[str, Any]] | None = []
        self.ultima_tarefa = ""  # a última tarefa guardável, para "guarda isso como roteiro"
        self.lote: dict[str, Any] | None = None  # uma lista rodando: qual linha de quantas
        self.lote_do_pedido = ""  # o lote montado no pedido de agora (o cartão vai na resposta)
        self.baixados: list[str] = []  # o que um site baixou no pedido de agora (vai ao chat)
        # O roteiro que parou num passo que não bateu (o site mudou): de onde o modelo continuou,
        # para propor a correção no fim do pedido (ADR 0145, ponto 6c).
        self.correcao: dict[str, Any] | None = None
        # O pedido como quem usa escreveu, sem a memória, os avisos e o foco que o núcleo junta
        # antes do cérebro: a política lê só o que veio dela (`novo_pedido`).
        self.pedido_cru = ""
        # A marca de emoção da resposta de agora ([tristeza]: não deu para fazer): o Zé confere
        # antes de perguntar "Funcionou?" (ADR 0147).
        self.emocao = ""
        # A última ferramenta e a tarefa de antes dela: se ela voltar com erro, nada aconteceu na
        # página e a tarefa volta a ser a de antes (`depois`).
        self._desfazer: tuple[str, list[dict[str, Any]] | None] | None = None

    def _mudar(self, modo: str) -> None:
        with self._trava:
            self.modo = modo

    def pausar(self) -> None:
        self._mudar(PAUSADO)

    def assumir(self) -> None:
        self._mudar(VOCE)

    def continuar(self) -> None:
        """Devolver e continuar são o mesmo: o Zé segue de onde parou."""
        self._mudar(ZE)

    def parar(self) -> None:
        with self._trava:
            self.parado, self.modo, self.gravacao = True, ZE, None

    def gravar(self, pedido: str = "", endereco: str = "", aba: str = "") -> Gravacao:
        """Começa a gravar: quem usa assume, e o que ela fizer vira passo de um roteiro."""
        with self._trava:
            self.gravacao = Gravacao(pedido, endereco, aba)
            self.modo, self.gravado = VOCE, None
            self.passos.clear()  # os passos da tarefa de antes não são desta
            self.numero, self._novo = 0, True
            return self.gravacao

    def concluir(self, descartar: bool = False) -> Gravacao | None:
        """Acaba a gravação (None se não havia): o navegador volta para o Zé, que mostra os
        passos gravados até usar o navegador de novo."""
        with self._trava:
            gravacao, self.gravacao = self.gravacao, None
            self.modo = ZE
            if gravacao is not None and not descartar:
                self.gravado = {"passos": gravacao.foto()["passos"], "hora": time.time()}
            return gravacao

    def novo_pedido(self, texto: str = "") -> None:
        """Um pedido novo de quem usa: o "parar" de antes não vale mais, e as palavras dele
        podem ir para os campos sem pergunta (`cerebro/navegador.do_pedido`)."""
        with self._trava:
            self.parado, self._novo, self.roteiro_do_pedido = False, True, ""
            self.lote_do_pedido, self.baixados, self.correcao = "", [], None
            self.emocao, self._desfazer = "", None
            cru, self.pedido_cru = self.pedido_cru, ""
        # O cérebro recebe o pedido com o contexto junto (a memória que mudou, um aviso dado):
        # as palavras e os verbos desse contexto não são de quem usa.
        navegador.lembrar_pedido(cru if cru and cru in texto else texto)

    def comecar_roteiro(
        self, titulo: str, total: int, desde: int = 1, frases: list[str] | None = None
    ) -> None:
        """Um roteiro começa (ou recomeça do passo `desde`, depois de um login): os passos dele
        dali em diante saem da lista, para não aparecerem duas vezes. As frases de todos os
        passos vão ao player, que mostra os que faltam."""
        with self._trava:
            self.roteiro = {"titulo": titulo, "total": total, "frases": list(frases or [])}
            self._titulo_do_pedido = titulo
            if desde > 1:
                for passo in [p for p in self.passos if p["n"] >= desde]:
                    self.passos.remove(passo)

    def comecar_lote(self, titulo: str, linha: int, total: int, feitas: int, itens: str) -> None:
        with self._trava:
            inicio = (self.lote or {}).get("inicio") or time.time()
            self.lote = {
                "titulo": titulo, "linha": linha, "total": total, "feitas": feitas,
                "itens": itens, "inicio": inicio, "espera": False,
            }  # fmt: skip

    def lote_esperando(self, espera: bool) -> None:
        """O lote parou num captcha ou login e espera quem usa (o player diz "Precisa de você")."""
        with self._trava:
            if self.lote is not None:
                self.lote["espera"] = espera

    def fim_lote(self) -> None:
        with self._trava:
            self.lote = None

    def fim_roteiro(self) -> None:
        with self._trava:
            self.roteiro = None

    def passo(self, frase: str, n: int | None = None) -> None:
        """Um passo que não veio de uma ferramenta do cérebro (o executor de um roteiro)."""
        self._registrar(frase)
        if n is not None:
            with self._trava:
                self.passos[-1]["n"] = n

    def _registrar(self, frase: str) -> None:
        with self._trava:
            if self._novo:
                self.passos.clear()
                self.numero, self._novo = 0, False
                self.gravado = None  # o Zé voltou a usar o navegador: a gravação sai da tela
                self.feitos = []
            self.numero += 1
            self.passos.append({"n": self.numero, "frase": frase, "hora": time.time()})

    async def antes(self, nome: str, entrada: dict[str, Any]) -> str | None:
        """Antes de cada ferramenta do cérebro: None deixa rodar; um texto recusa (vai ao
        modelo). Espera enquanto o navegador está pausado ou com quem usa."""
        if not nome.startswith(PREFIXO):
            return None
        esperado = 0.0
        while True:
            if self.parado:
                return PARADO
            if self.modo == ZE:
                break
            if esperado >= self.espera_s:
                return SEM_DEVOLVER.format(minutos=round(esperado / 60))
            await asyncio.sleep(self.pausa_s)
            esperado += self.pausa_s
        self._registrar(rotulo(nome, entrada))
        passos = como_passos(nome, entrada)
        with self._trava:
            self._desfazer = (nome, None if self.feitos is None else list(self.feitos))
            if passos is None:
                self.feitos = None
            elif self.feitos is not None:
                # O clique que abriu a escolha de arquivo e o envio são um passo só: ao repetir, o
                # executor clica nele se a página não tiver campo de arquivo.
                abriu = bool(self.feitos) and self.feitos[-1].get("acao") == "clicar"
                if passos and passos[0]["acao"] == "enviar" and abriu:
                    passos[0] = {**passos[0], "alvo": self.feitos.pop()["alvo"]}
                self.feitos.extend(passos)
        janela.guardar_em_breve()  # a janela que a ferramenta abrir vai para a área do Zé
        return None

    def depois(self, nome: str, erro: bool) -> None:
        """Depois de cada ferramenta do navegador: a que voltou com erro não fez nada na página
        (o clique em dois elementos iguais), e a tarefa volta a ser a de antes dela."""
        with self._trava:
            desfazer, self._desfazer = self._desfazer, None
            if erro and desfazer is not None and desfazer[0] == nome:
                self.feitos = desfazer[1]

    def roteiro_parou(self, nome: str, n: int, valores: dict[str, Any]) -> None:
        """Um passo do roteiro não bateu: o modelo continua com as ferramentas do navegador, e o
        caminho que ele fizer dali é a correção proposta no fim do pedido."""
        with self._trava:
            desde = len(self.feitos) if self.feitos is not None else -1
            self.correcao = {"nome": nome, "n": n, "valores": dict(valores), "desde": desde}

    def correcao_do_pedido(self) -> dict[str, Any] | None:
        """O roteiro que parou e os passos que o modelo fez dali; None se não houve, se algum
        elemento não estava na leitura (o caminho não se repetiria) ou se quem usa parou."""
        with self._trava:
            correcao, feitos, self.correcao = self.correcao, self.feitos, None
            if correcao is None or feitos is None or correcao["desde"] < 0 or self.parado:
                return None
            passos = list(feitos[correcao["desde"] :])
        if not any(p.get("acao") != "abrir" for p in passos):
            return None
        return {
            "nome": correcao["nome"],
            "n": correcao["n"],
            "valores": correcao["valores"],
            "passos": passos,
        }

    def tarefa_guardavel(self) -> list[dict[str, Any]] | None:
        """Os passos da tarefa de agora, se ela pode virar roteiro: feita pelo Zé (não por um
        roteiro), com algum passo além de abrir, sem parar no meio e sem o Zé dizer que não deu
        (a resposta marcada [tristeza])."""
        with self._trava:
            feitos = list(self.feitos or [])
            if self.roteiro_do_pedido or self.parado or self._novo or self.emocao == "tristeza":
                return None
        return feitos if any(p.get("acao") != "abrir" for p in feitos) else None

    def do_pedido(self) -> dict[str, Any] | None:
        """Os passos do pedido de agora, para o chat mostrar o cartão do navegador junto da
        resposta; None se o pedido não usou o navegador."""
        with self._trava:
            if self._novo or not self.passos:
                return None
            feito: dict[str, Any] = {
                "passos": [p["frase"] for p in self.passos][-12:],
                "total": len(self.passos) if self.roteiro_do_pedido else self.numero,
            }
            if self.roteiro_do_pedido:
                feito["roteiro"] = self._titulo_do_pedido  # "Roteiro Distância no Maps · 5 passos"
            return feito

    def estado(self) -> dict[str, Any]:
        with self._trava:
            passos = list(self.passos)
            return {
                "modo": self.modo,
                "parado": self.parado,
                "passo": passos[-1] if passos else None,
                "passos": passos,
                "gravacao": self.gravacao.foto() if self.gravacao else None,
                "gravado": self.gravado,
                "roteiro": self.roteiro,
                "lote": self.lote,
                "propondo": self.propondo,
            }
