# 0152 — O Antigravity como cérebro: a conta Google pelo `agy acp`

- Data: 05/12/2026
- Status: **Aceito** (pedido de quem usa em 05/12/2026: o Antigravity executando o cérebro do Zé
  com os modelos da conta, Gemini ou Claude, e a troca entre ele e o Claude quando um acaba).
- Complementa o [ADR 0010](0010-troca-de-cerebro-e-baterias.md) (os cérebros) e o
  [ADR 0151](0151-antigravity-nas-sessoes.md) (o Antigravity nas sessões).

## Contexto

Com a assinatura Google AI Pro, o Antigravity (`agy`) dá acesso aos modelos Gemini e, pela cota
"Claude and GPT" do Google, ao Claude Opus 5.5 e ao Sonnet 5.5. O ADR 0151 pôs o `agy` nas
sessões de código; quem usa quer também o cérebro do Zé (quem entende os pedidos e usa as
ferramentas) por essa conta, e poder passar de uma assinatura para a outra quando uma acaba.

Os termos do Antigravity permitem rodar o `agy` oficial chamado por outro programa, inclusive pela
ACP (Agent Client Protocol), e proíbem usar o token de login dele em software de terceiros. O
cérebro precisa da persona do Zé, das ferramentas do Zé com a aprovação falada, do modelo
escolhido e da reserva entre cérebros.

O que foi provado em 05/12/2026 com o `agy` 1.5.25:

- `agy acp`: `initialize` em 0,1 s e `session/new` em 1,6 s; `session/set_model` troca o modelo; o
  `session/prompt` devolve o uso de tokens no fim; o id da sessão é o da conversa salva.
- A persona entra em `_meta.antigravity.systemPrompt.append`; `_meta.systemPrompt` é ignorado.
- O texto chega inteiro no fim do turno, sem pedaços no meio.
- MCP: o `mcpServers` da ACP e o `.agents/mcp_config.json` da pasta são ignorados. O `agy` só lê MCP
  do arquivo global ou de um plugin (`~/.gemini/config/plugins/<nome>/`), e os dois valem para
  todo `agy` da máquina. O ambiente do processo chega ao servidor MCP, que cada `agy` abre o seu.
- O `agy` guarda a lista de ferramentas de cada servidor numa pasta comum
  (`~/.gemini/antigravity-cli/mcp/<plugin>_<servidor>`): um `agy` cujo servidor lista zero
  ferramentas apaga a lista do outro, e o modelo passa a tatear (tenta `ls`, chama sem argumentos).
  Um servidor que sai na hora não apaga nada.
- A lista chega uns 0,3 s depois de a sessão abrir: um pedido antes disso não vê as ferramentas.

## Decisão

1. **O cérebro `antigravity` entra no catálogo**, ao lado de Claude e Codex: o `agy acp` oficial,
   uma sessão com a persona do Zé e o modelo de `cerebro.modelo_antigravity` (vazio: o padrão da
   conta). O painel lista os modelos da conta (`agy models`), e a troca é pela voz ("muda para o
   Antigravity") ou em Modelos → Cérebro.
2. **As ferramentas do Zé chegam pelo plugin `zervis`**, que o cérebro põe em
   `~/.gemini/config/plugins/zervis/` (e reescreve só se mudou): um servidor stdio,
   `python -m zervis.cerebro.agy_ferramentas`, com o Python deste Zé. Com `ZE_CEREBRO_AGY`
   (porta e chave) no ambiente, ele repassa listar e chamar ao cérebro, em 127.0.0.1, com a chave
   daquela conexão. Sem ela, no `agy` que a pessoa abre no terminal ou numa sessão, ele sai na hora
   com "Disponível apenas no cérebro do Zérvis.", que o `/mcp` do `agy` mostra. Sair, e não listar
   zero, preserva a lista do cérebro.
3. **A política das ferramentas é a do Codex**: segurar, a pergunta falada, a frase exata e a
   Atividade, no próprio Zé. O pedido de permissão do `agy` é respondido "só desta vez" e nunca
   fica gravado nas regras dele: a ferramenta do Zé segue (a aprovação acontece na chamada);
   comandos, arquivos, navegador e subagentes do `agy` são recusados. O primeiro pedido espera o
   `agy` ler a lista, até 15 s.
4. **A conversa do cérebro é do Zé.** Ao recomeçar ou fechar, o cérebro a apaga da lista do `agy`
   (`agy conversations clean --yes <id>`), como o Codex usa conversas efêmeras.
5. **A reserva passa de uma assinatura para a outra.** No Claude, o Antigravity é a primeira
   alternativa, antes do Codex e das outras contas do Claude; no Antigravity, as contas do Claude e
   do Codex; nos outros cérebros, o Antigravity vem por último. Sem login no `agy`, a sessão não
   abre e a reserva segue para a próxima.
6. **O OmniRoute fica como está**: o cérebro "Gemini" (a rota `agy/`) não muda (ADR 0151).

## Consequências

- O Zé pensa e age pela cota do Google, inclusive com o Claude Sonnet e o Opus dela, com as mesmas
  ferramentas e aprovações dos outros cérebros. Medido: 1,7 s a 4 s numa resposta sem ferramenta,
  6 s a 10 s com uma.
- A fala começa depois do turno inteiro, porque o `agy` não manda o texto em pedaços.
- O `/mcp` do `agy` de quem usa mostra o servidor `zervis_zervis` com a linha acima. Se a pessoa
  desligar o plugin no próprio `agy`, o cérebro fica sem as ferramentas do Zé, e o registro avisa.
- Desinstalar o Zé deixa o plugin; apagar `~/.gemini/config/plugins/zervis` o remove.
- As respostas rápidas e o agente padrão das sessões pelo Antigravity ficam para um próximo passo.
