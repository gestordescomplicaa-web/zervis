<div align="center">
  <img src=".github/ze-logo.svg" width="148" alt="Logo do Zé, o assistente Zérvis">
  <h1>Zérvis</h1>
  <p><strong>Assistente pessoal local-first por voz para Linux e VPS: conduz agentes de código com conferência automática, opera sites lado a lado, atende o WhatsApp e separa clientes por projeto.</strong></p>
  <p>Você fala; o Zé executa, pede confirmação antes do que tem efeito e avisa quando termina.<br>Com Claude Code, Codex, Antigravity (Google), OmniRoute ou modelo local no Ollama — atrás de uma política única.</p>
  <p>
    <a href="#em-ação">Em ação</a> ·
    <a href="#arquitetura-e-pilares-de-engenharia">Arquitetura</a> ·
    <a href="#eficiência-medida">Eficiência medida</a> ·
    <a href="#testar-em-2-minutos-docker">Testar com Docker</a> ·
    <a href="#instalar-no-pc">Instalar no PC</a> ·
    <a href="docs/vps.md">VPS</a> ·
    <a href="docs/adr/">156 ADRs</a>
  </p>
  <p>
    <a href="LICENSE"><img alt="Licença AGPL-3.0-or-later" src="https://img.shields.io/badge/licen%C3%A7a-AGPL--3.0--or--later-45c6d8?style=flat-square"></a>
    <a href="https://github.com/gestordescomplicaa-web/zervis/actions/workflows/check.yml"><img alt="Verificação" src="https://img.shields.io/github/actions/workflow/status/gestordescomplicaa-web/zervis/check.yml?branch=master&label=CI&style=flat-square"></a>
    <img alt="Linux · Docker · Android" src="https://img.shields.io/badge/plataforma-Linux%20%C2%B7%20Docker%20%C2%B7%20Android%20(voz)-45c6d8?style=flat-square">
    <img alt="Python 3.12 a 3.14" src="https://img.shields.io/badge/python-3.12%E2%80%933.14-45c6d8?style=flat-square">
  </p>
</div>

> **Em uso diário por quem o constrói.** Cada decisão de engenharia, medição real e compromisso de arquitetura está registrada em [docs/adr/](docs/adr/).

---

## Em ação

<p align="center">
  <img src="docs/imagens/01-navegador-lista.png" alt="Navegador do Zé executando um lote de 20 notas fiscais ao lado da conversa, com controle para pausar ou assumir" width="100%">
  <em>Navegador próprio ao lado do chat: o Zé executa roteiros aprendidos sem gastar tokens a cada linha, enquanto você assiste e pode pausar ou assumir a tela a qualquer momento (<a href="docs/adr/0143-navegador-do-ze-ao-lado-da-conversa.md">ADR 0143</a>, <a href="docs/adr/0147-aprender-com-o-resultado.md">0147</a>).</em>
</p>

<p align="center">
  <img src="docs/imagens/02-tarefa-conferida.png" alt="Tarefa conferida no painel do Zérvis: o Zé delega correção e revisão a sessões de código e confere com make check antes de avisar" width="100%">
  <em>Orquestração de sessões de código com conferência automática: o Zé planeja, delega em cópias Git isoladas, roda a suíte de testes e só avisa no fim com o resultado verificado (<a href="docs/adr/0150-tarefas-conferidas.md">ADR 0150</a>).</em>
</p>

<p align="center">
  <img src="docs/imagens/03-imersao.png" alt="Modo Imersão 3D do Zérvis com avatar holográfico e diagrama interativo de conexões" width="100%">
  <em>Modo Imersão 3D: explicações visuais, diagramas, mapas reais (IBGE / Natural Earth) e modelos 3D controlados por voz ou gestos (<a href="docs/adr/0047-cenas-que-o-ze-escreve.md">ADR 0047</a>).</em>
</p>

---

## Arquitetura e pilares de engenharia

O Zérvis foi desenhado para rodar 24/7 no seu Linux ou em uma VPS com disciplina de produto e segurança defensiva:

1. **Processos isolados por ciclo de vida (`systemd --user` ou `tini` no Docker).**
   Reiniciar o Zé não derruba sessões de código nem o WhatsApp: os PTYs dos agentes vivem no supervisor `zervis-oficina` (Unix socket, [ADR 0068](docs/adr/0068-supervisor-das-sessoes.md)), o WhatsApp nativo roda em `zervis-atendimento` + `WaCalls` em Go ([ADR 0031](docs/adr/0031-atendimento-whatsapp-e-telefonia.md)) e o acesso HTTPS fica isolado em `zervis-tunel` (`cloudflared`).
2. **Paridade multi-cérebro com política única.**
   Claude Code, Codex, Antigravity (conta Google), OmniRoute e modelos locais (Ollama / Gemma) passam pelo mesmo funil de regras — vigia, aprovação falada, registro em `atividade.db` e marcação de texto externo — vigiado pelo teste `tests/test_paridade_dos_cerebros.py` ([ADR 0154](docs/adr/0154-paridade-dos-cerebros.md), [ADR 0155](docs/adr/0155-ferramentas-e-pesquisa-fora-do-claude.md)).
3. **Segurança *fail-closed* e rastreio de entrada externa ("turno de fora").**
   - Nada executa código de terceiros dentro do processo do Zé: extensões entram como `SKILL.md` (agentskills.io) ou servidores MCP isolados, presos à pasta do projeto para que um cliente nunca veja as credenciais de outro.
   - Conteúdo vindo de web, e-mail, sessões ou mensagens marca o turno como externo ([ADR 0073](docs/adr/0073-entrada-de-fora.md)), exigindo confirmação explícita para qualquer ação com efeito colateral.
   - Portas escutam apenas em `127.0.0.1` com token por instância, proteção contra DNS rebinding, CSP estrito, TOTP no acesso remoto, segredos em arquivos `0600` fora do SQLite e imagem Docker com `cap_drop: ALL` e `no-new-privileges`.
4. **Economia de tokens e dados locais primeiro.**
   - Estado durável em **SQLite por domínio** (modo WAL, FTS5, migrações numeradas e pool de conexões por thread) — ler conversas, buscar no arquivo do WhatsApp, vigiar fontes e rodar roteiros aprendidos gastam **zero tokens**.
   - Ferramentas carregadas sob demanda (`ToolSearch` mantendo top-16 mais usadas em 30 dias no Claude, [ADR 0097](docs/adr/0097-ferramentas-sob-demanda.md)) e via rápida para respostas curtas.
5. **Engenharia guiada por medição e *fitness functions* no CI.**
   - `make check` exige `ruff` (formatação + lint + segurança `S` + `ASYNC`), `mypy --strict`, `tsc --noEmit` (JS com JSDoc sem etapa de build), `pytest`, E2E do painel e da Imersão em **Chromium real** e `go vet` / `go test` no WaCalls.
   - Testes arquiteturais impedem regressões estruturais: teto rígido de **800 linhas** por módulo Python (`tests/test_tamanho_dos_modulos.py`), zero dado pessoal no código (`tests/test_usuario.py`), paridade entre cérebros e autoconhecimento sincronizado com as páginas do painel (`tests/test_mapa.py`).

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

Detalhes completos de componentes, máquina de estados, contratos de arquivo e fluxos estão em [docs/04-arquitetura.md](docs/04-arquitetura.md).

---

## Em números (05/12/2026)

| Camada | Stack | Dimensão atual |
|---|---|---|
| **Núcleo, voz, cérebros e domínios** | Python 3.12–3.14 (`uv`, deps pinadas) | **~83 mil linhas** em 369 módulos |
| **WhatsApp nativo e ligações (`WaCalls`)** | Go (`whatsmeow`, `pion`) | **~21 mil linhas** |
| **Painel web e Imersão 3D** | JS ES Modules + JSDoc (`tsc --noEmit`) | **~22 mil linhas** (zero bundler) |
| **App de voz (`android/`)** | Java / Kotlin | **~2,6 mil linhas** |
| **Testes automatizados** | `pytest`, Chromium E2E, `go test` | **~2.450 testes** em 234 arquivos |
| **Decisões de arquitetura** | Markdown com medições | **156 ADRs** em [docs/adr/](docs/adr/) |

### Eficiência medida

Medições na máquina real (AMD Ryzen 5 8500G, Linux com Btrfs, 05/12/2026) após o [ADR 0156](docs/adr/0156-eficiencia-em-repouso.md) (Live e LiveKit sob demanda, pool SQLite por thread e escrita por mudança no laço 1 Hz):

| Métrica | Valor medido | Observação |
|---|---:|---|
| **RSS do processo principal em repouso** | **386 MB** | Redução de 64,8% sobre os 1.099 MB anteriores (Live ONNX 378 MB e LiveKit sob demanda) |
| **Threads do processo principal em repouso** | **24** | Redução de 60,7% (61 → 24); GPU `/dev/dri` não é aberta em repouso |
| **Escritas do processo principal em 10 s idle** | **7 `syscw`** | Redução de 98,4% (450 → 7) eliminando amplificação de escrita em Btrfs/SSD |
| **Voz local (Piper Cadu, primeira frase)** | **~130 ms** | `onnxruntime` ajustado a 1 thread por núcleo físico (máx. 4) |
| **Contexto fixo no Claude (`ToolSearch`)** | **~23 mil tokens** | Queda de ~45% frente aos ~42 mil com todas as ferramentas carregadas ([ADR 0097](docs/adr/0097-ferramentas-sob-demanda.md)) |
| **Avaliação de julgamento do cérebro** | **93%** | 103 cenários × 3 execuções, incluindo 95% em testes de injeção de prompt ([docs/placar.md](docs/placar.md)) |

---

## O que o Zé faz (Núcleo vs. Módulos)

| Área | Capacidades principais |
|---|---|
| **Voz em todo lugar** *(Núcleo)* | Ativação `"Ei Zé"` local (`openWakeWord` + Silero VAD), transcrição em streaming (`Deepgram nova-3`), fim de turno semântico, corte no meio da fala, modos Silencioso / Normal / Live, voz local (`Piper`) ou nuvem (`ElevenLabs` / `Fish`) e app Android (`Zé Voz`) com tela bloqueada. |
| **Oficina de código e integrações** *(Núcleo)* | Sessões reais de **Claude Code, Codex e Antigravity** em PTYs isolados (`git worktree`), **Tarefas Conferidas** com validação automática por testes ([ADR 0150](docs/adr/0150-tarefas-conferidas.md)), conectores MCP com OAuth por projeto e **Apps** (2 mil+ serviços via Composio com chave própria, [ADR 0148](docs/adr/0148-apps-pelo-composio.md)). |
| **Navegador do Zé e RPA** *(Núcleo)* | Playwright MCP lado a lado com o chat, cursor visível, pausa/assunção manual, aprendizado automático de roteiros ("Funcionou?", [ADR 0147](docs/adr/0147-aprender-com-o-resultado.md)) e execução em lote por CSV/Excel sem chamar o modelo a cada linha. |
| **Memória, Skills e Automações** *(Núcleo)* | Memória curta/longa (`ai-memory`), linha do tempo, nota do dia, skills no padrão `agentskills.io` com aprovação por diff, fila durável de automações e modo autodesenvolvimento em cópia isolada com volta automática se a versão nova não subir. |
| **WhatsApp e Atendimento** *(Módulo isolado)* | Caixa e arquivo local com busca FTS5 sem tokens, detecção de leads, envio e resposta com aprovação falada, atendente automático em processo separado (`zervis-atendimento`) e prospecção controlada. |
| **Pesquisa, Imersão e Dispositivos** *(Módulos)* | Pesquisa profunda local (`SearXNG` + `Trafilatura` atrás de trava de rede pública) + CNPJ, modo Imersão 3D, métricas de Instagram/site, controle do sistema Omarchy por política de risco e integrações locais (câmera, TV, impressora 3D). |

---

## Como se compara

Comparação factual pela documentação oficial (detalhes e fontes em [docs/matriz-comparativa.md](docs/matriz-comparativa.md)):

| Capacidade | Hermes | OpenClaw | Zérvis |
|---|---|---|---|
| Conversa por múltiplos mensageiros | ● Telegram, Discord, Slack, WhatsApp | ● +25 canais | ◐ Voz, painel e WhatsApp (atendente/caixa) |
| Voz local-first (ativação treinada, Live, interrupção) | ◐ provedores de voz | ◐ Talk Mode | ● pipeline completo local + app Android |
| Orquestração de sessões de código (Claude, Codex, Antigravity) | — | — | ● PTY isolado, worktree e conferência por testes |
| Separação estrita de credenciais/MCP por projeto de cliente | ◐ perfis | ◐ gateways | ● conectores e apps presos à pasta do projeto |
| Navegador assistido + aprendizado de roteiros em lote | — | — | ● lado a lado, pausa/assunção e repetição sem LLM |
| Registro auditável de execuções (inclusive negadas) | ◐ | ◐ | ● `atividade.db` (SQLite) |
| Loja de plugins executando código dentro do núcleo | ● | ● ClawHub | — de propósito (segurança *fail-closed*) |

Legenda: **●** nativo · **◐** parcial · **—** não tem.

---

## Testar em 2 minutos (Docker)

A forma mais segura de avaliar o Zérvis sem instalar nada no host: a imagem roda como usuário comum, com `tini`, `cap_drop: ALL` e `no-new-privileges` ([Dockerfile](Dockerfile), [compose.yaml](compose.yaml)).

```sh
git clone https://github.com/gestordescomplicaa-web/zervis.git
cd zervis
docker compose up -d --build
docker compose exec zervis python -m zervis.portal.primeiro_acesso
```

O comando final entrega o endereço HTTPS (Cloudflare) e o convite de uso único para criar a senha e ligar o autenticador (TOTP). Para acesso apenas por túnel SSH local, consulte [docs/vps.md](docs/vps.md).

## Instalar no PC

Linux (Python 3.12–3.14), como usuário comum, com `git`, `make` e `curl`:

```sh
git clone https://github.com/gestordescomplicaa-web/zervis.git
cd zervis && deploy/instalar-pc.sh
```

Instala a última versão estável (use `--desenvolvimento` para seguir a `master`), configura o serviço `systemd --user`, o comando `zervis` e abre o painel em `http://127.0.0.1:8795/`. No Ubuntu 24.04: `sudo apt install git make curl xdg-utils pulseaudio-utils`.

## Instalar numa VPS

Ubuntu 24.04 / Debian 12+ como usuário comum (não root):

```sh
git clone https://github.com/gestordescomplicaa-web/zervis.git
cd zervis && deploy/instalar-servidor.sh
```

Passo a passo completo em [docs/vps.md](docs/vps.md).

## Desenvolver

Linux, Python 3.12–3.14, Node.js 22+ e [uv](https://docs.astral.sh/uv/):

```sh
uv sync && npm ci
make check                 # ruff, mypy --strict, tsc, pytest, Chromium E2E e Go
uv run python -m zervis    # painel em http://127.0.0.1:8795/
```

Comandos úteis do CLI: `zervis status`, `zervis doctor`, `zervis update`, `zervis logs`, `zervis abrir`, `zervis avaliar` e `zervis uninstall`.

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
