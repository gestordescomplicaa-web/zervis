# Matriz comparativa: Hermes, OpenClaw e Zérvis

Data: 15/10/2026, com a coluna do Zérvis revisada em **29/12/2026 (v0.14.0)** — incluindo
**Observabilidade por Missão** com linha do tempo e replay (ADR 0164), **Webhooks genéricos
autenticados** com filtro determinístico em código (ADR 0165), **Bot oficial do Telegram** no
Harness Corporativo e conversa pessoal (ADR 0166), **MCP Code Mode universal** em sandbox
`bubblewrap` para todos os cérebros e qualquer MCP interno ou externo (**-97,7% a -99,4%** de
schema medido em produção, ADR 0163), **Skydive** (controle visual do PC local e remoto VPS → PC
pelo binário portátil Go `zervis-estacao`, ADR 0162), **Navegador Modo Turbo** com inspeção de
front local e roteiros agendados RPA (#377), **Orquestração** com Vigia de PR/CI via `gh` e Revisor
sob pedido (#376), lembrança automática na memória (#375), **10 provedores oficiais** com OpenCode,
Gemini 3 API e Switch Auto (ADR 0161), Harness Corporativo multi-empresa (ADR 0160), imagem Docker
publicada no `ghcr.io` a cada versão e avaliação oficial em `docs/placar.md` (99%). Norte do
[roteiro](roteiro.md): o que cada agente faz que os outros não fazem, para decidir o que entra no
Zérvis com base em referência, e não em ideias soltas. Revisar a cada etapa concluída.

O objetivo do Zérvis é ser o melhor assistente pessoal de trabalho: o funcionário e o gerente que
uma empresa gostaria de ter. Por isso, além das funções, a matriz olha o que esse papel exige
(seção 4).

**Método.** Hermes e OpenClaw: documentação oficial (15/10/2026), sem instalar nem executar.
Zérvis: o que está no código (`zervis/`, v0.14.0) e validado na porta de qualidade (`make check`).
Medições iniciais na [auditoria de 14/10](auditoria/funcionalidades-e-desempenho-2026-10-14.md) e
números agregados atuais em [placar.md](placar.md).

Legenda: **●** tem · **◐** parcial ou sem validação · **—** não tem ou não documentado.

## 1. Funções lado a lado

### Voz

| Função | Hermes | OpenClaw | Zérvis (v0.14.0) |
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

| Função | Hermes | OpenClaw | Zérvis (v0.14.0) |
|---|---|---|---|
| Conversar pelos mensageiros | ● Telegram, Discord, Slack, WhatsApp, Signal, e-mail | ● mais de 25 (WhatsApp, Telegram, Slack, Teams, iMessage, Signal, SMS...) | ● WhatsApp (ADR 0102/0104) e **Bot oficial do Telegram** (conversa pessoal fail-closed + grupos corporativos — ADR 0166) |
| Grupos com ativação por menção | — | ● | ● Harness Corporativo multi-empresa por menção, vitrine e conectores por setor (ADR 0108/0160) |
| Pareamento de remetentes desconhecidos | ● | ● | ● lista de autorizados por grupo e remetente autorizado na conversa |
| Painel web | ◐ aplicativo de desktop | ● Control UI e WebChat | ● painel completo em módulos ES, sem build |
| Apps nativos | ◐ Windows e macOS | ● macOS, iOS, Android, Windows | ◐ app Android de voz; painel web nos demais |
| Acesso de fora com segurança | ● pelos mensageiros | ● SSH, Tailscale, token ou senha | ● túnel Cloudflare com senha e TOTP; Tailscale |
| API compatível com OpenAI | ● | ● | — |
| Integração com IDE (ACP) | ● VS Code, Zed, JetBrains | — | — |

### Modelos e contas

| Função | Hermes | OpenClaw | Zérvis (v0.14.0) |
|---|---|---|---|
| Vários provedores | ● mais de 300 modelos | ● Anthropic, OpenAI, Google e outros | ● Claude, Codex, Antigravity (Google), API (Gemini, OpenAI, Anthropic, OpenRouter), OmniRoute, Ollama |
| Usar a assinatura (sem chave de API) | ◐ Nous Portal | ● OAuth de assinatura | ● Claude Code, Codex e Antigravity logados |
| Modelos locais (Ollama, vLLM) | ● endpoints próprios | ● | ● Ollama / local com ferramentas e política única (ADR 0154/0155) |
| Alternativa automática se o provedor falhar | ● | ◐ | ● fallback e switch-auto antes de agir, sem repetir efeitos |
| Várias contas do mesmo agente | ● pool de chaves | — | ● contas por agente, com cota restante |
| Via rápida para respostas curtas | — | — | ● |

### Memória e aprendizado

| Função | Hermes | OpenClaw | Zérvis (v0.14.0) |
|---|---|---|---|
| Memória entre conversas | ● MEMORY.md e USER.md | ● local | ● curta (com validade e arquivo, ADR 0098), longa e por projeto (`ai-memory`) |
| Busca no histórico | ● FTS5 com resumo | ◐ | ● FTS5 em SQLite e histórico pelo `ai-memory` |
| Modelo de quem usa | ● Honcho | — | ● perfil, memória e lembrança automática antes do turno (#375) |
| Provedores de memória plugáveis | ● | — | — |
| Skills no padrão `agentskills.io` | ● | ● | ● |
| Criar e melhorar skills sozinho | ● sem aprovação | — | ● com aprovação + roteiros aprendidos no navegador (ADR 0147) |
| Linha do tempo e nota do dia | — | — | ● |
| Diagnóstico do que deu errado | ◐ `hermes doctor` | ◐ `openclaw doctor` | ● `zervis doctor` + diagnóstico agrupado por causa e evidências |

### Trabalho e automação

| Função | Hermes | OpenClaw | Zérvis (v0.14.0) |
|---|---|---|---|
| Sessões de código com agentes (Claude, Codex, Antigravity, OpenCode) | — | — | ● terminal real no supervisor isolado, cópia Git, prévia, aplicar, descartar, Vigia de PR/CI e Revisor sob pedido (#376) |
| Subagentes / tarefas orquestradas | ● subagentes | ● roteamento entre agentes | ● tarefas conferidas em sequência com validação por testes (ADR 0150) + sessões em paralelo |
| Narrar o andamento das tarefas | — | — | ● central de avisos por voz |
| Foco: frentes de trabalho em andamento | — | — | ● |
| Tarefas agendadas | ● cron em linguagem natural | ● cron e heartbeat | ● fila durável em SQLite: lembretes, perguntas, marketing e ligações (ADR 0069/0141) |
| Entregar o resultado num canal | ● | ● | ● painel, voz e relatórios agendados em grupos de empresas |
| Webhooks e hooks | ● hooks | ● hooks e webhooks | ● **Webhooks genéricos autenticados** (`POST /webhook/<slug>`, Bearer/HMAC, filtro determinístico e modos registrar/avisar/resumir — ADR 0165) + webhook Instagram |
| Fluxos de várias etapas | — | ● Lobster | ● tarefas conferidas (código) e roteiros multi-passo (navegador) |
| Pontos de restauração antes de mudar arquivos | ● `/rollback` | — | ◐ cópia isolada (`worktree`) nas sessões |
| Processamento em lote | ● | — | ● lotes no navegador por CSV/Excel (até 500 linhas, sem LLM por item — ADR 0145) |
| Atender clientes (WhatsApp e ligação) | — | ◐ canal de chamada de voz | ● WhatsApp nativo (`WaCalls`), grupos corporativos multi-empresa e ligações |
| Leads quentes nas mensagens recebidas | — | — | ● |
| Melhorar o próprio código | — | — | ● cópia isolada, testes, aprovação e volta automática |

### Ferramentas e computador

| Função | Hermes | OpenClaw | Zérvis (v0.14.0) |
|---|---|---|---|
| Conectores MCP | ● stdio e HTTP | ● stdio, SSE e HTTP | ● stdio, SSE e HTTP + **Apps via Composio** (ADR 0148/0149) + **MCP Code Mode universal** em `bwrap` (252 → 2 ferramentas, -99,4% medido, ADR 0163) |
| Conectores por projeto (cliente) | ◐ perfis separados | ◐ agentes e gateways isolados | ● ponte MCP com chave de sessão por projeto; credenciais fora do agente (ADR 0076) |
| Vigiar os sistemas dos clientes | ◐ cron sem modelo (`no_agent`) | ◐ heartbeat | ● vigia do n8n: fora do ar e de volta, sem modelo |
| Política por ferramenta | ● filtro | ● perfis e política | ● livre, com aprovação ou bloqueada + paridade em todos os cérebros |
| Navegador | ● vários backends | ● | ● Chromium próprio lado a lado, Modo Turbo em lote, inspeção de front local, Assumir/Devolver, aprende roteiros, lotes CSV/Excel, roteiros agendados RPA (#377) e cofre de logins com TOTP |
| Busca na web | ● | ● doze provedores | ● SearXNG local + Trafilatura + BrasilAPI/CNPJ atrás de trava de rede pública |
| Visão e imagem colada | ● | ● | ● anexos no chat (ADR 0137) e leitura sob demanda de XLSX/CSV/PDF nos grupos |
| Gerar imagem | ● | ● | ◐ acervo e montagem de visuais/vídeos; sem geração generativa nativa |
| Controle visual do PC (local e remoto) | ◐ uso do computador | ◐ comandos nos aparelhos | ● **Skydive** (visão HD com grade `0..1000`, assinatura enxuta, zoom 1:1, workspace 0 tokens, `VigiaDeriva`) + **Estação Remota** VPS → PC (`zervis-estacao` Go ~7 MB com drivers nativos Win32/DPIAware, macOS CoreGraphics/Retina e Linux Wayland/X11, ADR 0162) |
| Câmera, tela e localização do celular | — | ● | ◐ câmera local e fotos do app de voz; sem localização |
| Controle por gestos (modo imersivo) | — | — | ● 3D com Three.js + MediaPipe + acessibilidade remota via painel |
| Pacotes e marketplace | ● Skills Hub e plugins | ● ClawHub e SDK de plugins | — (sem loja aberta de propósito, por segurança) |

### Segurança

| Função | Hermes | OpenClaw | Zérvis (v0.14.0) |
|---|---|---|---|
| Aprovação de comandos | ● | ● | ● falada ou pela tela, *fail-closed* |
| Execução isolada (contêiner / sandbox) | ● sete backends | ● sandbox | ● `bubblewrap` + rede própria (ADR 0157) + `seccomp` (ADR 0159) no PC; Docker endurecido na VPS (falta isolar volume de dados na VPS) |
| Defesa contra prompt injection indireto | ◐ | ◐ | ● *taint tracking* (`de_fora`, ADR 0073) + bateria de 570 combinações + avaliação roteirizada no `make check` |
| Registro de tudo o que executa | ◐ | ◐ | ● Atividade em SQLite WAL + **Observabilidade por Missão** (linha do tempo, passos, duração, custo e replay — ADR 0164) |
| Zona protegida e essência | — | ◐ "política imposta por código" | ● |

## 2. Instalação e plataformas

| Etapa | Hermes | OpenClaw | Zérvis (v0.14.0) |
|---|---|---|---|
| Um comando | `curl …/install.sh \| bash` | `curl …/install.sh \| bash` | ● PC (`deploy/instalar-pc.sh`), VPS (`deploy/instalar-servidor.sh`) e Docker |
| Dependências | Instalador traz uv, Python, Node, ripgrep e FFmpeg | Instalador traz Node | ● instaladores cuidam de `uv`, Python, modelos e `WaCalls` |
| Configuração inicial | Assistente no terminal (`hermes setup`) | `openclaw onboard` | ● pela tela do painel (primeiro acesso guiado) |
| Serviço do sistema | `systemd` de usuário com linger | `systemd`, `launchd`, Tarefa Agendada | ● `systemd` de usuário (PC/VPS) e `tini` no Docker |
| Verificar a instalação | `hermes doctor` | `openclaw doctor` | ● `zervis doctor` |
| Atualizar | Pelo Git gerenciado | Comando próprio | ● `zervis atualizar` e painel (seguro com programa aberto) |
| Servidor sem tela (VPS) | Docker e serviço | Docker, Kubernetes | ● Ubuntu 24.04 provado do zero + imagem Docker publicada no `ghcr.io` a cada versão (`imagem.yml`) + controle do PC local via `zervis-estacao` |
| Plataformas | Linux, macOS, WSL2, Windows, Android | Linux, macOS, Windows, iOS, Android | Linux, Docker, Android (voz) e `zervis-estacao` (Linux/Windows/macOS em beta); **pendente:** Docker `arm64` e validação real Windows/macOS |

## 3. O que só cada um tem

**Só o Hermes:** pontos de restauração (`/rollback`), integração com IDE (ACP), modelo de quem
usa (Honcho), provedores de memória plugáveis, sete backends de execução, 300+ modelos prontos.

**Só o OpenClaw:** mais de 25 canais, apps nativos em todas as plataformas com câmera/localização,
Canvas, fluxos Lobster, vários gateways isolados, recarregar configuração sem reiniciar.

**Só o Zérvis:** voz completa em tempo real com *barge-in* e Piper local + app Android de tela
bloqueada, **MCP Code Mode universal** em sandbox `bwrap` para todos os 10 provedores e qualquer
MCP (-97,7% a -99,4% de schema medido em produção com aprovação *fail-closed*, ADR 0163),
**Skydive** local e remoto (VPS → PC via executável portátil Go de ~7 MB sem instalar o Zérvis no
computador), sessões de código multi-agente (Claude/Codex/Antigravity/OpenCode) em supervisor
isolado com conferência por testes + Vigia de PR/CI + Revisor, navegador RPA Modo Turbo que aprende
roteiros e roda lotes CSV/Excel sem gastar tokens por linha, Harness Corporativo multi-empresa no
WhatsApp, defesa *fail-closed* testada em CI contra injeção indireta, autodesenvolvimento com volta
automática e modo imersivo 3D.

## 4. O papel de assistente de trabalho

| O que o papel exige | Hermes | OpenClaw | Zérvis (v0.14.0) |
|---|---|---|---|
| Recebe o pedido onde a pessoa estiver (voz, mensageiro, celular) | ● | ● | ● voz, painel, app Android, WhatsApp e Telegram |
| Delega e acompanha trabalho de vários agentes | ● subagentes | ● vários agentes | ● sessões de código, tarefas conferidas, Vigia de PR/CI e Revisor sob pedido |
| Avisa só o que importa, sem ser cobrado | ◐ | ◐ heartbeat | ● central de avisos, prioridades e modo de fala |
| Não esquece o que começou | ◐ memória | ◐ memória | ● Foco, linha do tempo e lembrança automática antes do turno |
| Retoma depois de cair, sem refazer o que já fez | — | — | ● supervisor de sessões + filas duráveis em SQLite |
| Entrega com prova (testes, resultado verificável) | — | — | ● conferência por testes nas tarefas de código (ADR 0150) |
| Pede aprovação no que é sensível | ● | ● | ● *fail-closed* por código em todos os cérebros e na Estação |
| Atende clientes e passa para a pessoa quando precisa | — | — | ● atendimento + Harness Corporativo multi-empresa |
| Relata o que fez e quanto custou | — | — | ● Atividade + custo por tarefa e por empresa |
| Agenda, e-mail e documentos | ◐ por MCP | ◐ por plugins | ● MCP + Apps (Composio) + agenda/documentos nos grupos |

## 5. Próximas prioridades derivadas da matriz (v0.14.0+)

1. **VPS 24/7 redonda e alcance (`Alcance 7,6 → 8,5+`):** túnel fixo (Named Tunnel Cloudflare)
   configurável direto no painel da VPS, imagem Docker `arm64`, separar volume de dados das sessões
   na VPS e vídeo demo de 30–60 s no `README.md`.
2. **Validação em hardware real Windows/macOS e placar oficial atualizado:** testar o binário
   nativo `zervis-estacao` em máquinas reais Windows e macOS e rodar `zervis avaliar --noturna` na
   `v0.14.0` para registrar a economia do MCP Code Mode em `docs/placar.md`.
3. **Harness Corporativo 2.0 e latência da via rápida Ao Vivo (`p95 < 2,5 s`):** resposta por
   áudio no WhatsApp, memória isolada por empresa e redução da cauda de latência no modo Ao Vivo.

## Fontes

Consultadas em 15/10/2026 (revisão da coluna do Zérvis em 29/12/2026).

- Hermes: [README](https://github.com/NousResearch/hermes-agent/blob/main/README.md),
  [documentação](https://hermes-agent.nousresearch.com/docs/),
  [funções](https://hermes-agent.nousresearch.com/docs/user-guide/features/overview),
  [instalação](https://hermes-agent.nousresearch.com/docs/getting-started/installation).
- OpenClaw: [README](https://github.com/openclaw/openclaw/blob/main/README.md),
  [documentação](https://docs.openclaw.ai), [funções](https://docs.openclaw.ai/concepts/features),
  [ferramentas](https://docs.openclaw.ai/tools), [MCP](https://docs.openclaw.ai/tools/mcp),
  [instalação](https://docs.openclaw.ai/install), [gateway](https://docs.openclaw.ai/gateway).
