<div align="center">
  <img src=".github/ze-logo.svg" width="148" alt="Logo do Zé, o assistente Zérvis">
  <h1>Zérvis</h1>
  <p><strong>Assistente operacional local-first por voz para Linux e VPS.</strong></p>
  <p>Orquestra agentes de código com conferência automática por testes, opera sites lado a lado com aprendizado de roteiros, atende o WhatsApp e isola clientes por projeto — sempre com confirmação explícita antes de qualquer efeito colateral.</p>
  <p>
    <a href="#na-prática">Na prática</a> ·
    <a href="#em-ação">Em ação</a> ·
    <a href="#arquitetura-e-pilares-de-engenharia">Arquitetura</a> ·
    <a href="#trade-offs-assumidos">Trade-offs</a> ·
    <a href="#eficiência-medida">Eficiência medida</a> ·
    <a href="#começar-rápido">Começar rápido</a> ·
    <a href="docs/adr/">156 ADRs</a>
  </p>
  <p>
    <a href="LICENSE"><img alt="Licença AGPL-3.0-or-later" src="https://img.shields.io/badge/licen%C3%A7a-AGPL--3.0--or--later-45c6d8?style=flat-square"></a>
    <a href="https://github.com/gestordescomplicaa-web/zervis/actions/workflows/check.yml"><img alt="Verificação" src="https://img.shields.io/github/actions/workflow/status/gestordescomplicaa-web/zervis/check.yml?branch=master&label=CI&style=flat-square"></a>
    <img alt="Linux · Docker · Android" src="https://img.shields.io/badge/plataforma-Linux%20%C2%B7%20Docker%20%C2%B7%20Android%20(voz)-45c6d8?style=flat-square">
    <img alt="Python 3.12 a 3.14" src="https://img.shields.io/badge/python-3.12%E2%80%933.14-45c6d8?style=flat-square">
  </p>
</div>

> **O problema que o Zérvis resolve:** assistentes de IA costumam ficar presos a uma janela de chat, misturam credenciais entre clientes, executam ações sem auditoria ou dependem de infraestrutura na nuvem de terceiros. O Zérvis roda na sua máquina ou na sua VPS, usa suas próprias contas (**Claude Code, Codex, Antigravity/Google, OmniRoute ou Ollama local**) atrás de uma política única de segurança e deixa você delegar pela voz entrando só nas decisões.

---

## Na prática

Tudo abaixo funciona pela voz (no microfone do PC, no navegador ou no app Android com tela bloqueada) ou pelo chat do painel:

| Você pede | O que o Zérvis executa |
|---|---|
| *"Na loja, corrige o erro do cupom no checkout e pede para outra sessão revisar."* | Cria cópias Git isoladas (`worktree`), delega para Claude Code, Codex ou Antigravity, roda `make check` / testes e só avisa no fim com a evidência conferida — sem expor seus segredos. |
| *"Emite a nota fiscal de cada cliente da planilha de novembro."* | Abre o navegador próprio ao lado do chat e executa o roteiro aprendido em lote (CSV/Excel) **sem chamar o LLM a cada linha**, pausando em captcha ou se você clicar em **Assumir**. |
| *"Quem me chamou no WhatsApp? Responde a Ana que amanhã às 10h eu ligo."* | Consulta o arquivo local em SQLite (FTS5, **zero tokens**), lê em voz alta o destinatário e o texto exato, espera o seu *"sim"* e vigia a resposta dela. |
| *"Pesquisa os concorrentes da empresa X e traz o CNPJ e os sócios."* | Busca pelo `SearXNG` local + `Trafilatura` atrás de trava de rede pública, consulta BrasilAPI / Receita, guarda as fontes e marca o turno como externo (*taint tracking*). |
| *"Muda para o Antigravity"* · *"Muda para o local."* | Troca o cérebro em tempo real mantendo a mesma persona, as mesmas ferramentas, as mesmas travas de aprovação e o mesmo registro em `atividade.db`. |

---

## Em ação

<!-- Espaço reservado para o vídeo de introdução -->

<p align="center">
  <img src="docs/imagens/01-navegador-lista.png" alt="Navegador do Zé executando um lote de 20 notas fiscais ao lado da conversa, com controle para pausar ou assumir" width="100%">
  <em>Navegador próprio lado a lado com o chat: execução em lote por roteiros aprendidos sem gastar tokens por item, com pausa e assunção manual a qualquer instante (<a href="docs/adr/0143-navegador-do-ze-ao-lado-da-conversa.md">ADR 0143</a>, <a href="docs/adr/0147-aprender-com-o-resultado.md">0147</a>).</em>
</p>

<p align="center">
  <img src="docs/imagens/02-tarefa-conferida.png" alt="Tarefa conferida no painel do Zérvis: o Zé delega correção e revisão a sessões de código e confere com make check antes de avisar" width="100%">
  <em>Orquestração de sessões de código com conferência automática: delegação em worktrees isoladas, validação pela suíte de testes e aviso único no fim (<a href="docs/adr/0150-tarefas-conferidas.md">ADR 0150</a>).</em>
</p>

<p align="center">
  <img src="docs/imagens/03-imersao.png" alt="Modo Imersão 3D do Zérvis com avatar holográfico e diagrama interativo de conexões" width="100%">
  <em>Modo Imersão 3D: explicações visuais, diagramas, mapas reais (IBGE / Natural Earth) e modelos 3D controlados por voz ou gestos (<a href="docs/adr/0047-cenas-que-o-ze-escreve.md">ADR 0047</a>).</em>
</p>

---

## Arquitetura e pilares de engenharia

O Zérvis é mantido com disciplina de engenharia de sistemas: **156 ADRs** documentando decisões com medições reais antes de otimizar ou reescrever.

1. **Processos isolados por ciclo de vida (`systemd --user` ou `tini` no Docker).**
   Reiniciar o Zé não interrompe agentes trabalhando nem derruba o WhatsApp: os PTYs das sessões vivem no supervisor `zervis-oficina` via Unix socket ([ADR 0068](docs/adr/0068-supervisor-das-sessoes.md)), o WhatsApp nativo roda à parte em `zervis-atendimento` + `WaCalls` em Go ([ADR 0031](docs/adr/0031-atendimento-whatsapp-e-telefonia.md)) e o acesso externo HTTPS fica isolado em `zervis-tunel` (`cloudflared`).
2. **Paridade multi-cérebro com política única.**
   Claude Code, Codex, Antigravity (conta Google), OmniRoute e modelos locais (Ollama / Gemma) passam pelo mesmo funil de decisão — vigia pré-chamada, confirmação falada, marcação de texto externo e auditoria em `atividade.db`. Um teste automatizado (`tests/test_paridade_dos_cerebros.py`) garante o mesmo rastro em todos os cérebros ([ADR 0154](docs/adr/0154-paridade-dos-cerebros.md), [ADR 0155](docs/adr/0155-ferramentas-e-pesquisa-fora-do-claude.md)).
3. **Segurança *fail-closed* em camadas.**
   - **Zero plugin in-process:** extensões entram como `SKILL.md` (`agentskills.io`) ou servidores MCP em processos separados, presos à pasta do projeto para que credenciais de um cliente nunca vazem para outro.
   - **Rastreio de entrada externa ("turno de fora", [ADR 0073](docs/adr/0073-entrada-de-fora.md)):** texto lido da web, e-mail, sessões ou mensagens é tratado estritamente como dado — qualquer ação com efeito depois disso exige aprovação explícita.
   - **Superfície mínima:** serviços escutam apenas em `127.0.0.1` com token por instância, proteção contra DNS rebinding, CSP estrito, TOTP no acesso remoto, segredos `0600` fora dos bancos SQLite e Docker endurecido (`cap_drop: ALL`, `no-new-privileges`).
4. **Economia estrutural de tokens.**
   O modelo decide; o resto roda localmente sem gastar cota. Estado e buscas ficam em **SQLite WAL + FTS5** por domínio, ferramentas carregam sob demanda (`ToolSearch` mantendo top-16 usadas em 30 dias no Claude, [ADR 0097](docs/adr/0097-ferramentas-sob-demanda.md)) e conversas curtas passam por uma **via rápida** dedicada.
5. ***Fitness functions* arquiteturais no CI.**
   `make check` roda `ruff` (formatação, lint, segurança `S` e `ASYNC`), `mypy --strict`, `tsc --noEmit`, `pytest`, testes E2E do painel e da Imersão em **Chromium real** e `go vet` / `go test`. Testes travam o teto de **800 linhas** por módulo Python (`tests/test_tamanho_dos_modulos.py`), ausência de dados pessoais no código (`tests/test_usuario.py`) e sincronismo entre páginas do painel e autoconhecimento (`tests/test_mapa.py`).

### Modelo de permissão por ação

| Nível | Exemplos | Regra aplicada pelo núcleo |
|---|---|---|
| **Leitura** | Ler WhatsApp, buscar pesquisas, listar sessões, ver tela | Executa direto e registra em `atividade.db`. |
| **Efeito** | Enviar mensagem, delegar sessão, agendar, operar apps | Lê em voz alta a ação exata; só executa com `"sim"` dentro de 40 s (silêncio ou ambiguidade negam). |
| **Turno de fora** | Ação solicitada após leitura de página web, e-mail ou mensagem externa | Eleva exigência de confirmação contra prompt injection indireto ([ADR 0073](docs/adr/0073-entrada-de-fora.md)). |
| **Sistema / Destrutivo** | Comandos do sistema Omarchy, apagar dados | Política por nível de risco (frase exata ou proibido); exclusão definitiva só pelo painel. |

### Visão geral do sistema

```mermaid
flowchart TB
    subgraph rostos["Rostos (entradas trocáveis)"]
        mic["Microfone / PipeWire"]
        nav["Painel Web + Voz WS<br>(JS + JSDoc, sem bundler)"]
        app["App Zé Voz<br>(Android, tela bloqueada)"]
        holo["Imersão 3D<br>(Three.js + MediaPipe)"]
    end

    subgraph servico["zervis.service (núcleo síncrono + laços asyncio)"]
        voz["Voz<br>openWakeWord · Silero VAD · Deepgram · Piper/Nuvem"]
        nucleo["Núcleo<br>FSM de estados · serviços · portal :8795"]
        cerebro["Cérebros (política única — ADR 0154)<br>Via rápida · Claude · Codex · Antigravity · OmniRoute · Local"]
        mcp["Servidores MCP internos<br>jarvis · tempo · foco · atendente + Apps (Composio)"]
        dados["SQLite WAL por domínio + FTS5<br>(pool por thread · segredos 0600 fora do banco)"]
    end

    subgraph isolados["Processos isolados por ciclo de vida"]
        oficina["zervis-oficina (Unix socket)<br>PTYs de Claude Code, Codex e Antigravity"]
        atend["zervis-atendimento + WaCalls (Go)<br>WhatsApp nativo e ligações"]
        tunel["zervis-tunel (cloudflared)<br>HTTPS sem abrir porta"]
        ondemand["Sob demanda<br>Live (LiveKit) · Playwright MCP · SearXNG · ai-memory"]
    end

    mic & nav & app --> voz <--> nucleo
    nav <--> nucleo
    holo <--> nucleo
    nucleo <--> cerebro <--> mcp --> dados
    nucleo <--> oficina
    nucleo <-->|API local + token| atend
    nucleo -.-> ondemand
    tunel --> nucleo
```

Detalhes completos de contratos, máquina de estados e persistência estão em [docs/04-arquitetura.md](docs/04-arquitetura.md).

---

## Trade-offs assumidos

Decisões tomadas de propósito para manter o sistema simples de operar por uma pessoa só, sem infraestrutura extra:

- **SQLite WAL por domínio em vez de PostgreSQL:** zero servidor de banco para instalar, backup consistente nativo, isolamento de falha por área (`atividade.db`, `sessoes.db`, `whatsapp-arquivo.db`, `atendimento.db`) e busca FTS5 embutida. Em contrapartida, o foco é uso pessoal ou de consultoria (single-node), não multi-tenant de alta escala.
- **JavaScript nativo + JSDoc (`tsc --noEmit`) em vez de React/Vite:** zero etapa de build para o navegador, abertura do painel abaixo de 130 KB (vigiada por teste) e páginas carregadas sob demanda.
- **Python + Go por papel, sem reescrita prematura ([ADR 0032](docs/adr/0032-arquitetura-para-crescer.md)):** medições mostraram que o tempo dominante de uma conversa está na rede/LLM (1,0–5,0 s), enquanto o glue code Python gasta milissegundos; Go entra onde há mídia e conexão persistente (`WaCalls`), e C++/ONNX (`onnxruntime`, `Piper`) cuida da inferência local.
- **Sem loja de plugins in-process:** prioriza previsibilidade e segurança (*fail-closed*) acima da conveniência de instalar código arbitrário rodando dentro do núcleo.

---

## Em números e eficiência medida

### Base de código (05/12/2026)

| Camada | Stack | Dimensão |
|---|---|---|
| **Núcleo, voz, cérebros e domínios** | Python 3.12–3.14 (`uv`, dependências pinadas) | **~83 mil linhas** em 369 módulos |
| **WhatsApp nativo e ligações (`WaCalls`)** | Go (`whatsmeow`, `pion`) | **~21 mil linhas** |
| **Painel web e Imersão 3D** | JS ES Modules + JSDoc (`tsc --noEmit`) | **~22 mil linhas** (zero bundler) |
| **App de voz (`android/`)** | Java / Kotlin | **~2,6 mil linhas** |
| **Testes automatizados** | `pytest`, Chromium E2E, `go test` | **~2.450 testes** em 234 arquivos |
| **Decisões de arquitetura** | Markdown com medições | **156 ADRs** em [docs/adr/](docs/adr/) |

### Eficiência medida

Medições na máquina real (AMD Ryzen 5 8500G, Linux com Btrfs, 05/12/2026) após o [ADR 0156](docs/adr/0156-eficiencia-em-repouso.md) (Live e LiveKit sob demanda, pool SQLite por thread e escrita por mudança no laço 1 Hz):

| Métrica | Valor medido | Contexto |
|---|---:|---|
| **RSS do núcleo Python (perfil isolado)** | **386 MB** | Queda de 64,8% sobre 1.099 MB; 24 threads (antes: 61); `7 syscw` em 10 s idle (-98,4%) |
| **RSS do núcleo Python (produção real)** | **411 MB** | Queda de 56,6% sobre 948 MB; `livekit-server` (0 MB) e GPU `/dev/dri` fechados em repouso* |
| **Escrita real em SSD (Btrfs, produção)** | **2,46 MB/min** | Queda de 87,7% sobre ~20 MB/min (~28 GB/dia → ~3,5 GB/dia) com o painel aberto |
| **Resposta do painel local** | **0,8 ms** | `HTTP 200` em `127.0.0.1` |
| **Voz local (Piper Cadu, primeira frase)** | **~130 ms** | `onnxruntime` ajustado a 1 thread por núcleo físico (máx. 4) |
| **Contexto fixo no Claude (`ToolSearch`)** | **~23 mil tokens** | Queda de ~45% frente aos ~42 mil com todas as ferramentas carregadas ([ADR 0097](docs/adr/0097-ferramentas-sob-demanda.md)) |
| **Avaliação de julgamento do cérebro** | **93%** | 103 cenários × 3 rodadas, incluindo 95% contra injeção de prompt ([docs/placar.md](docs/placar.md)) |

*\*Nota transparente sobre memória total em produção: quando configurados residentes para resposta imediata, processos filhos externos (como agentes CLI em modo `acp`, Playwright MCP ou conectores MCP locais) somam seu próprio RSS ao cgroup do serviço; em VPS enxuta sem painel local, o requisito mínimo continua 2 GB de RAM (4 GB com sessões de código).*

---

## Núcleo vs. Módulos

Para evitar que domínios específicos se misturem à base, o sistema divide responsabilidades entre o núcleo operacional e integrações opcionais:

| Camada | Áreas | O que entrega |
|---|---|---|
| **Núcleo operacional** | **Voz e presença** | `"Ei Zé"` local (`openWakeWord` + Silero VAD), `Deepgram nova-3`, fim de turno semântico, corte na fala, modos Silencioso / Normal / Live, `Piper` local ou nuvem (`ElevenLabs`/`Fish`) e app Android (`Zé Voz`). |
| **Núcleo operacional** | **Oficina de código e integrações** | Sessões reais de **Claude Code, Codex e Antigravity** em worktrees isoladas, **Tarefas Conferidas** ([ADR 0150](docs/adr/0150-tarefas-conferidas.md)), conectores MCP com OAuth por projeto e **Apps** (2 mil+ serviços via Composio com chave própria, [ADR 0148](docs/adr/0148-apps-pelo-composio.md)). |
| **Núcleo operacional** | **Navegador e RPA** | Playwright MCP lado a lado no painel, pausa/assunção manual, aprendizado de roteiros ("Funcionou?", [ADR 0147](docs/adr/0147-aprender-com-o-resultado.md)) e execução em lote via CSV/Excel. |
| **Núcleo operacional** | **Memória, Skills e Automações** | Memória curta/longa (`ai-memory`), linha do tempo, nota do dia, skills `agentskills.io` aprovadas por diff, agenda durável e autodesenvolvimento com volta automática se a versão nova falhar no boot. |
| **Módulo isolado** | **WhatsApp e Atendimento** | Caixa e arquivo local FTS5 (zero tokens), detecção de leads, envio com aprovação falada, atendente automático em processo separado (`zervis-atendimento`) e prospecção controlada. |
| **Módulos opcionais** | **Pesquisa, Imersão e Dispositivos** | Busca profunda (`SearXNG` + `Trafilatura`) + CNPJ, modo Imersão 3D, métricas de Instagram/site, ações do Omarchy por nível de risco e dispositivos locais (câmera, TV, impressora 3D). |

---

## Como se compara — e quando escolher outro

Comparação factual pela documentação oficial (detalhes e fontes em [docs/matriz-comparativa.md](docs/matriz-comparativa.md)):

| Capacidade | Hermes | OpenClaw | Zérvis |
|---|---|---|---|
| Conversa por múltiplos mensageiros | ● Telegram, Discord, Slack, WhatsApp | ● +25 canais | ◐ Voz, painel e WhatsApp |
| Voz local-first (ativação treinada, Live, interrupção) | ◐ provedores de voz | ◐ Talk Mode | ● pipeline completo local + app Android |
| Orquestração de sessões de código (Claude, Codex, Antigravity) | — | — | ● PTY isolado, worktree e conferência por testes |
| Isolamento estrito de credenciais/MCP por projeto de cliente | ◐ perfis | ◐ gateways | ● conectores e apps presos à pasta do projeto |
| Navegador assistido + aprendizado de roteiros em lote | — | — | ● lado a lado, pausa/assunção e repetição sem LLM |
| Auditoria de todas as execuções (inclusive negadas) | ◐ | ◐ | ● `atividade.db` (SQLite) |
| Plugins rodando código de terceiros dentro do núcleo | ● | ● ClawHub | — de propósito (*fail-closed*) |

Legenda: **●** nativo · **◐** parcial · **—** não tem.

- **Escolha OpenClaw** se sua prioridade for conversar com o assistente por dezenas de mensageiros e apps móveis prontos.
- **Escolha Hermes** se você busca um generalista focado em centenas de modelos, integrações de IDE e ecossistema aberto de plugins.
- **Escolha Zérvis** se o seu foco é **voz mãos livres, orquestração verificada de agentes de código, automação de navegador e operação de clientes separados no seu próprio Linux ou VPS**.

---

## Começar rápido

### Pré-requisitos

| Item | Requisito |
|---|---|
| **Sistema** | Linux x86-64 ou arm64 com glibc 2.28+ (Ubuntu 22.04/24.04, Debian 12+, Arch/Omarchy) ou Docker |
| **Recursos** | 2 GB RAM mínimo (4 GB recomendado com sessões de código) · ~3 GB de disco livre |
| **Contas** | Pelo menos um cérebro: Claude, Codex, Antigravity (Google), OmniRoute ou Ollama local. Chave Deepgram opcional para entrada por voz. |

### 1. Testar em 2 minutos com Docker *(sem instalar nada no host)*

A imagem roda como usuário comum, com `tini`, `cap_drop: ALL` e `no-new-privileges` ([Dockerfile](Dockerfile), [compose.yaml](compose.yaml)):

```sh
git clone https://github.com/gestordescomplicaa-web/zervis.git
cd zervis
docker compose up -d --build
docker compose exec zervis python -m zervis.portal.primeiro_acesso
```

O último comando gera o endereço HTTPS (Cloudflare) e o convite de uso único para criar a senha e ativar o autenticador (TOTP). Para acesso via túnel SSH local, consulte [docs/vps.md](docs/vps.md).

### 2. Instalar no PC (Linux)

Como usuário comum, com `git`, `make` e `curl` (no Ubuntu 24.04: `sudo apt install git make curl xdg-utils pulseaudio-utils`):

```sh
git clone https://github.com/gestordescomplicaa-web/zervis.git
cd zervis && deploy/instalar-pc.sh
```

Instala a última release estável (use `--desenvolvimento` para seguir a `master`), configura o `systemd --user`, registra o comando `zervis` e abre o painel em `http://127.0.0.1:8795/`.

### 3. Instalar numa VPS

Ubuntu 24.04 / Debian 12+ como usuário comum (não root):

```sh
git clone https://github.com/gestordescomplicaa-web/zervis.git
cd zervis && deploy/instalar-servidor.sh
```

Guia completo em [docs/vps.md](docs/vps.md).

### 4. Desenvolver

Linux, Python 3.12–3.14, Node.js 22+ e [uv](https://docs.astral.sh/uv/):

```sh
uv sync && npm ci
make check                 # ruff, mypy --strict, tsc, pytest, Chromium E2E e Go
uv run python -m zervis    # painel em http://127.0.0.1:8795/
```

CLI de operação: `zervis status`, `zervis doctor`, `zervis update`, `zervis logs`, `zervis abrir`, `zervis avaliar` e `zervis uninstall`.

---

## Documentação

| Documento | Conteúdo |
|---|---|
| [docs/04-arquitetura.md](docs/04-arquitetura.md) | Topologia de processos, FSM, cérebros, SQLite e contratos |
| [docs/06-qualidade.md](docs/06-qualidade.md) | Regras de engenharia obrigatórias e porta de qualidade |
| [docs/essencia.md](docs/essencia.md) | Invariantes de produto e segurança |
| [docs/adr/](docs/adr/) | 156 registros de decisão arquitetural com medições |
| [docs/placar.md](docs/placar.md) | Avaliação de julgamento do cérebro e latência medida |
| [docs/matriz-comparativa.md](docs/matriz-comparativa.md) | Comparação detalhada com Hermes e OpenClaw |
| [docs/roteiro.md](docs/roteiro.md) | Próximos passos em ordem |
| [docs/pc.md](docs/pc.md) · [docs/vps.md](docs/vps.md) | Guias de operação no PC e em servidor |
| [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) | Como contribuir e política de segurança |

## Licença

[AGPL-3.0-or-later](LICENSE). Créditos e licenças de componentes e modelos de terceiros em [THIRD_PARTY.md](THIRD_PARTY.md).
