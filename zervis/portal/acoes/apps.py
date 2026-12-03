"""Ações da página Apps (ADR 0148): a chave do Composio, as contas, as permissões e o catálogo."""

from collections.abc import Callable, Iterator
from typing import Any, TypeVar

from zervis import apps
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido

T = TypeVar("T")


def _texto(dados: dict[str, Any], campo: str) -> str:
    return str(dados.get(campo, "")).strip()


class AcoesApps(Pagina):
    dependencias = ()

    @staticmethod
    def _apps(fazer: Callable[[], T]) -> T:
        try:
            return fazer()
        except apps.AppsErro as erro:
            raise PedidoInvalido(str(erro)) from None

    def apps(self) -> dict[str, Any]:
        return apps.PADRAO.estado()

    def catalogo_apps(self) -> dict[str, Any]:
        return self._apps(apps.PADRAO.catalogo)

    def chave_apps(self, dados: dict[str, Any]) -> dict[str, Any]:
        self._apps(lambda: apps.PADRAO.salvar_chave(_texto(dados, "chave")))
        return {**apps.PADRAO.estado(), "aviso": "Chave salva."}

    def remover_chave_apps(self, _dados: dict[str, Any]) -> dict[str, Any]:
        apps.PADRAO.remover_chave()
        return apps.PADRAO.estado()

    def conectar_app(self, dados: dict[str, Any]) -> dict[str, str]:
        """O endereço de login do app; a página acompanha a conta até ficar conectada."""
        return self._apps(
            lambda: apps.PADRAO.conectar(
                _texto(dados, "app"),
                _texto(dados, "nome"),
                _texto(dados, "ler") or "livre",
                _texto(dados, "agir") or "pergunta",
            )
        )

    def desconectar_app(self, dados: dict[str, Any]) -> dict[str, Any]:
        self._apps(lambda: apps.PADRAO.desconectar(_texto(dados, "conta")))
        return apps.PADRAO.estado()

    def remover_app(self, dados: dict[str, Any]) -> dict[str, Any]:
        self._apps(lambda: apps.PADRAO.remover_app(_texto(dados, "app")))
        return apps.PADRAO.estado()

    def permissoes_app(self, dados: dict[str, Any]) -> dict[str, Any]:
        ferramentas = dados.get("ferramentas")
        self._apps(
            lambda: apps.PADRAO.salvar_permissoes(
                _texto(dados, "app"),
                _texto(dados, "ler"),
                _texto(dados, "agir"),
                {str(k): str(v) for k, v in ferramentas.items()}
                if isinstance(ferramentas, dict)
                else None,
            )
        )
        return apps.PADRAO.estado()

    def ferramentas_app(self, dados: dict[str, Any]) -> dict[str, Any]:
        lista = self._apps(lambda: apps.PADRAO.ferramentas(_texto(dados, "app")))
        return {"ferramentas": lista}

    def logo_app(self, consulta: dict[str, str]) -> tuple[str, Iterator[bytes], str]:
        """O logo guardado pelo Zé: o painel não busca imagem de fora (CSP)."""
        tipo, corpo = self._apps(lambda: apps.PADRAO.logo(consulta.get("app", "")))
        return tipo, iter([corpo]), apps.REGRA_LOGO
