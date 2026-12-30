"""Interface compatível do serviço de oficina."""

from pathlib import Path
from typing import Any

from zervis import ambiente, conteiner
from zervis.nucleo.apoio import DADOS
from zervis.nucleo.servicos.interface import InterfaceServico, servico
from zervis.nucleo.servicos.oficina import ServicoOficina
from zervis.oficina.permissoes import Pedido
from zervis.oficina.sessoes import Sessao, Sessoes
from zervis.oficina.supervisor import Oficina, caminho_padrao
from zervis.oficina.tarefas import Tarefas


class InterfaceOficina(InterfaceServico):
    sessoes: Sessoes
    tarefas: Tarefas

    def _montar_sessoes(self, cfg: Any) -> None:
        """As sessões de código e, sobre elas, as tarefas conferidas: o plano do Zé, executado e
        conferido sem ele (ADR 0150)."""
        n: Any = self
        projetos = conteiner.pasta_projetos(cfg.caminho("oficina", "raiz_projetos"))
        isolado_por_volume = conteiner.em_conteiner() or bool(ambiente.ler("PROJETOS").strip())
        raizes = (projetos,) if isolado_por_volume else (Path.home(),)
        self.sessoes = Sessoes(
            DADOS / "sessoes",
            raizes,
            n._sessao_terminou,
            projetos_novos=projetos,
            skills=n.skills,
            # Os terminais num serviço à parte: reiniciar o Zé não derruba as sessões (ADR 0068).
            oficina=Oficina(caminho_padrao()),
            protegida_padrao=True,  # o agente só vê o projeto, salvo escolha (ADR 0074)
        )
        self.sessoes.ao_avisar = n._sessao_pede
        self.tarefas = Tarefas(self.sessoes, DADOS / "tarefas")

    def _contexto_da_manutencao(self) -> str:
        return servico(self, ServicoOficina)._contexto_da_manutencao()

    @staticmethod
    def _descrever_manutencao(nome: str, entrada: dict[str, Any]) -> str | None:
        return ServicoOficina._descrever_manutencao(nome, entrada)

    def diagnosticar(self, registro: list[str]) -> tuple[str, str]:
        return servico(self, ServicoOficina).diagnosticar(registro)

    def recomecar_diagnostico(self) -> str:
        return servico(self, ServicoOficina).recomecar_diagnostico()

    def _outras_trabalhando(self) -> list[str]:
        return servico(self, ServicoOficina)._outras_trabalhando()

    def mudar_manutencao(self, ligar: bool) -> str:
        return servico(self, ServicoOficina).mudar_manutencao(ligar)

    def _aplicar_quando_livre(self) -> None:
        servico(self, ServicoOficina)._aplicar_quando_livre()

    def aplicar_melhorias(self, revisado: bool = False) -> str:
        return servico(self, ServicoOficina).aplicar_melhorias(revisado)

    def _rodada_de_melhoria(self) -> str:
        return servico(self, ServicoOficina)._rodada_de_melhoria()

    def _manutencao_chegou(self, agora: float) -> None:
        servico(self, ServicoOficina)._manutencao_chegou(agora)

    def _vigiar_tarefas(self, agora: float) -> None:
        servico(self, ServicoOficina)._vigiar_tarefas(agora)

    def _sessao_terminou(self, sessao: Sessao, resumo: str) -> None:
        servico(self, ServicoOficina)._sessao_terminou(sessao, resumo)

    def _sessao_pede(self, sessao: Sessao, mensagem: str) -> None:
        servico(self, ServicoOficina)._sessao_pede(sessao, mensagem)

    def _permissao_pedida(self, pedido: Pedido) -> None:
        servico(self, ServicoOficina)._permissao_pedida(pedido)

    def _responder_permissao(self, aprovar: bool, tudo: bool = False) -> str:
        return servico(self, ServicoOficina)._responder_permissao(aprovar, tudo)

    def _responder_escolha(self, texto: str) -> str:
        return servico(self, ServicoOficina)._responder_escolha(texto)

    def _permissao_decidida(self, pedido: Pedido) -> None:
        servico(self, ServicoOficina)._permissao_decidida(pedido)

    def _avisar_interrompidas(self) -> None:
        servico(self, ServicoOficina)._avisar_interrompidas()
