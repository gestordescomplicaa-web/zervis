"""O mapa do Zé (ADR 0128): cada página do painel, o que ela é e como o Zé a consulta.

Caso de 24/11/2026: perguntado "está havendo disparo na prospecção?", o Zé disse que não conhecia
essa aba. Ela tinha entrado no painel sem ferramenta e sem linha no autoconhecimento. O painel é o
Zé visto de fora: toda página é uma parte dele, e ele precisa saber o que é e como ler o estado
dela, pela voz.

Regra (vigiada por `tests/test_mapa.py`): toda seção do menu do painel (`index.html`) tem uma
linha aqui, com pelo menos uma ferramenta que exista; a página que se abre por dentro de outra
(`dentro`, como a Voz em Ajustes) também. Página nova sem linha não passa no
`make check`. O texto vai para o `ze_sobre`, que o cérebro consulta sobre qualquer parte do Zé.
"""

from collections.abc import Mapping
from typing import NamedTuple

from zervis import modulos


class Pagina(NamedTuple):
    titulo: str
    o_que_e: str
    consultar: tuple[str, ...]  # as ferramentas que leem o estado dela (e agem, quando há)
    # Palavras (sem acento) que, num pedido, mandam direto ao cérebro completo, que tem as
    # ferramentas: a via rápida não sabe o estado das páginas (caso de 24/11/2026, "disparo de
    # prospecção" ficou na via rápida, que disse não conhecer a aba).
    assuntos: tuple[str, ...] = ()
    # A página de onde ela se abre, quando não está no menu (a Voz se abre em Ajustes, ADR 0135).
    dentro: str = ""


PAGINAS: dict[str, Pagina] = {
    "inicio": Pagina(
        "Início",
        "a conversa com o Zé (ADR 0136): o chat inteiro, falado ou escrito, dia a dia com a data "
        "(rolando para cima vêm os dias anteriores, ADR 0139), com as respostas, os avisos e as "
        "aprovações pedidas pelo WhatsApp, e as sugestões quando o dia começa; ao "
        "lado, o que precisa de quem usa (leads, sessões paradas, revisões), o que o Zé está "
        "fazendo agora, o foco e os números de hoje; e, quando o Zé usa o navegador, um player com "
        "a tela ao vivo dele (mini sobre o chat, lado a lado ou tela cheia), o passo atual e os "
        "botões Pausar, Assumir, Parar e Fechar (ADR 0143); Gravar passa o navegador a quem usa e "
        "grava a tarefa que ela faz, e o roteiro proposto vem num cartão no chat para salvar; "
        'uma tarefa que o Zé fez sozinho tem "Funcionou?" embaixo da resposta (Sim, Em parte, '
        "Não), e o Sim a guarda como roteiro (ADR 0145 e 0147); uma lista roda o roteiro uma vez "
        "por linha, com um cartão no chat que mostra "
        "o lote, o progresso e o relatório",
        ("ze_sobre", "atividade_buscar", "historico_buscar", "navegador_estado"),
        ("navegador", "gravacao", "gravando"),
    ),
    "imersao": Pagina(
        "Imersão",
        "a tela do Zé: o rosto, as cenas, os hologramas e as apresentações",
        ("tela_ver", "tela_agir", "tela_explicar"),
        ("imersao", "holograma", "cena"),
    ),
    "pc": Pagina(
        "Controle do PC",
        "ativa ou desativa o controle do computador (Modo Skydive), mostra as janelas abertas, "
        "captura a tela e permite que o Zé opere mouse, teclado e apps pelos comandos de voz",
        ("pc_estado", "pc_janelas", "pc_arvore", "pc_tela"),
        (
            "pc",
            "computador",
            "desktop",
            "janela",
            "janelas",
            "mouse",
            "ponteiro",
            "cursor",
            "teclado",
            "clicar",
            "digitar",
            "skydive",
            "atalho",
            "clipboard",
        ),
    ),
    "foco": Pagina(
        "Foco",
        "as frentes de trabalho de quem usa: a atual, as ativas, as paradas e as ideias",
        ("foco_ver",),
        ("foco", "frente", "frentes"),
    ),
    "sessoes": Pagina(
        "Sessões",
        "as sessões de código com os agentes (Claude, Codex), o que cada uma fez e o estado",
        ("sessoes_listar", "sessao_ler", "tarefas_ver"),
        ("sessao", "sessoes", "tarefa", "tarefas"),
    ),
    "automacoes": Pagina(
        "Automações",
        "lembretes, perguntas agendadas, artigos, vídeos, carrosséis e ligações que o Zé roda "
        "sozinho; cada uma se edita (quando, os temas, publicar sozinho)",
        ("automacoes_listar",),
        ("automacao", "automacoes", "lembrete", "lembretes", "agendado", "agendada"),
    ),
    "canais": Pagina(
        "Canais",
        "os canais de mensagem conectados ao Zérvis em abas: WhatsApp (pessoal e atendimento), "
        "bot do Telegram e Instagram",
        ("whatsapp_conversas", "whatsapp_leads", "redes_situacao", "instagram_perfil"),
        (
            "canal",
            "canais",
            "telegram",
            "whatsapp",
            "zap",
            "instagram",
            "insta",
        ),
    ),
    "atendimento": Pagina(
        "Redes sociais",
        "o WhatsApp conectado (caixa, leads, prioridade), o Instagram e o funil de comentários "
        "e direct, e o agente que atende clientes",
        ("whatsapp_conversas", "whatsapp_leads", "redes_situacao", "instagram_perfil"),
        (
            "whatsapp",
            "zap",
            "instagram",
            "insta",
            "comentario",
            "comentarios",
            "comentou",
            "direct",
            "lead",
            "leads",
            "atendente",
        ),
        dentro="canais",
    ),
    "empresas": Pagina(
        "Empresas",
        "as empresas que quem usa gere, com o grupo de WhatsApp e a vitrine de cada uma",
        ("empresas_listar",),
        ("empresas", "grupo", "grupos", "vitrine"),
    ),
    "projetos3d": Pagina(
        "Projetos 3D",
        "peças para imprimir, a prévia em holograma e a impressora",
        ("projetos3d_listar", "impressora_status"),
        ("impressora", "impressao", "imprimir", "3d"),
    ),
    "dispositivos": Pagina(
        "Dispositivos",
        "os aparelhos da casa ligados ao Zé (câmera, impressora, TV)",
        ("dispositivos_listar",),
        ("dispositivo", "dispositivos", "camera", "tv"),
    ),
    "marketing": Pagina(
        "Marketing",
        "o site e o blog (por PR), os posts e os vídeos do Instagram, as métricas do site e o "
        "funil do Instagram",
        ("marketing_situacao", "marketing_posts", "marketing_videos", "site_google"),
        (
            "marketing",
            "blog",
            "artigo",
            "artigos",
            "post",
            "posts",
            "reels",
            "video",
            "videos",
            "carrossel",
        ),
    ),
    "prospeccao": Pagina(
        "Prospecção",
        "empresas da cidade achadas no Google Maps, quem decide em cada uma, a nota, a mensagem "
        "e o envio pelo WhatsApp no limite do dia",
        ("prospeccao_situacao",),
        (
            "prospeccao",
            "prospectar",
            "prospectando",
            "prospectadas",
            "disparo",
            "disparos",
            "disparando",
            "abordagem",
            "abordagens",
        ),
    ),
    "pesquisas": Pagina(
        "Pesquisas",
        "tudo o que o Zé pesquisou, com as fontes",
        ("pesquisas_guardadas", "pesquisa_guardada"),
        ("pesquisas", "pesquisa"),
        dentro="memoria",
    ),
    "memoria": Pagina(
        "Memória",
        "o que o Zé lembra de quem usa e de si, além das pesquisas salvas na aba Pesquisas",
        ("memoria", "historico_buscar", "pesquisas_guardadas"),
        ("memoria", "lembra"),
    ),
    "integracoes": Pagina(
        "Integrações",
        "hub de integrações em abas: Conectores MCP, Apps Composio e Skills e Navegador",
        ("conectores_listar", "apps_listar", "skills_ver"),
        ("integracao", "integracoes", "mcp", "composio"),
    ),
    "skills": Pagina(
        "Skills",
        "os procedimentos do jeito de quem usa e as sugestões; e os roteiros do navegador, "
        "tarefas aprendidas quando deram certo ou gravadas por quem usa, que o Zé repete com "
        'outros valores, sem o modelo a cada clique, com o placar do "Funcionou?", as '
        "observações e os tokens da primeira vez e por uso (ADR 0145 e 0147)",
        ("skills_ver", "sugestoes_listar", "roteiro_usar"),
        ("skill", "skills", "roteiro", "roteiros"),
        dentro="integracoes",
    ),
    "apps": Pagina(
        "Apps",
        "as contas de outros serviços que o Zé usa nas tarefas (Gmail, Notion, Google Calendar, "
        "WhatsApp e mais de 2 mil), conectadas pelo Composio com a chave de projeto de quem usa: "
        "o que está conectado, várias contas por app com nome (pessoal, trabalho), as expiradas "
        "para reconectar e as permissões de cada app (Ler e Agir: livre, pede aprovação ou "
        "bloqueada, também por ferramenta); conectar é pelo login do serviço, na página "
        "(ADR 0148); um seletor escolhe de quem são as contas: Pessoal (na conversa com o Zé) "
        "ou um projeto (as contas do cliente, só nas sessões de código dele, ADR 0149)",
        ("apps_listar", "app_ferramentas", "app_executar"),
        ("app", "apps", "composio", "gmail", "notion"),
        dentro="integracoes",
    ),
    "conectores": Pagina(
        "Conectores",
        "as integrações com outros sistemas (n8n, navegador e outros)",
        ("conectores_listar",),
        ("conector", "conectores", "n8n", "integracao", "integracoes"),
        dentro="integracoes",
    ),
    "atividade": Pagina(
        "Atividade",
        "tudo o que o Zé executou, de qualquer parte, com o resultado e as falhas",
        ("atividade_buscar",),
        ("atividade", "aconteceu", "falhou", "falhas", "executou", "evento", "eventos"),
    ),
    "melhorias": Pagina(
        "Autodesenvolvimento",
        "o diagnóstico do que deu errado e as melhorias do próprio código, por PR",
        ("ze_sobre", "modo_manutencao"),
        ("autodesenvolvimento", "manutencao", "melhoria", "melhorias"),
    ),
    "ajustes": Pagina(
        "Ajustes",
        "tudo o que se configura no Zé, por assunto e com busca: perfil, modelos, voz, conectores, "
        "redes sociais, marketing, prospecção e atualizações",
        ("ze_sobre",),
        ("ajuste", "ajustes", "configuracao", "configuracoes"),
    ),
    "perfil": Pagina(
        "Perfil",
        "o nome, o jeito de quem usa, o fuso e a abertura do dia",
        ("ze_sobre",),
        dentro="ajustes",
    ),
    "modelos": Pagina(
        "Modelos",
        "a central única de IA do Zé (ADR 0161): quem faz o quê em cada papel, a fila ordenável "
        "do Switch Auto, as contas de assinatura, chaves de API, orçamento mensal, respostas "
        "rápidas, reconhecimento de fala e APIs auxiliares",
        ("ze_sobre",),
        ("modelo", "modelos", "switch", "provedor", "provedores", "assinatura", "opencode"),
    ),
    "voz": Pagina(
        "Voz",
        "a voz do Zé, o modo de fala, a ativação, os avisos e o acesso pelo celular",
        ("ze_sobre",),
        dentro="ajustes",
    ),
    "atualizacoes": Pagina(
        "Atualizações",
        "as versões novas do Zé e de onde vêm",
        ("atualizacoes_ver",),
        ("atualizacao", "atualizacoes", "versao"),
        dentro="ajustes",
    ),
    "modulos": Pagina(
        "Módulos",
        "os módulos opcionais fora do núcleo (quais estão ativos e quais estão desativados)",
        ("ze_sobre",),
        ("modulo", "modulos", "opcional", "opcionais"),
        dentro="ajustes",
    ),
}


def assuntos() -> frozenset[str]:
    """Todas as palavras que mandam um pedido ao cérebro completo (a via rápida usa)."""
    return frozenset(w for p in PAGINAS.values() for w in p.assuntos)


def texto(ativos: Mapping[str, bool] | None = None) -> str:
    """As páginas, para o `ze_sobre`: o Zé sabe que cada uma é parte dele e como lê-la."""
    linhas = [
        "## As minhas páginas (o painel)",
        "Cada página é uma parte de mim. Perguntado sobre qualquer uma, consulte a ferramenta dela "
        "(entre parênteses) e responda com o que vier; o que aconteceu em qualquer parte está em "
        "atividade_buscar. Nunca diga que não conhece uma página.",
    ]
    linhas += [
        f"- **{p.titulo}**{f' (em {PAGINAS[p.dentro].titulo})' if p.dentro else ''} "
        f"({', '.join(p.consultar)}): {p.o_que_e}."
        for chave, p in PAGINAS.items()
        if modulos.pagina_ativa(chave, ativos)
    ]
    if ativos is not None and (fora := modulos.desativados(ativos)):
        nomes = ", ".join(m.nome for m in fora)
        linhas.append(
            f"- **Módulos opcionais desativados** (ativáveis em Ajustes → Módulos): {nomes}."
        )
    return "\n".join(linhas)
