"""Os apps de quem usa, pelo Composio (ADR 0148): Gmail, Notion, Google Calendar e mais de 2 mil
serviços, com a chave de projeto da própria pessoa.

Cada instalação do Zé é um usuário (`zervis_…`) no projeto Composio de quem usa, com uma sessão
do Tool Router que guarda as contas conectadas (várias por app, cada uma com um nome) e executa
as ferramentas. O login de cada app acontece no site do serviço e o acesso fica no Composio, na
conta da pessoa: o Zé guarda só a chave (0600), o usuário, a sessão e as permissões. Sem broker:
nada passa por um servidor nosso, e o uso sai do plano da própria pessoa (decisão de 03/12/2026).

As permissões são por app, em dois grupos: Ler (buscar, listar, abrir) e Agir (criar, enviar,
apagar). Padrão: Ler livre, Agir pede a aprovação falada; Bloqueada nunca roda. O grupo de uma
ferramenta vem das marcas que o Composio dá a ela (`readOnlyHint`, `createHint`...) e, sem elas,
do verbo do nome; na dúvida, é Agir (falhar fechado).

Escopos (ADR 0149): o Pessoal (as contas de quem usa, na conversa com o Zé) e um por projeto (as
contas do cliente, nas sessões de código daquele projeto). Cada projeto é outro usuário no mesmo
projeto Composio, com a própria sessão: um projeto não vê as contas de outro, nem as pessoais.
"""

import json
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zervis import lugares
from zervis.apps.composio import (
    CATALOGO_VALE_S,
    CATEGORIAS,
    EXECUTAR,
    FERRAMENTA,
    FILTROS,
    LOGO_MAXIMO,
    LOGOS,
    NOME_CONTA,
    PADRAO_PERMISSOES,
    PAINEL_COMPOSIO,
    PERMISSOES,
    REGRA_LOGO,
    RESULTADO_MAXIMO,
    SLUG,
    TIPOS_DE_LOGO,
    AppsErro,
    Composio,
    Pedir,
    SessaoPerdida,
    _baixar,
    _estado_da_conta,
    _logo_reserva,
    _parametros,
    _pedir,
    tipo_da_ferramenta,
)

__all__ = [
    "EXECUTAR",
    "LOGOS",
    "PADRAO",
    "PAINEL_COMPOSIO",
    "PERMISSOES",
    "REGRA_LOGO",
    "Apps",
    "AppsErro",
    "tipo_da_ferramenta",
]  # fmt: skip

log = logging.getLogger(__name__)
PESSOAL = ""  # o escopo de quem usa; os outros são a pasta de um projeto
PROJETO = re.compile(r"/[^\x00]{1,1023}")
CACHE_CONTAS_S = 60.0  # contas em memória/disco: evita travar a abertura da página Apps
JANELA_LOGIN_S = 600.0  # durante o login OAuth, sempre consulta o Composio ao vivo


def _valido(escopo: str) -> str:
    if escopo and not PROJETO.fullmatch(escopo):
        raise AppsErro("Projeto inválido.")
    return escopo


class Apps:
    """O estado dos apps: a chave, os escopos (usuário, sessão, permissões) e o catálogo."""

    def __init__(
        self,
        config: Path | None = None,
        estado: Path | None = None,
        pedir: Pedir = _pedir,
        baixar: Callable[[str], tuple[str, bytes]] = _baixar,
        agora: Callable[[], float] = time.time,
    ) -> None:
        config = config or lugares.CONFIG
        estado = estado or lugares.ESTADO
        self.arquivo_chave = config / "chaves" / "composio.key"
        self.arquivo = config / "apps.json"
        self.arquivo_catalogo = estado / "apps-catalogo.json"
        self.arquivo_contas = estado / "apps-contas.json"
        self.pasta_logos = estado / "apps-logos"
        self.pedir = pedir
        self.baixar = baixar
        self.agora = agora
        self._trava = threading.Lock()
        self._cache_contas: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._revalidando_contas: set[str] = set()
        self._aguardando_login: dict[str, float] = {}
        self._cache_catalogo: tuple[float, dict[str, Any]] | None = None
        self._revalidando_catalogo = False
        # As marcas de cada ferramenta já vista (o cérebro consulta antes de executar).
        self._marcas: dict[str, list[str]] = {}
        # As liberadas sem pergunta, com o grupo usado, por escopo: se o Composio disser outro,
        # a execução recusa e a próxima chamada pergunta (as marcas reais já estarão guardadas).
        self._liberadas: dict[tuple[str, str], str] = {}

    # --- configuração e escopos ---

    def _ler(self) -> dict[str, Any]:
        try:
            dados = json.loads(self.arquivo.read_text())
        except (OSError, ValueError):
            return {}
        return dados if isinstance(dados, dict) else {}

    def _gravar(self, dados: dict[str, Any]) -> None:
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)
        temporario = self.arquivo.with_suffix(".next")
        temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=1))
        temporario.chmod(0o600)
        temporario.replace(self.arquivo)

    @staticmethod
    def _parte(dados: dict[str, Any], escopo: str) -> dict[str, Any]:
        """O bloco do escopo: o próprio arquivo no Pessoal, `projetos[pasta]` num projeto."""
        if not escopo:
            return dados
        projetos = dados.get("projetos")
        bloco = projetos.get(escopo) if isinstance(projetos, dict) else None
        return bloco if isinstance(bloco, dict) else {}

    @staticmethod
    def _parte_gravavel(dados: dict[str, Any], escopo: str) -> dict[str, Any]:
        if not escopo:
            return dados
        bloco: dict[str, Any] = dados.setdefault("projetos", {}).setdefault(escopo, {})
        return bloco

    def chave(self) -> str:
        try:
            return self.arquivo_chave.read_text().strip()
        except OSError:
            return ""

    def configurado(self) -> bool:
        return bool(self.chave()) and bool(self._ler().get("sessao"))

    def _cliente(self) -> Composio:
        chave = self.chave()
        if not chave:
            raise AppsErro("Apps não configurados.")
        return Composio(chave, self.pedir)

    @staticmethod
    def _usuario(parte: dict[str, Any]) -> str:
        usuario = parte.get("usuario")
        if not isinstance(usuario, str) or not usuario.startswith("zervis_"):
            usuario = "zervis_" + secrets.token_hex(6)
            parte["usuario"] = usuario
        return usuario

    def salvar_chave(self, chave: str) -> None:
        """Confere a chave abrindo a sessão; só então guarda (0600, numa pasta 0700). As sessões
        dos projetos se refazem na primeira vez (a chave nova pode ser de outro projeto)."""
        chave = chave.strip()
        if chave.startswith("uak_"):
            raise AppsErro("Use a chave de projeto (começa com ak_).")
        if not chave.startswith("ak_") or len(chave) > 200 or any(c.isspace() for c in chave):
            raise AppsErro("Chave inválida.")
        with self._trava:
            dados = self._ler()
            sessao = Composio(chave, self.pedir).criar_sessao(self._usuario(dados))
            pasta = self.arquivo_chave.parent
            pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
            pasta.chmod(0o700)
            temporario = self.arquivo_chave.with_suffix(".next")
            temporario.touch(mode=0o600)
            temporario.chmod(0o600)
            temporario.write_text(chave + "\n")
            temporario.replace(self.arquivo_chave)
            for bloco in (dados.get("projetos") or {}).values():
                bloco.pop("sessao", None)
            self._gravar({**dados, "sessao": sessao})
        self._invalidar_contas()
        self._cache_catalogo = None

    def remover_chave(self) -> None:
        """Tira a chave e as sessões; os usuários e as permissões ficam, para a mesma chave
        voltar com as mesmas contas."""
        with self._trava:
            self.arquivo_chave.unlink(missing_ok=True)
            dados = self._ler()
            dados.pop("sessao", None)
            for bloco in (dados.get("projetos") or {}).values():
                bloco.pop("sessao", None)
            self._gravar(dados)
        self._invalidar_contas()
        self._cache_catalogo = None

    def _nova_sessao(self, cliente: Composio, escopo: str) -> str:
        with self._trava:
            dados = self._ler()
            parte = self._parte_gravavel(dados, escopo)
            sessao = cliente.criar_sessao(self._usuario(parte))
            parte["sessao"] = sessao
            self._gravar(dados)
        return sessao

    def _com_sessao(self, fazer: Callable[[Composio, str], Any], escopo: str = PESSOAL) -> Any:
        """Roda na sessão do escopo; a de um projeto nasce na primeira vez, e a perdida no
        Composio é refeita uma vez."""
        if not self.configurado():
            raise AppsErro("Apps não configurados.")
        cliente = self._cliente()
        sessao = self._parte(self._ler(), escopo).get("sessao")
        if not isinstance(sessao, str) or not sessao:
            sessao = self._nova_sessao(cliente, escopo)
        try:
            return fazer(cliente, sessao)
        except SessaoPerdida:
            log.info("sessão do Composio perdida; abrindo outra")
            return fazer(cliente, self._nova_sessao(cliente, escopo))

    # --- permissões ---

    def permissoes(self, app: str, escopo: str = PESSOAL) -> dict[str, Any]:
        guardadas = self._parte(self._ler(), escopo).get("apps", {}).get(app, {})
        saida: dict[str, Any] = dict(PADRAO_PERMISSOES)
        for grupo in ("ler", "agir"):
            if guardadas.get(grupo) in PERMISSOES:
                saida[grupo] = guardadas[grupo]
        ferramentas = guardadas.get("ferramentas")
        saida["ferramentas"] = {
            k: v
            for k, v in (ferramentas or {}).items()
            if v in PERMISSOES and FERRAMENTA.fullmatch(k)
        }
        return saida

    def salvar_permissoes(
        self,
        app: str,
        ler: str,
        agir: str,
        ferramentas: dict[str, str] | None = None,
        escopo: str = PESSOAL,
    ) -> None:
        if not SLUG.fullmatch(app):
            raise AppsErro("App inválido.")
        if ler not in PERMISSOES or agir not in PERMISSOES:
            raise AppsErro("Permissão inválida.")
        _valido(escopo)
        with self._trava:
            dados = self._ler()
            atual = self._parte_gravavel(dados, escopo).setdefault("apps", {}).setdefault(app, {})
            atual.update({"ler": ler, "agir": agir})
            if ferramentas is not None:
                validas = {
                    k: v
                    for k, v in ferramentas.items()
                    if FERRAMENTA.fullmatch(k) and v in PERMISSOES
                }
                atual["ferramentas"] = validas
            self._gravar(dados)

    # --- contas ---

    def contas(self, escopo: str = PESSOAL) -> list[dict[str, Any]]:
        """As contas do escopo no Composio: id, app, nome, estado e desde quando."""
        usuario = self._parte(self._ler(), _valido(escopo)).get("usuario")
        if not isinstance(usuario, str):
            return []
        contas = []
        for item in self._cliente().contas(usuario):
            app = (item.get("toolkit") or {}).get("slug")
            if not isinstance(app, str) or not isinstance(item.get("id"), str):
                continue
            contas.append(
                {
                    "id": item["id"],
                    "app": app.lower(),
                    "nome": str(item.get("alias") or item.get("word_id") or "principal")[:40],
                    "estado": _estado_da_conta(item.get("status")),
                    "desde": str(item.get("created_at") or ""),
                }
            )
        return contas

    def _ler_cache_contas(self) -> dict[str, Any]:
        try:
            dados = json.loads(self.arquivo_contas.read_text())
        except (OSError, ValueError):
            return {}
        return dados if isinstance(dados, dict) else {}

    def _gravar_cache_contas(self, escopo: str, contas: list[dict[str, Any]]) -> None:
        agora = self.agora()
        with self._trava:
            self._cache_contas[escopo] = (agora, contas)
            dados = self._ler_cache_contas()
            dados[escopo] = {"em": agora, "contas": contas}
            self.arquivo_contas.parent.mkdir(parents=True, exist_ok=True)
            temporario = self.arquivo_contas.with_suffix(".next")
            temporario.write_text(json.dumps(dados, ensure_ascii=False))
            temporario.replace(self.arquivo_contas)

    def _invalidar_contas(self, escopo: str | None = None) -> None:
        with self._trava:
            if escopo is None:
                self._cache_contas.clear()
                self._aguardando_login.clear()
                self.arquivo_contas.unlink(missing_ok=True)
                return
            self._cache_contas.pop(escopo, None)
            dados = self._ler_cache_contas()
            if escopo in dados:
                dados.pop(escopo, None)
                self.arquivo_contas.parent.mkdir(parents=True, exist_ok=True)
                temporario = self.arquivo_contas.with_suffix(".next")
                temporario.write_text(json.dumps(dados, ensure_ascii=False))
                temporario.replace(self.arquivo_contas)

    def _contas_em_cache(self, escopo: str) -> tuple[float, list[dict[str, Any]]] | None:
        with self._trava:
            em_memoria = self._cache_contas.get(escopo)
            if em_memoria is not None:
                return em_memoria
        item = self._ler_cache_contas().get(escopo)
        if not isinstance(item, dict) or not isinstance(item.get("contas"), list):
            return None
        par = (float(item.get("em") or 0.0), item["contas"])
        with self._trava:
            self._cache_contas.setdefault(escopo, par)
        return par

    def _atualizar_contas_em_fundo(self, escopo: str) -> None:
        with self._trava:
            if escopo in self._revalidando_contas:
                return
            self._revalidando_contas.add(escopo)

        def rodar() -> None:
            try:
                if not self.configurado():
                    return
                contas = self.contas(escopo)
                apps_lista = sorted({c["app"] for c in contas})
                self._gravar_cache_contas(escopo, contas)
                self._registrar(apps_lista, sum(c["estado"] == "conectado" for c in contas), escopo)
            except AppsErro as erro:
                log.info("contas do Composio sem atualizar em segundo plano: %s", erro)
            finally:
                with self._trava:
                    self._revalidando_contas.discard(escopo)

        threading.Thread(target=rodar, name="apps-contas", daemon=True).start()

    def estado(self, escopo: str = PESSOAL, *, rapido: bool = False) -> dict[str, Any]:
        """O que a página Apps mostra de um escopo (e o Zé lê pelo `apps_listar`).
        Com `rapido=True`, devolve o último retrato em cache e revalida em segundo plano."""
        chave = self.chave()
        if not chave or not self._ler().get("sessao"):
            return {"configurado": False, "chave": "", "contas": [], "apps": {}, "nomes": {}}
        if rapido and self._aguardando_login.get(escopo, 0.0) <= self.agora():
            guardado = self._contas_em_cache(escopo)
            if guardado is not None:
                em, contas = guardado
                if not any(c.get("estado") == "aguardando" for c in contas):
                    if self.agora() - em > CACHE_CONTAS_S:
                        self._atualizar_contas_em_fundo(escopo)
                    apps = sorted({c["app"] for c in contas})
                    return {
                        "configurado": True,
                        "chave": chave[-4:],
                        "escopo": escopo,
                        "contas": contas,
                        "apps": {a: self.permissoes(a, escopo) for a in apps},
                        "nomes": self._nomes(apps),
                        "erro": "",
                    }
        erro, contas = "", []
        try:
            contas = self.contas(escopo)
        except AppsErro as falha:
            erro = str(falha)
        apps = sorted({c["app"] for c in contas})
        if not erro:
            self._gravar_cache_contas(escopo, contas)
            self._registrar(apps, sum(c["estado"] == "conectado" for c in contas), escopo)
            if not any(c["estado"] == "aguardando" for c in contas):
                self._aguardando_login.pop(escopo, None)
        return {
            "configurado": True,
            "chave": chave[-4:],
            "escopo": escopo,
            "contas": contas,
            "apps": {a: self.permissoes(a, escopo) for a in apps},
            "nomes": self._nomes(apps),
            "erro": erro,
        }

    def _registrar(self, apps: list[str], ativas: int, escopo: str) -> None:
        """Um app com conta entra nas permissões com o padrão (os ganchos decidem sem rede, pelo
        que está guardado), e o número de contas conectadas fica para o seletor e as sessões."""
        parte = self._parte(self._ler(), escopo)
        faltam = [a for a in apps if SLUG.fullmatch(a) and a not in parte.get("apps", {})]
        if not faltam and parte.get("contas") == ativas:
            return
        with self._trava:
            dados = self._ler()
            parte = self._parte_gravavel(dados, escopo)
            for app in faltam:
                parte.setdefault("apps", {}).setdefault(app, dict(PADRAO_PERMISSOES))
            parte["contas"] = ativas
            self._gravar(dados)

    def contagens(self) -> dict[str, int]:
        """As contas conectadas de cada escopo, da última vez que foram vistas (sem rede)."""
        dados = self._ler()
        saida = {PESSOAL: int(dados.get("contas") or 0)}
        for pasta, bloco in (dados.get("projetos") or {}).items():
            if isinstance(bloco, dict):
                saida[pasta] = int(bloco.get("contas") or 0)
        return saida

    def tem_apps(self, escopo: str) -> bool:
        """O projeto tem conta conectada: as sessões dele recebem os apps."""
        return self.configurado() and self.contagens().get(escopo, 0) > 0

    def _nomes(self, apps: list[str]) -> dict[str, str]:
        guardado = self._catalogo_guardado()
        por_slug = {i["slug"]: i["nome"] for i in guardado.get("apps", [])}
        return {a: por_slug.get(a, a.capitalize()) for a in apps}

    def conectar(
        self, app: str, nome: str, ler: str, agir: str, escopo: str = PESSOAL
    ) -> dict[str, str]:
        """O endereço de login do app, com o nome da conta. Uma conta vencida com o mesmo nome
        sai antes (é a reconexão); com o mesmo nome e conectada, recusa."""
        app, nome = app.strip().lower(), " ".join(nome.split())
        if not SLUG.fullmatch(app):
            raise AppsErro("App inválido.")
        if not NOME_CONTA.fullmatch(nome):
            raise AppsErro("Nome da conta inválido.")
        self.salvar_permissoes(app, ler, agir, escopo=escopo)
        cliente = self._cliente()
        for conta in self.contas(escopo):
            if conta["app"] != app or conta["nome"].casefold() != nome.casefold():
                continue
            if conta["estado"] == "conectado":
                raise AppsErro(f"Já existe uma conta {nome} neste app.")
            cliente.apagar_conta(conta["id"])
        resultado: dict[str, str] = self._com_sessao(lambda c, s: c.link(s, app, nome), escopo)
        self._invalidar_contas(escopo)
        self._aguardando_login[escopo] = self.agora() + JANELA_LOGIN_S
        return resultado

    def desconectar(self, conta: str, escopo: str = PESSOAL) -> None:
        """Revoga e apaga uma conta, só se for deste escopo."""
        if not any(c["id"] == conta for c in self.contas(escopo)):
            raise AppsErro("Conta não encontrada.")
        self._cliente().apagar_conta(conta)
        self._invalidar_contas(escopo)
        self._aguardando_login.pop(escopo, None)

    def remover_app(self, app: str, escopo: str = PESSOAL) -> None:
        """Todas as contas do app no escopo saem, e as permissões dele também."""
        cliente = self._cliente()
        for conta in self.contas(escopo):
            if conta["app"] == app:
                cliente.apagar_conta(conta["id"])
        with self._trava:
            dados = self._ler()
            self._parte(dados, escopo).get("apps", {}).pop(app, None)
            self._gravar(dados)
        self._invalidar_contas(escopo)
        self._aguardando_login.pop(escopo, None)

    # --- catálogo e logos ---

    def _catalogo_guardado(self) -> dict[str, Any]:
        try:
            dados = json.loads(self.arquivo_catalogo.read_text())
        except (OSError, ValueError):
            return {}
        return dados if isinstance(dados, dict) else {}

    def _atualizar_catalogo_em_fundo(self) -> None:
        with self._trava:
            if self._revalidando_catalogo:
                return
            self._revalidando_catalogo = True

        def rodar() -> None:
            try:
                if self.chave():
                    self._baixar_catalogo()
            except AppsErro as erro:
                log.info("catálogo do Composio sem atualizar em segundo plano: %s", erro)
            finally:
                with self._trava:
                    self._revalidando_catalogo = False

        threading.Thread(target=rodar, name="apps-catalogo", daemon=True).start()

    def catalogo(self, *, em_fundo: bool = False) -> dict[str, Any]:
        """Os apps que se conectam, mais usados primeiro, em forma curta para o painel:
        `[slug, nome, [índices dos filtros]]`. Guardado por um dia."""
        em_memoria = self._cache_catalogo
        if em_memoria is not None:
            em_cache, resposta = em_memoria
            velho_mem = self.agora() - em_cache > CATALOGO_VALE_S
            if not velho_mem:
                return resposta
            if em_fundo and resposta.get("apps") and self.chave():
                self._atualizar_catalogo_em_fundo()
                return resposta
        guardado = self._catalogo_guardado()
        velho = self.agora() - float(guardado.get("em", 0)) > CATALOGO_VALE_S
        if (velho or "apps" not in guardado) and self.chave():
            if em_fundo and guardado.get("apps"):
                self._atualizar_catalogo_em_fundo()
            else:
                try:
                    guardado = self._baixar_catalogo()
                except AppsErro as erro:
                    if not guardado.get("apps"):
                        raise
                    log.info("catálogo do Composio sem atualizar: %s", erro)
        apps = guardado.get("apps", [])
        compacto = [
            [a["slug"], a["nome"], [FILTROS.index(c) for c in a["categorias"] if c in FILTROS]]
            for a in apps
        ]
        categorias = {a["slug"]: (a["categorias"] or ["Outros"])[0] for a in apps}
        resposta = {"filtros": list(FILTROS), "apps": compacto, "categorias": categorias}
        if apps:
            self._cache_catalogo = (float(guardado.get("em", 0)), resposta)
        return resposta

    def _baixar_catalogo(self) -> dict[str, Any]:
        apps = []
        vistos: set[str] = set()
        for item in self._cliente().catalogo():
            slug = str(item.get("slug") or "").lower()
            if not SLUG.fullmatch(slug) or slug in vistos or item.get("no_auth") is True:
                continue
            vistos.add(slug)
            bruto = item.get("meta")
            meta: dict[str, Any] = bruto if isinstance(bruto, dict) else {}
            brutas = [
                c.get("name") if isinstance(c, dict) else c for c in meta.get("categories") or []
            ]
            categorias: list[str] = []
            for c in brutas:
                pt = CATEGORIAS.get(str(c or "").strip().lower())
                if pt and pt not in categorias:
                    categorias.append(pt)
            apps.append(
                {"slug": slug, "nome": str(item.get("name") or slug)[:60], "categorias": categorias}
            )
        guardado = {"em": self.agora(), "apps": apps}
        self.arquivo_catalogo.parent.mkdir(parents=True, exist_ok=True)
        temporario = self.arquivo_catalogo.with_suffix(".next")
        temporario.write_text(json.dumps(guardado, ensure_ascii=False))
        temporario.replace(self.arquivo_catalogo)
        self._cache_catalogo = None
        return guardado

    def logo(self, app: str) -> tuple[str, bytes]:
        """O logo do app, guardado aqui na primeira vez (o painel não busca nada de fora)."""
        if not SLUG.fullmatch(app):
            raise AppsErro("App inválido.")
        for tipo, sufixo in (
            ("image/svg+xml", "svg"),
            ("image/png", "png"),
            ("image/jpeg", "jpg"),
            ("image/webp", "webp"),
        ):
            guardado = self.pasta_logos / f"{app}.{sufixo}"
            if guardado.exists():
                return tipo, guardado.read_bytes()
        try:
            tipo, corpo = self.baixar(LOGOS + app)
        except (OSError, ValueError) as erro:
            log.info("logo de %s indisponível: %s", app, erro)
            return "image/svg+xml", _logo_reserva(app)
        if tipo not in TIPOS_DE_LOGO or len(corpo) > LOGO_MAXIMO or not corpo:
            return "image/svg+xml", _logo_reserva(app)
        sufixo = {
            "image/svg+xml": "svg",
            "image/png": "png",
            "image/jpeg": "jpg",
            "image/webp": "webp",
        }[tipo]
        self.pasta_logos.mkdir(parents=True, exist_ok=True)
        (self.pasta_logos / f"{app}.{sufixo}").write_bytes(corpo)
        return tipo, corpo

    # --- ferramentas (o cérebro e as sessões) ---

    @staticmethod
    def _app_da_ferramenta(slug: str, apps: list[str]) -> str | None:
        """O app conectado dono da ferramenta, pelo começo do nome (o mais longo ganha)."""
        donos = [a for a in apps if slug.startswith(a.upper().replace("-", "_") + "_")]
        return max(donos, key=len) if donos else None

    def ferramentas(
        self, app: str, busca: str = "", detalhes: bool = False, escopo: str = PESSOAL
    ) -> list[dict[str, Any]]:
        """As ferramentas de um app: o nome, o que faz, o grupo e a permissão que vale."""
        app = app.strip().lower()
        if not SLUG.fullmatch(app):
            raise AppsErro("App inválido.")
        itens = self._cliente().ferramentas(app, busca.strip()[:100])
        permissoes = self.permissoes(app, escopo)
        saida = []
        for item in itens:
            slug = str(item.get("slug") or "")
            if not FERRAMENTA.fullmatch(slug):
                continue
            marcas = [str(t) for t in item.get("tags") or []]
            self._marcas[slug] = marcas
            tipo = tipo_da_ferramenta(slug, app, marcas)
            linha = {
                "ferramenta": slug,
                "nome": str(item.get("name") or slug)[:80],
                "descricao": str(item.get("description") or "")[:300],
                "tipo": tipo,
                "permissao": permissoes["ferramentas"].get(slug, permissoes[tipo]),
            }
            if detalhes:
                linha["parametros"] = _parametros(item.get("input_parameters"))
            saida.append(linha)
        return saida

    def decisao(self, slug: str, escopo: str = PESSOAL) -> tuple[str | None, str, str]:
        """(app, grupo, permissão) de uma ferramenta, sem rede: para os ganchos da aprovação.
        O app sai das permissões guardadas do escopo, pelo prefixo do nome."""
        conhecidos = list(self._parte(self._ler(), escopo).get("apps", {}))
        app = self._app_da_ferramenta(slug, conhecidos)
        if app is None:
            return None, "agir", "pergunta"
        tipo = tipo_da_ferramenta(slug, app, self._marcas.get(slug))
        permissoes = self.permissoes(app, escopo)
        return app, tipo, permissoes["ferramentas"].get(slug, permissoes[tipo])

    def executar(
        self, slug: str, argumentos: dict[str, Any], conta: str = "", escopo: str = PESSOAL
    ) -> str:
        """Roda uma ferramenta de um app conectado no escopo, com a permissão conferida aqui."""
        if not self.configurado():
            raise AppsErro("Apps não configurados.")
        if not FERRAMENTA.fullmatch(slug):
            raise AppsErro("Ferramenta inválida.")
        contas = [c for c in self.contas(escopo) if c["estado"] == "conectado"]
        app = self._app_da_ferramenta(slug, sorted({c["app"] for c in contas}))
        if app is None:
            raise AppsErro("Esta ferramenta é de um app não conectado.")
        if slug not in self._marcas:
            achada = self._cliente().ferramenta(slug)
            if achada is None:
                raise AppsErro("Ferramenta não encontrada.")
            self._marcas[slug] = [str(t) for t in achada.get("tags") or []]
        tipo = tipo_da_ferramenta(slug, app, self._marcas[slug])
        permissoes = self.permissoes(app, escopo)
        permissao = permissoes["ferramentas"].get(slug, permissoes[tipo])
        liberada = self._liberadas.pop((escopo, slug), None)
        if permissao == "bloqueada":
            raise AppsErro("Bloqueada nas permissões do app.")
        if liberada is not None and liberada != tipo and permissao != "livre":
            raise AppsErro("Esta ferramenta altera dados: chame de novo para pedir a aprovação.")
        escolhida = self._conta(app, contas, conta)
        dados = self._com_sessao(lambda c, s: c.executar(s, slug, argumentos, escolhida), escopo)
        texto = json.dumps(dados, ensure_ascii=False, default=str)
        return texto if len(texto) <= RESULTADO_MAXIMO else texto[:RESULTADO_MAXIMO] + " …(cortado)"

    @staticmethod
    def _conta(app: str, contas: list[dict[str, Any]], pedida: str) -> str:
        do_app = [c for c in contas if c["app"] == app]
        pedida = pedida.strip()
        if pedida:
            for c in do_app:
                if pedida in (c["id"], c["nome"]) or c["nome"].casefold() == pedida.casefold():
                    return str(c["id"])
            nomes = ", ".join(c["nome"] for c in do_app)
            raise AppsErro(f"Conta {pedida} não encontrada. Contas: {nomes}.")
        if len(do_app) == 1:
            return str(do_app[0]["id"])
        nomes = ", ".join(c["nome"] for c in do_app)
        raise AppsErro(f"Diga qual conta: {nomes}.")

    def _frase(self, slug: str, conta: str, app: str | None) -> str:
        titulo = self._nomes([app])[app] if app else "um app"
        acao = slug.removeprefix((app or "").upper() + "_").replace("_", " ").lower()
        return f"usar o {titulo}{f', conta {conta}' if conta else ''}: {acao}"

    # --- as sessões de código de um projeto (ADR 0149) ---

    def decidir_na_sessao(self, entrada: dict[str, Any], escopo: str) -> tuple[str, str] | None:
        """O gancho de permissão da sessão: ("aprovado", "") quando é livre, ("negado", motivo)
        quando é bloqueada ou de app que o projeto não tem; None pergunta a quem usa."""
        slug = str(entrada.get("ferramenta", ""))
        app, tipo, permissao = self.decisao(slug, escopo)
        if app is None:
            return "negado", "Esta ferramenta é de um app que o projeto não tem."
        if permissao == "bloqueada":
            return "negado", "Bloqueada nas permissões do app (página Apps)."
        if permissao == "livre":
            self._liberadas[(escopo, slug)] = tipo
            return "aprovado", ""
        return None

    def frase_na_sessao(self, entrada: dict[str, Any], escopo: str) -> str:
        slug = str(entrada.get("ferramenta", ""))
        return self._frase(
            slug, str(entrada.get("conta") or "").strip(), self.decisao(slug, escopo)[0]
        )

    # --- ganchos da aprovação na conversa (o Pessoal; sem rede: rodam no laço do cérebro) ---

    def prechecar(self, nome: str, entrada: dict[str, Any]) -> str | None:
        if nome != EXECUTAR:
            return None
        if not self.configurado():
            return "Os apps não estão configurados. Quem usa configura em Apps."
        slug = str(entrada.get("ferramenta", ""))
        app, tipo, permissao = self.decisao(slug)
        if app is None:
            return f"{slug} não é de um app conectado. Veja em apps_listar."
        if permissao == "bloqueada":
            grupo = "Ler" if tipo == "ler" else "Agir"
            return f"{grupo} está bloqueado para {app}. Quem usa muda em Apps."
        return None

    def autoaprovar(self, nome: str, entrada: dict[str, Any]) -> bool:
        """Liberada sem pergunta quando a permissão do grupo (ou da ferramenta) é livre."""
        if nome != EXECUTAR:
            return False
        slug = str(entrada.get("ferramenta", ""))
        app, tipo, permissao = self.decisao(slug)
        if app is None or permissao != "livre":
            return False
        self._liberadas[(PESSOAL, slug)] = tipo
        return True

    def autoaprovar_leitura(self, nome: str, entrada: dict[str, Any]) -> bool:
        """Num turno de fora (o Zé leu um e-mail, uma página), só ler continua sem pergunta."""
        if nome != EXECUTAR:
            return False
        app, tipo, _ = self.decisao(str(entrada.get("ferramenta", "")))
        return app is not None and tipo == "ler" and self.autoaprovar(nome, entrada)

    def descrever(self, nome: str, entrada: dict[str, Any]) -> str | None:
        """A frase da aprovação: o app, a conta e a ferramenta."""
        if nome != EXECUTAR:
            return None
        slug = str(entrada.get("ferramenta", ""))
        conta = str(entrada.get("conta") or "").strip()
        return f"Vou {self._frase(slug, conta, self.decisao(slug)[0])}."


PADRAO = Apps()
