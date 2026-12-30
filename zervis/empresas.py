"""As empresas geridas, com grupos de WhatsApp e Telegram por área (ADR 0105/0108/0166).

Cada empresa reúne nome, pasta do projeto (opcional), vitrine (`<dados>/empresas/<id>/vitrine/`),
limites de tokens, motor/modelo e grupos/áreas (`grupos: tuple[GrupoEmpresa, ...]`). Os grupos
WhatsApp ligados vão para `GRUPOS_LIGADOS` (lido pelo WaCalls); grupos Telegram (`tg:-...`) são
atendidos pelo bot oficial no mesmo `EmpresasHarness`.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from zervis import empresas_permissoes, fuso, lugares

log = logging.getLogger(__name__)
ARQUIVO = lugares.CONFIG / "empresas.json"
GRUPOS_LIGADOS = lugares.CONFIG / "whatsapp-grupos.json"  # o WaCalls lê (WACALLS_GRUPOS)
PASTA = lugares.DADOS / "empresas"
NOME_MAXIMO = 60
AREA_MAXIMO = 40
INSTRUCOES_MAXIMO = 2000
SOBRE_MAXIMO = 8000
VITRINE_MAXIMA = 16000  # o que vai ao agente do grupo, no total
LIMITE_HORA_PADRAO = 20
MAX_TOKENS_LIMITE = 1_000_000_000
TEXTOS = (".md", ".txt")
GRUPO = re.compile(r"\d{6,40}(-\d{6,20})?@g\.us")
GRUPO_TG = re.compile(r"^tg:-\d{5,20}$")
MODOS_GRUPO = ("vitrine", "leitura_conectores", "execucao_com_aprovacao")
MODOS_AUDIO = ("nunca", "quando_audio", "sempre")
ACOES_LIMITE = ("bloquear", "avisar")
CANAIS_GRUPO = ("whatsapp", "telegram")


def _chat_grupo_valido(chat: str) -> bool:
    return bool(GRUPO.fullmatch(chat) or GRUPO_TG.fullmatch(chat))


class EmpresaErro(ValueError):
    """Um cadastro que não pode ser salvo; a mensagem vai para a tela."""


def _limpar_lista_texto(valores: Iterable[str] | str | None, maximo: int = 80) -> tuple[str, ...]:
    if valores is None:
        return ()
    itens = re.split(r"[\n,;]+", valores) if isinstance(valores, str) else list(valores)
    saida: list[str] = []
    vistos: set[str] = set()
    for item in itens:
        limpo = str(item).strip()[:maximo]
        if limpo and limpo not in vistos:
            vistos.add(limpo)
            saida.append(limpo)
    return tuple(saida)


def _limpar_telefones(
    valores: Iterable[str] | str | None, *, min_digitos: int = 8
) -> tuple[str, ...]:
    if valores is None:
        return ()
    itens = re.split(r"[\n,;]+", valores) if isinstance(valores, str) else list(valores)
    saida: list[str] = []
    vistos: set[str] = set()
    for item in itens:
        digitos = re.sub(r"\D+", "", str(item))
        if min_digitos <= len(digitos) <= 20 and digitos not in vistos:
            vistos.add(digitos)
            saida.append(digitos)
    return tuple(saida)


def _inteiro_limite(valor: Any, nome: str, maximo: int = MAX_TOKENS_LIMITE) -> int:
    if valor in (None, ""):
        return 0
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        raise EmpresaErro(f"{nome} inválido.") from None
    if numero < 0 or numero > maximo:
        raise EmpresaErro(f"{nome} fora do intervalo permitido.")
    return numero


@dataclass(frozen=True)
class GrupoEmpresa:
    id: str
    chat: str  # "...@g.us" no WhatsApp (ou chat_id em canais futuros)
    nome: str = ""
    area: str = ""
    canal: str = "whatsapp"
    instrucoes: str = ""
    pre_prompt: str = ""
    modo: str = "vitrine"
    conectores: tuple[str, ...] = ()
    apps: tuple[str, ...] = ()
    limite_tokens_dia: int = 0
    limite_tokens_semana: int = 0
    limite_tokens_mes: int = 0
    limite_hora: int = LIMITE_HORA_PADRAO
    acao_limite: str = "bloquear"
    autorizados: tuple[str, ...] = ()
    ligado: bool = True
    responder_sem_chamar: bool = False
    responder_audio: str = "quando_audio"
    acoes_diretas: tuple[str, ...] = ()
    acoes_bloqueadas: tuple[str, ...] = ()
    operadores_diretos: tuple[str, ...] = ()

    def para_json(self) -> dict[str, Any]:
        dados = asdict(self)
        dados["conectores"] = list(self.conectores)
        dados["apps"] = list(self.apps)
        dados["autorizados"] = list(self.autorizados)
        dados["acoes_diretas"] = list(self.acoes_diretas)
        dados["acoes_bloqueadas"] = list(self.acoes_bloqueadas)
        dados["operadores_diretos"] = list(self.operadores_diretos)
        return dados

    def para_tela(self, consumo: Mapping[str, Any] | None = None) -> dict[str, Any]:
        dados = self.para_json()
        if consumo is not None:
            dados["consumo"] = dict(consumo)
        return dados


@dataclass(frozen=True)
class Empresa:
    id: str
    nome: str
    grupo: str = ""  # primeiro grupo (mantido em sincronia para compatibilidade)
    grupo_nome: str = ""
    pasta: str = ""  # a pasta do projeto nesta máquina, como o painel mostra (~/...)
    ligada: bool = False
    criada: str = field(default_factory=lambda: _agora())
    grupos: tuple[GrupoEmpresa, ...] = ()
    limite_tokens_semana: int = 0
    limite_tokens_mes: int = 0
    motor: str = ""  # ex.: "anthropic", "openai", "plano", "codex" (vazio = padrão)
    modelo: str = ""
    conectores: tuple[str, ...] = ()

    def para_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "nome": self.nome,
            "grupo": self.grupo,
            "grupo_nome": self.grupo_nome,
            "pasta": self.pasta,
            "ligada": self.ligada,
            "criada": self.criada,
            "grupos": [g.para_json() for g in self.grupos],
            "limite_tokens_semana": self.limite_tokens_semana,
            "limite_tokens_mes": self.limite_tokens_mes,
            "motor": self.motor,
            "modelo": self.modelo,
            "conectores": list(self.conectores),
        }

    def para_tela(
        self,
        vitrine: Path,
        consumo: Mapping[str, Any] | None = None,
        consumos_grupos: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        arquivos = [p for p in vitrine.rglob("*") if p.is_file()] if vitrine.is_dir() else []
        mapa_grupos = consumos_grupos or {}
        saida: dict[str, Any] = {
            **self.para_json(),
            "grupos": [g.para_tela(mapa_grupos.get(g.id)) for g in self.grupos],
            "vitrine": str(vitrine).replace(str(Path.home()), "~", 1),
            "publicados": len(arquivos),
        }
        if consumo is not None:
            saida["consumo"] = dict(consumo)
        return saida


def _agora() -> str:
    return datetime.now(fuso.local()).isoformat(timespec="seconds")


def identificador(nome: str) -> str:
    """O nome sem acento, em minúsculas e com hífens: "Padaria São João" → "padaria-sao-joao"."""
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", sem_acento.lower()).strip("-")[:40] or "empresa"


def _inteiro_nao_neg(valor: Any) -> int:
    try:
        return max(0, int(valor or 0))
    except (TypeError, ValueError):
        return 0


def _grupo_do_dict(d: Mapping[str, Any]) -> GrupoEmpresa | None:
    chat = str(d.get("chat", "")).strip()
    if not chat or not _chat_grupo_valido(chat):
        return None
    area = " ".join(str(d.get("area", "")).split())[:AREA_MAXIMO]
    nome = " ".join(str(d.get("nome", "")).split())[:120]
    ident = str(d.get("id", "")).strip() or identificador(area or nome or "geral")
    modo = str(d.get("modo", "vitrine")).strip()
    if modo not in MODOS_GRUPO:
        modo = "vitrine"
    acao = str(d.get("acao_limite", "bloquear")).strip()
    if acao not in ACOES_LIMITE:
        acao = "bloquear"
    resp_audio = str(d.get("responder_audio", "quando_audio")).strip().lower()
    if resp_audio not in MODOS_AUDIO:
        resp_audio = "quando_audio"
    limite_hora = max(1, min(200, _inteiro_nao_neg(d.get("limite_hora")) or LIMITE_HORA_PADRAO))
    canal = (
        "telegram"
        if GRUPO_TG.fullmatch(chat)
        else (str(d.get("canal", "whatsapp")).strip() or "whatsapp")
    )
    min_id = 5 if canal == "telegram" else 8
    return GrupoEmpresa(
        id=ident,
        chat=chat,
        nome=nome,
        area=area,
        canal=canal,
        instrucoes=str(d.get("instrucoes", "")).strip()[:INSTRUCOES_MAXIMO],
        pre_prompt=str(d.get("pre_prompt", "")).strip()[:INSTRUCOES_MAXIMO],
        modo=modo,
        conectores=_limpar_lista_texto(d.get("conectores")),
        apps=_limpar_lista_texto(d.get("apps")),
        limite_tokens_dia=_inteiro_nao_neg(d.get("limite_tokens_dia")),
        limite_tokens_semana=_inteiro_nao_neg(d.get("limite_tokens_semana")),
        limite_tokens_mes=_inteiro_nao_neg(d.get("limite_tokens_mes")),
        limite_hora=limite_hora,
        acao_limite=acao,
        autorizados=_limpar_telefones(d.get("autorizados"), min_digitos=min_id),
        ligado=d.get("ligado", True) is not False,
        responder_sem_chamar=d.get("responder_sem_chamar") is True,
        responder_audio=resp_audio,
        acoes_diretas=empresas_permissoes.limpar_regras_acoes(
            d.get("acoes_diretas"), estrito=False
        ),
        acoes_bloqueadas=empresas_permissoes.limpar_regras_acoes(
            d.get("acoes_bloqueadas"), estrito=False
        ),
        operadores_diretos=_limpar_telefones(d.get("operadores_diretos"), min_digitos=min_id),
    )


def _empresa_do_dict(d: Mapping[str, Any]) -> Empresa | None:
    if not d.get("id") or not d.get("nome"):
        return None
    brutos = d.get("grupos")
    grupos_lidos: list[GrupoEmpresa] = []
    vistos: set[str] = set()
    if isinstance(brutos, list):
        for item in brutos:
            if not isinstance(item, Mapping):
                continue
            g = _grupo_do_dict(item)
            if g is not None and g.chat not in vistos:
                vistos.add(g.chat)
                grupos_lidos.append(g)
    grupo_legado = str(d.get("grupo", "")).strip()
    grupo_nome_legado = " ".join(str(d.get("grupo_nome", "")).split())[:120]
    if not grupos_lidos and grupo_legado and _chat_grupo_valido(grupo_legado):
        grupos_lidos.append(
            GrupoEmpresa(
                id="geral",
                chat=grupo_legado,
                nome=grupo_nome_legado,
                area="Geral",
                canal="telegram" if GRUPO_TG.fullmatch(grupo_legado) else "whatsapp",
                ligado=True,
            )
        )
    primeiro = grupos_lidos[0] if grupos_lidos else None
    return Empresa(
        id=str(d["id"]),
        nome=str(d["nome"]),
        grupo=primeiro.chat if primeiro else "",
        grupo_nome=primeiro.nome if primeiro else "",
        pasta=str(d.get("pasta", "")).strip(),
        ligada=d.get("ligada") is True,
        criada=str(d.get("criada") or _agora()),
        grupos=tuple(grupos_lidos),
        limite_tokens_semana=_inteiro_nao_neg(d.get("limite_tokens_semana")),
        limite_tokens_mes=_inteiro_nao_neg(d.get("limite_tokens_mes")),
        motor=str(d.get("motor", "")).strip()[:40],
        modelo=str(d.get("modelo", "")).strip()[:100],
        conectores=_limpar_lista_texto(d.get("conectores")),
    )


class Empresas:
    def __init__(
        self, arquivo: Path | None = None, pasta: Path | None = None, grupos: Path | None = None
    ) -> None:
        self.arquivo = arquivo or ARQUIVO
        self.pasta = pasta or PASTA
        self.grupos = grupos or (self.arquivo.parent / GRUPOS_LIGADOS.name)
        self._trava = threading.Lock()

    def listar(self) -> list[Empresa]:
        try:
            dados = json.loads(self.arquivo.read_text())
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as erro:
            log.warning("empresas: cadastro ilegível (%s)", erro)
            return []
        lista = dados.get("empresas") if isinstance(dados, dict) else None
        empresas: list[Empresa] = []
        for d in lista if isinstance(lista, list) else []:
            if not isinstance(d, dict):
                continue
            if (e := _empresa_do_dict(d)) is not None:
                empresas.append(e)
        return sorted(empresas, key=lambda e: e.nome.lower())

    def achar(self, ident: str) -> Empresa | None:
        return next((e for e in self.listar() if e.id == ident), None)

    def grupo_ativo(self, chat: str) -> tuple[Empresa, GrupoEmpresa] | None:
        """A empresa e o grupo ligados a este chat (só se ambos estiverem ligados)."""
        for e in self.listar():
            if not e.ligada:
                continue
            for g in e.grupos:
                if g.chat == chat and g.ligado:
                    return e, g
        return None

    def empresa_do_chat(self, chat: str) -> tuple[Empresa, GrupoEmpresa] | None:
        """A empresa e o grupo donos deste chat, independente de estarem ligados."""
        for e in self.listar():
            for g in e.grupos:
                if g.chat == chat:
                    return e, g
        return None

    def do_grupo(self, chat: str) -> Empresa | None:
        """A empresa ligada a este grupo (compatível com chamadores antigos)."""
        achado = self.grupo_ativo(chat)
        return achado[0] if achado is not None else None

    def vitrine(self, ident: str) -> Path:
        return self.pasta / ident / "vitrine"

    def sobre(self, ident: str) -> str:
        """O que quem usa escreveu para o grupo saber (`sobre.md` da vitrine)."""
        try:
            return (self.vitrine(ident) / "sobre.md").read_text()[:SOBRE_MAXIMO]
        except OSError:
            return ""

    def guardar_sobre(self, ident: str, texto: str) -> None:
        if self.achar(ident) is None:
            raise EmpresaErro("Empresa não encontrada.")
        pasta = self.vitrine(ident)
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "sobre.md").write_text(texto.strip()[:SOBRE_MAXIMO] + "\n")

    def conhecimento(self, ident: str) -> str:
        """A vitrine em texto, para o agente do grupo: o `sobre.md` primeiro, depois os outros
        arquivos de texto (relatórios, perguntas frequentes), até `VITRINE_MAXIMA`."""
        pasta = self.vitrine(ident)
        if not pasta.is_dir():
            return ""
        arquivos = sorted(
            (p for p in pasta.rglob("*") if p.is_file() and p.suffix in TEXTOS),
            key=lambda p: (p.name != "sobre.md", p.name),
        )
        partes, total = [], 0
        for p in arquivos:
            try:
                texto = p.read_text(errors="replace").strip()
            except OSError:
                continue
            if not texto:
                continue
            bloco = f"## {p.relative_to(pasta)}\n{texto}"
            if total + len(bloco) > VITRINE_MAXIMA:
                bloco = bloco[: max(0, VITRINE_MAXIMA - total)]
            partes.append(bloco)
            total += len(bloco)
            if total >= VITRINE_MAXIMA:
                break
        return "\n\n".join(partes)

    def _conferir_conflito_chat(
        self, empresas: Iterable[Empresa], chat: str, ignorar_empresa: str = ""
    ) -> None:
        for outra in empresas:
            if outra.id == ignorar_empresa:
                continue
            if any(g.chat == chat for g in outra.grupos):
                raise EmpresaErro(f"Esse grupo já está ligado a {outra.nome}.")

    def salvar(
        self,
        nome: str,
        grupo: str | None = "",
        grupo_nome: str = "",
        pasta: str = "",
        ligada: bool = False,
        ident: str = "",
        *,
        limite_tokens_semana: int | None = None,
        limite_tokens_mes: int | None = None,
        motor: str | None = None,
        modelo: str | None = None,
        conectores: Iterable[str] | str | None = None,
    ) -> Empresa:
        """Cria (sem `ident`) ou altera uma empresa. Ligar exige ao menos um grupo."""
        nome = " ".join(nome.split())
        pasta = pasta.strip()
        if not nome:
            raise EmpresaErro("Informe o nome da empresa.")
        if len(nome) > NOME_MAXIMO:
            raise EmpresaErro(f"Nome longo demais (até {NOME_MAXIMO} caracteres).")
        grupo_limpo = None if grupo is None else grupo.strip()
        if grupo_limpo and not _chat_grupo_valido(grupo_limpo):
            raise EmpresaErro("Grupo inválido.")
        limite_sem_valido = (
            None
            if limite_tokens_semana is None
            else _inteiro_limite(limite_tokens_semana, "Limite semanal de tokens")
        )
        limite_valido = (
            None
            if limite_tokens_mes is None
            else _inteiro_limite(limite_tokens_mes, "Limite mensal de tokens")
        )
        with self._trava:
            empresas = {e.id: e for e in self.listar()}
            antes = empresas.get(ident) if ident else None
            if ident and antes is None:
                raise EmpresaErro("Empresa não encontrada.")
            outros = [e for e in empresas.values() if e.id != ident]
            if any(e.nome.lower() == nome.lower() for e in outros):
                raise EmpresaErro("Já existe uma empresa com esse nome.")
            grupos_finais = self._resolver_grupos_salvar(antes, grupo_limpo, grupo_nome)
            for g in grupos_finais:
                self._conferir_conflito_chat(outros, g.chat)
            if ligada and not any(g.ligado for g in grupos_finais):
                raise EmpresaErro("Escolha o grupo antes de ligar.")
            if antes is None:
                ident = identificador(nome)
                base, n = ident, 2
                while ident in empresas:
                    ident, n = f"{base}-{n}", n + 1
            primeiro = grupos_finais[0] if grupos_finais else None
            lim_sem = (
                antes.limite_tokens_semana
                if limite_sem_valido is None and antes is not None
                else (limite_sem_valido or 0)
            )
            lim_mes = (
                antes.limite_tokens_mes
                if limite_valido is None and antes is not None
                else (limite_valido or 0)
            )
            mot = antes.motor if motor is None and antes is not None else (motor or "").strip()[:40]
            mod = (
                antes.modelo
                if modelo is None and antes is not None
                else (modelo or "").strip()[:100]
            )
            con_emp = (
                antes.conectores
                if conectores is None and antes is not None
                else _limpar_lista_texto(conectores)
            )
            empresa = Empresa(
                id=ident,
                nome=nome,
                grupo=primeiro.chat if primeiro else "",
                grupo_nome=primeiro.nome if primeiro else "",
                pasta=pasta,
                ligada=ligada,
                criada=antes.criada if antes else _agora(),
                grupos=grupos_finais,
                limite_tokens_semana=lim_sem,
                limite_tokens_mes=lim_mes,
                motor=mot,
                modelo=mod,
                conectores=con_emp,
            )
            empresas[ident] = empresa
            self._gravar(list(empresas.values()))
        self.vitrine(ident).mkdir(parents=True, exist_ok=True)
        return empresa

    @staticmethod
    def _resolver_grupos_salvar(
        antes: Empresa | None, grupo: str | None, grupo_nome: str
    ) -> tuple[GrupoEmpresa, ...]:
        """Mantém compatibilidade com o fluxo legado de 1 grupo e preserva multi-grupo."""
        if grupo is None:
            return antes.grupos if antes is not None else ()
        nome_limpo = " ".join(grupo_nome.split())[:120]
        if not grupo:
            if antes is not None and len(antes.grupos) > 1:
                return antes.grupos
            return ()
        if antes is not None and antes.grupos:
            primeiro = antes.grupos[0]
            if any(g.chat == grupo for g in antes.grupos[1:]):
                raise EmpresaErro("Esse grupo já está cadastrado nesta empresa.")
            atualizado = replace(
                primeiro,
                chat=grupo,
                nome=nome_limpo or primeiro.nome,
                area=primeiro.area or "Geral",
            )
            return (atualizado, *antes.grupos[1:])
        return (
            GrupoEmpresa(
                id="geral",
                chat=grupo,
                nome=nome_limpo,
                area="Geral",
                canal="telegram" if GRUPO_TG.fullmatch(grupo) else "whatsapp",
                ligado=True,
            ),
        )

    def salvar_grupo(
        self,
        empresa_id: str,
        chat: str,
        *,
        nome: str = "",
        area: str = "",
        instrucoes: str = "",
        pre_prompt: str | None = None,
        modo: str = "vitrine",
        conectores: Iterable[str] | str = (),
        apps: Iterable[str] | str = (),
        limite_tokens_dia: Any = 0,
        limite_tokens_semana: Any = None,
        limite_tokens_mes: Any = 0,
        limite_hora: Any = LIMITE_HORA_PADRAO,
        acao_limite: str = "bloquear",
        autorizados: Iterable[str] | str = (),
        ligado: bool = True,
        responder_sem_chamar: bool | None = None,
        responder_audio: str | None = None,
        acoes_diretas: Iterable[str] | str | None = None,
        acoes_bloqueadas: Iterable[str] | str | None = None,
        operadores_diretos: Iterable[str] | str | None = None,
        grupo_id: str = "",
    ) -> tuple[Empresa, GrupoEmpresa]:
        """Adiciona ou atualiza um grupo/área dentro de uma empresa."""
        chat = chat.strip()
        if not chat or not _chat_grupo_valido(chat):
            raise EmpresaErro("Grupo inválido.")
        canal = "telegram" if GRUPO_TG.fullmatch(chat) else "whatsapp"
        min_id = 5 if canal == "telegram" else 8
        area_limpa = " ".join(area.split())[:AREA_MAXIMO]
        nome_limpo = " ".join(nome.split())[:120]
        instrucoes_limpas = instrucoes.strip()[:INSTRUCOES_MAXIMO]
        modo_limpo = modo.strip() or "vitrine"
        if modo_limpo not in MODOS_GRUPO:
            raise EmpresaErro("Modo de grupo inválido.")
        acao_limpa = acao_limite.strip() or "bloquear"
        if acao_limpa not in ACOES_LIMITE:
            raise EmpresaErro("Ação de limite inválida.")
        dia = _inteiro_limite(limite_tokens_dia, "Limite diário de tokens")
        semana_informado = (
            None
            if limite_tokens_semana is None
            else _inteiro_limite(limite_tokens_semana, "Limite semanal de tokens")
        )
        mes = _inteiro_limite(limite_tokens_mes, "Limite mensal de tokens")
        hora = _inteiro_limite(limite_hora or LIMITE_HORA_PADRAO, "Limite por hora", maximo=200)
        if hora < 1:
            raise EmpresaErro("Limite por hora deve ser maior que zero.")

        with self._trava:
            empresas = {e.id: e for e in self.listar()}
            empresa = empresas.get(empresa_id)
            if empresa is None:
                raise EmpresaErro("Empresa não encontrada.")
            self._conferir_conflito_chat(empresas.values(), chat, ignorar_empresa=empresa_id)
            existentes = list(empresa.grupos)
            indice = -1
            if grupo_id:
                indice = next((i for i, g in enumerate(existentes) if g.id == grupo_id), -1)
                if indice < 0:
                    raise EmpresaErro("Grupo não encontrado nesta empresa.")
            for i, g in enumerate(existentes):
                if i != indice and g.chat == chat:
                    raise EmpresaErro("Esse grupo já está cadastrado nesta empresa.")
            if indice >= 0:
                gid = existentes[indice].id
            else:
                gid = identificador(area_limpa or nome_limpo or "grupo")
                usados = {g.id for g in existentes}
                base, n = gid, 2
                while gid in usados:
                    gid, n = f"{base}-{n}", n + 1
            sem_chamar = (
                bool(responder_sem_chamar)
                if responder_sem_chamar is not None
                else (existentes[indice].responder_sem_chamar if indice >= 0 else False)
            )
            if responder_audio is not None:
                resp_audio_final = str(responder_audio).strip().lower() or "quando_audio"
                if resp_audio_final not in MODOS_AUDIO:
                    raise EmpresaErro("Modo de resposta em áudio inválido.")
            else:
                resp_audio_final = (
                    existentes[indice].responder_audio if indice >= 0 else "quando_audio"
                )
            try:
                diretas = (
                    empresas_permissoes.limpar_regras_acoes(acoes_diretas, estrito=True)
                    if acoes_diretas is not None
                    else (existentes[indice].acoes_diretas if indice >= 0 else ())
                )
                bloqueadas_setor = (
                    empresas_permissoes.limpar_regras_acoes(acoes_bloqueadas, estrito=True)
                    if acoes_bloqueadas is not None
                    else (existentes[indice].acoes_bloqueadas if indice >= 0 else ())
                )
                empresas_permissoes.validar_conflito_acoes(diretas, bloqueadas_setor)
            except ValueError as erro:
                raise EmpresaErro(str(erro)) from None
            op_diretos = (
                _limpar_telefones(operadores_diretos, min_digitos=min_id)
                if operadores_diretos is not None
                else (existentes[indice].operadores_diretos if indice >= 0 else ())
            )
            pre_prompt_final = (
                (existentes[indice].pre_prompt if indice >= 0 else "")
                if pre_prompt is None
                else str(pre_prompt).strip()[:INSTRUCOES_MAXIMO]
            )
            novo = GrupoEmpresa(
                id=gid,
                chat=chat,
                nome=nome_limpo,
                area=area_limpa or nome_limpo or "Geral",
                canal=canal,
                instrucoes=instrucoes_limpas,
                pre_prompt=pre_prompt_final,
                modo=modo_limpo,
                conectores=_limpar_lista_texto(conectores),
                apps=_limpar_lista_texto(apps),
                limite_tokens_dia=dia,
                limite_tokens_semana=(
                    semana_informado
                    if semana_informado is not None
                    else (existentes[indice].limite_tokens_semana if indice >= 0 else 0)
                ),
                limite_tokens_mes=mes,
                limite_hora=hora,
                acao_limite=acao_limpa,
                autorizados=_limpar_telefones(autorizados, min_digitos=min_id),
                ligado=ligado,
                responder_sem_chamar=sem_chamar,
                responder_audio=resp_audio_final,
                acoes_diretas=diretas,
                acoes_bloqueadas=bloqueadas_setor,
                operadores_diretos=op_diretos,
            )
            if indice >= 0:
                existentes[indice] = novo
            else:
                existentes.append(novo)
            grupos_finais = tuple(existentes)
            primeiro = grupos_finais[0]
            atualizada = replace(
                empresa,
                grupo=primeiro.chat,
                grupo_nome=primeiro.nome,
                grupos=grupos_finais,
            )
            empresas[empresa_id] = atualizada
            self._gravar(list(empresas.values()))
        return atualizada, novo

    def remover_grupo(self, empresa_id: str, grupo_id: str) -> Empresa:
        """Remove um grupo da empresa; se não restar nenhum grupo ligado, desliga a empresa."""
        with self._trava:
            empresas = {e.id: e for e in self.listar()}
            empresa = empresas.get(empresa_id)
            if empresa is None:
                raise EmpresaErro("Empresa não encontrada.")
            restantes = tuple(g for g in empresa.grupos if g.id != grupo_id)
            if len(restantes) == len(empresa.grupos):
                raise EmpresaErro("Grupo não encontrado nesta empresa.")
            primeiro = restantes[0] if restantes else None
            ligada = empresa.ligada and any(g.ligado for g in restantes)
            atualizada = replace(
                empresa,
                grupo=primeiro.chat if primeiro else "",
                grupo_nome=primeiro.nome if primeiro else "",
                ligada=ligada,
                grupos=restantes,
            )
            empresas[empresa_id] = atualizada
            self._gravar(list(empresas.values()))
        return atualizada

    def garantir_escopo(self, empresa_id: str) -> tuple[Empresa, Path]:
        """Garante uma pasta isolada de recursos (MCP/Apps) para a empresa quando ela ainda não
        tem um projeto de código vinculado (nunca usa o escopo pessoal do dono)."""
        with self._trava:
            empresas = {e.id: e for e in self.listar()}
            empresa = empresas.get(empresa_id)
            if empresa is None:
                raise EmpresaErro("Empresa não encontrada.")
            if empresa.pasta.strip():
                caminho = Path(empresa.pasta).expanduser().resolve()
                if caminho.is_dir():
                    return empresa, caminho
            proprio = (self.pasta / empresa.id / "recursos").resolve()
            proprio.mkdir(parents=True, exist_ok=True)
            caminho_tela = str(proprio).replace(str(Path.home()), "~", 1)
            atualizada = replace(empresa, pasta=caminho_tela)
            empresas[empresa_id] = atualizada
            self._gravar(list(empresas.values()))
        return atualizada, proprio

    def atualizar_conectores(
        self, empresa_id: str, conectores_lista: Iterable[str] | str
    ) -> Empresa:
        """Define os conectores MCP vinculados diretamente a uma empresa (painel Empresas)."""
        limpos = _limpar_lista_texto(conectores_lista)
        with self._trava:
            empresas = {e.id: e for e in self.listar()}
            empresa = empresas.get(empresa_id)
            if empresa is None:
                raise EmpresaErro("Empresa não encontrada.")
            pasta = empresa.pasta
            if limpos and not pasta.strip():
                proprio = (self.pasta / empresa.id / "recursos").resolve()
                proprio.mkdir(parents=True, exist_ok=True)
                pasta = str(proprio).replace(str(Path.home()), "~", 1)
            atualizada = replace(empresa, pasta=pasta, conectores=limpos)
            empresas[empresa_id] = atualizada
            self._gravar(list(empresas.values()))
        return atualizada

    def remover(self, ident: str) -> Empresa:
        """Tira a empresa do cadastro; a vitrine fica nos dados, para não perder o publicado."""
        with self._trava:
            empresas = self.listar()
            alvo = next((e for e in empresas if e.id == ident), None)
            if alvo is None:
                raise EmpresaErro("Empresa não encontrada.")
            self._gravar([e for e in empresas if e.id != ident])
        return alvo

    def _gravar(self, empresas: list[Empresa]) -> None:
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)
        temporario = self.arquivo.with_suffix(".next")
        dados = {"empresas": [e.para_json() for e in empresas]}
        temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=1))
        temporario.chmod(0o600)
        temporario.replace(self.arquivo)
        self.publicar_grupos(empresas)

    def publicar_grupos(self, empresas: list[Empresa] | None = None) -> None:
        """A lista de todos os grupos ligados, para o WaCalls (a Central chama ao subir, para o
        arquivo existir mesmo num cadastro de antes do ADR 0108)."""
        empresas = self.listar() if empresas is None else empresas
        ligados = {
            "grupos": [
                g.chat
                for e in empresas
                if e.ligada
                for g in e.grupos
                if g.ligado and g.chat and g.canal == "whatsapp"
            ]
        }
        self.grupos.parent.mkdir(parents=True, exist_ok=True)
        temporario = self.grupos.with_suffix(".next")
        temporario.write_text(json.dumps(ligados))
        temporario.chmod(0o600)
        temporario.replace(self.grupos)


PADRAO = Empresas()
