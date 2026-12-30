"""Registro das rotas do painel; cada página recebe apenas os serviços que usa."""

from functools import partial
from pathlib import Path
from typing import Any

from zervis import visuais
from zervis.automacoes.jobs import JobErro
from zervis.cerebro.mcp_externo import McpInvalido
from zervis.habilidades.skills import SkillErro
from zervis.habilidades.skills import dos_agentes as skills_dos_agentes
from zervis.memoria.curta import MemoriaErro
from zervis.navegador import arquivos as navegador_arquivos
from zervis.navegador import lote
from zervis.oficina import arquivos
from zervis.oficina.sessoes import SessaoErro
from zervis.portal.acoes.abertura import AcoesAbertura
from zervis.portal.acoes.acesso import AcoesAcesso
from zervis.portal.acoes.apps import AcoesApps
from zervis.portal.acoes.atendimento import AcoesAtendimento
from zervis.portal.acoes.atualizacoes import AcoesAtualizacoes
from zervis.portal.acoes.camera import AcoesCamera
from zervis.portal.acoes.cerebro import AcoesCerebro
from zervis.portal.acoes.conectores import AcoesConectores
from zervis.portal.acoes.configuracao import AcoesConfiguracao
from zervis.portal.acoes.desktop import AcoesDesktop
from zervis.portal.acoes.dispositivos import AcoesDispositivos
from zervis.portal.acoes.empresas import AcoesEmpresas
from zervis.portal.acoes.inicio import AcoesInicio
from zervis.portal.acoes.marketing import AcoesMarketing
from zervis.portal.acoes.melhorias import AcoesMelhorias
from zervis.portal.acoes.memoria import AcoesMemoria
from zervis.portal.acoes.navegador import AcoesNavegador
from zervis.portal.acoes.pagina import Servicos
from zervis.portal.acoes.pesquisas import AcoesPesquisas
from zervis.portal.acoes.projetos3d import AcoesProjetos3D
from zervis.portal.acoes.prospeccao import AcoesProspeccao
from zervis.portal.acoes.sessoes import AcoesSessoes
from zervis.portal.acoes.tela_tv import AcoesTelaTV
from zervis.portal.acoes.telegram import AcoesTelegram
from zervis.portal.acoes.voz import AcoesVoz
from zervis.portal.acoes.webhooks import AcoesWebhooks
from zervis.portal.servidor import Escrita, Fluxo, Leitura, PedidoInvalido


class Acoes:
    def __init__(self, nucleo: Any, pasta_latencias: Path, pasta_teste: Path) -> None:
        self.n = nucleo
        self.pasta_latencias = pasta_latencias
        self.pasta_teste = pasta_teste
        self.conectores_pendentes = False
        self._registrar(nucleo)

    def _registrar(self, nucleo: Any) -> None:
        self._funcoes: dict[str, Any] = {}
        for tipo in (
            AcoesAtendimento,
            AcoesAcesso,
            AcoesMelhorias,
            AcoesVoz,
            AcoesCerebro,
            AcoesConfiguracao,
            AcoesSessoes,
            AcoesMemoria,
            AcoesConectores,
            AcoesApps,
            AcoesInicio,
            AcoesAtualizacoes,
            AcoesCamera,
            AcoesDispositivos,
            AcoesMarketing,
            AcoesPesquisas,
            AcoesProjetos3D,
            AcoesTelaTV,
            AcoesEmpresas,
            AcoesProspeccao,
            AcoesAbertura,
            AcoesNavegador,
            AcoesDesktop,
            AcoesWebhooks,
            AcoesTelegram,
        ):
            pagina = tipo(
                self, Servicos({nome: partial(getattr, nucleo, nome) for nome in tipo.dependencias})
            )
            for nome, membro in tipo.__dict__.items():
                if callable(membro) or isinstance(membro, staticmethod):
                    self._funcoes[nome] = getattr(pagina, nome)

    def __getattr__(self, nome: str) -> Any:
        if nome == "_funcoes" or "n" not in self.__dict__:
            raise AttributeError(nome)
        if "_funcoes" not in self.__dict__:
            self._registrar(self.n)
        try:
            return self._funcoes[nome]
        except KeyError:
            raise AttributeError(nome) from None

    def leituras(self) -> dict[str, Leitura]:
        return {
            "estado": self.estado,
            "conversa": self.conversa,
            "remoto": self.remoto,
            "atividade": self.atividade,
            "atividade/missoes": self.atividade_missoes,
            "autoconhecimento": self.autoconhecimento,
            "configuracao": self.configuracao,
            "modulos": self.modulos,
            "orcamento": self.orcamento,
            "abertura": self.abertura,
            "contas": self.contas,
            "inicio": self.inicio,
            "precisa": self.precisa,
            "cerebro": self.cerebro,
            "roteamento": self.roteamento,
            "escuta": self.escuta,
            "sintese": self.sintese,
            "skills": self.skills,
            "skills/sugeridas": self.skills_sugeridas,
            "memoria": self.memoria,
            "skills/agentes": skills_dos_agentes,
            "automacoes": self.automacoes,
            "webhooks": self.webhooks,
            "foco": self.foco,
            "sessoes": self.sessoes,
            "pastas": self.pastas,
            "sessoes/protecao": self.protecao,
            "conectores": self.conectores,
            "apps": self.apps,  # os apps pelo Composio (ADR 0148)
            "apps/catalogo": self.catalogo_apps,
            "atendimento": self.atendimento,
            "atualizacoes": self.atualizacoes,
            "pesquisas": self.lista_de_pesquisas,
            "projetos3d": self.projetos_3d,
            "tv": self.modo_tv,
            "pc": self.pc_dados,
            "empresas": self.empresas,
            "telegram": self.telegram,
            "prospeccao": self.prospeccao,
            "camera": self.camera,
            "navegador": self.navegador,
            "roteiros": self.roteiros,  # os roteiros do navegador, na página Skills (ADR 0145)
            "cofre": self.cofre,
            "dispositivos": self.dispositivos,
            "marketing": self.marketing,
            "marketing/metricas": self.metricas,
            "marketing/prs": self.prs,
            "marketing/videos": self.videos,
            "impressora": self.impressora_3d,
        }

    def escritas(self) -> dict[str, Escrita]:
        return {
            "cerebro": self.mudar_cerebro,
            "roteamento/switch": self.roteamento_switch,
            "roteamento/fila": self.roteamento_fila,
            "roteamento/papel": self.roteamento_papel,
            "roteamento/limpar-cooldown": self.roteamento_limpar_cooldown,
            # O navegador ao lado da conversa (ADR 0143).
            "navegador/pausar": self.pausar_navegador,
            "navegador/continuar": self.continuar_navegador,
            "navegador/assumir": self.assumir_navegador,
            "navegador/devolver": self.devolver_navegador,
            "navegador/parar": self.parar_navegador,
            "navegador/entrada": self.entrada_navegador,
            "navegador/fechar": self.fechar_navegador,
            # Os roteiros do navegador (ADR 0145): gravar, concluir e o roteiro proposto.
            "navegador/gravar": self.gravar_navegador,
            "navegador/concluir": self.concluir_gravacao,
            "navegador/cancelar": self.cancelar_gravacao,
            "navegador/roteiro/salvar": self.salvar_roteiro,
            "navegador/roteiro/descartar": self.descartar_roteiro,
            "navegador/retorno": self.retorno_navegador,  # o "Funcionou?" (ADR 0147)
            # As listas: o mesmo roteiro, uma vez por linha (ADR 0145).
            "navegador/lote/rodar": self.rodar_lote,
            "navegador/lote/refazer": self.refazer_lote,
            "navegador/lote/cancelar": self.cancelar_lote,
            "cofre/salvar": self.salvar_cofre,
            "cofre/remover": self.remover_cofre,
            "fala/modo": self.mudar_modo_fala,
            "escuta/modo": self.mudar_escuta,
            "voz/token": self.token_voz,
            "voz/apertar": self.apertar,
            "voz/soltar": self.soltar,
            "voz/chamado": self.mudar_chamado,
            "voz/espera": self.mudar_espera,
            "remoto/ativar": self.ativar_remoto,
            "voz/evento": self.evento_voz,
            "atividade/registro": self.registro_tecnico,
            "atividade/repetir": self.repetir_missao,
            "webhooks/salvar": self.salvar_webhook,
            "webhooks/alternar": self.alternar_webhook,
            "webhooks/remover": self.remover_webhook,
            "webhooks/testar": self.testar_webhook,
            "ze/melhorias": self.melhorias,
            "ze/diagnosticar": self.diagnosticar,
            "ze/manutencao": self.manutencao,
            "conversa/escrever": self.escrever,
            "conversa/aprovacao": self.decidir_aprovacao,
            "conversa/anteriores": self.conversa_anteriores,
            "avisos/marcar": self.marcar_avisos,
            "avisos/dispensar": self.dispensar_aviso,
            "link/abrir": self.abrir_link,
            "ze/diagnostico": self.diagnostico,
            "ze/diagnostico/recomecar": self.recomecar_diagnostico,
            "ze/sessao": self.sessao_de_melhorias,
            "ze/central": self.central_de_melhorias,
            "ze/unificar": self.unificar_melhorias,
            "ze/aplicar": self.aplicar_melhorias,
            "ze/propor": self.propor_melhorias,
            "ze/descartar": self.descartar_melhorias,
            "acesso/senha": self.definir_senha,
            "acesso/encerrar": self.encerrar_acessos,
            "acesso/desconectar": self.desconectar_aparelho,
            "acesso/codigo/preparar": self.preparar_codigo,
            "acesso/codigo/confirmar": self.confirmar_codigo,
            "acesso/codigo/desligar": self.desligar_codigo,
            "remoto/desativar": self.desativar_remoto,
            "tunel/ativar": self.ativar_tunel,
            "tunel/desativar": self.desativar_tunel,
            "tunel/fixar": self.fixar_tunel,
            "tunel/rapido": self.tunel_rapido,
            "voz-app/codigo": self.codigo_app_voz,
            "voz-app/remover": self.remover_app_voz,
            "mensagens/whatsapp": self.mudar_mensagens,
            "whatsapp/conversa": self.mudar_conversa_whatsapp,
            "whatsapp/conectar": self.conectar_whatsapp,
            "instagram/conectar": self.conectar_instagram,
            "instagram/desconectar": self.desconectar_instagram,
            "pesquisas/buscar": self.buscar_pesquisas,
            "pesquisas/ler": self.ler_pesquisa,
            "pesquisas/apagar": self.apagar_pesquisa,
            "projetos3d/criar": self.criar_projeto_3d,
            "projetos3d/comecar": self.comecar_projeto_3d,
            "projetos3d/mostrar": self.mostrar_projeto_3d,
            "projetos3d/ajustes": self.ajustes_projetos_3d,
            "projetos3d/impressora": self.guardar_impressora,
            "projetos3d/impressora/procurar": self.procurar_impressora,
            "projetos3d/impressora/status": self.status_da_impressora,
            "projetos3d/impressora/foto": self.foto_da_impressora,
            "projetos3d/trajetos": self.trajetos_do_projeto_3d,
            "projetos3d/impressora/comando": self.comando_da_impressora,
            "projetos3d/fatiar": self.fatiar_projeto_3d,
            "projetos3d/imprimir": self.imprimir_projeto_3d,
            "projetos3d/mostrar-tv": self.mostrar_projeto_na_tv,
            "camera/salvar": self.salvar_camera,
            "camera/procurar": self.procurar_camera,
            "camera/testar": self.testar_camera,
            "camera/foto": self.foto_camera,
            "camera/atender": self.atender_camera,
            "camera/encerrar": self.encerrar_camera,
            "tv": self.salvar_modo_tv,
            "pc/iniciar": self.pc_iniciar,
            "pc/parar": self.pc_parar,
            "pc/focar": self.pc_focar,
            "pc/tela": self.pc_capturar,
            "pc/cerebro": self.pc_cerebro,
            "pc/estacao/codigo": self.pc_estacao_codigo,
            "pc/estacao/selecionar": self.pc_estacao_selecionar,
            "pc/estacao/remover": self.pc_estacao_remover,
            "marketing/site": self.guardar_site,
            "marketing/pedir": self.pedir_marketing,
            "marketing/pr": self.pr_marketing,
            "marketing/publicar": self.publicar_marketing,
            "marketing/paleta": self.guardar_paleta,
            "marketing/post/criar": self.criar_post,
            "marketing/post": self.ver_post,
            "marketing/post/refazer": self.refazer_post,
            "marketing/post/publicar": self.publicar_post,
            "marketing/post/descartar": self.descartar_post,
            "marketing/video/criar": self.criar_video,
            "marketing/video/paleta": self.paleta_video,
            "marketing/video/pixabay": self.chave_pixabay,
            "marketing/video/preferencias": self.preferencias_video,
            "marketing/video/refazer": self.refazer_video,
            "marketing/video/descartar": self.descartar_video,
            "marketing/video/publicar": self.publicar_video,
            "marketing/metricas/chave": self.guardar_metricas,
            "marketing/metricas/remover": self.remover_metricas,
            "marketing/fotos": self.fotos_da_marca,
            "marketing/foto/remover": self.remover_foto,
            "marketing/instagram/comentarios": self.ligar_comentarios,
            "marketing/instagram/ignoradas": self.ignorar_contas,
            "marketing/instagram/direct": self.ajustar_direct,
            "marketing/instagram/direct/devolver": self.devolver_direct,
            "marketing/instagram/avisos": self.guardar_avisos,
            "marketing/instagram/avisos/remover": self.remover_avisos,
            "tv/procurar": self.procurar_tv,
            "empresas/grupos": self.grupos_whatsapp,
            "empresas/salvar": self.salvar_empresa,
            "empresas/remover": self.remover_empresa,
            "telegram/salvar": self.salvar_telegram,
            "telegram/desconectar": self.desconectar_telegram,
            "empresas/grupo/salvar": self.salvar_grupo_empresa,
            "empresas/grupo/remover": self.remover_grupo_empresa,
            "empresas/historico": self.historico_empresa,
            "empresas/relatorio/agendar": self.agendar_relatorio_empresa,
            "empresas/relatorio/remover": self.remover_relatorio_empresa,
            "empresas/relatorio/enviar": self.enviar_relatorio_empresa,
            "empresas/exportar": self.exportar_empresa,
            "empresas/apagar_dados": self.apagar_dados_empresa,
            "empresas/memoria/listar": self.memoria_empresa,
            "empresas/memoria/salvar": self.salvar_memoria_empresa,
            "empresas/memoria/remover": self.remover_memoria_empresa,
            "prospeccao/salvar": self.salvar_prospeccao,
            "prospeccao/apify": self.chave_apify,
            "prospeccao/buscar": self.buscar_prospeccao,
            "prospeccao/adicionar": self.adicionar_prospeccao,
            "prospeccao/aprovar": self.aprovar_prospeccao,
            "prospeccao/descartar": self.descartar_prospeccao,
            "tv/abrir": self.abrir_tv,
            "tv/fechar": self.fechar_tv,
            "whatsapp/desconectar": self.desconectar_whatsapp,
            "atendente/salvar": self.salvar_atendente,
            "atendente/testar": self.testar_atendente,
            "atendente/devolver": self.devolver_atendimento,
            "atendente/publicar": self.publicar_atendente,
            "atendente/sessao": self.sessao_do_atendente,
            "atendente/esquecer": self.esquecer_atendimento,
            "atendente/chave": self.chave_do_atendente,
            "atendente/chave/apagar": self.apagar_chave_do_atendente,
            "painel/vendo": self.painel_vendo,
            "chave": self.guardar_chave,
            "chave/apagar": self.apagar_chave,
            "testar": self.testar,
            "escuta/chave": self.guardar_chave_escuta,
            "escuta/apagar": self.apagar_chave_escuta,
            "escuta/testar": self.testar_chave_escuta,
            "sintese/chave": self.guardar_chave_sintese,
            "sintese/apagar": self.apagar_chave_sintese,
            "sintese/escolher": self.escolher_sintese,
            "perfil": self.salvar_perfil,
            "modulos/alterar": self.alterar_modulo,
            "modulos/perfil": self.aplicar_perfil_modulos,
            "orcamento/salvar": self.salvar_orcamento,
            "abertura": self.salvar_abertura,
            "abertura/musica/remover": self.remover_musica,
            "acesso/chave": self.guardar_chave_claude,
            "acesso/chave-codex": self.guardar_chave_codex,
            "acesso/remover": self.remover_acesso,
            "acesso/testar": self.testar_acesso,
            "conta/adicionar": self.adicionar_conta,
            "conta/remover": self.remover_conta,
            "conta/usar": self.usar_conta,
            "sessoes/agente": self.agente_das_sessoes,  # o agente das sessões novas (ADR 0153)
            "conta/entrar": self.entrar_conta,
            "conta/login/ler": self.ler_login,
            "conta/login/codigo": self.codigo_login,
            "conta/login/fechar": self.fechar_login,
            "sessao/criar": self.criar_sessao,
            "sessao/ler": self.ler_sessao,
            "sessao/trocar": self.trocar_sessao,
            "sessao/modelo": self.modelo_da_sessao,
            "sessao/conectores": self.conectores_da_sessao,
            "sessao/conectores/salvar": self.salvar_conectores_da_sessao,
            "sessao/interrompida": self.tarefa_interrompida,
            "sessao/permissao": self.permissao_da_sessao,
            "sessao/copia": lambda d: self._chamar(
                lambda: self.n.sessoes.copia(str(d.get("id", "")))
            ),
            "sessao/copia/aplicar": self.aplicar_copia,
            "sessao/copia/descartar": self.descartar_copia,
            "terminal/abrir": self.abrir_terminal,
            "terminal/ler": self.ler_terminal,
            "terminal/escrever": self.escrever_terminal,
            "terminal/tamanho": self.tamanho_terminal,
            "terminal/fechar": self.fechar_terminal,
            "sessao/arquivo": self.criar_arquivo,
            "sessao/arquivos": self.arquivos,
            "sessao/ver": self.ver_arquivo,
            "sessao/buscar": self.buscar_arquivos,
            "skill/ver": self.ver_skill,
            "skill/salvar": self.salvar_skill,
            "conector/salvar": self.salvar_conector,
            "conector/importar": self.importar_conector,
            "conector/remover": self.remover_conector,
            "conector/ligar": self.ligar_conector,
            "conector/segredo": self.segredo_conector,
            "conector/testar": self.testar_conector,
            "conectores/aplicar": self.aplicar_conectores,
            # Os apps pelo Composio (ADR 0148).
            "apps/chave": self.chave_apps,
            "apps/chave/remover": self.remover_chave_apps,
            "apps/conectar": self.conectar_app,
            "apps/desconectar": self.desconectar_app,
            "apps/remover": self.remover_app,
            "apps/permissoes": self.permissoes_app,
            "apps/ferramentas": self.ferramentas_app,
            "apps/projeto": self.projeto_apps,  # o seletor Pessoal / projeto (ADR 0149)
            "conector/entrar": self.entrar_conector,
            "conector/entrar/concluir": self.concluir_conector,
            "conector/sair": self.sair_conector,
            "conector/cliente": self.guardar_cliente_conector,
            "conector/cliente/apagar": self.apagar_cliente_conector,
            "foco/acao": self.acao_no_foco,
            "automacao/ativar": self.ativar_automacao,
            "automacao/remover": self.remover_automacao,
            "automacao/editar": self.editar_automacao,
            "memoria/mudar": self.mudar_memoria,
            "sugestao/decidir": self.decidir_sugestao,
            "skill/ligar": self.ligar_skill,
            "skill/instalar-sugerida": self.instalar_skill_sugerida,
            "skill/excluir": self.excluir_skill,
            "sessao/excluir": self.excluir_sessao,
            "sessao/renomear": self.renomear_sessao,
            "cerebro/escolher": self.escolher_cerebro,
            "cerebro/modelo": self.modelo_do_cerebro,
            "omniroute/salvar": self.salvar_omniroute,
            "atualizacoes/procurar": self.procurar_atualizacao,
            "atualizacoes/canal": self.canal_de_atualizacao,
            "atualizacoes/aplicar": self.aplicar_atualizacao,
        }

    def fluxos(self) -> dict[str, Fluxo]:
        return {
            "camera/ao-vivo": self.ao_vivo_camera,
            "navegador/tela": self.tela_do_navegador,  # a tela ao vivo do navegador (ADR 0143)
            "navegador/arquivo": navegador_arquivos.fluxo,  # o que um site gerou, para baixar
            "navegador/lote": lote.arquivos_do_lote,  # o que as linhas de um lote geraram, num zip
            "marketing/video": self.arquivo_video,
            "visual": visuais.PADRAO.fluxo,  # os visuais do chat (ADR 0138)
            "apps/logo": self.logo_app,  # o logo de um app, guardado pelo Zé (ADR 0148)
        }

    def envios(self) -> dict[str, Any]:
        return {
            "sessao/anexo": self.anexar,
            "conversa/anexo": self.anexar_conversa,
            "abertura/musica": self.enviar_musica,
            "projetos3d/imagem": self.criar_projeto_3d_com_imagem,
            "marketing/foto": self.enviar_foto,
        }

    def _chamar(self, fazer: Any) -> Any:
        try:
            return fazer()
        except (
            SessaoErro,
            arquivos.ArquivoErro,
            SkillErro,
            McpInvalido,
            JobErro,
            MemoriaErro,
        ) as erro:
            raise PedidoInvalido(str(erro)) from None
