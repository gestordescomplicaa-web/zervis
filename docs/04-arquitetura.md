# 04 — Arquitetura

Atualizada em 05/12/2026 (v0.6.0+, ADRs 0032, 0068, 0070, 0096, 0097, 0143, 0150 e 0154–0156).
Para a visão executiva e benchmarks rápidos, veja o [README](../README.md#arquitetura-e-pilares-de-engenharia).

## Topologia de processos

O Zérvis separa componentes pelo **ciclo de vida** e pela **fronteira de confiança**, usando
unidades `systemd --user` no Linux (ou `tini` no contêiner Docker, [ADR 0096](adr/0096-imagem-docker.md)).
Todos os serviços locais escutam apenas em `127.0.0.1` (ou Unix socket `0600`) com token por subida.

```
                     ┌────────────── Painel Web :8795 + Imersão 3D :8794 ──────────────┐
                     │  ES modules + JSDoc (tsc --noEmit) · WS de voz/terminal · HUD   │
                     └───────────────▲────────────────────────────────▲────────────────┘
                                     │ HTTP/WS (X-Ze-Token)           │ estado volátil
┌────────────────────────────────────┴────────────────────────────────┴────────────────────────┐
│                            zervis.service  (python -m zervis)                                │
│                                                                                              │
│  Presença ──► Máquina de estados (FSM) ◄── Voz (openWakeWord · Silero · Deepgram · Piper)    │
│                 │                                                                            │
│                 ├──► Cérebro (política única — ADR 0154, thread asyncio dedicada)            │
│                 │      ├─► Via rápida (persona enxuta; escala com [completo])                │
│                 │      ├─► ClaudeBrain (Agent SDK + ToolSearch sob demanda, ADR 0097)        │
│                 │      ├─► CodexBrain  (codex app-server JSON-RPC)                           │
│                 │      ├─► AntigravityBrain (agy acp, conta Google, ADR 0152/0155)           │
│                 │      ├─► OmniRoute / LocalBrain (Ollama Gemma, ADR 0063)                   │
│                 │      └─► Ferramentas MCP: jarvis · tempo · foco · atendente + Apps         │
│                 ├──► Orquestração (tarefas conferidas, ADR 0150)                             │
│                 ├──► Avisos (fila durável) · Automações · Memória · Skills · Revisão         │
│                 └──► Navegador do Zé (Playwright MCP + roteiros RPA, ADR 0143/0147)          │
│                                                                                              │
│  Estado: SQLite WAL por domínio (pool por thread, ADR 0070/0156) + Markdown + segredos 0600  │
└───────────────┬────────────────────────────┬───────────────────────────┬─────────────────────┘
                │ Unix socket                │ HTTP local + token        │ sob demanda
   ┌────────────▼────────────┐  ┌────────────▼────────────┐  ┌───────────▼───────────┐
   │ zervis-oficina.service  │  │ zervis-atendimento      │  │ Processos sob demanda │
   │ Supervisor de PTYs      │  │ Central + WaCalls (Go)  │  │ Live (LiveKit ONNX)   │
   │ Claude/Codex/Agy        │  │ WhatsApp e ligações     │  │ livekit-server        │
   │ (sobrevive a reinícios) │  │ (independente do Zé)    │  │ SearXNG · ai-memory   │
   └─────────────────────────┘  └─────────────────────────┘  └───────────────────────┘
```

### Linguagem por papel ([ADR 0032](adr/0032-arquitetura-para-crescer.md))

| Papel | Linguagem | Motivo |
|---|---|---|
| Núcleo, voz, cérebros, MCP, orquestração | **Python 3.12–3.14** | Ecossistema de IA/SDKs; latência dominante está na rede/LLM, não no glue code |
| WhatsApp nativo e mídia em tempo real (`WaCalls`) | **Go** | `whatsmeow` + `pion` WebRTC com baixa latência e binário único |
| Painel web e Imersão 3D | **JavaScript + JSDoc** | Verificado por `tsc --noEmit` no CI sem etapa de build/bundler |
| App de voz em tela bloqueada | **Java / Kotlin** | Cliente Android nativo (`android/`) com AEC do aparelho |

Regra do projeto: nenhuma peça é reescrita noutra linguagem sem medição comprovando que ela é o gargalo.

## Pacotes principais (`zervis/`)

| Pacote | Responsabilidade | Fronteira / regra |
|---|---|---|
| `zervis/nucleo` | Máquina de estados (`estados.py`), laço principal (`laco.py`, `ciclo.py`), serviços (`servicos/`) e autoconhecimento (`mapa.py`, `retrato.py`) | Não mistura lógica de domínio; cada módulo ≤ 800 linhas |
| `zervis/presenca` | Decide ATIVO/INATIVO e qual rosto está conectado (janela Hyprland, escuta contínua, voz remota) | Não abre janelas |
| `zervis/transporte` | Entrada/saída de áudio trocáveis: `TransporteLocal` (PipeWire), `VozNavegador` (WebSocket) e `SalaRemota` (LiveKit sob demanda) | Não transcreve nem sintetiza |
| `zervis/voz` | Ativação `"Ei Zé"`, Silero VAD, `Deepgram nova-3`, fim de turno, modo `Live` sob demanda e saída (`Piper` local, `ElevenLabs`, `Fish`) | Não decide o que responder |
| `zervis/cerebro` | Interface `Brain`, adaptadores (`claude.py`, `codex.py`, `agy.py`, `local.py`), `rapido.py`, reserva automática, contas, conectores MCP/OAuth e ferramentas (`ferramentas/`) | Política única em `ClaudeBrain.executar` + ganchos (ADR 0154) |
| `zervis/oficina` | Supervisor de PTYs (`supervisor.py`), sessões por pasta/worktree (`sessoes.py`), agentes (`agentes.py`), tarefas conferidas (`tarefas.py`) e modo manutenção | Terminais sobrevivem ao reinício do `zervis.service` (ADR 0068) |
| `zervis/navegador` | Playwright MCP, player ao vivo no painel, gravação e repetição de roteiros sem LLM, lote CSV/Excel e aprendizado pelo resultado | Pausa em captcha e respeita limites por site |
| `zervis/portal` | Servidor HTTP/WS (`ThreadingHTTPServer`), ações por página (`acoes/`), login/TOTP (`senha.py`), pareamento Android (`voz_app.py`) e túnel (`tunel.py`) | Só `127.0.0.1`; bloqueia DNS rebinding e exige `X-Ze-Token` |
| `zervis/atendimento` | Central de Atendimento, atendente automático e ponte `WaCalls` em Go | Processo próprio (`zervis-atendimento`) com SQLite WAL compartilhado |
| `zervis/dados` | Abstração SQLite (`banco.py`, `documentos.py`): modo WAL, migrações numeradas, backup consistente e pool de conexões por thread | Todo estado mutável durável fica aqui (ADR 0070) |
| `zervis/memoria` | Memória curta (`USUARIO.md`, `JARVIS.md`), conversas, linha do tempo, nota do dia e `ai-memory` | Escritas passam por varredura de injeção/credenciais |
| `zervis/habilidades` | Skills no padrão `agentskills.io`, curadoria automática, diário de aprendizado e revisão em segundo plano | Mudanças viram pendência com diff para aprovação |
| `zervis/imersivo` e `zervis/rosto` | Servidor da Imersão (base Barehands AGPL-3.0), cenas 3D/mapas/fotos, anel, HUD e abertura | Processo filho recuperável |
| `zervis/pesquisa`, `zervis/apps`, `zervis/sistema`, `zervis/avisos`, `zervis/automacoes`, `zervis/foco` | Busca profunda (`SearXNG` + `Trafilatura`), Apps (Composio), ações Omarchy por risco, avisos, agenda durável e frentes de trabalho | Cada integração sob política explícita |

## Máquina de estados do núcleo

```
INATIVO ──(rosto conectou)──► ATIVO ──("Ei Zé")─────► OUVINDO ──(fim da fala)──► PENSANDO
   ▲                            ▲                                                   │
   │(último rosto saiu:         │◄──────────────(fala terminou)─── FALANDO ◄───────┘
   │ corta fala e microfone)    │                                     │("Ei Zé" = interromper)
   │                            │◄──("sim"/"não"/40s)─ CONFIRMANDO ◄─┘(ação com efeito)
```

Invariantes cobertas por testes (`tests/test_estados.py`):
1. Em `INATIVO`, o microfone fica **fechado** e nenhuma fala ou card é emitido.
2. Só se entra em `OUVINDO` pela palavra de ativação ou pela continuação autorizada da conversa; `"ok"`, silêncio ou fechar a janela encerram a conversa ([ADR 0009](adr/0009-conversa-continua-com-ok.md)).
3. Em `FALANDO`, o microfone não é transcrito (proteção contra eco), exceto pelo detector de ativação para interrupção.
4. `CONFIRMANDO` só aceita `"sim"` ou `"não"`; silêncio, ambiguidade ou prazo de 40 s negam por padrão (*fail-closed*).
5. Uma fala por vez; avisos só saem em `ATIVO` e sem pedido em andamento.

## Cérebros e política única ([ADR 0154](adr/0154-paridade-dos-cerebros.md))

Interface assíncrona comum (`zervis/cerebro/base.py`):

```python
class Brain(Protocol):
    async def start(self, persona: str, mcp_servers: dict) -> None
    async def ask(self, text: str) -> AsyncIterator[Event]
    async def interrupt(self) -> None
    async def reset(self) -> None
    async def close(self) -> None
```

- **Concorrência:** o núcleo é síncrono com filas de eventos para que o laço do microfone nunca espere rede nem disco lento; o cérebro executa em um laço `asyncio` numa thread dedicada (`Ponte`).
- **Paridade:** toda regra de ferramenta (vigia pré-chamada, aprovação falada, execução, marcação de turno de fora, registro na Atividade, ajuste de resposta e notificação de falha) vive na política comum (`ClaudeBrain.executar` + ganchos do Claude). Os adaptadores (`CodexBrain`, `AntigravityBrain`, `LocalBrain`) apenas traduzem o transporte. `tests/test_paridade_dos_cerebros.py` verifica o mesmo rastro em todos.
- **Autenticação:** reutiliza o login oficial dos CLIs instalados (`claude`, `codex`, `agy`) ou chave de API em arquivo `0600`, sem implementar OAuth próprio para assinaturas.

## Dados, eficiência e isolamento

| Armazenamento | Caminho padrão | Uso |
|---|---|---|
| **SQLite WAL por domínio** | `~/.local/share/zervis/*.db` e `~/.local/state/zervis/*.db` | Atividade, consumo, conversas, sessões, atendimento, arquivo do WhatsApp, linha do tempo, automações, prospecção, vigia n8n, uso de ferramentas. Pool de conexões por thread com `PRAGMA synchronous=NORMAL` e detecção de troca de inode ([ADR 0156](adr/0156-eficiencia-em-repouso.md)). |
| **Configuração e segredos** | `~/.config/zervis/` | `config.toml` validado por esquema; chaves e tokens em arquivos `0600` fora dos bancos e fora do repositório. |
| **Markdown editável** | `~/.local/share/zervis/{memoria,skills}/` | `USUARIO.md`, `JARVIS.md` (com limite de tamanho) e skills (`SKILL.md`), sempre com escrita atômica. |
| **Estado volátil de IPC** | `~/.local/state/zervis/status.json` e `imersivo/state/` | Gravados imediatamente na mudança de estado e renovados em intervalos espaçados em repouso (`10 s` no `status.json`, `5 s` em `presenca.json`, [ADR 0156](adr/0156-eficiencia-em-repouso.md)). |

### Carregamento sob demanda ([ADR 0156](adr/0156-eficiencia-em-repouso.md))

- `Live` (`livekit-plugins-turn-detector` + 2º Silero VAD) não carrega pesos ONNX no boot: sobe na primeira conexão de voz ao vivo.
- `livekit-server` e `SalaRemota` (WebRTC / threads Tokio) só sobem no primeiro pedido de token de voz remota (`token_voz_remota`).
- `SearXNG` sobe sob demanda na primeira busca profunda.

## Execução: PC vs. VPS / Docker

- **PC (Linux / Omarchy):** `zervis.service` (`Restart=on-failure`, sem `PartOf=graphical-session.target` para resistir a reinícios do Hyprland), captura local PipeWire, ações do sistema Omarchy com níveis de risco e painel local em `127.0.0.1:8795`.
- **VPS / Docker ([ADR 0096](adr/0096-imagem-docker.md)):** `python -m zervis.conteiner` sob `tini` (PID 1), `cap_drop: ALL`, `no-new-privileges`, volume único em `/home/ze` e acesso externo via Cloudflare Tunnel com convite de uso único, senha e TOTP. Recursos dependentes de hardware local (microfone PipeWire, janela Hyprland, câmera, ações Omarchy) ficam desabilitados automaticamente e ausentes da persona.
