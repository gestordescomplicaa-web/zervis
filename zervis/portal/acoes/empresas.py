"""A página Empresas (ADR 0105, 0108 e Harness Corporativo): as empresas que quem usa gere,
múltiplos grupos de WhatsApp por área (ex.: Financeiro, Design, Estratégia), a vitrine e os
limites de tokens por grupo e por empresa."""

from typing import Any

from zervis import atividade, empresas, empresas_consumo, empresas_harness
from zervis.atendimento import cerebro as atendimento_cerebro
from zervis.atendimento import cliente
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido


class AcoesEmpresas(Pagina):
    dependencias = ("central", "aprovacoes_pendentes")

    def empresas(self) -> dict[str, Any]:
        cadastro = empresas.PADRAO
        consumo = empresas_consumo.PADRAO
        itens = []
        for e in cadastro.listar():
            resumo_emp = consumo.resumo_empresa(e.id)
            resumos_grupos = {g.id: consumo.resumo_grupo(e.id, g.id) for g in e.grupos}
            itens.append(
                {
                    **e.para_tela(cadastro.vitrine(e.id), resumo_emp, resumos_grupos),
                    "sobre": cadastro.sobre(e.id),
                    "recursos": empresas_harness.recursos_do_projeto(e.pasta),
                }
            )
        pendentes = getattr(self.n, "aprovacoes_pendentes", None)
        aprovacoes = [
            a
            for a in (pendentes() if pendentes is not None else [])
            if str(a.get("origem", "")).startswith(empresas_harness.PREFIXO_ORIGEM)
        ]
        return {
            "empresas": itens,
            "pastas": self.painel.pastas(),
            "motores": atendimento_cerebro.opcoes(),
            "aprovacoes": aprovacoes,
        }

    def grupos_whatsapp(self, dados: dict[str, Any]) -> dict[str, Any]:
        """Os grupos do número do Zé (bloqueia: pergunta à Central)."""
        try:
            grupos = self.n.central.grupos()
        except cliente.CentralErro as erro:
            raise PedidoInvalido(str(erro) or "WhatsApp indisponível.") from None
        ligados: dict[str, tuple[str, str]] = {}
        for e in empresas.PADRAO.listar():
            for g in e.grupos:
                if g.chat:
                    ligados[g.chat] = (e.nome, g.area)
        for g in grupos:
            dono = ligados.get(str(g.get("chat", "")))
            g["empresa"] = dono[0] if dono else ""
            if dono and dono[1]:
                g["area"] = dono[1]
        return {"grupos": grupos}

    def salvar_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        grupo_bruto = dados.get("grupo") if "grupo" in dados else None
        limite_bruto = dados.get("limite_tokens_mes") if "limite_tokens_mes" in dados else None
        motor_bruto = str(dados["motor"]) if "motor" in dados else None
        modelo_bruto = str(dados["modelo"]) if "modelo" in dados else None
        try:
            empresa = empresas.PADRAO.salvar(
                str(dados.get("nome", "")),
                grupo=None if grupo_bruto is None else str(grupo_bruto),
                grupo_nome=str(dados.get("grupo_nome", "")),
                pasta=str(dados.get("pasta", ""))[:300],
                ligada=dados.get("ligada") is True,
                ident=str(dados.get("id", "")),
                limite_tokens_mes=limite_bruto,
                motor=motor_bruto,
                modelo=modelo_bruto,
            )
            if isinstance(dados.get("sobre"), str):
                empresas.PADRAO.guardar_sobre(empresa.id, dados["sobre"])
        except empresas.EmpresaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        estado = "ligada" if empresa.ligada else "desligada"
        atividade.PADRAO.registrar(
            "execucao", f"Empresa {empresa.nome} salva ({estado})", origem="painel"
        )
        return {**self.empresas(), "aviso": "Salvo."}

    def remover_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        try:
            empresa = empresas.PADRAO.remover(str(dados.get("id", "")))
        except empresas.EmpresaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        atividade.PADRAO.registrar("execucao", f"Empresa {empresa.nome} removida", origem="painel")
        return {**self.empresas(), "aviso": "Removida."}

    def salvar_grupo_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        empresa_id = str(dados.get("empresa_id", "")).strip()
        try:
            empresa, grupo = empresas.PADRAO.salvar_grupo(
                empresa_id,
                str(dados.get("chat", "")),
                nome=str(dados.get("nome", "")),
                area=str(dados.get("area", "")),
                instrucoes=str(dados.get("instrucoes", "")),
                modo=str(dados.get("modo", "vitrine")),
                conectores=dados.get("conectores") or (),
                apps=dados.get("apps") or (),
                limite_tokens_dia=dados.get("limite_tokens_dia", 0),
                limite_tokens_mes=dados.get("limite_tokens_mes", 0),
                limite_hora=dados.get("limite_hora", empresas.LIMITE_HORA_PADRAO),
                acao_limite=str(dados.get("acao_limite", "bloquear")),
                autorizados=dados.get("autorizados") or (),
                ligado=dados.get("ligado", True) is not False,
                grupo_id=str(dados.get("grupo_id", "")).strip(),
            )
        except empresas.EmpresaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        atividade.PADRAO.registrar(
            "execucao",
            f"Grupo {grupo.area or grupo.nome} salvo em {empresa.nome}",
            origem="painel",
        )
        return {**self.empresas(), "aviso": "Grupo salvo."}

    def remover_grupo_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        empresa_id = str(dados.get("empresa_id", "")).strip()
        grupo_id = str(dados.get("grupo_id", "")).strip()
        try:
            empresa = empresas.PADRAO.remover_grupo(empresa_id, grupo_id)
        except empresas.EmpresaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        atividade.PADRAO.registrar(
            "execucao", f"Grupo {grupo_id} removido de {empresa.nome}", origem="painel"
        )
        return {**self.empresas(), "aviso": "Grupo removido."}
