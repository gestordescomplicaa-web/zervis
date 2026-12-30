"""Ações da página configuracao."""

import asyncio
import logging
import shutil
from typing import Any

from zervis import atividade, fuso, modulos, usuario
from zervis.cerebro import acesso, contas, logins, rapido
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido
from zervis.sistema import maquina as maquina_atual

log = logging.getLogger(__name__)


class AcoesConfiguracao(Pagina):
    dependencias = (
        "aplicar_acesso",
        "aplicar_perfil",
        "cfg",
        "imersivo",
        "modulos_ativos",
        "provedor",
        "testar_omniroute",
    )

    def configuracao(self) -> dict[str, Any]:
        p = usuario.ler()
        return {
            "feita": usuario.existe(),
            "perfil": {"nome": p.nome, "sobre": p.sobre, "fuso": p.fuso},
            "fuso_sistema": fuso.do_sistema().key,
            "fusos": fuso.nomes(),
            "acesso": acesso.situacao(),
            "agentes": acesso.agentes(),
            "chave_anthropic": "https://console.anthropic.com/settings/keys",
            "chave_openai": "https://platform.openai.com/api-keys",
            "openai_salva": bool(rapido.ler_chave("openai", "")),  # a das Respostas rápidas
        }

    def salvar_perfil(self, dados: dict[str, Any]) -> dict[str, Any]:
        nome = str(dados.get("nome", "")).strip()
        sobre = str(dados.get("sobre", "")).strip()
        zona = str(dados.get("fuso", "")).strip()
        if len(nome) > 60:
            raise PedidoInvalido("Nome com mais de 60 caracteres.")
        if len(sobre) > 2000:
            raise PedidoInvalido("Texto com mais de 2.000 caracteres.")
        if zona and not fuso.valido(zona):
            raise PedidoInvalido("Fuso horário inválido.")
        antes = fuso.local().key
        perfil = usuario.Perfil(nome, sobre, zona)
        usuario.gravar(perfil)
        aviso = self.n.aplicar_perfil(perfil) or "Perfil salvo."
        if fuso.local().key != antes:
            aviso += " O fuso horário vale a partir do próximo início."
        return {**self.painel.configuracao(), "aviso": aviso}

    def _acesso(self, aviso: str) -> dict[str, Any]:
        return {
            "acesso": acesso.situacao(),
            "agentes": acesso.agentes(),
            "aviso": self.n.aplicar_acesso() or aviso,
        }

    def guardar_chave_claude(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            rapido.gravar_chave("anthropic", str(dados.get("chave", "")))
        except rapido.MotorErro:
            raise PedidoInvalido("Informe a chave.") from None
        return self.painel._acesso("Chave salva.")

    def guardar_chave_codex(self, dados: dict[str, Any]) -> dict[str, Any]:
        """A chave da OpenAI no Codex: colada agora ou a mesma das Respostas rápidas."""
        if dados.get("reusar"):
            chave = rapido.ler_chave("openai", "") or ""
        else:
            chave = str(dados.get("chave", ""))
        try:
            acesso.chave_no_codex(chave)
        except acesso.AcessoErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return self.painel._acesso("Chave salva no Codex.")

    def remover_acesso(self, dados: dict[str, Any]) -> dict[str, Any]:
        rapido.apagar_chave("anthropic")
        return self.painel._acesso("Chave removida.")

    def testar_acesso(self, dados: dict[str, Any]) -> dict[str, Any]:
        """Uma pergunta mínima ao provedor escolhido com o acesso salvo."""
        if self.n.provedor == "auto":
            ok, mensagem = self.n.testar_omniroute()
            return {"ok": ok, "mensagem": mensagem}
        if self.n.provedor == "local":
            from zervis.cerebro import local

            c = self.n.cfg["cerebro"]
            ok, mensagem = asyncio.run(local.testar(c["local_endereco"], c["modelo_local"]))
            return {"ok": ok, "mensagem": mensagem}
        if self.n.provedor == "codex":
            from zervis.cerebro.codex import testar

            ok, mensagem = asyncio.run(
                testar(self.n.cfg["cerebro"]["modelo_codex"], self.painel.pasta_teste / "codex")
            )
            return {"ok": ok, "mensagem": mensagem}
        if self.n.provedor == "antigravity":
            from zervis.cerebro import agy

            ok, mensagem = asyncio.run(
                agy.testar(
                    self.n.cfg["cerebro"]["modelo_antigravity"],
                    self.painel.pasta_teste / "antigravity",
                )
            )
            return {"ok": ok, "mensagem": mensagem}
        if self.n.provedor == "opencode":
            from zervis.cerebro import opencode_brain

            ok, mensagem = asyncio.run(
                opencode_brain.testar(
                    self.n.cfg["cerebro"]["modelo_opencode"],
                    self.painel.pasta_teste / "opencode",
                )
            )
            return {"ok": ok, "mensagem": mensagem}
        from zervis.cerebro import api_brain, catalogo

        if self.n.provedor in api_brain.PROVEDORES:
            modelo_api = self.n.cfg["cerebro"][catalogo.CHAVE_DO_MODELO[self.n.provedor]]
            ok, mensagem = asyncio.run(api_brain.testar(self.n.provedor, modelo_api))
            return {"ok": ok, "mensagem": mensagem}
        if not acesso.situacao()["metodo"]:
            return {"ok": False, "mensagem": "Acesso não configurado."}
        modelo = self.n.cfg["cerebro"]["modelo"]
        self.painel.pasta_teste.mkdir(parents=True, exist_ok=True, mode=0o700)
        ok, mensagem = asyncio.run(acesso.testar(modelo, self.painel.pasta_teste))
        return {"ok": ok, "mensagem": mensagem}

    def contas(self) -> dict[str, Any]:
        cs = contas.Contas()
        instalados = {a["id"]: a["instalado"] for a in acesso.agentes()}
        tem_agy = shutil.which("agy") is not None
        instalados.setdefault("antigravity", tem_agy)
        instalados.setdefault("opencode", shutil.which("opencode") is not None)
        return {
            "sessoes": cs.agente_das_sessoes(),  # o agente das sessões novas ("": automático)
            "agentes": [
                {
                    "id": agente,
                    "nome": nome,
                    "instalado": instalados.get(agente, False),
                    "instalar": contas.INSTALAR_CLI.get(agente, {}),
                    "em_uso": cs.em_uso(agente).id,
                    "varias": agente not in contas.UMA_CONTA,  # o Antigravity: só a conta Google
                    "contas": [
                        {
                            "id": c.id,
                            "nome": c.nome,
                            "padrao": not c.pasta,
                            "provedor": c.provedor,
                            "comando": " ".join(c.comando_login()[1:]),
                            **contas.quem(c, aguardar=False),
                        }
                        for c in cs.listar(agente)
                    ],
                    # Outros provedores no Claude Code: a pessoa cola a chave (ADR 0016).
                    "provedores": [
                        {"id": id_, "nome": p.nome, "criar_chave": p.criar_chave}
                        for id_, p in contas.PROVEDORES.items()
                    ]
                    if agente == "claude"
                    else [],
                }
                for agente, nome in contas.NOMES.items()
            ],
        }

    def adicionar_conta(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            if provedor := str(dados.get("provedor", "")):
                c = contas.Contas().adicionar_provedor(provedor, str(dados.get("chave", "")))
                aviso = (
                    f"Conta {c.nome} criada, chave testada ({len(c.modelos)} modelos). "
                    "Escolha-a no agente e conta da sessão."
                )
            else:
                c = contas.Contas().adicionar(
                    str(dados.get("agente", "")), str(dados.get("nome", ""))
                )
                aviso = f"Conta {c.nome} criada. Entre nela para usar."
        except (contas.ContaErro, OSError) as erro:
            raise PedidoInvalido(str(erro)) from None
        return {**self.painel.contas(), "aviso": aviso}

    def remover_conta(self, dados: dict[str, Any]) -> dict[str, Any]:
        cs = contas.Contas()
        try:
            conta = cs.achar(str(dados.get("id", "")))
            em_uso = cs.em_uso(conta.agente).id == conta.id
            cs.remover(conta.id)
        except contas.ContaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        if em_uso:
            self.n.aplicar_acesso()
        return {**self.painel.contas(), "aviso": "Conta removida."}

    def agente_das_sessoes(self, dados: dict[str, Any]) -> dict[str, Any]:
        agente = str(dados.get("agente", ""))
        try:
            contas.Contas().escolher_agente_das_sessoes(agente)
        except contas.ContaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {**self.painel.contas(), "aviso": "Agente padrão atualizado."}

    def usar_conta(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            conta = contas.Contas().usar(str(dados.get("id", "")))
        except contas.ContaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        aviso = self.n.aplicar_acesso()
        return {**self.painel.contas(), "aviso": aviso or f"Usando a conta {conta.nome}."}

    def entrar_conta(self, dados: dict[str, Any]) -> dict[str, Any]:
        """O login do agente roda no Zé e aparece no painel: funciona sem tela, numa VPS."""
        try:
            conta = contas.Contas().achar(str(dados.get("id", "")))
            if conta.provedor:
                raise contas.ContaErro(
                    "essa conta usa chave de API; para trocar, remova e cole outra"
                )
            logins.PADRAO.abrir(conta)
        except contas.ContaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {"login": conta.id, **logins.PADRAO.ler(conta.id, 3.0)}

    def ler_login(self, dados: dict[str, Any]) -> dict[str, Any]:
        id_ = str(dados.get("id", ""))
        estado = logins.PADRAO.ler(id_, float(dados.get("espera", 2)))
        if estado["codigo"] == 0:
            logins.PADRAO.fechar(id_)
            if id_.startswith("antigravity:"):
                from zervis.oficina import antigravity

                antigravity.esquecer()
            return {**estado, "contas": self.painel.contas(), "aviso": "Conta conectada."}
        return estado

    def codigo_login(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            logins.PADRAO.escrever(str(dados.get("id", "")), str(dados.get("codigo", "")))
        except contas.ContaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {}

    def fechar_login(self, dados: dict[str, Any]) -> dict[str, Any]:
        logins.PADRAO.fechar(str(dados.get("id", "")))
        return {}

    def modulos(self) -> dict[str, Any]:
        m = maquina_atual.detectar()
        return modulos.para_painel(self.n.modulos_ativos, m.modo, m.servidor)

    def alterar_modulo(self, dados: dict[str, Any]) -> dict[str, Any]:
        chave = str(dados.get("modulo", "")).strip()
        ativo = bool(dados.get("ativo"))
        try:
            novos = modulos.definir(chave, ativo, self.n.cfg["modulos"])
        except modulos.ModuloInvalido as erro:
            raise PedidoInvalido(str(erro)) from None
        self.n.modulos_ativos.clear()
        self.n.modulos_ativos.update(novos)
        aviso_extra = ""
        if chave == "imersao":
            # A aba Imersão aparece no menu na hora; o servidor filho (8794) precisa acompanhar.
            imersivo = self.n.imersivo
            if ativo:
                imersivo.iniciar()
                if hasattr(imersivo, "aguardar") and not imersivo.aguardar():
                    aviso_extra = " O servidor da Imersão não respondeu."
            else:
                imersivo.parar()
        nome = modulos.POR_ID[chave].nome
        acao = "ativado" if ativo else "desativado"
        atividade.PADRAO.registrar(
            "execucao",
            f"Módulo {nome}: {acao}",
            autorizacao="painel",
        )
        aviso = (
            f"Módulo {nome} {acao}.{aviso_extra}"
            " Reinicie o Zérvis para atualizar as ferramentas do cérebro."
        )
        return {**self.painel.modulos(), "aviso": aviso}

    def aplicar_perfil_modulos(self, dados: dict[str, Any]) -> dict[str, Any]:
        perfil = str(dados.get("perfil", "")).strip()
        m = maquina_atual.detectar()
        antes_imersao = bool(self.n.modulos_ativos.get("imersao"))
        try:
            novos = modulos.aplicar_perfil(perfil, servidor=m.servidor)
        except modulos.PerfilInvalido as erro:
            raise PedidoInvalido(str(erro)) from None
        self.n.modulos_ativos.clear()
        self.n.modulos_ativos.update(novos)
        aviso_extra = ""
        agora_imersao = bool(novos.get("imersao"))
        if antes_imersao != agora_imersao:
            imersivo = self.n.imersivo
            if agora_imersao:
                imersivo.iniciar()
                if hasattr(imersivo, "aguardar") and not imersivo.aguardar():
                    aviso_extra = " O servidor da Imersão não respondeu."
            else:
                imersivo.parar()
        nome = modulos.PERFIS_POR_ID[perfil].nome
        atividade.PADRAO.registrar(
            "execucao",
            f"Perfil de módulos: {nome}",
            autorizacao="painel",
        )
        aviso = (
            f"Perfil {nome} aplicado.{aviso_extra}"
            " Reinicie o Zérvis para atualizar as ferramentas do cérebro."
        )
        return {**self.painel.modulos(), "aviso": aviso}

    def orcamento(self) -> dict[str, Any]:
        from zervis.cerebro import orcamento as mod_orc

        cfg = mod_orc.PADRAO.ler()
        consumo = getattr(self.n, "consumo", None)
        mes: dict[str, Any] = (
            consumo.mes_atual()
            if consumo is not None and hasattr(consumo, "mes_atual")
            else {"mes": "", "custo_usd": 0.0, "custo_api_usd": 0.0, "respostas": 0, "tokens": 0}
        )
        teto = float(cfg["teto_mensal_usd"])
        gasto_api = float(mes.get("custo_api_usd") or 0.0)
        return {
            **mes,
            **cfg,
            "atingido": teto > 0 and gasto_api >= teto,
        }

    def salvar_orcamento(self, dados: dict[str, Any]) -> dict[str, Any]:
        from zervis.cerebro import orcamento as mod_orc

        try:
            salvo = mod_orc.PADRAO.salvar(
                float(dados.get("teto_mensal_usd", 0) or 0),
                int(dados.get("aviso_pct", mod_orc.AVISO_PADRAO_PCT) or mod_orc.AVISO_PADRAO_PCT),
            )
        except (TypeError, ValueError, mod_orc.OrcamentoErro) as erro:
            raise PedidoInvalido(str(erro)) from None
        teto = float(salvo["teto_mensal_usd"])
        aviso = (
            f"Teto mensal de API salvo em US$ {teto:.2f}."
            if teto > 0
            else "Teto mensal de API desativado."
        )
        return {**self.orcamento(), "aviso": aviso}
