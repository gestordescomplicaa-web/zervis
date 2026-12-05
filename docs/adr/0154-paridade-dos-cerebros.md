# 0154 — A paridade dos cérebros: o Zé é um só, o cérebro é só o modelo

- Data: 05/12/2026
- Status: **Aceito** (pedido de quem usa em 05/12/2026: toda IA tem de entender o sistema do Zé;
  executar bem ou não é do modelo, mas nenhum cérebro pode ser o único que enxerga o caminho).
- Complementa o [ADR 0010](0010-troca-de-cerebro-e-baterias.md) (os cérebros), o
  [ADR 0147](0147-aprender-com-o-resultado.md) (o vigia do navegador) e o
  [ADR 0152](0152-antigravity-como-cerebro.md) (o Antigravity como cérebro).

## Contexto

Em 05/12/2026, com o cérebro do Antigravity, "abre o navegador" falhava ("não conseguiu se
conectar à tela"), e com o Claude funcionava. O Claude pelo Antigravity também falhava, então não
era o modelo: era o caminho. Cada cérebro recebe o Zé por um transporte diferente:

- o Claude, pelo Claude Code: a persona no `system_prompt`, as ferramentas pelos servidores que o
  próprio Claude Code abre, e a política pelos ganchos (`PreToolUse`, `can_use_tool`,
  `PostToolUse`, `PostToolUseFailure`);
- o Codex, o Antigravity e o local, por uma ponte do Zé (`FerramentasCodex`), com cópias da
  política escritas à mão em cada um.

O que só o caminho do Claude fazia, só o Claude fazia. A revisão achou:

1. a ponte abria os servidores stdio com o ambiente mínimo da biblioteca MCP, sem a tela
   (corrigido no PR #310);
2. com a chamada caída (tempo, servidor fechado), o vigia do navegador não era avisado; o
   `PostToolUseFailure` do Claude avisa;
3. o cérebro local tinha uma terceira cópia da política, sem o vigia antes da ferramenta;
4. a persona citava "as ferramentas mcp__navegador__", nome que só o Claude Code usa (na ponte é
   `ze__navegador__`);
5. o Claude carrega só as ferramentas essenciais e acha o resto pela busca do Claude Code; os
   outros recebem todas de uma vez;
6. a pesquisa nativa difere: o Claude tem a dele, o Antigravity a dele, o Codex nenhuma.

Também foi checado e não se confirmou: o Antigravity põe a própria identidade antes da persona,
mas, com a persona real, ele se apresenta como o Zé no Gemini e no Claude (medido em 05/12/2026).

## Decisão

1. **Uma política só.** `ClaudeBrain.executar` é o caminho de toda ferramenta nos cérebros que não
   são o Claude Code (Codex, Antigravity, local). Ele segue a mesma ordem dos ganchos: o vigia
   antes, a pergunta falada quando precisa, a chamada, o turno de fora, a Atividade, o ajuste da
   resposta e, se a chamada cair, o vigia avisado de que nada foi feito. Nenhum adaptador tem cópia
   própria; ele só traduz o transporte.
2. **Um teste que vigia** (`tests/test_paridade_dos_cerebros.py`). O mesmo pedido passa pelos
   ganchos do Claude, chamados como o Claude Code chama, e pelo `executar` de cada cérebro. O
   rastro (vigia, voz, chamada, Atividade, ajuste) tem de ser igual nos cenários: aprovada, negada
   pela voz, recusada pelo vigia, livre sem pergunta, turno de fora e chamada caída. O teste também
   confere que a persona e a foto chegam inteiras a cada cérebro, e que a persona não cita nome de
   ferramenta de um cérebro só (`mcp__`, `ze__`). Cérebro novo entra na lista do teste.
3. **A regra** vai para o `docs/06-qualidade.md`: capacidade do cérebro entra na política comum,
   nunca num adaptador.
4. **O que fica para o próximo passo**: a busca de ferramentas (5) e a pesquisa (6) iguais para
   todos, que mudam o que cada modelo recebe; e o ensaio com modelos reais, um conjunto fixo de
   pedidos por área rodado em cada cérebro, só quando quem usa pedir (gasta cota). O teste acima
   garante que todos entendem; o ensaio mede quem executa bem.

## Consequências

- Uma regra nova da política (um vigia, um registro) entra num lugar e vale em todos os cérebros;
  esquecer um caminho derruba o `make check`.
- O cérebro local passa a ter o vigia antes da ferramenta e a avisar a queda, como os outros.
- O rastro compara o comportamento, não o texto: uma diferença de transporte que o teste não vê
  (como a da tela, que depende do processo aberto) ainda precisa de um teste próprio; o do
  ambiente está em `tests/test_codex.py`.
