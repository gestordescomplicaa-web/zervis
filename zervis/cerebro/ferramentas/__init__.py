"""Servidor MCP `jarvis` dentro do processo (docs/04-arquitetura.md): sessões, memória e histórico.

Cada grupo de ferramentas mora no seu módulo (sessões, aprendizado, automacoes, sistema, tela,
manutencao, navegador, conectores, apps, atualizacoes, pesquisa, profunda, modelos, imagens,
whatsapp, instagram, prospeccao, paginas); aqui ficam a montagem, a lista do que passa sem
perguntar e os ganchos do ClaudeBrain.

Leitura (projetos, situação, saída) passa sem perguntar; delegar, responder a um agente, criar
projeto, abrir frente, mudar status e renomear passam pela aprovação falada do `can_use_tool`.
Apagar não existe aqui de propósito: excluir uma sessão é no painel (decisão de 06/10/2026).
"""

import dataclasses
import time
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

from claude_agent_sdk import McpSdkServerConfig, SdkMcpTool, create_sdk_mcp_server

from zervis import atividade, metricas_site, modulos
from zervis import visuais as visuais_do_chat
from zervis.automacoes.jobs import Jobs
from zervis.cerebro.ferramentas import anexos as g_anexos
from zervis.cerebro.ferramentas import apps as g_apps
from zervis.cerebro.ferramentas import aprendizado as g_aprendizado
from zervis.cerebro.ferramentas import atualizacoes as g_atualizacoes
from zervis.cerebro.ferramentas import automacoes as g_automacoes
from zervis.cerebro.ferramentas import camera as g_camera
from zervis.cerebro.ferramentas import conectores as g_conectores
from zervis.cerebro.ferramentas import desktop as g_desktop
from zervis.cerebro.ferramentas import dispositivos as g_dispositivos
from zervis.cerebro.ferramentas import imagens as g_imagens
from zervis.cerebro.ferramentas import instagram as g_instagram
from zervis.cerebro.ferramentas import manutencao as g_manutencao
from zervis.cerebro.ferramentas import marketing as g_marketing
from zervis.cerebro.ferramentas import metricas as g_metricas
from zervis.cerebro.ferramentas import modelos as g_modelos
from zervis.cerebro.ferramentas import navegador as g_navegador
from zervis.cerebro.ferramentas import paginas as g_paginas
from zervis.cerebro.ferramentas import pesquisa as g_pesquisa
from zervis.cerebro.ferramentas import profunda as g_profunda
from zervis.cerebro.ferramentas import projetos3d as g_projetos3d
from zervis.cerebro.ferramentas import prospeccao as g_prospeccao
from zervis.cerebro.ferramentas import sessoes as g_sessoes
from zervis.cerebro.ferramentas import sistema as g_sistema
from zervis.cerebro.ferramentas import sobre as g_sobre
from zervis.cerebro.ferramentas import tarefas as g_tarefas
from zervis.cerebro.ferramentas import tela as g_tela
from zervis.cerebro.ferramentas import tela_tv as g_tela_tv
from zervis.cerebro.ferramentas import visuais as g_visuais
from zervis.cerebro.ferramentas import whatsapp as g_whatsapp
from zervis.cerebro.ferramentas.comum import _mudanca, _skill_nova
from zervis.habilidades import revisao
from zervis.habilidades.diario import Diario
from zervis.habilidades.skills import SkillErro, Skills
from zervis.impressora3d import Impressora3D
from zervis.memoria import anexos as anexos_do_chat
from zervis.memoria.curta import Memoria, MemoriaErro
from zervis.oficina.manutencao import Manutencao
from zervis.oficina.sessoes import Sessoes
from zervis.oficina.tarefas import Tarefas
from zervis.pesquisa.buscador import Buscador
from zervis.pesquisa.guardadas import Guardadas
from zervis.pesquisa.saude import Vigia
from zervis.projetos3d import Projetos3D
from zervis.redes.instagram import Instagram
from zervis.rosto import andamento
from zervis.rosto.tela import Tela
from zervis.sistema.politica import Sistema
from zervis.tv import TelaTV

SERVIDOR = "jarvis"
LEITURA = [
    "sessoes_listar",
    "sessao_ler",
    "sessao_renomear",  # só o nome da sessão; nada roda
    "tarefas_ver",  # só os estados e as conferências (ADR 0150); criar e parar pedem o sim
    "historico_buscar",
    "historico_ler",
    "skills_ver",
    "sugestoes_listar",
    "sugestao_descartar",
    "automacoes_listar",
    "sistema_buscar",
    "sistema_estado",
    "pc_estado",
    "pc_janelas",
    "pc_arvore",
    "pc_arquivos_recentes",
    "pc_tela",
    "pc_controle_parar",  # kill switch instantâneo: parar nunca pede permissão
    "automacao_lembrete",  # o usuário pediu o lembrete; perguntar "posso?" de novo seria ruído
    "tela_ver",
    "tela_agir",  # só a própria tela do Zé: abrir, mostrar, zoom, tema; tudo reversível
    "tela_explicar",  # uma cena animada na própria tela; some com a tecla A ou outra cena
    "janela_fechar",  # fechar a própria janela apaga a câmera; abrir (acende) pede confirmação
    "navegador_continuar",  # o resto de uma página que o Zé já leu (só leitura)
    "navegador_estado",
    "navegador_cofre_listar",  # o navegador ao lado da conversa: a página, o controle e os passos
    "navegador_esconder",  # só tira a janela do navegador da frente; a página continua
    "navegador_gravar",  # passa o navegador a quem usa e grava o que ela faz; nada sai dele
    "navegador_gravacao_concluir",  # só propõe o roteiro no chat; salvar é de quem usa
    "navegador_resultado",  # o "Funcionou?" pela voz; guardar o roteiro é o sim de quem usa
    "navegador_anexar",  # só copia, para a pasta do navegador, um anexo que quem usa mandou
    "navegador_comprovante",  # só o print da página de agora, para o chat
    "navegador_ver_front",  # só leitura de localhost (console, rede, DOM e print)
    "roteiro_lote",  # só monta a lista e mostra o cartão; rodar pede o sim
    "conectores_listar",
    "apps_listar",  # os apps do Composio (ADR 0148); executar passa pela permissão do app
    "app_ferramentas",
    "conector_testar",  # sobe só o que a pessoa aprovou ao cadastrar
    "atualizacoes_ver",  # só lê; atualizar é no painel
    "ze_sobre",  # o retrato do próprio Zé, sem segredos (ADR 0043)
    "internet_pesquisar",  # só lê a internet, numa consulta à parte (ADR 0044)
    "modelo3d_buscar",  # só lê um acervo livre de modelos (ADR 0049)
    "modelo3d_baixar",  # só grava no próprio Acervo, de uma fonte permitida, e mostra na tela
    "imagem_buscar",  # só lê a Wikimedia (ADR 0058)
    "imagem_baixar",  # só grava no próprio Acervo, da Wikimedia, com o crédito
    "pagina_capturar",  # o print de uma página pública, atrás da trava de rede
    "whatsapp_conversas",  # só lê a caixa de entrada (ADR 0054); responder pede o sim
    "whatsapp_ler",
    "whatsapp_buscar",  # só lê o arquivo do WhatsApp (ADR 0056); esquecer pede o sim
    "whatsapp_contatos",  # só lê a agenda do celular que o WhatsApp sincroniza
    "whatsapp_ligacoes",  # só lê as ligações que o agente atendeu
    "whatsapp_ligacao",  # a resposta a "pode atender?": o sim (ou o não) já é a decisão dele
    "whatsapp_leads",  # só lê os leads esperando resposta (ADR 0053)
    "whatsapp_ja_vi",  # só para um lembrete
    "whatsapp_prioridade",  # só muda quem o Zé vigia (ADR 0055); nada sai para ninguém
    "instagram_perfil",  # o Instagram é só leitura (ADR 0057)
    "instagram_posts",
    "pesquisa_profunda",  # só lê a internet pelo buscador próprio e a trava (ADR 0059)
    "pagina_ler",
    "empresa_cnpj",  # só lê o cadastro público da Receita
    "pesquisas_guardadas",  # só lê as pesquisas já feitas (ADR 0060)
    "pesquisa_guardada",
    "fontes_saude",  # só testa as fontes com pedidos pequenos
    "projetos3d_listar",  # só lê a pasta dos projetos 3D (ADR 0082)
    "projeto3d_mostrar",  # só a prévia no próprio Acervo e a própria tela; criar pede o sim
    "projeto3d_fatiar",  # só prepara o arquivo na pasta do projeto (ADR 0083); imprimir pede o sim
    "impressora_status",  # só lê a impressora; os comandos e imprimir pedem o sim
    "impressora_foto",  # só a câmera da impressora (ADR 0085)
    "camera_foto",  # foto sob pedido; não é enviada automaticamente
    "camera_movimentos",  # consulta as fotos locais da câmera (plano-camera)
    "dispositivos_listar",  # só lê o estado dos aparelhos da casa (ADR 0089)
    "marketing_posts",  # só lista os posts do Instagram; criar, refazer e publicar pedem o sim
    "marketing_videos",  # só lista os vídeos (ADR 0109); criar e publicar pedem o sim
    "marketing_situacao",  # só lê o site, o blog e os PRs (ADR 0091); pedir e o PR pedem o sim
    "site_google",  # as métricas do site são só leitura (ADR 0094)
    "site_visitas",
    "camera_conversas",  # só lê o histórico das conversas pela câmera (ADR 0088)
    # Abrir e encerrar a conversa pela câmera é pedido de quem usa; o Zé de lá só conversa,
    # isolado na Central (sem ferramentas nem memória): ADR 0088.
    "camera_atender",
    "camera_encerrar",
    "prospeccao_situacao",  # só lê a Prospecção (ADR 0128); aprovar, enviar e ajustar pedem o sim
    "empresas_listar",  # só lê o cadastro das empresas
    "redes_situacao",  # só lê o funil do Instagram
    "atividade_buscar",  # só lê a Atividade: todo acontecimento do Zé
    "tela_tv_mostrar",  # o Modo TV (ADR 0084): o navegador da TV de quem usa; fechar volta atrás
    "tela_tv_fechar",
    "anexo_ler",  # só lê o que quem usa anexou no chat (ADR 0137)
    "visual_criar",  # só grava um visual, que roda isolado, sem rede nem o painel (ADR 0138)
]
LIVRES = [f"mcp__{SERVIDOR}__{nome}" for nome in LEITURA]

# Entrada de fora (plano de maturidade, Frente 2): as ferramentas cuja resposta traz texto de
# terceiros, e de onde. Depois de uma delas, o turno é "de fora": nada se executa sem a
# aprovação falada (`ClaudeBrain.viu`). Conectores de outros servidores (n8n, o navegador)
# também contam.
DE_FORA = {
    "whatsapp_conversas": "as conversas do WhatsApp",
    "whatsapp_ler": "uma conversa do WhatsApp",
    "whatsapp_buscar": "o arquivo do WhatsApp",
    "whatsapp_leads": "os leads do WhatsApp",
    "whatsapp_ligacoes": "o que foi falado nas ligações",
    "internet_pesquisar": "a internet",
    "pesquisa_profunda": "a internet",
    "pagina_ler": "uma página da internet",
    "pagina_capturar": "uma página da internet",
    "navegador_continuar": "uma página da internet",
    "navegador_estado": "uma página da internet",  # o título e o endereço vêm da página
    "navegador_ver_front": "uma página local do navegador",
    "pc_janelas": "os títulos das janelas do computador",
    "pc_arvore": "os elementos da janela do computador",
    "pc_arquivos_recentes": "os nomes de arquivos locais do computador",
    "pc_tela": "uma captura da tela do computador",
    "pesquisa_guardada": "uma pesquisa guardada",
    "instagram_perfil": "o Instagram",
    "instagram_posts": "o Instagram",
    "site_google": "as buscas do Google",  # o que estranhos digitaram no Google
    "site_visitas": "o Google Analytics",  # qualquer um manda página falsa ao GA4
    "historico_buscar": "o histórico",
    "historico_ler": "o histórico",
    "sessao_ler": "a resposta de uma sessão de código",
    "prospeccao_situacao": "as empresas da prospecção",  # nomes, avaliações e respostas
    "redes_situacao": "os comentários do Instagram",
    "atividade_buscar": "a Atividade",  # guarda textos enviados e recebidos
    "anexo_ler": "um anexo do chat",  # pode ser o documento de outra pessoa (ADR 0137)
    "app_executar": "um app conectado",  # um e-mail, uma página do Notion (ADR 0148)
}
EMBUTIDAS_DE_FORA = {"WebSearch": "a internet", "WebFetch": "uma página da internet"}
# As livres que mudam alguma coisa (as outras só leem): num turno de fora, pedem a aprovação.
COM_EFEITO = frozenset(
    f"mcp__{SERVIDOR}__{nome}"
    for nome in (
        "automacao_lembrete",
        "sugestao_descartar",
        "conector_testar",
        "modelo3d_baixar",
        "imagem_baixar",
        "projeto3d_mostrar",
        "projeto3d_fatiar",
        "tela_tv_mostrar",
        "whatsapp_ja_vi",
        "whatsapp_prioridade",
    )
)


def de_fora(nome: str) -> str:
    """De onde vem o texto de terceiros que a ferramenta devolve ("" se não traz nenhum)."""
    if nome.startswith(f"mcp__{SERVIDOR}__"):
        return DE_FORA.get(nome.removeprefix(f"mcp__{SERVIDOR}__"), "")
    if nome.startswith("mcp__"):
        return f"o conector {nome.split('__')[1]}"
    return EMBUTIDAS_DE_FORA.get(nome, "")


SKILL_ESCRITA = {f"mcp__{SERVIDOR}__skill_criar", f"mcp__{SERVIDOR}__skill_corrigir"}


def prechecagem(memoria: Memoria, skills: Skills | None = None) -> Any:
    """Para o ClaudeBrain: recusa sem perguntar ao usuário o que já não seria aceito."""

    def prechecar(nome: str, entrada: dict[str, Any]) -> str | None:
        from zervis.sistema import desktop as desktop_pc

        if motivo := desktop_pc.PADRAO.prechecar(nome, entrada):
            return motivo
        try:
            if nome == f"mcp__{SERVIDOR}__memoria":
                memoria.resultado(_mudanca(entrada))
            elif nome in SKILL_ESCRITA and skills is not None:
                _skill_nova(skills, entrada)
        except MemoriaErro as erro:
            return f"A memória não aceitou: {erro}"
        except SkillErro as erro:
            return f"A skill não foi aceita: {erro}"
        return None

    return prechecar


APROVAR_SUGESTAO = f"mcp__{SERVIDOR}__sugestao_aprovar"


def mostrador(skills: Skills, apresentar: Any, pendencias: revisao.Pendencias | None = None) -> Any:
    """Para o ClaudeBrain: o diff de uma skill vai para o Barehands enquanto a fala pergunta."""

    def mostrar(nome: str, entrada: dict[str, Any]) -> None:
        if nome in SKILL_ESCRITA:
            alvo = str(entrada.get("nome", ""))
            apresentar(f"Skill {alvo}", skills.diff(alvo, _skill_nova(skills, entrada)))
        elif nome == APROVAR_SUGESTAO and pendencias is not None:
            p = pendencias.achar(str(entrada.get("id", "")))
            if p is not None and p.tipo == "skill":
                alvo = p.dados["nome"]
                apresentar(f"Skill {alvo}", skills.diff(alvo, p.dados.get("final", "")))

    return mostrar


def descritor(pendencias: revisao.Pendencias) -> Any:
    """Para o ClaudeBrain: a frase da aprovação de uma sugestão diz o que ela é, e uma escrita
    na memória depois de ler dados externos avisa explicitamente a origem."""

    def descrever_extra(nome: str, entrada: dict[str, Any]) -> str | None:
        from zervis.sistema import desktop as desktop_pc

        if texto_pc := desktop_pc.PADRAO.descrever(nome, entrada):
            return texto_pc
        if nome == f"mcp__{SERVIDOR}__memoria":
            from zervis.memoria import protecao

            aviso = protecao.PADRAO.aviso_memoria()
            if not aviso:
                return None
            resumo = revisao.resumo_da_memoria(_mudanca(entrada))
            return f"Vou {resumo}.{aviso}"
        if nome != APROVAR_SUGESTAO:
            return None
        p = pendencias.achar(str(entrada.get("id", "")))
        if p is None:
            return None
        tela = " O texto está no Barehands." if p.tipo == "skill" else ""
        return f"Vou {p.resumo}.{tela}"

    return descrever_extra


def servidor(ferramentas: list[SdkMcpTool[Any]]) -> McpSdkServerConfig:
    return create_sdk_mcp_server(SERVIDOR, tools=ferramentas)


def montar(
    sessoes: Sessoes | None,
    memoria: Memoria,
    skills: Skills,
    pendencias: revisao.Pendencias | None = None,
    jobs: Jobs | None = None,
    sistema: Sistema | None = None,
    diario: Diario | None = None,
    tela: Tela | None = None,
    manutencao: Manutencao | None = None,
    sobre: Callable[[], str] | None = None,
    pesquisar: Callable[[str], Awaitable[str]] | None = None,
    acervo: Path | None = None,
    leads: g_whatsapp.Nucleo | None = None,
    instagram: Instagram | None = None,
    buscador: Buscador | None = None,
    vigia: Vigia | None = None,
    pesquisas: Guardadas | None = None,
    projetos: Projetos3D | None = None,
    impressora: Impressora3D | None = None,
    tela_tv: TelaTV | None = None,
    camera_dispositivo: Any = None,
    vigia_camera: Any = None,
    mostrar_camera: Callable[[Path, str], str] | None = None,
    conversa_camera: tuple[Callable[[], str], Callable[[], str]] | None = None,
    tarefas: Tarefas | None = None,
    modulos_ativos: Mapping[str, bool] | None = None,
) -> list[SdkMcpTool[Any]]:
    """As ferramentas do servidor `jarvis` (a pasta do Zé lista os nomes como conexões),
    cada uma registrada na atividade ao rodar (ADR 0025)."""
    grupos = por_grupo(
        sessoes, memoria, skills, pendencias, jobs, sistema, diario, tela, manutencao, sobre,
        pesquisar, acervo, leads, instagram, buscador, vigia, pesquisas, projetos, impressora,
        tela_tv, camera_dispositivo, vigia_camera, mostrar_camera, conversa_camera, tarefas,
        modulos_ativos,
    )  # fmt: skip
    return [f for fs in grupos.values() for f in fs]


def por_grupo(
    sessoes: Sessoes | None,
    memoria: Memoria,
    skills: Skills,
    pendencias: revisao.Pendencias | None = None,
    jobs: Jobs | None = None,
    sistema: Sistema | None = None,
    diario: Diario | None = None,
    tela: Tela | None = None,
    manutencao: Manutencao | None = None,
    sobre: Callable[[], str] | None = None,
    pesquisar: Callable[[str], Awaitable[str]] | None = None,
    acervo: Path | None = None,
    leads: g_whatsapp.Nucleo | None = None,
    instagram: Instagram | None = None,
    buscador: Buscador | None = None,
    vigia: Vigia | None = None,
    pesquisas: Guardadas | None = None,
    projetos: Projetos3D | None = None,
    impressora: Impressora3D | None = None,
    tela_tv: TelaTV | None = None,
    camera_dispositivo: Any = None,
    vigia_camera: Any = None,
    mostrar_camera: Callable[[Path, str], str] | None = None,
    conversa_camera: tuple[Callable[[], str], Callable[[], str]] | None = None,
    tarefas: Tarefas | None = None,
    modulos_ativos: Mapping[str, bool] | None = None,
) -> dict[str, list[SdkMcpTool[Any]]]:
    """As mesmas ferramentas, por grupo (o módulo de cada uma): o Zé diz o que sabe fazer por
    área (ADR 0045). Grupo sem ferramenta (o serviço não existe aqui) ou de módulo opcional
    desligado (ADR 0158) fica de fora."""
    fora = modulos.grupos_desligados(modulos_ativos) if modulos_ativos is not None else frozenset()
    grupos = {
        "sessoes": g_sessoes.ferramentas(sessoes),
        "tarefas": g_tarefas.ferramentas(sessoes, tarefas),
        "tela": g_tela.ferramentas(tela),
        "sistema": g_sistema.ferramentas(sistema),
        "desktop": g_desktop.ferramentas(),
        "automacoes": g_automacoes.ferramentas(jobs),
        "aprendizado": g_aprendizado.ferramentas(memoria, skills, pendencias, diario),
        "manutencao": g_manutencao.ferramentas(manutencao),
        "navegador": g_navegador.ferramentas(skills, jobs),
        "conectores": g_conectores.ferramentas(),
        "apps": g_apps.ferramentas(),
        "atualizacoes": g_atualizacoes.ferramentas(),
        "sobre": g_sobre.ferramentas(sobre),
        "pesquisa": g_pesquisa.ferramentas(pesquisar),
        "profunda": g_profunda.ferramentas(buscador, vigia, pesquisar, pesquisas),
        "modelos": g_modelos.ferramentas(acervo, tela),
        "imagens": g_imagens.ferramentas(acervo),
        "whatsapp": g_whatsapp.ferramentas(leads),
        "instagram": g_instagram.ferramentas(instagram),
        "projetos3d": g_projetos3d.ferramentas(projetos, sessoes, tela, acervo, impressora),
        "marketing": g_marketing.ferramentas(sessoes, jobs),
        "metricas": g_metricas.ferramentas(metricas_site.PADRAO),
        "tela_tv": g_tela_tv.ferramentas(tela_tv, projetos),
        "dispositivos": g_dispositivos.ferramentas(
            camera_dispositivo, vigia_camera, impressora, tela_tv
        ),
        "camera": g_camera.ferramentas(
            camera_dispositivo, vigia_camera, mostrar_camera, *(conversa_camera or (None, None))
        ),
        "prospeccao": g_prospeccao.ferramentas(),
        "paginas": g_paginas.ferramentas(),
        "anexos": g_anexos.ferramentas(anexos_do_chat.PADRAO),
        "visuais": g_visuais.ferramentas(visuais_do_chat.PADRAO),
    }
    return {
        nome: [auditada(f) for f in fs] for nome, fs in grupos.items() if fs and nome not in fora
    }


def auditada(ferramenta: SdkMcpTool[Any]) -> SdkMcpTool[Any]:
    """A mesma ferramenta, registrando na atividade o que fez, como foi autorizada e o resultado."""
    original = ferramenta.handler

    async def registrar(entrada: dict[str, Any]) -> dict[str, Any]:
        inicio = time.monotonic()
        titulo = atividade.titulo_da_ferramenta(ferramenta.name, entrada)
        como = atividade.PADRAO.autorizacao(ferramenta.name)
        andamento.PADRAO.ferramenta(ferramenta.name)  # a barra de carregamento (ADR 0064)
        try:
            resposta = await original(entrada)
        except Exception as erro:
            andamento.PADRAO.pensando()
            atividade.PADRAO.registrar(
                "falha", titulo, ferramenta=ferramenta.name, entrada=entrada, autorizacao=como,
                erro=f"{type(erro).__name__}: {erro}",
            )  # fmt: skip
            raise
        andamento.PADRAO.pensando()
        textos = [c.get("text", "") for c in resposta.get("content", []) if isinstance(c, dict)]
        atividade.PADRAO.registrar(
            "falha" if resposta.get("is_error") else "execucao",
            titulo,
            ferramenta=ferramenta.name,
            entrada=entrada,
            autorizacao=como,
            resultado=" ".join(textos).strip(),
            duracao_ms=round((time.monotonic() - inicio) * 1000),
        )
        return resposta

    return dataclasses.replace(ferramenta, handler=registrar)
