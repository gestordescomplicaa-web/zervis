"""Consumo de tokens do dia: cada resposta do cérebro soma aqui (pedido do usuário, 06/10/2026).

Na assinatura não se paga por token, mas tudo gasta as janelas de uso (as baterias). Medido em
06/10/2026: um turno lê ~6,4 mil tokens de contexto, quase todos do cache; o primeiro turno de
uma sessão cria o cache (~3,2 mil). O total do dia vai para o log, o `status.json` e o relatório
de baterias, para dar para ver quando algo novo (skill, MCP, revisão) começar a pesar.

Ao virar o dia, o dia anterior é arquivado em `consumo.db` (os últimos `DIAS_GUARDADOS`): a
pasta do Zé mostra a média por resposta caindo (ou não) conforme ele aprende.
"""

import logging
import threading
from datetime import date
from pathlib import Path
from typing import Any

from zervis.cerebro import orcamento
from zervis.dados.documentos import Documentos, lista_json, objeto_json

log = logging.getLogger(__name__)
DIAS_GUARDADOS = 60
CAMPOS = {
    "entrada": "input_tokens",
    "cache_lido": "cache_read_input_tokens",
    "cache_criado": "cache_creation_input_tokens",
    "saida": "output_tokens",
}


# O que não é resposta de uma mensagem: o Zé faz sozinho, em segundo plano.
FUNDO = ("aviso", "nota do dia", "revisão", "automação")


def gasto(
    uso: dict[str, Any] | None, rotulo: str, modelo: str = "", provedor: str = ""
) -> dict[str, Any] | None:
    """Uma parte do gasto de uma mensagem (pedido de 27/10/2026: ver na Conversa como o Zé gasta
    os tokens): quem respondeu, provedor/modelo e os tokens, nos nomes curtos do consumo."""
    if not uso:
        return None
    dados: dict[str, Any] = {
        "rotulo": rotulo,
        "modelo": modelo,
        **{nome: int(uso.get(chave) or 0) for nome, chave in CAMPOS.items()},
    }
    if provedor:
        dados["provedor"] = provedor
    return dados


PARTES = {"rapida": "via rápida", "completo": "cérebro", "pesquisa": "pesquisa"}


def da_atividade(gasto: dict[str, Any] | None) -> dict[str, Any]:
    """O gasto de uma mensagem (`_gasto_do_turno`) nos campos da Atividade: o total de tokens
    (`consumo`) e cada parte ("via rápida 1,2 mil"). Sem gasto (comando local), nada."""
    partes = (gasto or {}).get("partes") or []
    if not partes:
        return {}
    por_parte: dict[str, int] = {}
    for p in partes:
        rotulo = PARTES.get(str(p.get("rotulo", "")), str(p.get("rotulo", "")))
        por_parte[rotulo] = por_parte.get(rotulo, 0) + sum(int(p.get(c) or 0) for c in CAMPOS)
    return {
        "consumo": sum(por_parte.values()),
        "consumo_partes": " · ".join(f"{r} {mil(n)}" for r, n in por_parte.items()),
    }


def mil(n: int) -> str:
    """Tokens para ler: "820", "4,4 mil"."""
    return str(n) if n < 1000 else f"{n / 1000:.1f} mil".replace(".", ",")


def somar_usos(*usos: dict[str, Any] | None) -> dict[str, Any] | None:
    """Os usos de várias chamadas como um só (nas chaves do SDK), para o consumo do dia."""
    validos = [u for u in usos if u]
    if not validos:
        return None
    return {chave: sum(int(u.get(chave) or 0) for u in validos) for chave in CAMPOS.values()}


class Consumo:
    def __init__(self, arquivo: Path, legado: Path | None = None) -> None:
        self._dados = Documentos(arquivo)
        self.arquivo = self._dados.banco.arquivo
        antigo = legado or arquivo
        self.dias = antigo.with_name("consumo-dias.json")
        self._dados.importar(self.dias, lista_json, "dias", campo_chave="dia")
        self._dados.importar(antigo, objeto_json, "consumo", chave="hoje")
        self.trava = threading.Lock()
        self._hoje: dict[str, Any] = self._dados.ler("consumo", "hoje") or {}

    @property
    def hoje(self) -> dict[str, Any]:
        return self.retrato()

    def _do_dia(self) -> dict[str, Any]:
        self._hoje = self._dados.ler("consumo", "hoje") or self._hoje
        dia = date.today().isoformat()
        if self._hoje.get("dia") != dia:
            if self._hoje.get("respostas"):
                self._guardar_dia(self._hoje)
            self._hoje = {"dia": dia, "respostas": 0, "locais": 0, **dict.fromkeys(CAMPOS, 0)}
            self._salvar()
        return self._hoje

    def _guardar_dia(self, dia: dict[str, Any]) -> None:
        historico = [d for d in self.historico() if d.get("dia") != dia.get("dia")]
        self._dados.substituir("dias", [*historico, dia][-DIAS_GUARDADOS:], "dia")

    def historico(self) -> list[dict[str, Any]]:
        return self._dados.listar("dias")

    def retrato(self) -> dict[str, Any]:
        with self.trava, self._dados.banco.transacao():
            return dict(self._do_dia())

    def _salvar(self) -> None:
        self._dados.guardar("consumo", self._hoje, "hoje")

    def somar_local(self) -> None:
        """Um pedido resolvido pelo próprio núcleo, sem ir ao cérebro (zero token)."""
        with self.trava, self._dados.banco.transacao():
            hoje = self._do_dia()
            hoje["locais"] = hoje.get("locais", 0) + 1
            self._salvar()

    def somar(
        self,
        uso: dict[str, Any] | None,
        provedor: str,
        modelo: str = "",
        via_api: bool = False,
    ) -> None:
        if not uso:
            return
        usd = orcamento.estimar_usd(uso, modelo)
        with self.trava, self._dados.banco.transacao():
            hoje = self._do_dia()
            turno = {nome: int(uso.get(chave) or 0) for nome, chave in CAMPOS.items()}
            for nome, valor in turno.items():
                hoje[nome] += valor
            hoje["respostas"] += 1
            hoje["custo_usd"] = round(float(hoje.get("custo_usd") or 0.0) + usd, 6)
            if via_api:
                hoje["custo_api_usd"] = round(float(hoje.get("custo_api_usd") or 0.0) + usd, 6)
            # Por origem: o cérebro das mensagens, a pesquisa e o que roda em segundo plano.
            origem = hoje.setdefault("origens", {}).setdefault(
                provedor, {"respostas": 0, **dict.fromkeys(CAMPOS, 0)}
            )
            origem["respostas"] += 1
            for nome, valor in turno.items():
                origem[nome] = origem.get(nome, 0) + valor
            self._salvar()
        log.info(
            "consumo (%s): leu %d (cache %d, criou %d), escreveu %d",
            provedor,
            turno["entrada"] + turno["cache_lido"] + turno["cache_criado"],
            turno["cache_lido"],
            turno["cache_criado"],
            turno["saida"],
        )

    def mes_atual(self) -> dict[str, Any]:
        """Totais acumulados no mês corrente (hoje + dias arquivados do mesmo YYYY-MM)."""
        with self.trava, self._dados.banco.transacao():
            hoje = dict(self._do_dia())
            mes = str(hoje.get("dia") or date.today().isoformat())[:7]
            dias = [d for d in self.historico() if str(d.get("dia") or "").startswith(mes)]
            todos = [*dias, hoje]
        custo_usd = sum(float(d.get("custo_usd") or 0.0) for d in todos)
        custo_api_usd = sum(float(d.get("custo_api_usd") or 0.0) for d in todos)
        respostas = sum(int(d.get("respostas") or 0) for d in todos)
        tokens = sum(sum(int(d.get(c) or 0) for c in CAMPOS) for d in todos)
        return {
            "mes": mes,
            "custo_usd": round(custo_usd, 4),
            "custo_api_usd": round(custo_api_usd, 4),
            "respostas": respostas,
            "tokens": tokens,
        }

    def resumo_falado(self) -> str:
        with self.trava, self._dados.banco.transacao():
            hoje = dict(self._do_dia())
        if not hoje["respostas"]:
            return "Hoje ainda não respondi nada pelo cérebro."
        lido = hoje["entrada"] + hoje["cache_lido"] + hoje["cache_criado"]
        cache = round(100 * hoje["cache_lido"] / lido) if lido else 0
        saida = hoje["saida"]
        escritos = f"{saida}" if saida < 1000 else f"{round(saida / 1000)} mil"
        return (
            f"Hoje foram {hoje['respostas']} respostas, com {round(lido / 1000)} mil tokens lidos, "
            f"{cache}% do cache, e {escritos} escritos."
        )


class UsoDeFerramentas:
    """Quantas vezes cada ferramenta foi usada e quando (o mapa do cérebro mostra as conexões
    que de fato trabalham). Só o núcleo escreve, ao fim de cada resposta."""

    def __init__(self, arquivo: Path) -> None:
        self._dados = Documentos(arquivo)
        self.arquivo = self._dados.banco.arquivo
        self._dados.importar(arquivo, objeto_json, "uso", chave="atual")
        self.trava = threading.Lock()

    def ler(self) -> dict[str, dict[str, int]]:
        return self._dados.ler("uso", "atual") or {}

    def somar(self, nomes: list[str], agora: float) -> None:
        if not nomes:
            return
        with self.trava, self._dados.banco.transacao():
            uso = self.ler()
            for nome in nomes:
                registro = uso.setdefault(nome, {"usos": 0})
                registro["usos"] += 1
                registro["ultimo"] = round(agora)
            self._dados.guardar("uso", uso, "atual")
