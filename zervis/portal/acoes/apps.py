"""Ações da página Apps (ADR 0148 e 0149): a chave do Composio, as contas, as permissões e o
catálogo, no Pessoal ou num projeto (as pastas das sessões e das empresas)."""

import contextlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, TypeVar

from zervis import apps, empresas
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido

T = TypeVar("T")


def _texto(dados: dict[str, Any], campo: str) -> str:
    return str(dados.get(campo, "")).strip()


class AcoesApps(Pagina):
    dependencias = ("sessoes",)

    @staticmethod
    def _apps(fazer: Callable[[], T]) -> T:
        try:
            return fazer()
        except apps.AppsErro as erro:
            raise PedidoInvalido(str(erro)) from None

    def _projetos(self) -> list[dict[str, Any]]:
        """Os projetos que podem ter apps: as pastas das sessões e as das empresas."""
        pastas: dict[str, str] = {}
        with contextlib.suppress(Exception):  # sem o serviço das sessões, só as empresas
            for s in self.n.sessoes.listar():
                pastas.setdefault(str(s.pasta), "")
        for e in empresas.PADRAO.listar():
            if e.pasta:
                pastas[str(Path(e.pasta).expanduser().resolve())] = e.nome
            else:
                proprio = (empresas.PADRAO.pasta / e.id / "recursos").resolve()
                if proprio.is_dir():
                    pastas[str(proprio)] = e.nome
        contagens = apps.PADRAO.contagens()
        casa = str(Path.home())
        lista = [
            {
                "pasta": pasta,
                "nome": empresa or Path(pasta).name,
                "empresa": empresa,
                "mostrar": pasta.replace(casa, "~", 1),
                "contas": contagens.get(pasta, 0),
            }
            for pasta, empresa in pastas.items()
        ]
        return sorted(lista, key=lambda p: (not p["contas"], p["nome"].casefold()))

    def _escopo(self, dados: dict[str, Any]) -> str:
        """O projeto pedido, só se for um dos conhecidos; vazio é o Pessoal."""
        pasta = _texto(dados, "projeto")
        if pasta and pasta not in {p["pasta"] for p in self._projetos()}:
            raise PedidoInvalido("Projeto desconhecido.")
        return pasta

    def _estado(self, escopo: str = "", *, rapido: bool = False) -> dict[str, Any]:
        estado = apps.PADRAO.estado(escopo, rapido=rapido)  # antes das contagens: ele as atualiza
        return {
            **estado,
            "projetos": self._projetos(),
            "pessoais": apps.PADRAO.contagens().get("", 0),
        }

    def apps(self) -> dict[str, Any]:
        return self._estado(rapido=True)

    def projeto_apps(self, dados: dict[str, Any]) -> dict[str, Any]:
        """O estado de um escopo (o Pessoal ou um projeto), para o seletor da página."""
        return self._estado(self._escopo(dados), rapido=True)

    def catalogo_apps(self) -> dict[str, Any]:
        return self._apps(lambda: apps.PADRAO.catalogo(em_fundo=True))

    def chave_apps(self, dados: dict[str, Any]) -> dict[str, Any]:
        self._apps(lambda: apps.PADRAO.salvar_chave(_texto(dados, "chave")))
        return {**self._estado(), "aviso": "Chave salva."}

    def remover_chave_apps(self, _dados: dict[str, Any]) -> dict[str, Any]:
        apps.PADRAO.remover_chave()
        return self._estado()

    def conectar_app(self, dados: dict[str, Any]) -> dict[str, str]:
        """O endereço de login do app; a página acompanha a conta até ficar conectada."""
        escopo = self._escopo(dados)
        return self._apps(
            lambda: apps.PADRAO.conectar(
                _texto(dados, "app"),
                _texto(dados, "nome"),
                _texto(dados, "ler") or "livre",
                _texto(dados, "agir") or "pergunta",
                escopo,
            )
        )

    def desconectar_app(self, dados: dict[str, Any]) -> dict[str, Any]:
        escopo = self._escopo(dados)
        self._apps(lambda: apps.PADRAO.desconectar(_texto(dados, "conta"), escopo))
        return self._estado(escopo)

    def remover_app(self, dados: dict[str, Any]) -> dict[str, Any]:
        escopo = self._escopo(dados)
        self._apps(lambda: apps.PADRAO.remover_app(_texto(dados, "app"), escopo))
        return self._estado(escopo)

    def permissoes_app(self, dados: dict[str, Any]) -> dict[str, Any]:
        escopo = self._escopo(dados)
        ferramentas = dados.get("ferramentas")
        self._apps(
            lambda: apps.PADRAO.salvar_permissoes(
                _texto(dados, "app"),
                _texto(dados, "ler"),
                _texto(dados, "agir"),
                {str(k): str(v) for k, v in ferramentas.items()}
                if isinstance(ferramentas, dict)
                else None,
                escopo,
            )
        )
        return self._estado(escopo)

    def ferramentas_app(self, dados: dict[str, Any]) -> dict[str, Any]:
        escopo = self._escopo(dados)
        lista = self._apps(lambda: apps.PADRAO.ferramentas(_texto(dados, "app"), escopo=escopo))
        return {"ferramentas": lista}

    def logo_app(self, consulta: dict[str, str]) -> tuple[str, Iterator[bytes], str, str]:
        """O logo guardado pelo Zé: o painel não busca imagem de fora (CSP)."""
        tipo, corpo = self._apps(lambda: apps.PADRAO.logo(consulta.get("app", "")))
        return tipo, iter([corpo]), apps.REGRA_LOGO, "private, max-age=86400"
