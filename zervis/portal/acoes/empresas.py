"""A página Empresas (ADR 0105, 0108 e Harness Corporativo): as empresas que quem usa gere,
múltiplos grupos de WhatsApp por área (ex.: Financeiro, Design, Estratégia), a vitrine e os
limites de tokens por grupo e por empresa."""

from datetime import datetime
from typing import Any

from zervis import (
    atividade,
    empresas,
    empresas_consumo,
    empresas_harness,
    empresas_memoria,
    empresas_relatorios,
    fuso,
)
from zervis.atendimento import cerebro as atendimento_cerebro
from zervis.atendimento import cliente
from zervis.automacoes import jobs as jobs_mod
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido


class AcoesEmpresas(Pagina):
    dependencias = ("central", "aprovacoes_pendentes", "jobs")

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
                    "memorias_total": empresas_memoria.PADRAO.contar(e.id),
                    "recursos": empresas_harness.recursos_do_projeto(
                        e.pasta, conectores_empresa=e.conectores
                    ),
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
        """Os grupos do WhatsApp e os grupos do Telegram vistos pelo bot."""
        from zervis.atendimento import telegram

        grupos: list[dict[str, Any]] = []
        erro_wa: str | None = None
        try:
            grupos = list(self.n.central.grupos())
        except cliente.CentralErro as erro:
            erro_wa = str(erro) or "WhatsApp indisponível."
        for g_tg in telegram.PADRAO.grupos_vistos():
            grupos.append(
                {
                    "chat": str(g_tg["chat"]),
                    "nome": f"[Telegram] {g_tg.get('nome') or g_tg['chat']}",
                    "canal": "telegram",
                }
            )
        if not grupos and erro_wa:
            raise PedidoInvalido(erro_wa)
        ligados: dict[str, tuple[str, str]] = {}
        for e in empresas.PADRAO.listar():
            for g in e.grupos:
                if g.chat:
                    ligados[g.chat] = (e.nome, g.area)
        for item_g in grupos:
            dono = ligados.get(str(item_g.get("chat", "")))
            item_g["empresa"] = dono[0] if dono else ""
            if dono and dono[1]:
                item_g["area"] = dono[1]
        return {"grupos": grupos}

    def salvar_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        acao_recursos = str(dados.get("acao_recursos", "")).strip()
        if acao_recursos == "conectores":
            try:
                empresa = empresas.PADRAO.atualizar_conectores(
                    str(dados.get("id", "")).strip(), dados.get("conectores") or ()
                )
            except empresas.EmpresaErro as erro:
                raise PedidoInvalido(str(erro)) from None
            atividade.PADRAO.registrar(
                "execucao",
                f"Conectores MCP atualizados em {empresa.nome}",
                origem="painel",
            )
            return {**self.empresas(), "aviso": "Conectores da empresa salvos."}
        if acao_recursos == "garantir_escopo":
            try:
                empresa, caminho = empresas.PADRAO.garantir_escopo(str(dados.get("id", "")).strip())
            except empresas.EmpresaErro as erro:
                raise PedidoInvalido(str(erro)) from None
            return {**self.empresas(), "projeto": str(caminho), "aviso": "Escopo pronto."}
        grupo_bruto = dados.get("grupo") if "grupo" in dados else None
        limite_sem_bruto = (
            dados.get("limite_tokens_semana") if "limite_tokens_semana" in dados else None
        )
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
                limite_tokens_semana=limite_sem_bruto,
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
                pre_prompt=(str(dados.get("pre_prompt", "")) if "pre_prompt" in dados else None),
                modo=str(dados.get("modo", "vitrine")),
                conectores=dados.get("conectores") or (),
                apps=dados.get("apps") or (),
                limite_tokens_dia=dados.get("limite_tokens_dia", 0),
                limite_tokens_semana=(
                    dados.get("limite_tokens_semana") if "limite_tokens_semana" in dados else None
                ),
                limite_tokens_mes=dados.get("limite_tokens_mes", 0),
                limite_hora=dados.get("limite_hora", empresas.LIMITE_HORA_PADRAO),
                acao_limite=str(dados.get("acao_limite", "bloquear")),
                autorizados=dados.get("autorizados") or (),
                ligado=dados.get("ligado", True) is not False,
                responder_sem_chamar=(
                    dados.get("responder_sem_chamar") is True
                    if "responder_sem_chamar" in dados
                    else None
                ),
                responder_audio=(
                    str(dados.get("responder_audio", "")) if "responder_audio" in dados else None
                ),
                acoes_diretas=(dados.get("acoes_diretas") if "acoes_diretas" in dados else None),
                acoes_bloqueadas=(
                    dados.get("acoes_bloqueadas") if "acoes_bloqueadas" in dados else None
                ),
                operadores_diretos=(
                    dados.get("operadores_diretos") if "operadores_diretos" in dados else None
                ),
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

    def historico_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        empresa_id = str(dados.get("id", "")).strip()
        grupo_id = str(dados.get("grupo_id", "")).strip()
        try:
            return empresas_relatorios.historico_empresa(
                empresa_id,
                jobs=getattr(self.n, "jobs", None),
                grupo_id=grupo_id,
            )
        except empresas_relatorios.RelatorioErro as erro:
            raise PedidoInvalido(str(erro)) from None

    def agendar_relatorio_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        empresa_id = str(dados.get("empresa_id", "")).strip()
        grupo_id = str(dados.get("grupo_id", "")).strip()
        arquivo = str(dados.get("arquivo", "")).strip()
        agenda = str(dados.get("agenda", "")).strip()
        nome = str(dados.get("nome", "")).strip()
        cabecalho = str(dados.get("cabecalho", "")).strip()
        jobs = getattr(self.n, "jobs", None)
        if jobs is None:
            raise PedidoInvalido("Automações indisponíveis.")
        try:
            texto = empresas_relatorios.pedido_agendado(
                empresa_id, grupo_id, arquivo, cabecalho=cabecalho
            )
            job = jobs.criar(
                nome or f"Relatório {empresa_id}: {arquivo}",
                agenda,
                "relatorio",
                texto,
                datetime.now(fuso.local()),
            )
        except (empresas_relatorios.RelatorioErro, jobs_mod.JobErro) as erro:
            raise PedidoInvalido(str(erro)) from None
        atividade.PADRAO.registrar(
            "execucao",
            f"Relatório agendado para {empresa_id}/{grupo_id}: {arquivo} ({job.agenda})",
            origem="painel",
        )
        return {
            **empresas_relatorios.historico_empresa(empresa_id, jobs=jobs),
            "aviso": "Relatório agendado.",
        }

    def remover_relatorio_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        empresa_id = str(dados.get("empresa_id", "")).strip()
        job_id = str(dados.get("job_id", "")).strip()
        jobs = getattr(self.n, "jobs", None)
        if jobs is None:
            raise PedidoInvalido("Automações indisponíveis.")
        permitidos = {a["id"] for a in empresas_relatorios.agendados_empresa(empresa_id, jobs)}
        if job_id not in permitidos:
            raise PedidoInvalido("Agendamento não encontrado nesta empresa.")
        try:
            jobs.remover(job_id)
        except jobs_mod.JobErro as erro:
            raise PedidoInvalido(str(erro)) from None
        atividade.PADRAO.registrar(
            "execucao", f"Relatório agendado {job_id} removido de {empresa_id}", origem="painel"
        )
        return {
            **empresas_relatorios.historico_empresa(empresa_id, jobs=jobs),
            "aviso": "Agendamento removido.",
        }

    def enviar_relatorio_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        empresa_id = str(dados.get("empresa_id", "")).strip()
        grupo_id = str(dados.get("grupo_id", "")).strip()
        arquivo = str(dados.get("arquivo", "")).strip()
        cabecalho = str(dados.get("cabecalho", "")).strip()
        try:
            reg = empresas_relatorios.enviar_relatorio(
                empresa_id,
                grupo_id,
                arquivo,
                self.n.central.enviar_ao_grupo,
                cabecalho=cabecalho,
                origem="painel",
            )
        except (empresas_relatorios.RelatorioErro, cliente.CentralErro) as erro:
            raise PedidoInvalido(str(erro)) from None
        atividade.PADRAO.registrar(
            "execucao",
            f"Relatório enviado manualmente ({empresa_id}/{reg['area']}): {reg['arquivo']}",
            origem="painel",
        )
        return {
            **empresas_relatorios.historico_empresa(empresa_id, jobs=getattr(self.n, "jobs", None)),
            "aviso": "Relatório enviado.",
        }

    def exportar_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        empresa_id = str(dados.get("id", "")).strip()
        try:
            pacote = empresas_relatorios.exportar_empresa(
                empresa_id, jobs=getattr(self.n, "jobs", None)
            )
        except empresas_relatorios.RelatorioErro as erro:
            raise PedidoInvalido(str(erro)) from None
        atividade.PADRAO.registrar(
            "execucao", f"Dados exportados da empresa {empresa_id} (LGPD)", origem="painel"
        )
        return {"arquivo": f"{empresa_id}-dados.json", "dados": pacote}

    def apagar_dados_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        empresa_id = str(dados.get("id", "")).strip()
        manter = dados.get("manter_cadastro") is True
        try:
            res = empresas_relatorios.apagar_dados_empresa(
                empresa_id,
                jobs=getattr(self.n, "jobs", None),
                manter_cadastro=manter,
            )
        except (empresas_relatorios.RelatorioErro, empresas.EmpresaErro) as erro:
            raise PedidoInvalido(str(erro)) from None
        atividade.PADRAO.registrar(
            "execucao",
            f"Dados apagados da empresa {res['empresa_nome']} (LGPD)",
            origem="painel",
        )
        return {**self.empresas(), "aviso": "Dados apagados."}

    def memoria_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        empresa_id = str(dados.get("id", "")).strip()
        if empresas.PADRAO.achar(empresa_id) is None:
            raise PedidoInvalido("Empresa não encontrada.")
        consulta = str(dados.get("consulta", "")).strip()
        categoria = str(dados.get("categoria", "")).strip()
        try:
            itens = empresas_memoria.PADRAO.listar(
                empresa_id, consulta=consulta, categoria=categoria, limite=100
            )
            total = empresas_memoria.PADRAO.contar(empresa_id)
        except empresas_memoria.MemoriaEmpresaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        return {
            "empresa_id": empresa_id,
            "total": total,
            "categorias": list(empresas_memoria.CATEGORIAS),
            "memorias": [m.para_dict() for m in itens],
        }

    def salvar_memoria_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        empresa_id = str(dados.get("id", "")).strip()
        empresa = empresas.PADRAO.achar(empresa_id)
        if empresa is None:
            raise PedidoInvalido("Empresa não encontrada.")
        try:
            item = empresas_memoria.PADRAO.memorizar(
                empresa_id,
                str(dados.get("conteudo", "")),
                categoria=str(dados.get("categoria", empresas_memoria.CATEGORIA_PADRAO)),
                tags=str(dados.get("tags", "")),
                autor="gestor",
            )
        except empresas_memoria.MemoriaEmpresaErro as erro:
            raise PedidoInvalido(str(erro)) from None
        atividade.PADRAO.registrar(
            "execucao",
            f"Memória salva em {empresa.nome} ({item.categoria})",
            origem="painel",
        )
        return {**self.memoria_empresa({"id": empresa_id}), "aviso": "Memória salva."}

    def remover_memoria_empresa(self, dados: dict[str, Any]) -> dict[str, Any]:
        empresa_id = str(dados.get("id", "")).strip()
        empresa = empresas.PADRAO.achar(empresa_id)
        if empresa is None:
            raise PedidoInvalido("Empresa não encontrada.")
        try:
            removido = empresas_memoria.PADRAO.esquecer(
                empresa_id, int(dados.get("memoria_id") or 0)
            )
        except (empresas_memoria.MemoriaEmpresaErro, TypeError, ValueError) as erro:
            raise PedidoInvalido(str(erro)) from None
        if not removido:
            raise PedidoInvalido("Memória não encontrada nesta empresa.")
        atividade.PADRAO.registrar(
            "execucao", f"Memória removida de {empresa.nome}", origem="painel"
        )
        return {**self.memoria_empresa({"id": empresa_id}), "aviso": "Memória removida."}
