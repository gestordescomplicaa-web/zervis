"""Ações do painel para a caixa Controle do PC (Modo Skydive)."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from zervis import atividade
from zervis.cerebro import skydive_config
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido
from zervis.sistema import desktop
from zervis.sistema.desktop import ControladorDesktop, DesktopErro
from zervis.sistema.desktop_drivers import DriverErro


class AcoesDesktop(Pagina):
    dependencias = ()

    def _pc(self) -> ControladorDesktop:
        return desktop.PADRAO

    def _skydive_resumo(self) -> dict[str, Any]:
        nucleo = getattr(self, "n", None)
        prov = str(getattr(nucleo, "provedor", "") or "")
        cerebro = getattr(nucleo, "cerebro", None)
        mod = str(getattr(cerebro, "modelo_usado", None) or getattr(cerebro, "modelo", "") or "")
        return skydive_config.resumo_painel(cerebro_principal=prov, modelo_principal=mod)

    def pc_dados(self) -> dict[str, Any]:
        ctrl = self._pc()
        estado = ctrl.estado()
        try:
            janelas = ctrl.janelas()
            erro_janelas = ""
        except (DesktopErro, DriverErro) as erro:
            janelas = []
            erro_janelas = str(erro)
        return {
            **estado,
            "skydive": self._skydive_resumo(),
            "janelas": janelas,
            "erro_janelas": erro_janelas,
            "historico": list(reversed(ctrl.historico[-12:])),
        }

    def pc_cerebro(self, dados: dict[str, Any]) -> dict[str, Any]:
        modo_raw = str(dados.get("modo") or "").strip()
        try:
            modo = skydive_config.gravar_modo(modo_raw)
        except ValueError as erro:
            raise PedidoInvalido(str(erro)) from None
        info = skydive_config.MODOS_POR_ID[modo]
        atividade.PADRAO.registrar(
            "execucao",
            f"Cérebro do Skydive alterado para {info.titulo}",
            origem="desktop",
        )
        return {
            **self.pc_dados(),
            "aviso": f"Cérebro do Skydive agora é: {info.titulo}. Vale já no próximo comando.",
        }

    def pc_iniciar(self, dados: dict[str, Any]) -> dict[str, Any]:
        ctrl = self._pc()
        try:
            duracao = int(dados.get("duracao_s") or desktop.TTL_PADRAO_S)
        except (TypeError, ValueError):
            duracao = desktop.TTL_PADRAO_S
        apps_raw = dados.get("apps_permitidos")
        if isinstance(apps_raw, str):
            apps = [a.strip() for a in apps_raw.split(",") if a.strip()]
        elif isinstance(apps_raw, list):
            apps = [str(a).strip() for a in apps_raw if str(a).strip()]
        else:
            apps = []
        try:
            ctrl.iniciar_controle(
                duracao,
                apps=apps or None,
                motivo="ativado na caixa Controle do PC",
            )
        except (DesktopErro, DriverErro) as erro:
            raise PedidoInvalido(str(erro)) from None
        mins = max(1, round(ctrl.permissao.segundos_restantes() / 60))
        atividade.PADRAO.registrar(
            "execucao",
            f"Controle do PC ativado pelo painel ({mins} min)",
            origem="desktop",
        )
        return {
            **self.pc_dados(),
            "aviso": f"Controle do PC ativo por {mins} min. Pode falar seus comandos ao Zé.",
        }

    def pc_parar(self, dados: dict[str, Any]) -> dict[str, Any]:
        ctrl = self._pc()
        ctrl.parar_controle("parado na caixa Controle do PC")
        atividade.PADRAO.registrar(
            "execucao",
            "Controle do PC interrompido pelo painel",
            origem="desktop",
        )
        return {**self.pc_dados(), "aviso": "Controle do PC desativado."}

    def pc_focar(self, dados: dict[str, Any]) -> dict[str, Any]:
        ctrl = self._pc()
        alvo = str(dados.get("alvo") or "").strip()
        if not alvo:
            raise PedidoInvalido("Escolha a janela para focar.")
        try:
            janelas = ctrl.driver.listar_janelas()
            from zervis.sistema.desktop_drivers import _achar_janela

            escolhida = _achar_janela(janelas, alvo)
            if desktop.APPS_SENSIVEIS.search(escolhida.app) or desktop.TITULOS_SENSIVEIS.search(
                escolhida.titulo
            ):
                raise PedidoInvalido("Janela sensível protegida pelo Zérvis.")
            ctrl.driver.focar_janela(escolhida.id or alvo)
        except (DesktopErro, DriverErro) as erro:
            raise PedidoInvalido(str(erro)) from None
        return {**self.pc_dados(), "aviso": f"Janela em foco: {escolhida.app}."}

    def pc_capturar(self, dados: dict[str, Any]) -> dict[str, Any]:
        ctrl = self._pc()
        try:
            res = ctrl.tela("painel")
            caminho = Path(str(res.get("print") or ""))
            imagem = ""
            if caminho.is_file():
                imagem = "data:image/png;base64," + base64.b64encode(caminho.read_bytes()).decode(
                    "ascii"
                )
        except (DesktopErro, DriverErro, OSError) as erro:
            raise PedidoInvalido(str(erro)) from None
        return {**self.pc_dados(), "imagem": imagem, "aviso": "Tela capturada."}
