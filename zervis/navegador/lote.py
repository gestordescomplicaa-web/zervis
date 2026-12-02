"""Uma lista: o mesmo roteiro, uma vez por linha (ADR 0145, ponto 7).

Serve para qualquer roteiro e qualquer lista (uma planilha em CSV anexada no chat ou linhas
coladas): as colunas viram os valores do roteiro, pelo mapa que o modelo monta lendo o cabeçalho.
Nada aqui é de um site: o nome do lote, as colunas, o botão ("Emitir 12 notas", "Cadastrar 30
clientes", "Rodar 12 vezes") e o estado de cada linha vêm do roteiro e dos dados.

- **Proposto:** o cartão no chat mostra as primeiras linhas e o total; um "sim" só, para o lote
  inteiro (o botão, ou a aprovação falada de `roteiro_lote_rodar`), antes de qualquer passo.
- **Rodando:** linha por linha, pelo `executor`, com o ritmo de gente entre os passos e uma pausa
  maior entre as linhas; o limite por site conta cada linha e, cheio, o lote espera a janela.
- **Precisa de você:** captcha, login ou bloqueio param a linha; quem usa assume, resolve e
  devolve, e a mesma linha continua do mesmo passo.
- **Erro de uma linha** (o site recusou o dado: um aviso na página depois do último passo) não
  para as outras. O site que mudou (um elemento que sumiu) para o lote: o modelo resolve.
- **Concluído:** o relatório (feitas, com erro e o motivo) e refazer só as que deram erro.
"""

import csv
import io
import json
import logging
import random
import re
import secrets
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.cerebro import navegador as politica
from zervis.navegador import arquivos, executor
from zervis.navegador import controle as controle_mod
from zervis.navegador.gravacao import endereco_curto

log = logging.getLogger(__name__)
LOTES = lugares.DADOS / "navegador" / "lotes"
MAX_LINHAS = 500
PAUSA_LINHAS_S = (4.0, 9.0)  # entre uma linha e outra, além do ritmo entre os passos
ESPERA_QUEM_USA_S = 30 * 60  # quanto o lote espera quem usa resolver um captcha ou login
# Um aviso na página depois do último passo que diz que o site recusou o dado.
RECUSA = re.compile(
    r"inv[aá]lid|incorret|obrigat[oó]ri|n[aã]o (foi poss[ií]vel|encontrad|permitid)|erro|falh|"
    r"rejeitad|recusad|j[aá] (existe|cadastrad)",
    re.IGNORECASE,
)
_trava = threading.Lock()


class LoteErro(ValueError):
    pass


# --- Montar ---------------------------------------------------------------------------------


def linhas_do_csv(texto: str, colunas: dict[str, str]) -> list[dict[str, str]]:
    """As linhas de uma planilha em CSV (vírgula, ponto e vírgula ou tab), com cada valor do
    roteiro tirado da coluna que o mapa diz (pelo nome do cabeçalho)."""
    try:
        dialeto: Any = csv.Sniffer().sniff(texto[:4096], delimiters=",;\t")
    except csv.Error:
        dialeto = csv.excel
    leitor = csv.DictReader(io.StringIO(texto), dialect=dialeto)
    cabecalho = {(c or "").strip().casefold(): c for c in leitor.fieldnames or []}
    faltam = [c for c in colunas.values() if c.strip().casefold() not in cabecalho]
    if faltam:
        raise LoteErro("Colunas que não estão na planilha: " + ", ".join(faltam) + ".")
    linhas = []
    for registro in leitor:
        linha = {
            chave: str(registro.get(cabecalho[c.strip().casefold()]) or "").strip()
            for chave, c in colunas.items()
        }
        if any(linha.values()):  # linha vazia no fim da planilha
            linhas.append(linha)
    return linhas


def texto_do_arquivo(dados: bytes) -> str:
    """O CSV como texto: UTF-8 (com ou sem BOM) ou o Windows-1252 do Excel em português."""
    try:
        return dados.decode("utf-8-sig")
    except UnicodeDecodeError:
        return dados.decode("cp1252", errors="replace")


def _verbo(roteiro: dict[str, Any]) -> str:
    """A primeira palavra do passo com efeito ("Emitir NFS-e" -> "Emitir"), ou "Rodar"."""
    for passo in roteiro.get("passos") or []:
        nome = str((passo.get("alvo") or {}).get("nome", ""))
        if politica.EFEITO.search(nome):
            primeira = nome.split()[0] if nome.split() else ""
            if primeira.isalpha():
                return primeira.capitalize()
    return "Rodar"


def montar(
    nome: str, roteiro: dict[str, Any], linhas: list[dict[str, Any]], itens: str = ""
) -> dict[str, Any]:
    """O lote proposto, guardado e pronto para o cartão do chat."""
    chaves = [str(v.get("chave")) for v in roteiro.get("valores") or []]
    if not linhas:
        raise LoteErro("A lista está vazia.")
    if len(linhas) > MAX_LINHAS:
        raise LoteErro(f"No máximo {MAX_LINHAS} linhas por lote.")
    limpas = []
    for n, linha in enumerate(linhas, 1):
        valores = {k: str(linha.get(k, "")).strip() for k in chaves}
        if faltam := [k for k in chaves if not valores[k]]:
            raise LoteErro(f"A linha {n} está sem: {', '.join(faltam)}.")
        limpas.append({"n": n, "valores": valores, "estado": "fila", "detalhe": "", "retomar": 1})
    lote = {
        "id": secrets.token_hex(6),
        "estado": "proposto",
        "criado": time.time(),
        "roteiro": nome,
        "titulo": roteiro.get("titulo") or nome,
        "colunas": [
            {"chave": v.get("chave"), "rotulo": v.get("rotulo")}
            for v in (roteiro.get("valores") or [])[:3]
        ],
        "verbo": _verbo(roteiro) if not politica.roteiro_sem_efeito(roteiro["passos"]) else "Rodar",
        "itens": re.sub(r"[^\wÀ-ÿ -]", "", str(itens or ""))[:30].strip(),
        "passos": len(roteiro.get("passos") or []),
        "linhas": limpas,
    }
    guardar(lote)
    return lote


def rotulo_do_botao(lote: dict[str, Any]) -> str:
    """ "Emitir 12 notas", "Cadastrar 30 clientes" ou "Rodar 12 vezes"."""
    n = len(lote["linhas"])
    return f"{lote.get('verbo') or 'Rodar'} {n} {lote.get('itens') or 'vezes'}"


# --- Guardar e ler --------------------------------------------------------------------------


def _caminho(id_: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", id_ or ""):
        raise LoteErro("Lote não encontrado.")
    return LOTES / f"{id_}.json"


def guardar(lote: dict[str, Any]) -> None:
    with _trava:
        caminho = _caminho(lote["id"])
        caminho.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporario = caminho.with_suffix(".tmp")
        temporario.write_text(json.dumps(lote, ensure_ascii=False))
        temporario.chmod(0o600)
        temporario.replace(caminho)


def ler(id_: str) -> dict[str, Any]:
    try:
        dado = json.loads(_caminho(id_).read_text())
    except (OSError, ValueError):
        raise LoteErro("Lote não encontrado.") from None
    return dict(dado)


def estimativa_min(roteiro_passos: int, linhas: int) -> int:
    """Uns quantos minutos: o ritmo entre os passos e a pausa entre as linhas, por linha."""
    por_linha = roteiro_passos * sum(executor.RITMO_S) / 2 + sum(PAUSA_LINHAS_S) / 2 + 3
    return max(1, round(linhas * por_linha / 60))


def cartao(id_: str) -> dict[str, Any] | None:
    """O lote como o chat mostra: as colunas, as linhas com o estado e as contas."""
    try:
        lote = ler(id_)
    except LoteErro:
        return None
    linhas = lote["linhas"]
    feitas = sum(1 for linha in linhas if linha["estado"] == "feita")
    erros = sum(1 for linha in linhas if linha["estado"] == "erro")
    return {
        "arquivos": sum(len(linha.get("arquivos") or []) for linha in linhas),
        "id": lote["id"],
        "estado": lote["estado"],
        "titulo": lote["titulo"],
        "colunas": lote["colunas"],
        "botao": rotulo_do_botao(lote),
        "itens": lote.get("itens") or "",
        "total": len(linhas),
        "feitas": feitas,
        "erros": erros,
        "aviso": lote.get("aviso", ""),
        "minutos": estimativa_min(int(lote.get("passos") or 0), len(linhas)),
        "linhas": [
            {
                "n": linha["n"],
                "valores": linha["valores"],
                "estado": linha["estado"],
                "detalhe": linha["detalhe"],
                "arquivos": len(linha.get("arquivos") or []),
            }
            for linha in linhas
        ],
    }


def arquivos_do_lote(consulta: dict[str, str]) -> tuple[str, Iterator[bytes], str]:
    """O que as linhas geraram, num zip para baixar de uma vez ("Baixar as notas", pelo painel em
    /fluxo/navegador/lote?id=...): cada arquivo com o número da linha na frente do nome."""
    lote = ler(str(consulta.get("id", "")))
    memoria, postos = io.BytesIO(), 0
    with zipfile.ZipFile(memoria, "w", zipfile.ZIP_DEFLATED) as zip_:
        for linha in lote["linhas"]:
            for guardado in linha.get("arquivos") or []:
                alvo = arquivos.caminho(str(guardado))
                if alvo is not None:
                    nome = arquivos.info(str(guardado))["nome"]
                    zip_.write(alvo, f"linha-{int(linha['n']):03d}-{nome}")
                    postos += 1
    if not postos:
        raise LoteErro("Este lote não gerou arquivos.")
    dados = memoria.getvalue()
    return "application/zip", iter([dados]), "default-src 'none'; sandbox"


def _mudar(id_: str, mudar: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    lote = ler(id_)
    mudar(lote)
    guardar(lote)
    return lote


def corrigir(id_: str, trocas: dict[str, Any]) -> None:
    """Quem usa corrigiu dados: {"7": {"cpf": "..."}} troca os valores da linha 7."""

    def fazer(lote: dict[str, Any]) -> None:
        por_n = {linha["n"]: linha for linha in lote["linhas"]}
        for n, valores in trocas.items():
            linha = por_n.get(int(n)) if str(n).isdigit() else None
            if linha is None or not isinstance(valores, dict):
                raise LoteErro(f"Linha {n} não existe no lote.")
            for chave, valor in valores.items():
                if chave not in linha["valores"]:
                    raise LoteErro(f"O roteiro não tem o valor {chave}.")
                linha["valores"][chave] = str(valor).strip()

    _mudar(id_, fazer)


def cancelar(id_: str) -> None:
    def fazer(lote: dict[str, Any]) -> None:
        if lote["estado"] != "proposto":
            raise LoteErro("Este lote já começou.")
        lote["estado"] = "cancelado"

    _mudar(id_, fazer)


# --- Rodar ----------------------------------------------------------------------------------


class Rodada:
    """O lote rodando numa linha própria, linha por linha. `registrar` põe a mensagem do Zé no
    chat (o captcha, o fim); `controle` é o do navegador (Pausar, Assumir, Parar)."""

    def __init__(
        self,
        ler_roteiro: Callable[[str], dict[str, Any] | None],
        controle: controle_mod.Controle,
        registrar: Callable[[str, dict[str, Any]], object] | None = None,
        repetir: Callable[..., executor.Resultado] = executor.repetir,
        dormir: Callable[[float], None] = time.sleep,
        sortear: Callable[[float, float], float] = random.uniform,
        ritmo: executor.Ritmo | None = None,
    ) -> None:
        self.ler_roteiro, self.controle, self.registrar = ler_roteiro, controle, registrar
        self.repetir, self.dormir, self.sortear = repetir, dormir, sortear
        self.ritmo = ritmo or executor.Ritmo()
        self.rodando: str = ""  # o lote de agora (um de cada vez: o navegador é um só)

    def comecar(self, id_: str, linhas: list[int] | None = None) -> None:
        """O "sim" de quem usa: o lote (ou só as linhas pedidas, para refazer) vai rodar."""
        if self.rodando:
            raise LoteErro("Já há um lote rodando.")
        lote = ler(id_)
        if lote["estado"] in ("rodando", "cancelado"):
            raise LoteErro("Este lote não pode rodar agora.")
        if self.ler_roteiro(lote["roteiro"]) is None:
            raise LoteErro("O roteiro deste lote não existe mais.")

        def preparar(dado: dict[str, Any]) -> None:
            for linha in dado["linhas"]:
                if linhas is not None and linha["n"] in linhas:
                    linha.update(estado="fila", detalhe="", retomar=1)
            dado["estado"], dado["aviso"] = "rodando", ""

        _mudar(id_, preparar)
        self.rodando = id_
        threading.Thread(target=self._rodar, args=(id_,), name="roteiro-lote", daemon=True).start()

    def _dizer(self, texto: str, id_: str) -> None:
        if self.registrar is not None:
            self.registrar(texto, {"lote": id_})

    def _rodar(self, id_: str) -> None:
        try:
            self._linhas(id_)
        except Exception:
            log.exception("lote: falhou")
            _mudar(id_, lambda lote: lote.update(estado="parado", aviso="erro"))
            self._dizer("O lote parou por um erro meu. As linhas feitas estão marcadas.", id_)
        finally:
            self.rodando = ""
            self.controle.fim_lote()

    def _linhas(self, id_: str) -> None:
        lote = ler(id_)
        roteiro = self.ler_roteiro(lote["roteiro"]) or {}
        total = len(lote["linhas"])
        itens = lote.get("itens") or "linhas"
        primeira = True
        for indice in range(total):
            linha = ler(id_)["linhas"][indice]
            if linha["estado"] not in ("fila", "espera"):
                continue
            if not primeira:
                self.dormir(self.sortear(*PAUSA_LINHAS_S))
            primeira = False
            while True:
                if self.controle.parado:
                    _mudar(id_, lambda lote: lote.update(estado="parado"))
                    return
                self._esperar_limite(id_, roteiro)
                feitas = sum(1 for x in ler(id_)["linhas"] if x["estado"] == "feita")
                self.controle.comecar_lote(str(lote["titulo"]), linha["n"], total, feitas, itens)
                self._marcar(id_, indice, estado="rodando", detalhe="")
                resultado = self.repetir(
                    roteiro, linha["valores"], self.controle, int(linha.get("retomar") or 1),
                    ritmo=self.ritmo,
                )  # fmt: skip
                if resultado.arquivos:  # o que esta linha gerou (a nota, o XML), junto dela
                    guardados = [*(linha.get("arquivos") or []), *resultado.arquivos]
                    self._marcar(id_, indice, arquivos=guardados)
                    linha = ler(id_)["linhas"][indice]
                if resultado.ok:
                    if RECUSA.search(resultado.alerta):
                        self._marcar(id_, indice, estado="erro", detalhe=resultado.alerta[:120])
                    else:
                        self._marcar(id_, indice, estado="feita", detalhe="")
                    break
                if resultado.motivo in ("captcha", "login", "bloqueio"):
                    o_que = {"captcha": "um captcha", "login": "login", "bloqueio": "um bloqueio"}
                    self._marcar(
                        id_,
                        indice,
                        estado="espera",
                        detalhe=o_que[resultado.motivo],
                        retomar=resultado.n,
                    )
                    _mudar(id_, lambda lote: lote.update(estado="espera"))
                    self._dizer(
                        f"O site pediu {o_que[resultado.motivo]} na linha {linha['n']}. Toque em "
                        "Assumir, resolva e devolva; eu continuo de onde parei.",
                        id_,
                    )
                    if not self._esperar_quem_usa():
                        _mudar(id_, lambda lote: lote.update(estado="parado"))
                        return
                    linha = ler(id_)["linhas"][indice]
                    _mudar(id_, lambda lote: lote.update(estado="rodando"))
                    continue
                if resultado.motivo == "parado":
                    self._marcar(id_, indice, estado="fila", detalhe="")
                    _mudar(id_, lambda lote: lote.update(estado="parado"))
                    return
                # O site mudou (um elemento sumiu) ou um erro: para o lote, o modelo resolve.
                self._marcar(id_, indice, estado="erro", detalhe=f"parou no passo {resultado.n}")
                _mudar(id_, lambda lote: lote.update(estado="parado"))
                self._dizer(
                    f"O lote parou na linha {linha['n']}: o site parece ter mudado no passo "
                    f"{resultado.n}. Me peça para resolver e eu continuo.",
                    id_,
                )
                return
        final = ler(id_)
        feitas = sum(1 for x in final["linhas"] if x["estado"] == "feita")
        erros = [x for x in final["linhas"] if x["estado"] == "erro"]
        _mudar(id_, lambda lote: lote.update(estado="concluido"))
        texto = f"Pronto: {feitas} de {total} feitas."
        if erros:
            texto += " " + ("A linha" if len(erros) == 1 else "As linhas") + " "
            texto += ", ".join(str(x["n"]) for x in erros) + " deu erro; veja no cartão."
        self._dizer(texto, id_)

    def _marcar(self, id_: str, indice: int, **campos: Any) -> None:
        _mudar(id_, lambda lote: lote["linhas"][indice].update(campos))

    def _esperar_limite(self, id_: str, roteiro: dict[str, Any]) -> None:
        """O limite por site cheio: o lote espera a janela, dizendo isso no cartão."""
        abrir = next(
            (p.get("url") for p in roteiro.get("passos") or [] if p.get("acao") == "abrir"), ""
        )
        host = endereco_curto(str(abrir)).split("/", 1)[0] or "site"
        while self.ritmo.conferir(host, time.time()) and not self.controle.parado:
            _mudar(id_, lambda lote: lote.update(aviso="limite"))
            self.dormir(30.0)
        _mudar(id_, lambda lote: lote.update(aviso=""))

    def _esperar_quem_usa(self) -> bool:
        """Depois de um captcha ou login: espera quem usa assumir e devolver (ou continuar)."""
        self.controle.lote_esperando(True)
        try:
            return self._esperar_devolver()
        finally:
            self.controle.lote_esperando(False)

    def _esperar_devolver(self) -> bool:
        esperado, assumiu = 0.0, False
        while esperado < ESPERA_QUEM_USA_S:
            if self.controle.parado:
                return False
            if self.controle.modo == controle_mod.VOCE:
                assumiu = True
            elif assumiu and self.controle.modo == controle_mod.ZE:
                return True
            self.dormir(1.0)
            esperado += 1.0
        return False
