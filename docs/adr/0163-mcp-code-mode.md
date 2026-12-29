# 0163 — MCP Code Mode em sandbox `bwrap` com política `fail-closed`

- Data: 28/12/2026
- Status: **Aceito**
- Relacionado: [0097](0097-ferramentas-sob-demanda.md) (`ToolSearch` no Claude),
  [0074](0074-sessao-protegida.md) (`bubblewrap`), [0073](0073-entrada-de-fora.md) (entrada de fora),
  [0160](0160-harness-corporativo.md) (Harness Corporativo), [0161](0161-paridade-universal-modelos.md).

## Contexto

Com 137 ferramentas MCP internas somadas a conectores externos (n8n, ERPs, CRMs) e apps Composio,
enviar todos os JSON Schemas a cada rodada gera dois problemas em provedores de API (`ApiBrain`) e
no Harness Corporativo:

1. **Custo fixo alto de entrada:** dezenas de milhares de tokens de schema repetidos por turno.
2. **Ping-pong e truncamento em dados grandes:** quando um MCP devolve centenas de registros, o
   modelo precisa de várias rodadas para filtrar/cruzar/somar e ainda sofre truncamento em 12–24 KB.

O padrão **Code Mode** (popularizado pela Cloudflare e Anthropic) resolve ambos trocando dezenas de
schemas por duas meta-ferramentas: busca de assinaturas compactas + execução de código em sandbox
que encadeia chamadas MCP e devolve apenas o resultado filtrado/calculado.

## Decisão

1. **Catálogo compacto (`CatalogoCodeMode`):**
   - Converte schemas MCP em assinaturas Python tipadas de 1 linha (`mcp.<nome>(arg: tipo)`),
     reduzindo o payload de definições em ~85–95% frente aos JSON Schemas tradicionais.
   - `mcp_buscar(consulta)` devolve apenas as assinaturas relevantes sob demanda.
2. **Execução isolada em `bwrap` (`MotorCodeMode` + `code_mode_worker.py`):**
   - `mcp_executar(codigo)` roda o script Python em subprocesso isolado por `bubblewrap`
     (`--ro-bind / / --unshare-pid --unshare-net --tmpfs /tmp --tmpfs $HOME --die-with-parent`),
     com ambiente limpo sem nenhuma chave/token, limite de CPU (`RLIMIT_CPU=5s`), timeout de
     parede (`12 s`), limite de `20` chamadas MCP e teto de saída (`16 KB`).
   - Defesa em profundidade no worker: validação AST bloqueando `import`, acesso a atributos
     privados (`_`/`__`) e builtins perigosos (`open`, `eval`, `exec`, `__import__`), oferecendo
     apenas stdlib segura de dados (`json`, `math`, `re`, `statistics`, `datetime`, `collections`).
3. **Política `fail-closed` preservada integralmente:**
   - Toda chamada `mcp.<ferramenta>(...)` atravessa o processo pai via JSON-RPC stdin/stdout e passa
     exatamente pelo mesmo funil de autorização (`prechecar`, aprovação falada/painel, `de_fora`
     ADR 0073, escopo de empresa e auditoria em `atividade.db`).
4. **Modo híbrido por tamanho de catálogo em todos os cérebros:**
   - Ferramentas enxutas e de baixa latência (ex.: Skydive com 6 ferramentas ou atalhos diretos)
     continuam diretas; catálogos extensos (`> 20` ferramentas) ativam o Code Mode em **todos os
     cérebros**: `ApiBrain`, `EmpresasHarness`, `ClaudeBrain` (servidor MCP SDK `zervis_code`),
     `AntigravityBrain` e `OpenCodeBrain` (ponte MCP `agy_ferramentas` com `ze__code__*`),
     `CodexBrain` (`dynamicTools` com `ze__code__*`) e `LocalBrain` (Ollama `/api/chat`).

## Consequências

- Redução medida de >90% nos bytes de schema enviados às APIs pagas em catálogos grandes.
- Filtragem, cruzamento e cálculos exatos sobre listas grandes de ERPs/planilhas/WhatsApp em
  uma única chamada ao LLM, sem truncamento nem erro aritmético do modelo.
- Zero dependência externa nova (reaproveita `bwrap` e Python já presentes no Zérvis).
