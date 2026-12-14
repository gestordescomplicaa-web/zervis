"""Ações da página cerebro."""

import asyncio
import contextlib
import logging
from typing import Any

from zervis.cerebro import (
    api_brain,
    catalogo,
    contas,
    despacho,
    local,
    modelos,
    rapido,
)
from zervis.cerebro import roteamento as rot_mod
from zervis.portal.acoes.apoio import (
    AGENTES,
    AGENTES_SESSOES,
    MOTORES,
    catalogo_provedor,
)
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido

log = logging.getLogger(__name__)


class AcoesCerebro(Pagina):
    dependencias = (
        "_chave_do_omniroute",
        "aplicar_acesso",
        "aplicar_via_rapida",
        "cerebro",
        "cfg",
        "configurar_omniroute",
        "modelos_do_omniroute",
        "mudar_modelo_do_cerebro",
        "persona_rapida",
        "provedor",
        "sessoes",
        "trocar_cerebro",
    )

    def _via(self) -> dict[str, Any]:
        return rapido.efetiva(self.n.cfg["via_rapida"])

    def cerebro(self) -> dict[str, Any]:
        via = self.painel._via()
        return {
            "via": {k: via[k] for k in rapido.AJUSTAVEIS},
            "ativa": isinstance(self.n.cerebro, rapido.Roteado),
            "motores": MOTORES,
            # Os motores com lista de modelos (com a versão), como no cérebro; os outros têm
            # modelos demais para listar e ficam com o campo livre.
            "listas": {
                motor: [{"id": m["id"], "nome": m["nome"]} for m in lista]
                for motor, lista in (
                    ("plano", modelos.do_cerebro("claude", aguardar=False)),
                    ("codex", modelos.do_cerebro("codex", aguardar=False)),
                    ("antigravity", modelos.do_cerebro("antigravity", aguardar=False)),
                    ("opencode", modelos.do_cerebro("opencode", aguardar=False)),
                    ("gemini", api_brain.modelos_padrao("gemini_api")),
                    ("anthropic", modelos.CLAUDE),
                    ("omniroute", [{"id": r, "nome": r} for r in self.n.modelos_do_omniroute()]),
                    ("local", local.que_funcionam(self.n.cfg["cerebro"]["local_endereco"])),
                )
            },
            "chaves": {
                m["id"]: rapido.situacao_da_chave(
                    m["id"], via["arquivo_chave"] if m["id"] == via["motor"] else ""
                )
                for m in MOTORES
            },
            "api_provedores": {p: api_brain.info_painel(p) for p in api_brain.PROVEDORES},
            "completo": self.painel._completo(),
            # Cérebro e sessões de código usam as contas cadastradas (ADR 0020).
            "agentes": AGENTES,
            "sessoes": {"agentes": AGENTES_SESSOES, "total": len(self.n.sessoes.listar())},
        }

    def _completo(self) -> dict[str, Any]:
        """O cérebro em uso para a tela: o agente, o modelo e a lista de modelos dele."""
        c, provedor = self.n.cfg["cerebro"], self.n.provedor
        omni = {
            "endereco": c["omniroute_endereco"],
            "tem_chave": bool(self.n._chave_do_omniroute()),
        }
        if provedor == "auto":
            rotas = self.n.modelos_do_omniroute()
            return {
                "provedor": "omniroute",
                "modelo": c["omniroute_rota"],
                "modelos": [{"id": r, "nome": r} for r in rotas],
                "omniroute": omni,
            }
        if provedor == "local":
            no_ar = bool(local.modelos(c["local_endereco"]))
            cerebro = getattr(self.n.cerebro, "principal", self.n.cerebro)  # sob a reserva
            return {
                "provedor": "local",
                "modelo": c["modelo_local"],
                "modelos": local.que_funcionam(c["local_endereco"]),
                "omniroute": omni,
                "local": {
                    "endereco": c["local_endereco"],
                    "no_ar": no_ar,
                    "preparando": not getattr(cerebro, "pronto", True),
                },
            }
        if provedor in api_brain.PROVEDORES:
            return {
                "provedor": provedor,
                "modelo": c[catalogo.CHAVE_DO_MODELO[provedor]],
                "modelos": api_brain.modelos_padrao(provedor),
                "omniroute": omni,
                "api": api_brain.info_painel(provedor),
            }
        com_lista = ("claude", "codex", "antigravity", "opencode")
        lista = modelos.do_cerebro(provedor, aguardar=False) if provedor in com_lista else []
        return {
            "provedor": provedor,
            "modelo": c[catalogo.CHAVE_DO_MODELO.get(provedor, "modelo")],
            "modelos": [{"id": m["id"], "nome": m["nome"]} for m in lista],
            "omniroute": omni,
        }

    def salvar_omniroute(self, dados: dict[str, Any]) -> dict[str, Any]:
        chave = str(dados.get("chave", "")).strip() or None  # vazio: mantém a chave salva
        try:
            aviso = self.n.configurar_omniroute(str(dados.get("endereco", "")), chave)
        except ValueError as erro:
            raise PedidoInvalido(str(erro)) from None
        return {**self.painel.cerebro(), "aviso": aviso}

    def modelo_do_cerebro(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            aviso = self.n.mudar_modelo_do_cerebro(
                str(dados.get("agente", "")), str(dados.get("modelo", ""))
            )
        except ValueError as erro:
            raise PedidoInvalido(str(erro)) from None
        return {**self.painel.cerebro(), "aviso": aviso}

    def escolher_cerebro(self, dados: dict[str, Any]) -> dict[str, Any]:
        agente = str(dados.get("agente", ""))
        permitidos = (
            "claude",
            "codex",
            "antigravity",
            "opencode",
            "omniroute",
            "local",
            *api_brain.PROVEDORES,
        )
        if agente not in permitidos:
            raise PedidoInvalido("Agente desconhecido.")
        aviso = self.n.trocar_cerebro(catalogo_provedor(agente))
        return {**self.painel.cerebro(), "aviso": aviso}

    def mudar_cerebro(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            rapido.gravar_escolha(dados)
        except rapido.MotorErro as erro:
            raise PedidoInvalido(str(erro)) from None
        aviso = self.n.aplicar_via_rapida()
        return {**self.painel.cerebro(), "aviso": aviso}

    def guardar_chave(self, dados: dict[str, Any]) -> dict[str, Any]:
        motor, chave = str(dados.get("motor", "")), str(dados.get("chave", ""))
        try:
            rapido.gravar_chave(motor, chave)
        except rapido.MotorErro as erro:
            raise PedidoInvalido(str(erro)) from None
        aviso = self.n.aplicar_via_rapida() if motor == self.painel._via()["motor"] else ""
        if (
            self.n.provedor in api_brain.PROVEDORES
            and api_brain.PROVEDORES[self.n.provedor].chave_motor == motor
        ):
            aviso = self.n.aplicar_acesso() or aviso
        return {**self.painel.cerebro(), "aviso": aviso}

    def apagar_chave(self, dados: dict[str, Any]) -> dict[str, Any]:
        motor = str(dados.get("motor", ""))
        try:
            rapido.apagar_chave(motor)
        except rapido.MotorErro as erro:
            raise PedidoInvalido(str(erro)) from None
        aviso = self.n.aplicar_via_rapida() if motor == self.painel._via()["motor"] else ""
        if (
            self.n.provedor in api_brain.PROVEDORES
            and api_brain.PROVEDORES[self.n.provedor].chave_motor == motor
        ):
            aviso = self.n.aplicar_acesso() or aviso
        return {**self.painel.cerebro(), "aviso": aviso}

    def testar(self, dados: dict[str, Any]) -> dict[str, Any]:
        """Mede um motor com os dados da tela, ainda sem salvar."""
        try:
            escolha = rapido.validar_escolha({k: v for k, v in dados.items() if k != "ligada"})
        except rapido.MotorErro as erro:
            raise PedidoInvalido(str(erro)) from None
        via = {**self.painel._via(), **escolha}
        if via["motor"] != self.painel._via()["motor"]:
            via["arquivo_chave"] = ""
        try:
            motor = rapido.criar_motor(via, self.painel.pasta_teste)
        except rapido.MotorErro as erro:
            raise PedidoInvalido(str(erro)) from None
        if motor is None:
            return {"ok": False, "erro": "falta a chave deste motor"}
        persona = self.n.persona_rapida()
        return asyncio.run(rapido.medir(motor, persona))

    # --- Central Unificada de Modelos & Switch Auto -------------------------------------------

    @staticmethod
    def _extras_api() -> list[dict[str, Any]]:
        """Resumo de todas as demais funcionalidades do Zérvis que usam assinatura ou API."""
        from zervis import apps, lugares
        from zervis.video import pixabay
        from zervis.voz import deepgram

        dg = deepgram.ler_chave(lugares.CONFIG / "deepgram.key")
        eleven = deepgram.ler_chave(lugares.CONFIG / "elevenlabs.key")
        fish_k = deepgram.ler_chave(lugares.CONFIG / "fish.key")
        px = pixabay.chave()
        comp = apps.PADRAO.configurado()
        return [
            {
                "id": "deepgram",
                "nome": "Deepgram · Reconhecimento de fala",
                "tipo": "api",
                "icone": "mic",
                "pronto": bool(dg),
                "detalhe": f"Chave salva ····{dg[-4:]}"
                if dg
                else "Sem chave (voz por microfone desligada)",
                "alvo": "#cartao-escuta",
                "acao_texto": "Gerenciar abaixo",
            },
            {
                "id": "elevenlabs",
                "nome": "ElevenLabs · Síntese de voz",
                "tipo": "api",
                "icone": "audio-lines",
                "pronto": bool(eleven),
                "detalhe": f"Chave salva ····{eleven[-4:]}"
                if eleven
                else "Usando Piper local (grátis)",
                "alvo": "#voz",
                "acao_texto": "Abrir Voz",
            },
            {
                "id": "fish",
                "nome": "Fish Audio · Narração e Vídeos",
                "tipo": "api",
                "icone": "audio-lines",
                "pronto": bool(fish_k),
                "detalhe": f"Chave salva ····{fish_k[-4:]}"
                if fish_k
                else "Opcional (narração natural)",
                "alvo": "#voz",
                "acao_texto": "Abrir Voz",
            },
            {
                "id": "pixabay",
                "nome": "Pixabay · Banco de mídia (Vídeos)",
                "tipo": "api",
                "icone": "image",
                "pronto": bool(px),
                "detalhe": f"Chave salva ····{px[-4:]}"
                if px
                else "Opcional para vídeos em Marketing",
                "alvo": "#marketing",
                "acao_texto": "Abrir Marketing",
            },
            {
                "id": "composio",
                "nome": "Composio · Apps integrados",
                "tipo": "api",
                "icone": "layout-grid",
                "pronto": bool(comp),
                "detalhe": "Conectado (apps OAuth disponíveis)" if comp else "Sem chave (opcional)",
                "alvo": "#apps",
                "acao_texto": "Abrir Apps",
            },
        ]

    def roteamento(self) -> dict[str, Any]:
        """Estado completo da Central de Modelos: papéis, fila de Switch Auto e APIs auxiliares."""
        rot = rot_mod.ler(primeiro=self.n.provedor)
        cfg = self.n.cfg
        fila_tela = []
        for item in rot["fila"]:
            pid = str(item["id"])
            disp = rot_mod.disponibilidade(pid, cfg=cfg, checar_rede=False)
            fila_tela.append(
                {
                    "id": pid,
                    "nome": disp["nome"],
                    "tipo": disp["tipo"],
                    "ativo": bool(item.get("ativo", True)),
                    "modelo": str(item.get("modelo") or ""),
                    "configurado": disp["configurado"],
                    "pronto": disp["pronto"],
                    "motivo": disp["motivo"],
                    "cooldown": disp["cooldown"],
                }
            )
        papeis_tela = []
        for info in rot_mod.PAPEIS:
            pcfg = rot["papeis"].get(info.id) or {
                "modo": "auto",
                "provedor": "",
                "modelo": "",
                "fallback": True,
            }
            cands = despacho.candidatos(
                info.id,
                apenas_clis=(info.id == "sessoes"),
                cfg=cfg,
                primeiro_padrao=self.n.provedor,
            )
            ativo = cands[0] if cands else None
            papeis_tela.append(
                {
                    "id": info.id,
                    "titulo": info.titulo,
                    "descricao": info.descricao,
                    "icone": info.icone,
                    "apenas_clis": info.id == "sessoes",
                    "modo": pcfg["modo"],
                    "provedor": pcfg["provedor"],
                    "modelo": pcfg["modelo"],
                    "fallback": bool(pcfg.get("fallback", True)),
                    "ativo_agora": {
                        "id": ativo.provedor,
                        "nome": rot_mod.NOME_PROVEDOR.get(ativo.provedor, ativo.provedor),
                        "tipo": rot_mod.TIPO_PROVEDOR.get(ativo.provedor, "api"),
                        "modelo": ativo.modelo,
                    }
                    if ativo
                    else None,
                }
            )
        return {
            "switch_auto": bool(rot["switch_auto"]),
            "empresas_isolam_api": bool(rot["empresas_isolam_api"]),
            "fila": fila_tela,
            "papeis": papeis_tela,
            "historico": rot_mod.SAUDE.historico()[:10],
            "extras_api": self._extras_api(),
        }

    def roteamento_switch(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            rot_mod.atualizar_switch(
                switch_auto=dados.get("switch_auto") if "switch_auto" in dados else None,
                empresas_isolam_api=dados.get("empresas_isolam_api")
                if "empresas_isolam_api" in dados
                else None,
            )
        except rot_mod.RoteamentoErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {**self.roteamento(), "aviso": "Switch Auto atualizado."}

    def roteamento_fila(self, dados: dict[str, Any]) -> dict[str, Any]:
        fila = dados.get("fila")
        if not isinstance(fila, list):
            raise PedidoInvalido("Informe a fila de provedores.")
        try:
            rot_mod.atualizar_fila(fila)
        except rot_mod.RoteamentoErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {**self.roteamento(), "aviso": "Ordem da fila salva."}

    def roteamento_papel(self, dados: dict[str, Any]) -> dict[str, Any]:
        papel = str(dados.get("papel", ""))
        modo = str(dados.get("modo", "auto"))
        provedor = str(dados.get("provedor", ""))
        modelo = str(dados.get("modelo", ""))
        fallback = dados.get("fallback", True) is not False
        try:
            salvo = rot_mod.definir_papel(
                papel, modo=modo, provedor=provedor, modelo=modelo, fallback=fallback
            )
        except rot_mod.RoteamentoErro as erro:
            raise PedidoInvalido(str(erro)) from None
        aviso = "Papel atualizado."
        pcfg = salvo["papeis"][papel]
        if papel == "cerebro" and pcfg["modo"] == "fixo" and pcfg["provedor"]:
            aviso = self.n.trocar_cerebro(catalogo_provedor(pcfg["provedor"])) or aviso
            if pcfg["modelo"]:
                with contextlib.suppress(ValueError):
                    aviso = (
                        self.n.mudar_modelo_do_cerebro(pcfg["provedor"], pcfg["modelo"]) or aviso
                    )
        elif papel == "sessoes":
            alvo = pcfg["provedor"] if pcfg["modo"] == "fixo" else ""
            with contextlib.suppress(contas.ContaErro):
                contas.Contas().escolher_agente_das_sessoes(alvo)
        return {**self.roteamento(), "aviso": aviso}

    def roteamento_limpar_cooldown(self, dados: dict[str, Any]) -> dict[str, Any]:
        provedor = str(dados.get("provedor", "")).strip() or None
        rot_mod.SAUDE.limpar(provedor)
        return {**self.roteamento(), "aviso": "Cooldowns limpos."}
