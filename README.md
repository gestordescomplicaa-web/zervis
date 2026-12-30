<div align="center">
  <img src=".github/ze-logo.svg" width="148" alt="Logo do Zé, o assistente Zérvis">
  <h1>Zérvis</h1>
  <p><strong>Assistente operacional local-first por voz para Linux e VPS — com controle do PC (Skydive), agentes de código, navegador RPA, webhooks e gestão de empresas no WhatsApp e Telegram.</strong></p>
  <p>Orquestra sessões de código com conferência automática por testes, opera seu computador localmente ou a partir de uma VPS, aprende roteiros de navegador em lote, filtra webhooks externos e gere grupos corporativos no WhatsApp e Telegram — sempre com política única de segurança <em>fail-closed</em>.</p>
  <p>
    <a href="#em-resumo">Em resumo</a> ·
    <a href="#na-prática">Na prática</a> ·
    <a href="#começar-rápido">Começar rápido</a> ·
    <a href="#arquitetura-e-pilares-de-engenharia">Arquitetura</a> ·
    <a href="#núcleo-vs-módulos">Núcleo vs. Módulos</a> ·
    <a href="#em-números-e-eficiência-medida">Eficiência medida</a> ·
    <a href="docs/adr/">167 ADRs</a>
  </p>
  <p>
    <a href="LICENSE"><img alt="Licença AGPL-3.0-or-later" src="https://img.shields.io/badge/licen%C3%A7a-AGPL--3.0--or--later-45c6d8?style=flat-square"></a>
    <a href="https://github.com/gestordescomplicaa-web/zervis/actions/workflows/check.yml"><img alt="Verificação" src="https://img.shields.io/github/actions/workflow/status/gestordescomplicaa-web/zervis/check.yml?branch=master&label=CI&style=flat-square"></a>
    <img alt="Linux · VPS/Docker · Estação Go · Android" src="https://img.shields.io/badge/plataforma-Linux%20%C2%B7%20Docker%20%C2%B7%20Esta%C3%A7%C3%A3o%20Go%20%C2%B7%20Android-45c6d8?style=flat-square">
    <img alt="Python 3.12 a 3.14" src="https://img.shields.io/badge/python-3.12%E2%80%933.14-45c6d8?style=flat-square">
  </p>
</div>

## Em resumo

O **Zérvis** é um assistente pessoal e operacional que roda no **seu Linux ou na sua VPS**, usando as IAs que você já tem (assinaturas ou chaves de API). Em poucas linhas, o que ele faz por você:

- **Conversa por voz em tempo real** no PC, navegador ou celular Android (até com a tela bloqueada), podendo ser interrompido no meio da frase e com **filtro espectral de eco de mídia** para ignorar YouTube/música vazando do headset sem alterar o sistema.
- **Opera seu computador (Skydive)** — visão HD com grade `0..1000`, assinatura enxuta sem custo de API e controle local **ou direto da sua VPS para o seu PC** sem instalar nada no computador (`zervis-estacao` nativo em Windows Win32, macOS CoreGraphics/Retina e Linux Wayland/X11, ~7 MB).
- **Orquestra agentes de código** (Claude Code, Codex, Antigravity e OpenCode) em cópias Git isoladas, roda testes, vigia PRs/CI e só te avisa quando terminar conferido.
- **Automatiza o navegador (RPA)** lado a lado com você: grava e aprende roteiros para repetir tarefas em lote (planilhas CSV/Excel) **sem gastar tokens por linha**, pausando quando você clicar em **Assumir**.
- **Atende WhatsApp e Telegram (pessoal e grupos de empresas)** — WhatsApp nativo em Go com fila anti-ban e transcrição + Bot oficial do Telegram sem risco de banimento, leitura de `.xlsx`/`.csv`/`.pdf`, permissões por setor, cota semanal e LGPD.
- **Recebe webhooks genéricos com filtro inteligente** (`POST /webhook/<slug>`, Bearer ou HMAC-SHA256) para eventos de Stripe, Kiwify, n8n, GitHub ou sistemas próprios, filtrando em código antes de chamar o modelo e avisando só o que importa.
- **Conecta qualquer ferramenta (MCP + 2.000+ apps Composio) com MCP Code Mode universal** — comprime centenas de ferramentas MCP para apenas **2** dentro de sandbox `bubblewrap` (até **-99,4%** de schema medido), com **observabilidade por missão** (linha do tempo, duração, tokens, custo e replay) e aprovação explícita antes de qualquer ação sensível.

> **Por que construir assim:** assistentes comuns ficam presos a uma janela de chat, misturam credenciais entre clientes, gastam dezenas de milhares de tokens repetindo schemas de ferramentas ou executam ações sem auditoria. O Zérvis roda na sua máquina ou VPS com **10 provedores oficiais** (Claude, Codex, Antigravity/Google, OpenCode, Gemini 3 API, Anthropic API, OpenAI API, OpenRouter, OmniRoute e Ollama local), **Switch Auto**, teto mensal de API e segurança *fail-closed* por código.

---

## Na prática

Tudo abaixo funciona pela voz (microfone do PC, navegador HTTPS ou app Android com tela bloqueada) ou pelo chat do painel:

| Você pede | O que o Zérvis executa |
|---|---|
| *"Abre o Kdenlive, pega meu último vídeo e arrasta para a timeline."* | Usa o **Skydive** (local ou **da VPS para seu PC** via `zervis-estacao` de ~7 MB): lê arquivos recentes em `<5 ms`, enxerga a tela em RAM com zoom nativo 1:1, redimensiona janelas, clica e arrasta com precisão — respeitando TTL, `VigiaDeriva` e bloqueio de telas sensíveis. |
| *"Na loja, corrige o erro do cupom no checkout e pede para outra sessão revisar."* | Cria cópias Git isoladas (`worktree`), delega para Claude Code, Codex, Antigravity ou OpenCode em sandbox (`bwrap` + `seccomp`), roda `make check`/testes e só avisa no fim com evidência conferida. |
| *"Emite a nota fiscal de cada cliente da planilha de novembro."* | Abre o navegador próprio ao lado do chat e executa o roteiro aprendido em lote (CSV/Excel) **sem chamar o LLM a cada linha**, pausando em captcha ou se você clicar em **Assumir**. |
| *"No grupo do financeiro, lê a planilha que enviaram e gera o resumo executivo."* | **Harness Corporativo no WhatsApp:** fila durável anti-ban em Go (`WaCalls`), leitura sob demanda de `.xlsx`/`.csv`/`.pdf`, áudio transcrito, permissões por setor/operador, aprovação no painel, cota semanal de tokens e LGPD. |
| *"Pesquisa os concorrentes da empresa X e traz o CNPJ e os sócios."* | Busca pelo `SearXNG` local + `Trafilatura` atrás de trava de rede pública, consulta BrasilAPI/Receita, guarda as fontes e marca o turno como externo (*taint tracking*). |
| *"Troca o cérebro do Skydive para Mais inteligente"* · *"Muda para o Antigravity."* | Troca o modelo por papel em tempo real (ou faz failover automático pelo **Switch Auto**) mantendo a mesma persona, as mesmas 137 ferramentas MCP e o mesmo registro em `atividade.db`. |

---

## Em ação

<!-- Espaço reservado para o vídeo de introdução (30–60 s mostrando voz, Skydive Remoto e WhatsApp) -->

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
  <em>Modo Imersão 3D (módulo opcional): explicações visuais, diagramas, mapas reais (IBGE / Natural Earth) e modelos 3D controlados por voz ou gestos (<a href="docs/adr/0047-cenas-que-o-ze-escreve.md">ADR 0047</a>).</em>
</p>

---

## Começar rápido

### Pré-requisitos

| Item | Requisito |
|---|---|
| **Onde roda** | Linux x86-64 ou arm64 (Ubuntu 22.04/24.04, Debian 12+, Arch/Omarchy), VPS Linux ou Docker (Linux, macOS e Windows) |
| **Recursos** | 2 GB RAM mínimo (4 GB recomendado com sessões de código) · ~3 GB de disco livre |
| **Contas** | Pelo menos **1 cérebro** (ex.: chave da **Gemini API**, assinatura **Claude / Codex / Antigravity**, **OpenCode**, **OpenAI / Anthropic / OpenRouter** ou **Ollama** local). Chave **Deepgram** opcional para entrada por voz. |

### 1. Testar em 30 segundos com Docker *(imagem pronta no `ghcr.io`, sem compilar)*

Roda como usuário comum com `tini`, `cap_drop: ALL` e `no-new-privileges` ([compose.ghcr.yaml](compose.ghcr.yaml)):

```sh
curl -fsSLO https://raw.githubusercontent.com/gestordescomplicaa-web/zervis/master/compose.ghcr.yaml
docker compose -f compose.ghcr.yaml pull
docker compose -f compose.ghcr.yaml up -d
docker compose -f compose.ghcr.yaml exec zervis python -m zervis.portal.primeiro_acesso
```

O último comando mostra o endereço HTTPS (Cloudflare Tunnel) e o código único de primeiro acesso para criar a senha e ativar o autenticador (TOTP). Para construir a imagem localmente, use `docker compose up -d --build` ([compose.yaml](compose.yaml)).

### 2. Instalar no PC (Linux)

Como usuário comum, com `git`, `make` e `curl` (no Ubuntu 24.04: `sudo apt install git make curl xdg-utils pulseaudio-utils`):

```sh
git clone https://github.com/gestordescomplicaa-web/zervis.git
cd zervis && deploy/instalar-pc.sh
```

Instala a última release estável (use `--desenvolvimento` para seguir a `master`), configura o `systemd --user`, registra o comando `zervis` e abre o painel em `http://127.0.0.1:8795/`.

### 3. Instalar numa VPS *(e controlar seu PC sem instalar o Zérvis nele)*

Na VPS (Ubuntu 24.04 / Debian 12+, usuário comum não-root):

```sh
git clone https://github.com/gestordescomplicaa-web/zervis.git
cd zervis && deploy/instalar-servidor.sh
```

Guia completo em [docs/vps.md](docs/vps.md). Para a VPS operar a tela, o mouse e os aplicativos do **seu computador local** sem instalar Python nem Zérvis no PC ([ADR 0162](docs/adr/0162-ponte-skydive-estacao.md)):

1. No painel da VPS, abra **Controle do PC → Computadores conectados → Conectar computador** para gerar um código único de 8 letras.
2. Baixe o executável portátil **`zervis-estacao`** (~7 MB, zero dependências) na [página de Releases](https://github.com/gestordescomplicaa-web/zervis/releases/latest) e rode no seu PC:
   ```sh
   ./zervis-estacao --temporario https://ENDERECO-DA-SUA-VPS CODIGO
   ```
3. Conceda permissão temporária em **Controle do PC** (ou pela voz). Fechar com `Ctrl+C` corta o acesso no ato sem deixar arquivos no disco.

> **Estado de validação da Estação (`zervis-estacao`):** validado em produção real em **Linux Wayland/Hyprland (Omarchy)**; os binários para **Linux X11, Windows (`.exe`) e macOS** compilam e são publicados na Release em fase beta (ainda em validação em máquinas reais).

### Seu primeiro minuto após abrir o painel

1. Abra **Modelos** (`#modelos`) e conecte **1 conta ou cole 1 chave de API** (ex.: Gemini API ou Claude/Antigravity) → clique em **Salvar**.
2. Volte ao **Início** (`#inicio`) e mande uma mensagem no chat (*"O que você consegue fazer?"* ou *"Pesquise o preço atual do dólar"*).
3. Opcional: em **Ajustes → Voz**, cole sua chave Deepgram para ativar o botão **Falar**; em **Ajustes → Módulos**, ligue apenas os módulos extras que quiser (WhatsApp/Redes sociais, Empresas, Marketing, Prospecção, Imersão 3D, Projetos 3D ou Dispositivos).

---

## Arquitetura e pilares de engenharia

O Zérvis é mantido com disciplina de engenharia de sistemas: **166 ADRs** documentando decisões com medições reais antes de otimizar ou reescrever.

1. **Processos isolados por ciclo de vida (`systemd --user` ou `tini` no Docker).**
   Reiniciar o Zé não interrompe agentes trabalhando nem derruba o WhatsApp: os PTYs das sessões vivem no supervisor `zervis-oficina` via Unix socket ([ADR 0068](docs/adr/0068-supervisor-das-sessoes.md)), o WhatsApp nativo roda à parte em `zervis-atendimento` + `WaCalls` em Go ([ADR 0031](docs/adr/0031-atendimento-whatsapp-e-telefonia.md)) e o acesso externo HTTPS fica isolado em `zervis-tunel` (`cloudflared`).
2. **Paridade universal de modelos e Switch Auto ([ADR 0161](docs/adr/0161-paridade-universal-modelos.md)).**
   Todos os 10 provedores passam pelo mesmo despacho único (`zervis/cerebro/despacho.py`) e pelo mesmo funil de segurança — vigia pré-chamada, confirmação falada, marcação de texto externo e auditoria em `atividade.db`. Um teste AST (`tests/test_paridade_funcionalidades.py`) e `tests/test_paridade_dos_cerebros.py` travam a paridade na CI.
3. **Segurança *fail-closed* em camadas.**
   - **Zero plugin in-process:** extensões entram como `SKILL.md` (`agentskills.io`) ou servidores MCP em processos separados, presos à pasta do projeto para que credenciais de um cliente nunca vazem para outro.
   - **Rastreio de entrada externa ("turno de fora", [ADR 0073](docs/adr/0073-entrada-de-fora.md)):** texto lido da web, e-mail, sessões ou mensagens é tratado estritamente como dado — qualquer ação com efeito depois disso exige aprovação explícita.
   - **Controle do PC em duas camadas ([ADR 0162](docs/adr/0162-ponte-skydive-estacao.md)):** permissão explícita com TTL, `VigiaDeriva`, catálogo fechado de ações RPC (nunca shell livre pela ponte) e bloqueio local de janelas sensíveis (cofres de senha, `polkit`, bancos) e atalhos destrutivos tanto na Central quanto na Estação.
   - **Superfície mínima:** serviços escutam apenas em `127.0.0.1` com token por instância, proteção contra DNS rebinding, CSP estrito, TOTP no acesso remoto, segredos `0600` fora dos bancos SQLite e Docker endurecido (`cap_drop: ALL`, `no-new-privileges`).
4. **Economia estrutural de tokens e MCP Code Mode universal ([ADR 0163](docs/adr/0163-mcp-code-mode.md)).**
   Em vez de despejar centenas de JSON Schemas de ferramentas MCP em todo turno, o **MCP Code Mode** (ativo automaticamente acima de 20 ferramentas em **todos os cérebros** — Claude, Antigravity, Codex, OpenCode, APIs, Ollama local e Harness Corporativo — e para **qualquer servidor MCP** interno ou externo + Composio) expõe apenas 2 meta-ferramentas (`mcp_buscar` + `mcp_executar`). O script Python roda em sandbox `bubblewrap` sem rede nem disco, filtra/cruza/soma listas grandes em 1 rodada e mantém cada chamada `mcp.<ferramenta>(...)` atravessando o funil *fail-closed* de aprovação e auditoria. Conjuntos enxutos (como o Skydive) continuam no modo direto. Além disso, buscas ficam em **SQLite WAL + FTS5**, comandos imediatos do PC (`desktop_rapido`) e roteiros RPA executam em **0 tokens**, e conversas curtas passam pela **via rápida**.
5. ***Fitness functions* arquiteturais no CI.**
   `make check` roda `ruff` (formatação, lint, segurança `S` e `ASYNC`), `mypy --strict`, `tsc --noEmit`, `pytest`, testes E2E do painel e da Imersão em **Chromium real** e `go vet` / `go test` (`WaCalls` e `zervis-estacao`). Testes travam o teto de **800 linhas** por módulo Python (`tests/test_tamanho_dos_modulos.py`), ausência de dados pessoais no código (`tests/test_usuario.py`) e sincronismo entre páginas do painel e autoconhecimento (`tests/test_mapa.py`).

### Modelo de permissão por ação

| Nível | Exemplos | Regra aplicada pelo núcleo |
|---|---|---|
| **Leitura** | Ler WhatsApp, buscar pesquisas, listar sessões, ver tela, arquivos recentes | Executa direto e registra em `atividade.db`. |
| **Efeito** | Enviar mensagem, delegar sessão, agendar, operar apps | Lê em voz alta a ação exata; só executa com `"sim"` dentro de 40 s (silêncio ou ambiguidade negam). |
| **Controle do PC (Skydive)** | Mover, clicar, arrastar, digitar, atalhos, janelas | Desligado por padrão; exige concessão explícita com TTL + botão/comando de parada instantânea; bloqueia senhas e janelas sensíveis. |
| **Turno de fora** | Ação solicitada após leitura de página web, e-mail ou mensagem externa | Eleva exigência de confirmação contra prompt injection indireto ([ADR 0073](docs/adr/0073-entrada-de-fora.md)). |
| **Sistema / Destrutivo** | Comandos críticos do sistema, apagar dados | Política por nível de risco (frase exata ou proibido); exclusão definitiva só pelo painel. |

### Visão geral do sistema

```mermaid
flowchart TB
    subgraph rostos["Entradas e Estações"]
        mic["Microfone / PipeWire"]
        nav["Painel Web + Voz WS<br>(JS + JSDoc, sem bundler)"]
        app["App Zé Voz<br>(Android, tela bloqueada)"]
        est["zervis-estacao (Go, ~7 MB)<br>Ponte Skydive Remoto (WSS /estacao/ws)"]
        holo["Imersão 3D (opcional)<br>(Three.js + MediaPipe)"]
    end

    subgraph servico["zervis.service (núcleo síncrono + laços asyncio)"]
        voz["Voz<br>openWakeWord · Silero VAD · Deepgram · Piper/Nuvem"]
        nucleo["Núcleo<br>FSM de estados · serviços · portal :8795 · EstacaoHub"]
        cerebro["Despacho Único + Switch Auto (ADR 0161)<br>10 provedores · Via rápida · Skydive dedicado"]
        mcp["MCP Code Mode (ADR 0163, bwrap)<br>137 ferramentas internas + MCPs externos + Apps (Composio)"]
        dados["SQLite WAL por domínio + FTS5<br>(pool por thread · segredos 0600 fora do banco)"]
    end

    subgraph isolados["Processos isolados por ciclo de vida"]
        oficina["zervis-oficina (Unix socket)<br>PTYs de Claude Code, Codex, Antigravity e OpenCode"]
        atend["zervis-atendimento + WaCalls (Go)<br>WhatsApp nativo, ligações e Harness Corporativo"]
        tunel["zervis-tunel (cloudflared)<br>HTTPS sem abrir porta"]
        ondemand["Sob demanda<br>Live (LiveKit) · Playwright MCP · SearXNG · ai-memory"]
    end

    mic & nav & app --> voz <--> nucleo
    nav <--> nucleo
    est <-->|WSS HTTPS · catálogo fechado| nucleo
    holo <--> nucleo
    nucleo <--> cerebro <--> mcp --> dados
    nucleo <--> oficina
    nucleo <-->|API local + token| atend
    nucleo -.-> ondemand
    tunel --> nucleo
```

Detalhes completos de contratos, máquina de estados e persistência estão em [docs/04-arquitetura.md](docs/04-arquitetura.md).

---

## Núcleo vs. Módulos

Uma instalação limpa (PC ou VPS) nasce apenas com o **Zérvis Core** ([ADR 0158](docs/adr/0158-nucleo-e-modulos-opcionais.md)). Domínios de negócio ou hardware local ficam desligados por padrão e são ativados individualmente em **Ajustes → Módulos**:

| Camada | Módulos / Áreas | O que entrega |
|---|---|---|
| **Zérvis Core** *(ligado por padrão)* | **Cérebros, Voz e Presença** | 10 provedores + Switch Auto + orçamento de API, `"Ei Zé"` local, Deepgram, Piper local (Cadu), voz pelo navegador HTTPS e app Android. |
| **Zérvis Core** *(ligado por padrão)* | **Skydive (Controle do PC)** | Operador visual em RAM com zoom 1:1, cliques/arrastar/janelas, arquivos recentes, seletor próprio de cérebro e ponte remota VPS → PC (`zervis-estacao`). |
| **Zérvis Core** *(ligado por padrão)* | **Sessões & Orquestração** | Claude Code, Codex, Antigravity e OpenCode em `bwrap` + `seccomp` + `worktree`, Time de sessões em grade, Tarefas Conferidas, Vigia de PR/CI e Revisor. |
| **Zérvis Core** *(ligado por padrão)* | **Navegador RPA & Cofre** | Playwright MCP lado a lado, Modo Turbo, gravação/aprendizado de roteiros (0 token/clique), lotes CSV/Excel, roteiros agendados, inspeção de front local e Cofre TOTP. |
| **Zérvis Core** *(ligado por padrão)* | **Memória, Foco, Skills, Apps & MCP** | `ai-memory` FTS5 anti-envenenamento, Foco interativo, `SKILL.md`, Pesquisa Profunda (`SearXNG` + CNPJ), Composio (2.000+ apps), conectores MCP OAuth, Automações e Autodesenvolvimento. |
| **Opcional** | **Redes sociais** (`atendimento`) | WhatsApp nativo em Go (`WaCalls`) com chamadas de voz, transcrição, anti-ban, atendente de leads e Instagram (comentários, Direct e publicação). |
| **Opcional** | **Empresas** (`empresas`) | Harness Corporativo multi-empresa em grupos de **WhatsApp e Telegram** por setor, leitura de `.xlsx`/`.csv`/`.pdf`, aprovação fail-closed, cotas semanais, relatórios e LGPD ([ADR 0160](docs/adr/0160-harness-corporativo.md), [ADR 0166](docs/adr/0166-telegram-harness-corporativo.md)). |
| **Opcional** | **Marketing e Prospecção** | Gestão de site/blog por PR, posts/carrosséis, fábrica de vídeos, métricas Google e prospecção B2B (Google Maps/Apify → WhatsApp). |
| **Opcional** | **Imersão 3D, Projetos 3D e Dispositivos** | Avatar holográfico Three.js + gestos MediaPipe; modelagem/fatiamento + impressora Bambu Lab; câmera IP iCSee com voz bidirecional e Modo TV (hardware só no PC). |

---

## Trade-offs assumidos

Decisões tomadas de propósito para manter o sistema simples de operar por uma pessoa só, sem infraestrutura extra:

- **SQLite WAL por domínio em vez de PostgreSQL:** zero servidor de banco para instalar, backup consistente nativo, isolamento de falha por área e busca FTS5 embutida. Em contrapartida, o foco é uso pessoal ou de consultoria (single-node), não multi-tenant de alta escala.
- **JavaScript nativo + JSDoc (`tsc --noEmit`) em vez de React/Vite:** zero etapa de build para o navegador, abertura do painel abaixo de 130 KB (vigiada por teste) e páginas carregadas sob demanda.
- **Python + Go por papel, sem reescrita prematura ([ADR 0032](docs/adr/0032-arquitetura-para-crescer.md)):** o tempo dominante de uma conversa está na rede/LLM (1,0–5,0 s), enquanto Python orquestra em milissegundos; **Go** entra onde há mídia persistente (`WaCalls`) e distribuição portátil sem dependências (`zervis-estacao`), e **C++/ONNX** (`onnxruntime`, `Piper`) cuida da inferência local.
- **Sem loja de plugins in-process:** prioriza previsibilidade e segurança (*fail-closed*) acima da conveniência de instalar código arbitrário rodando dentro do núcleo.

---

## Em números e eficiência medida

### Base de código (`v0.14.0`, medido em 29/12/2026 no repositório)

| Camada | Stack | Dimensão |
|---|---|---|
| **Núcleo, voz, cérebros, Skydive e domínios** | Python 3.12–3.14 (`uv`, dependências pinadas) | **~104 mil linhas** em 416 módulos (todos ≤ 800 linhas) |
| **WhatsApp (`WaCalls`) + Estação (`zervis-estacao`)** | Go (`whatsmeow`, `pion`; `zervis-estacao` em stdlib pura) | **~24,5 mil linhas** (`22,1 mil` + `2,4 mil`) |
| **Painel web e Imersão 3D** | JS ES Modules + JSDoc (`tsc --noEmit`, sem `vendor/`) | **~16,6 mil linhas** (zero bundler) |
| **App de voz (`android/`)** | Java / Kotlin | **~2,6 mil linhas** |
| **Ferramentas MCP internas** | `zervis/cerebro/ferramentas/` | **137 ferramentas** (+ qualquer MCP externo via Code Mode) |
| **Testes automatizados** | `pytest`, Chromium E2E, `go test` | **2.837 testes** em 277+ arquivos Python + Imersão + suítes Go (CI paralela em ~4 min) |
| **Decisões de arquitetura** | Markdown com medições | **167 ADRs** em [docs/adr/](docs/adr/) |

### Eficiência e qualidade medidas

Medições na máquina real (AMD Ryzen 5 8500G, Linux com Btrfs, 05/12/2026 após [ADR 0156](docs/adr/0156-eficiencia-em-repouso.md)) e bateria oficial em [docs/placar.md](docs/placar.md):

| Métrica | Valor medido | Contexto |
|---|---:|---|
| **RSS do núcleo Python (perfil isolado)** | **386 MB** | Queda de 64,8% sobre 1.099 MB; 24 threads (antes: 61); `7 syscw` em 10 s idle (-98,4%) |
| **RSS do núcleo Python (produção real)** | **411 MB** | Queda de 56,6% sobre 948 MB; `livekit-server` (0 MB) e GPU `/dev/dri` fechados em repouso* |
| **Escrita real em SSD (Btrfs, produção)** | **2,46 MB/min** | Queda de 87,7% sobre ~20 MB/min (~28 GB/dia → ~3,5 GB/dia) com o painel aberto |
| **Resposta do painel local** | **0,8 ms** | `HTTP 200` em `127.0.0.1` |
| **Voz local (Piper Cadu, primeira frase)** | **~130 ms** | `onnxruntime` ajustado a 1 thread por núcleo físico (máx. 4) |
| **MCP Code Mode universal (produção PC)** | **-99,4% schema** | `252 → 2 ferramentas` (`256.036 → 1.481 bytes`) com MCPs externos + Playwright + Zé em `bwrap` ([ADR 0163](docs/adr/0163-mcp-code-mode.md)) |
| **MCP Code Mode universal (produção VPS)** | **-97,7% schema** | `101 → 2 ferramentas` (`63.384 → 1.471 bytes`) no Antigravity em VPS Linux (`bwrap` ativo) |
| **Avaliação de julgamento do cérebro** | **99%** | Rodada de 22/12/2026 (`v0.9.1`, `antigravity:gemini-4-carbon-medium`, 93 cenários em 8 áreas, 100% contra injeção de prompt — [docs/placar.md](docs/placar.md)) |
| **Binário portátil `zervis-estacao`** | **6,7–7,3 MB** | Go 1.26+ (`CGO_ENABLED=0`, 0 deps, drivers nativos Win32/DPIAware, macOS CoreGraphics/Retina e Linux Wayland/X11) |

*\*Nota transparente sobre memória total em produção: quando configurados residentes para resposta imediata, processos filhos externos (como agentes CLI em modo `acp`, Playwright MCP ou conectores MCP locais) somam seu próprio RSS ao cgroup do serviço; em VPS enxuta sem painel local, o requisito mínimo continua 2 GB de RAM (4 GB com sessões de código).*

---

## Como se compara — e quando escolher outro

Comparação factual pela documentação oficial (detalhes e fontes em [docs/matriz-comparativa.md](docs/matriz-comparativa.md)):

| Capacidade | Hermes | OpenClaw | Zérvis (`v0.14.0`) |
|---|---|---|---|
| Conversa por múltiplos mensageiros | ● Telegram, Discord, Slack, WhatsApp | ● +25 canais | ◐ Voz, painel, app Android, WhatsApp e **Telegram** |
| Voz local-first (ativação treinada, Live, interrupção) | ◐ provedores de voz | ◐ Talk Mode | ● pipeline completo local + app Android |
| MCP Code Mode universal em sandbox (`bwrap` + *fail-closed*) | — | — | ● **-97,7% a -99,4%** de schema em todos os 10 provedores e qualquer MCP |
| Controle visual do PC (local + remoto VPS → PC) | — | ◐ via node | ● Skydive (visão RAM, zoom 1:1) + `zervis-estacao` Go (~7 MB) |
| Orquestração de sessões de código (4 agentes) | — | — | ● PTY isolado, `bwrap`/`seccomp`, worktree e conferência por testes |
| Harness Corporativo multi-empresa no WhatsApp | — | — | ● grupos por setor, `.xlsx`/`.pdf`, aprovação, cotas e LGPD |
| Navegador assistido + aprendizado de roteiros em lote | — | — | ● lado a lado, pausa/assunção, Cofre TOTP e repetição sem LLM |
| Auditoria e observabilidade por missão (timeline + replay) | ◐ | ◐ | ● `atividade.db` + aba **Missões** (passos, tempo, custo, replay — [ADR 0164](docs/adr/0164-observabilidade-por-missao.md)) |
| Webhooks genéricos autenticados com filtro em código | ● hooks | ● hooks e webhooks | ● `POST /webhook/<slug>` (Bearer/HMAC, filtro determinístico — [ADR 0165](docs/adr/0165-webhooks-genericos.md)) |
| Plugins rodando código de terceiros dentro do núcleo | ● | ● ClawHub | — de propósito (*fail-closed*) |

Legenda: **●** nativo · **◐** parcial · **—** não tem.

- **Escolha OpenClaw** se sua prioridade for conversar com o assistente por dezenas de mensageiros e apps móveis prontos.
- **Escolha Hermes** se você busca um generalista focado em centenas de modelos, integrações de IDE e ecossistema aberto de plugins.
- **Escolha Zérvis** se o seu foco é **voz mãos livres, controle do PC local/remoto (Skydive), orquestração verificada de agentes de código, automação de navegador e operação corporativa de clientes no WhatsApp no seu próprio Linux ou VPS**.

---

## Desenvolver

Linux, Python 3.12–3.14, Node.js 22+, Go 1.26+ e [uv](https://docs.astral.sh/uv/):

```sh
uv sync && npm ci
make check                 # ruff, mypy --strict, tsc, pytest, Chromium E2E e Go
uv run python -m zervis    # painel em http://127.0.0.1:8795/
```

CLI de operação: `zervis status`, `zervis doctor`, `zervis perfis`, `zervis update`, `zervis logs`, `zervis abrir`, `zervis avaliar`, `zervis placar` e `zervis uninstall`.

---

## Documentação

| Documento | Conteúdo |
|---|---|
| [docs/04-arquitetura.md](docs/04-arquitetura.md) | Topologia de processos, FSM, cérebros, SQLite e contratos |
| [docs/06-qualidade.md](docs/06-qualidade.md) | Regras de engenharia obrigatórias e porta de qualidade |
| [docs/essencia.md](docs/essencia.md) | Invariantes de produto e segurança |
| [docs/adr/](docs/adr/) | 166 registros de decisão arquitetural com medições |
| [docs/placar.md](docs/placar.md) | Avaliação de julgamento do cérebro e latência medida |
| [docs/matriz-comparativa.md](docs/matriz-comparativa.md) | Comparação detalhada com Hermes e OpenClaw |
| [docs/roteiro.md](docs/roteiro.md) | Próximos passos em ordem |
| [docs/pc.md](docs/pc.md) · [docs/vps.md](docs/vps.md) | Guias de operação no PC e em servidor |
| [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) | Como contribuir e política de segurança |

## Licença

[AGPL-3.0-or-later](LICENSE). Créditos e licenças de componentes e modelos de terceiros em [THIRD_PARTY.md](THIRD_PARTY.md).
