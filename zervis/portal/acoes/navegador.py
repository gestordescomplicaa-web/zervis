"""O navegador do Zé ao lado da conversa (ADR 0143): o estado, os botões e a tela ao vivo; e os
roteiros (ADR 0145): gravar, o roteiro proposto no chat, o "Funcionou?" (ADR 0147) e a lista em
Skills."""

from collections.abc import Iterator
from typing import Any

from zervis import camera_ao_vivo
from zervis import navegador as navegador_ze
from zervis.navegador import cofre, controle, instalacao, lote, roteiros, tela
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido


class AcoesNavegador(Pagina):
    dependencias = ("ponte", "skills")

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
            tela.entrada(dados, navegador_ze.CONTROLE.gravacao)
        except tela.TelaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {"ok": True}

    # --- Roteiros (ADR 0145) -------------------------------------------------------------

    def gravar_navegador(self, _dados: dict[str, Any]) -> dict[str, Any]:
        """Gravar: quem usa assume a página aberta e cada gesto vira passo de um roteiro."""
        if motivo := navegador_ze.gravar():
            raise PedidoInvalido(motivo)
        return self._com_aviso("Gravando.")

    def concluir_gravacao(self, _dados: dict[str, Any]) -> dict[str, Any]:
        passos = navegador_ze.concluir()
        if passos is None:
            raise PedidoInvalido("Nenhuma gravação em andamento.")
        return self._com_aviso("Montando o roteiro." if passos else "Nenhum passo gravado.")

    def cancelar_gravacao(self, _dados: dict[str, Any]) -> dict[str, Any]:
        if navegador_ze.concluir(descartar=True) is None:
            raise PedidoInvalido("Nenhuma gravação em andamento.")
        return self._com_aviso("Gravação descartada.")

    def roteiros(self) -> list[dict[str, Any]]:
        return roteiros.listar(self.n.skills)

    def salvar_roteiro(self, dados: dict[str, Any]) -> dict[str, Any]:
        """Salvar o roteiro proposto (com o que quem usa editou no cartão) como skill."""
        id_ = str(dados.get("id", ""))
        mudancas: dict[str, Any] = {
            k: dados[k] for k in ("titulo", "quando", "pronto") if k in dados
        }
        try:
            nome = roteiros.salvar(self.n.skills, id_, mudancas)
        except roteiros.RoteiroErro as erro:
            raise PedidoInvalido(str(erro)) from None
        cartao = roteiros.cartao(id_)
        aviso = "Correção salva." if (cartao or {}).get("tipo") == "correcao" else "Roteiro salvo."
        return {"nome": nome, "roteiro": cartao, "aviso": aviso}

    def retorno_navegador(self, dados: dict[str, Any]) -> dict[str, Any]:
        """O "Funcionou?" no chat (ADR 0147): Sim, Em parte ou Não; os dois últimos voltam com o
        campo, e a segunda chamada traz a `observacao` ou `pular`."""
        observacao = dados.get("observacao")
        try:
            cartao = navegador_ze.responder(
                str(dados.get("tarefa", "")),
                str(dados.get("resultado", "")),
                str(observacao) if observacao is not None else None,
                bool(dados.get("pular")),
            )
        except roteiros.RoteiroErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {"retorno": cartao}

    def _rodada(self) -> Any:
        if navegador_ze.RODADA is None:
            raise PedidoInvalido("Os lotes não estão ligados.")
        return navegador_ze.RODADA

    def rodar_lote(self, dados: dict[str, Any]) -> dict[str, Any]:
        """O botão do cartão ("Emitir 12 notas"): o sim de quem usa para o lote inteiro."""
        id_ = str(dados.get("id", ""))
        try:
            self._rodada().comecar(id_)
        except lote.LoteErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {"lote": lote.cartao(id_), "aviso": "Começando."}

    def refazer_lote(self, dados: dict[str, Any]) -> dict[str, Any]:
        id_ = str(dados.get("id", ""))
        linhas = [int(n) for n in dados.get("linhas") or [] if str(n).isdigit()]
        if not linhas:
            raise PedidoInvalido("Diga quais linhas refazer.")
        try:
            self._rodada().comecar(id_, linhas)
        except lote.LoteErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {"lote": lote.cartao(id_), "aviso": "Refazendo."}

    def cancelar_lote(self, dados: dict[str, Any]) -> dict[str, Any]:
        id_ = str(dados.get("id", ""))
        try:
            lote.cancelar(id_)
        except lote.LoteErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {"lote": lote.cartao(id_), "aviso": "Lote cancelado."}

    def descartar_roteiro(self, dados: dict[str, Any]) -> dict[str, Any]:
        id_ = str(dados.get("id", ""))
        try:
            roteiros.descartar(id_)
        except roteiros.RoteiroErro as erro:
            raise PedidoInvalido(str(erro)) from None
        cartao = roteiros.cartao(id_)
        mantido = (cartao or {}).get("tipo") == "correcao"
        return {
            "roteiro": cartao,
            "aviso": "Roteiro mantido." if mantido else "Roteiro descartado.",
        }

    def cofre(self) -> list[dict[str, Any]]:
        return cofre.PADRAO.listar_seguro()

    def salvar_cofre(self, dados: dict[str, Any]) -> dict[str, Any]:
        campos_brutos = dados.get("campos")
        campos = (
            {str(k): str(v) for k, v in campos_brutos.items()}
            if isinstance(campos_brutos, dict)
            else {}
        )
        try:
            salvo = cofre.PADRAO.salvar(
                str(dados.get("chave", "")),
                str(dados.get("rotulo", "")),
                dados.get("dominios") or "",
                campos,
            )
        except cofre.CofreErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {"entrada": salvo, "aviso": "Salvo no cofre."}

    def remover_cofre(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            cofre.PADRAO.remover(str(dados.get("chave", "")))
        except cofre.CofreErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {"aviso": "Removido do cofre."}

    def tela_do_navegador(self, _consulta: dict[str, str]) -> tuple[str, Iterator[bytes]]:
        """A tela ao vivo, num `<img>`: um JPEG a cada mudança da página."""
        if falta := instalacao.falta():
            raise PedidoInvalido(falta)
        return camera_ao_vivo.TIPO, (camera_ao_vivo.parte(jpeg) for jpeg in tela.quadros())
