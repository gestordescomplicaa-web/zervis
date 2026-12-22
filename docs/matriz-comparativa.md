# Matriz comparativa: Hermes, OpenClaw e Zérvis

Data: 15/10/2026, com a coluna do Zérvis revisada em **21/12/2026 (v0.9.1)** — incluindo
navegador com roteiros/lotes/cofre, Harness Corporativo multi-empresa no WhatsApp, paridade
universal de cérebros (Claude, Codex, Antigravity, API e local), tarefas conferidas, Apps via
Composio, isolamento com rede própria e `seccomp`, imagem Docker e avaliação roteirizada sem
tokens. Norte do [roteiro](roteiro.md): o que cada agente faz que os outros não fazem, para
decidir o que entra no Zérvis com base em referência, e não em ideias soltas. Revisar a cada
etapa concluída.

O objetivo do Zérvis é ser o melhor assistente pessoal de trabalho: o funcionário e o gerente que
uma empresa gostaria de ter. Por isso, além das funções, a matriz olha o que esse papel exige
(seção 4).

**Método.** Hermes e OpenClaw: documentação oficial (15/10/2026), sem instalar nem executar.
Zérvis: o que está no código (`zervis/`, v0.9.1) e validado na porta de qualidade (`make check`).
Medições iniciais na [auditoria de 14/10](auditoria/funcionalidades-e-desempenho-2026-10-14.md) e
números agregados atuais em [placar.md](placar.md).

Legenda: **●** tem · **◐** parcial ou sem validação · **—** não tem ou não documentado.

## 1. Funções lado a lado

### Voz

| Função | Hermes | OpenClaw | Zérvis (v0.9.1) |
|---|---|---|---|
| Conversa por voz em tempo real | ● terminal e mensageiros | ● Talk Mode | ● LiveKit + Deepgram + corte de fala (*barge-in*) |
| Palavra de ativação | ● "Hey Hermes" | ● Voice Wake nos apps | ● "Ei Zé" universal e treino com a voz de quem usa |
| Interromper a fala do agente | — | — | ● |
| Fim de turno pela entonação | — | — | ● detector multilíngue (LiveKit) |
| Voz local, sem nuvem | ◐ dez provedores de TTS | ◐ vários provedores de TTS | ● Piper no próprio processo (e Fish/ElevenLabs opcionais) |
| Transcrever mensagem de voz | ● | ● | ● áudio na conversa com o Zé pelo WhatsApp (ADR 0103) |
| Voz pelo celular | ● pelos mensageiros | ● apps iOS e Android | ● app Android Zé Voz (tela bloqueada) e navegador HTTPS |
| Pausar a música enquanto conversa | — | — | ● |

### Canais e acesso

| Função | Hermes | OpenClaw | Zérvis (v0.9.1) |
|---|---|---|---|
| Conversar pelos mensageiros | ● Telegram, Discord, Slack, WhatsApp, Signal, e-mail | ● mais de 25 (WhatsApp, Telegram, Slack, Teams, iMessage, Signal, SMS...) | ● WhatsApp (conversa pessoal com aprovação no painel — ADR 0102/0104) |
| Grupos com ativação por menção | — | ● | ● Harness Corporativo multi-empresa por menção, vitrine e conectores por setor (ADR 0108/0160) |
| Pareamento de remetentes desconhecidos | ● | ● | ● lista de autorizados por grupo e remetente autorizado na conversa |
| Painel web | ◐ aplicativo de desktop | ● Control UI e WebChat | ● painel completo em módulos ES, sem build |
| Apps nativos | ◐ Windows e macOS | ● macOS, iOS, Android, Windows | ◐ app Android de voz; painel web nos demais |
| Acesso de fora com segurança | ● pelos mensageiros | ● SSH, Tailscale, token ou senha | ● túnel Cloudflare com senha e TOTP; Tailscale |
| API compatível com OpenAI | ● | ● | — |
| Integração com IDE (ACP) | ● VS Code, Zed, JetBrains | — | — |

### Modelos e contas

| Função | Hermes | OpenClaw | Zérvis (v0.9.1) |
|---|---|---|---|
| Vários provedores | ● mais de 300 modelos | ● Anthropic, OpenAI, Google e outros | ● Claude, Codex, Antigravity (Google), API (Gemini, OpenAI, Anthropic, OpenRouter), OmniRoute, Ollama |
| Usar a assinatura (sem chave de API) | ◐ Nous Portal | ● OAuth de assinatura | ● Claude Code, Codex e Antigravity logados |
| Modelos locais (Ollama, vLLM) | ● endpoints próprios | ● | ● Ollama / local com ferramentas e política única (ADR 0154/0155) |
| Alternativa automática se o provedor falhar | ● | ◐ | ● fallback e switch-auto antes de agir, sem repetir efeitos |
| Várias contas do mesmo agente | ● pool de chaves | — | ● contas por agente, com cota restante |
| Via rápida para respostas curtas | — | — | ● |

### Memória e aprendizado

| Função | Hermes | OpenClaw | Zérvis (v0.9.1) |
|---|---|---|---|
| Memória entre conversas | ● MEMORY.md e USER.md | ● local | ● curta (com validade e arquivo, ADR 0098), longa e por projeto (`ai-memory`) |
| Busca no histórico | ● FTS5 com resumo | ◐ | ● FTS5 em SQLite e histórico pelo `ai-memory` |
| Modelo de quem usa | ● Honcho | — | ◐ perfil e memória (falta busca automática antes do turno) |
| Provedores de memória plugáveis | ● | — | — |
| Skills no padrão `agentskills.io` | ● | ● | ● |
| Criar e melhorar skills sozinho | ● sem aprovação | — | ● com aprovação + roteiros aprendidos no navegador (ADR 0147) |
| Linha do tempo e nota do dia | — | — | ● |
| Diagnóstico do que deu errado | ◐ `hermes doctor` | ◐ `openclaw doctor` | ● `zervis doctor` + diagnóstico agrupado por causa e evidências |

### Trabalho e automação

| Função | Hermes | OpenClaw | Zérvis (v0.9.1) |
|---|---|---|---|
| Sessões de código com Claude, Codex e Antigravity | — | — | ● terminal real no supervisor isolado, cópia Git, prévia, aplicar e descartar |
| Subagentes / tarefas orquestradas | ● subagentes | ● roteamento entre agentes | ● tarefas conferidas em sequência com validação por testes (ADR 0150) + sessões em paralelo |
| Narrar o andamento das tarefas | — | — | ● central de avisos por voz |
| Foco: frentes de trabalho em andamento | — | — | ● |
| Tarefas agendadas | ● cron em linguagem natural | ● cron e heartbeat | ● fila durável em SQLite: lembretes, perguntas, marketing e ligações (ADR 0069/0141) |
| Entregar o resultado num canal | ● | ● | ● painel, voz e relatórios agendados em grupos de empresas |
| Webhooks e hooks | ● hooks | ● hooks e webhooks | ◐ webhook do Instagram; sem webhooks genéricos |
| Fluxos de várias etapas | — | ● Lobster | ● tarefas conferidas (código) e roteiros multi-passo (navegador) |
| Pontos de restauração antes de mudar arquivos | ● `/rollback` | — | ◐ cópia isolada (`worktree`) nas sessões |
| Processamento em lote | ● | — | ● lotes no navegador por CSV/Excel (até 500 linhas, sem LLM por item — ADR 0145) |
| Atender clientes (WhatsApp e ligação) | — | ◐ canal de chamada de voz | ● WhatsApp nativo (`WaCalls`), grupos corporativos multi-empresa e ligações |
| Leads quentes nas mensagens recebidas | — | — | ● |
| Melhorar o próprio código | — | — | ● cópia isolada, testes, aprovação e volta automática |

### Ferramentas e computador

| Função | Hermes | OpenClaw | Zérvis (v0.9.1) |
|---|---|---|---|
| Conectores MCP | ● stdio e HTTP | ● stdio, SSE e HTTP | ● stdio e HTTP + **Apps via Composio** por projeto (ADR 0148/0149) |
| Conectores por projeto (cliente) | ◐ perfis separados | ◐ agentes e gateways isolados | ● ponte MCP com chave de sessão por projeto; credenciais fora do agente (ADR 0076) |
| Vigiar os sistemas dos clientes | ◐ cron sem modelo (`no_agent`) | ◐ heartbeat | ● vigia do n8n: fora do ar e de volta, sem modelo |
| Política por ferramenta | ● filtro | ● perfis e política | ● livre, com aprovação ou bloqueada + paridade em todos os cérebros |
| Navegador | ● vários backends | ● | ● Chromium próprio lado a lado, Assumir/Devolver, aprende roteiros, lotes CSV/Excel e cofre de logins com TOTP |
| Busca na web | ● | ● doze provedores | ● SearXNG local + Trafilatura + BrasilAPI/CNPJ atrás de trava de rede pública |
| Visão e imagem colada | ● | ● | ● anexos no chat (ADR 0137) e leitura sob demanda de XLSX/CSV/PDF nos grupos |
| Gerar imagem | ● | ● | ◐ acervo e montagem de visuais/vídeos; sem geração generativa nativa |
| Ações do sistema com nível de risco | ◐ uso do computador | ◐ comandos nos aparelhos | ● Omarchy/Hyprland (níveis 0 a 4); ainda sem controle visual de apps desktop arbitrários |
| Câmera, tela e localização do celular | — | ● | ◐ câmera local e fotos do app de voz; sem localização |
| Controle por gestos (modo imersivo) | — | — | ● 3D com Three.js + MediaPipe + acessibilidade remota via painel |
| Pacotes e marketplace | ● Skills Hub e plugins | ● ClawHub e SDK de plugins | — (sem loja aberta de propósito, por segurança) |

### Segurança

| Função | Hermes | OpenClaw | Zérvis (v0.9.1) |
|---|---|---|---|
| Aprovação de comandos | ● | ● | ● falada ou pela tela, *fail-closed* |
| Execução isolada (contêiner / sandbox) | ● sete backends | ● sandbox | ● `bubblewrap` + rede própria (ADR 0157) + `seccomp` (ADR 0159) no PC; Docker endurecido na VPS (falta isolar volume de dados na VPS) |
| Defesa contra prompt injection indireto | ◐ | ◐ | ● *taint tracking* (`de_fora`, ADR 0073) + bateria de 570 combinações + avaliação roteirizada no `make check` |
| Registro de tudo o que executa | ◐ | ◐ | ● Atividade em SQLite WAL, inclusive recusas e custo |
| Zona protegida e essência | — | ◐ "política imposta por código" | ● |

## 2. Instalação e plataformas

| Etapa | Hermes | OpenClaw | Zérvis (v0.9.1) |
|---|---|---|---|
| Um comando | `curl …/install.sh \| bash` | `curl …/install.sh \| bash` | ● PC (`deploy/instalar-pc.sh`), VPS (`deploy/instalar-servidor.sh`) e Docker |
| Dependências | Instalador traz uv, Python, Node, ripgrep e FFmpeg | Instalador traz Node | ● instaladores cuidam de `uv`, Python, modelos e `WaCalls` |
| Configuração inicial | Assistente no terminal (`hermes setup`) | `openclaw onboard` | ● pela tela do painel (primeiro acesso guiado) |
| Serviço do sistema | `systemd` de usuário com linger | `systemd`, `launchd`, Tarefa Agendada | ● `systemd` de usuário (PC/VPS) e `tini` no Docker |
| Verificar a instalação | `hermes doctor` | `openclaw doctor` | ● `zervis doctor` |
| Atualizar | Pelo Git gerenciado | Comando próprio | ● `zervis atualizar` e painel (seguro com programa aberto) |
| Servidor sem tela (VPS) | Docker e serviço | Docker, Kubernetes | ● Ubuntu 24.04 provado do zero + imagem Docker na CI (`imagem.yml`) |
| Plataformas | Linux, macOS, WSL2, Windows, Android | Linux, macOS, Windows, iOS, Android | Linux, Docker e Android (voz); **pendente:** Docker Desktop `arm64` para macOS/Windows |

## 3. O que só cada um tem

**Só o Hermes:** pontos de restauração (`/rollback`), integração com IDE (ACP), modelo de quem
usa (Honcho), provedores de memória plugáveis, sete backends de execução, 300+ modelos prontos.

**Só o OpenClaw:** mais de 25 canais, apps nativos em todas as plataformas com câmera/localização,
Canvas, fluxos Lobster, vários gateways isolados, recarregar configuração sem reiniciar.

**Só o Zérvis:** voz completa em tempo real com *barge-in* e Piper local + app Android de tela
bloqueada, sessões de código multi-agente (Claude/Codex/Antigravity) em supervisor isolado com
conferência automática por testes, navegador RPA que aprende roteiros e roda lotes CSV/Excel sem
gastar tokens por linha, Harness Corporativo multi-empresa no WhatsApp, defesa *fail-closed*
testada em CI contra injeção indireta, autodesenvolvimento com volta automática e modo imersivo 3D.

## 4. O papel de assistente de trabalho

| O que o papel exige | Hermes | OpenClaw | Zérvis (v0.9.1) |
|---|---|---|---|
| Recebe o pedido onde a pessoa estiver (voz, mensageiro, celular) | ● | ● | ● voz, painel, app Android e WhatsApp |
| Delega e acompanha trabalho de vários agentes | ● subagentes | ● vários agentes | ● sessões de código e tarefas conferidas (falta vigia de PR/CI e revisor sob pedido) |
| Avisa só o que importa, sem ser cobrado | ◐ | ◐ heartbeat | ● central de avisos, prioridades e modo de fala |
| Não esquece o que começou | ◐ memória | ◐ memória | ● Foco e linha do tempo (falta busca automática na memória antes do turno) |
| Retoma depois de cair, sem refazer o que já fez | — | — | ● supervisor de sessões + filas duráveis em SQLite |
| Entrega com prova (testes, resultado verificável) | — | — | ● conferência por testes nas tarefas de código (ADR 0150) |
| Pede aprovação no que é sensível | ● | ● | ● *fail-closed* por código em todos os cérebros |
| Atende clientes e passa para a pessoa quando precisa | — | — | ● atendimento + Harness Corporativo multi-empresa |
| Relata o que fez e quanto custou | — | — | ● Atividade + custo por tarefa e por empresa |
| Agenda, e-mail e documentos | ◐ por MCP | ◐ por plugins | ● MCP + Apps (Composio) + agenda/documentos nos grupos |

## 5. Próximas prioridades derivadas da matriz (v0.9.1+)

1. **Avaliação contínua e latência:** rodada oficial na versão atual (`placar.md`), avaliação
   determinística sem tokens no `make check` (`roteirizada.py`) e trazer a via rápida de voz para
   `p95 < 2,5 s`.
2. **Orquestração completa:** Vigia de PR/CI sem modelo e Revisor sob pedido (etapas 2 e 3 do
   [plano de orquestração](plano-orquestracao.md)).
3. **Navegador mais rápido e autônomo:** sessões de código vendo o front, roteiros em automação
   agendada, e ações em lote / modelo tático rápido.
4. **Alcance multiplataforma e isolamento na VPS:** Docker `arm64` (Mac/Windows via Docker
   Desktop), separar volume de dados da sessão na VPS e prova de instalação externa sem ajuda.

## Fontes

Consultadas em 15/10/2026 (revisão da coluna do Zérvis em 21/12/2026).

- Hermes: [README](https://github.com/NousResearch/hermes-agent/blob/main/README.md),
  [documentação](https://hermes-agent.nousresearch.com/docs/),
  [funções](https://hermes-agent.nousresearch.com/docs/user-guide/features/overview),
  [instalação](https://hermes-agent.nousresearch.com/docs/getting-started/installation).
- OpenClaw: [README](https://github.com/openclaw/openclaw/blob/main/README.md),
  [documentação](https://docs.openclaw.ai), [funções](https://docs.openclaw.ai/concepts/features),
  [ferramentas](https://docs.openclaw.ai/tools), [MCP](https://docs.openclaw.ai/tools/mcp),
  [instalação](https://docs.openclaw.ai/install), [gateway](https://docs.openclaw.ai/gateway).
