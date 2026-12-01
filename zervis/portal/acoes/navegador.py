"""O navegador do Zé ao lado da conversa (ADR 0143): o estado, os botões e a tela ao vivo."""

from collections.abc import Iterator
from typing import Any

from zervis import camera_ao_vivo
from zervis import navegador as navegador_ze
from zervis.navegador import controle, instalacao, tela
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido


class AcoesNavegador(Pagina):
    dependencias = ("ponte",)

    def navegador(self) -> dict[str, Any]:
        return navegador_ze.estado()

    def _com_aviso(self, aviso: str) -> dict[str, Any]:
        return {**navegador_ze.estado(), "aviso": aviso}

    def pausar_navegador(self, _dados: dict[str, Any]) -> dict[str, Any]:
        navegador_ze.CONTROLE.pausar()
        return self._com_aviso("Pausado.")

    def continuar_navegador(self, _dados: dict[str, Any]) -> dict[str, Any]:
        navegador_ze.CONTROLE.continuar()
        return self._com_aviso("Continuando.")

    def assumir_navegador(self, _dados: dict[str, Any]) -> dict[str, Any]:
        navegador_ze.CONTROLE.assumir()
        tela.quem("voce")  # o cursor na página passa a dizer "Você"
        return self._com_aviso("Navegador com você.")

    def devolver_navegador(self, _dados: dict[str, Any]) -> dict[str, Any]:
        navegador_ze.CONTROLE.continuar()
        tela.quem("ze")
        return self._com_aviso("Navegador com o Zé.")

    def fechar_navegador(self, _dados: dict[str, Any]) -> dict[str, Any]:
        """Fecha o Chromium do Zé; a próxima tarefa abre de novo, com os logins guardados."""
        navegador_ze.CONTROLE.continuar()
        tela.fechar()
        return self._com_aviso("Navegador fechado.")

    def parar_navegador(self, _dados: dict[str, Any]) -> dict[str, Any]:
        """Para a tarefa: as ferramentas do navegador são recusadas até o próximo pedido, e o
        turno em andamento é interrompido (como "Zé, para")."""
        navegador_ze.CONTROLE.parar()
        self.n.ponte.interromper()
        return self._com_aviso("Parado.")

    def entrada_navegador(self, dados: dict[str, Any]) -> dict[str, Any]:
        """Um gesto de quem assumiu (clique, rolagem, texto, tecla, voltar, endereço)."""
        if navegador_ze.CONTROLE.modo != controle.VOCE:
            raise PedidoInvalido("Clique em Assumir para usar o navegador.")
        try:
            tela.entrada(dados)
        except tela.TelaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {"ok": True}

    def tela_do_navegador(self, _consulta: dict[str, str]) -> tuple[str, Iterator[bytes]]:
        """A tela ao vivo, num `<img>`: um JPEG a cada mudança da página."""
        if falta := instalacao.falta():
            raise PedidoInvalido(falta)
        return camera_ao_vivo.TIPO, (camera_ao_vivo.parte(jpeg) for jpeg in tela.quadros())
