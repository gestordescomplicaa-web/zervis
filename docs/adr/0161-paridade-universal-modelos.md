# ADR 0161 — Paridade Universal de Modelos, Central "Quem faz o quê" e Switch Auto com Fila

## Contexto

Com a evolução do Zérvis (Cérebro principal, Via Rápida, Atendimento, Empresas/Grupos, Marketing, Vídeos, Prospecção, Revisão, Automações, Pesquisa, Sessões de código e Avaliação), cada subsistema passou a manter sua própria lista de provedores. Na prática:

- Várias tarefas de fundo (Revisão, Nota do dia, Avisos, Vídeos, Posts, Instagram, Prospecção, Roteiros e Automações) tentavam sempre o **Claude** primeiro, ignorando a escolha do usuário e falhando quando a conta Claude era bloqueada ou batia limite;
- A criação de Vídeos travava a escolha apenas em `Opus 5.5` e `Sonnet 5.5`;
- O julgamento de Leads tinha fallback hardcoded em `MotorPlano("haiku")`;
- Faltavam **OpenCode** (`opencode acp` / `opencode run`) e **Anthropic API** direto no cérebro e no despacho;
- A configuração de modelos, assinaturas e chaves de API ficava espalhada em múltiplas telas, sem visão única de "quem faz o quê" nem fila ordenável de troca automática.

## Decisão

1. **Paridade dos 10 provedores oficiais** (`zervis/cerebro/opencode_brain.py`, `api_brain.py`, `motores.py`, `catalogo.py`):
   - **Assinaturas:** `Antigravity` (`agy acp`), `Codex`, `Claude`, `OpenCode` (`opencode acp` / `opencode run --format json --archived --standalone`, destravando 75+ provedores);
   - **APIs diretas:** `Anthropic API`, `Gemini API`, `OpenAI API`, `OpenRouter`;
   - **Gateway / Local:** `OmniRoute`, `Local (Ollama)`.
2. **Fonte única de roteamento e Switch Auto (`zervis/cerebro/roteamento.py` + `despacho.py`):**
   - Estado persistido sem segredos em `~/.config/zervis/roteamento.json` com `switch_auto`, `empresas_isolam_api`, **fila ordenável** de provedores e os **8 papéis unificados** (`cerebro`, `via_rapida`, `atendimento`, `empresas`, `marketing`, `fundo`, `automacoes`, `sessoes`).
   - **Cooldown inteligente em memória (`SaudeProvedores`):** `limite_de_uso` (30 min ou reset da janela), `acesso_invalido` (60 min), `tempo_esgotado`/queda (3 min), com histórico recente na UI e na Atividade.
   - **Proteções financeiras:** APIs pagas entram desligadas por padrão na fila (opt-in), respeitam o teto mensal de `orcamento.py`, e Empresas com API própria não vazam para assinatura pessoal quando `empresas_isolam_api` está ligado.
3. **Central Unificada no menu lateral (`O Zé → Modelos`):**
   - 3 abas internas (**Quem faz o quê**, **Switch Auto (Fila)** e **Contas, Chaves & APIs**), reunindo no mesmo lugar todos os LLMs e também os serviços auxiliares com API/assinatura (`Deepgram`, `ElevenLabs`, `Fish Audio`, `Pixabay`, `Composio`), com ícones por marca e badges visuais diferenciando `Switch Auto`, `Assinatura`, `Assinatura · API`, `Chave de API`, `Gateway` e `Local`.
4. **Trava de regressão na CI (`tests/test_paridade_funcionalidades.py`):**
   - Teste AST proíbe qualquer módulo novo fora de `zervis/cerebro/` de instanciar diretamente provedores específicos (`MotorPlano`, `ClaudeBrain`, `CodexBrain`, `AntigravityBrain`, `OpenCodeBrain`).

## Consequências

- Qualquer funcionalidade do Zérvis continua respondendo mesmo quando uma assinatura bate limite ou é bloqueada pela organização, alternando automaticamente pela fila escolhida pelo usuário.
- Pesquisas e automações funcionam mesmo em instalações somente-API ou somente-OpenCode graças ao fallback **SearXNG local + LLM**.
- Nenhuma nova funcionalidade pode nascer acoplada a um único provedor sem quebrar a CI.
