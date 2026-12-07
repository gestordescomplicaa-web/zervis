# 0151 — O Antigravity nas sessões: a assinatura Google AI Pro pelo programa oficial

- Data: 05/12/2026
- Status: **Aceito** (pedido de quem usa em 05/12/2026: usar a assinatura Google AI Pro no Zé, sem
  mexer no OmniRoute por enquanto).
- Complementa o [ADR 0016](0016-continuidade-entre-contas-e-agentes.md) (agentes e contas), o
  [ADR 0039](0039-aprovar-sessoes-pela-voz-e-pelo-painel.md) (aprovar pela voz e pelo painel) e o
  [ADR 0040](0040-outros-modelos-pelo-claude-code.md) (outros modelos).

## Contexto

A assinatura Google AI Pro vale no Antigravity, o agente de código do Google, que substituiu o
Gemini CLI para contas pessoais. Os termos adicionais do Antigravity (seção 6, revista por volta de
01/12/2026) permitem rodar o CLI oficial (`agy`) sem modificação, inclusive chamado por outra
ferramenta, em modo interativo, headless ou pela ACP. Proíbem usar o token de login dele
diretamente dentro de software de terceiros, ou usar o Antigravity como "proxy" de modelo. A
punição é a suspensão do acesso ao Antigravity, sem afetar a conta Google.

A rota `agy/` do OmniRoute, que o cérebro "Gemini" usa (ADR 0010), reaproveita esse token: fica
como está nesta decisão, a pedido de quem usa, mas não deve ser usada com a assinatura.

## Decisão

1. **O `agy` é o terceiro agente das sessões**, ao lado do Claude Code e do Codex: o programa
   oficial num terminal real, com o login de quem usa, que o Zé nunca lê. Retoma a conversa pelo
   id (`--conversation`), confia a pasta só naquela sessão (`--settings`) e libera as edições
   dentro do projeto (`--mode accept-edits`).
2. **Os ganchos vão no `~/.gemini/config/hooks.json`**, o único lugar de onde o `agy` os lê fora
   do projeto: um grupo `zervis`, posto sem mexer nos outros (o do Orca), que só age quando a
   sessão do Zé está no ambiente (`ZE_EVENTOS`); fora, cada evento responde o neutro na hora.
   `PreInvocation` marca o começo do turno, `PostToolUse` as ações, `Stop` o fim e o id da conversa;
   a última resposta sai da transcrição dele. A saída das ferramentas não vai para o Zé.
3. **A aprovação é a mesma das outras sessões.** O `PreToolUse` pergunta ao Zé pela rota de
   permissão: rodar comando e usar ferramenta de MCP passam pela voz e pelo painel; os comandos de
   teste vão liberados; o resto segue a regra do próprio `agy`. Sem decisão no prazo, o `agy`
   pergunta no terminal.
4. **A sessão do Antigravity não é protegida.** O login dele fica no chaveiro do sistema, que o
   isolamento das sessões (ADR 0074) esconde de propósito; abrir o chaveiro ao agente exporia todas
   as senhas de quem usa. O painel diz "Indisponível no Antigravity"; a voz e o painel pedem a
   aprovação dos comandos.
5. **Uma conta: a Google** (revisto em 05/12/2026, a pedido de quem usa: "igual ao Claude e ao
   Codex"). O Antigravity aparece em Ajustes → Modelos → Contas e no seletor de agente e conta da
   sessão, com a "Conta Google": conectada ou não e a cota do Gemini, pelo `agy usage`; os modelos
   da sessão, pelo `agy models`. "Entrar" usa o login do painel (ADR 0035): o Zé abre o `agy` num
   pseudo-terminal largo, escolhe "Google OAuth" no menu, mostra o link do Google e recebe o código
   que a página `antigravity.google/oauth-callback` dá; o login vale quando o `agy` passa a
   responder a cota, porque ele não fecha depois de entrar. Funciona numa máquina nova. Não há
   segunda conta nem "Trocar login": trocar de conta Google é dentro do Antigravity, e o login
   fica no chaveiro, que o Zé não lê. Ele fica fora da escolha automática do agente: só por escolha
   de quem usa.

## Consequências

- "Abre uma sessão com o Antigravity na loja" usa o Gemini da assinatura, com a voz, o aviso de
  fim, as skills do Zé (`.agents/skills`) e as tarefas conferidas.
- Os conectores do projeto e os Apps (revisto em 07/12/2026): chegam ao `agy` por um plugin
  temporário próprio do Zé na pasta da sessão (`.agents/plugins/zervis-conectores/mcp_config.json`,
  0600, excluído do Git e limpo ao fechar a última sessão Antigravity daquela pasta), passando os
  segredos pela ponte HTTP do Zé (ADR 0076) e aplicando `disabledTools`. No `PreToolUse`,
  `call_mcp_tool` é traduzido para `mcp__<servidor>__<ferramenta>`, aprovando na hora as
  ferramentas livres do projeto e perguntando as demais pela voz e pelo painel.
- Ficam para depois: o cérebro da conversa pelo `agy acp` e a troca da rota do OmniRoute.
- Provado em 05/12/2026 e 07/12/2026 com o `agy` 1.5.25: os campos dos eventos, o `--settings`, o
  `auto_approve`, um comando aprovado pela permissão do Zé e um conector MCP via plugin + ponte
  HTTP (inclusive retomando conversa existente com `--conversation` e em pastas sem `.git`).
