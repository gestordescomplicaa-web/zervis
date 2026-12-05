# 0153 — O Antigravity nas sessões, nas respostas rápidas e nas tarefas de fundo

- Data: 05/12/2026
- Status: **Aceito** (pedido de quem usa em 05/12/2026: a conta Google AI Pro executando "tudo",
  com a passagem de uma assinatura para a outra quando uma acaba).
- Complementa o [ADR 0151](0151-antigravity-nas-sessoes.md) (as sessões) e o
  [ADR 0152](0152-antigravity-como-cerebro.md) (o cérebro).

## Contexto

Depois do cérebro (ADR 0152), o Antigravity ainda não estava em três lugares que gastam a cota:

- **As sessões de código**: começavam sempre pelo agente com conta conectada, e o Antigravity só
  quando pedido. No limite, a sessão trocava só de conta dentro do mesmo agente, e só com modelo e
  esforço explícitos. Uma sessão do Claude sem esforço fixado parava ("Escolha um modelo e esforço
  explícitos"), e a do Antigravity não tinha limite reconhecido.
- **As respostas rápidas**: Claude pela assinatura, Codex ou chave de API.
- **As tarefas de fundo**: a revisão, a nota do dia e as automações pelo Claude, e a pesquisa
  na internet pelo Codex e pelo Claude. Uma consulta que batia o limite devolvia o aviso de limite
  como se fosse o texto pedido, e a nota do dia saía com ele.

Medido em 05/12/2026 com o agy 1.5.25:

- primeira palavra numa resposta curta: Claude pela assinatura, 0,7 a 1,6 s; Claude Sonnet pelo
  Antigravity, 1,0 a 1,4 s; Gemini pelo Antigravity, 3,2 a 4,1 s;
- a busca do agy roda sem pedir permissão (tipo `search`): uma pesquisa levou 8 a 22 s;
- o `agy usage` dá a cota por grupo ("Gemini Models", "Claude and GPT models") e janela (5 horas,
  semana); o próprio agy reconhece a cota esgotada por `RESOURCE_EXHAUSTED`, `exhausted your
  capacity`, `quota`, `429` e "Out of credits".

## Decisão

1. **O agente padrão das sessões** se escolhe em Modelos → Sessões de código: Automático (o
   primeiro com conta conectada, como antes), Claude, Codex ou Antigravity. Vale para as sessões
   novas do painel e da voz; um agente escolhido sem conta volta ao automático. O formulário de
   sessão nova já abre nele, e, com o Antigravity, sem a proteção (ADR 0151).
2. **No limite, a sessão passa para outro agente** quando não há outra conta do mesmo agente para
   tentar: o Claude e o Codex vão para o Antigravity, e o Claude vai com o mesmo modelo pela cota
   do Google ("opus" vira `claude-opus-5-5-high`, no esforço da sessão ou no alto); o Antigravity
   vai para o Claude ou o Codex conectado. A sessão leva a passagem do que já foi feito e o pedido
   interrompido. Cada agente é tentado uma vez por sessão até um pedido terminar bem, então não
   há vaivém entre dois agentes no limite. A sessão protegida e a de tarefa não vão (ADR 0151 e
   ADR 0146).
3. **O limite do Antigravity se confirma pela cota**, como o do Claude e o do Codex se confirma
   pelo registro deles: a tela do agy com um dos sinais acima só dispara a conferência, e quem
   confirma é o `agy usage`, lido de novo na hora, com o grupo do modelo da sessão em 0%.
4. **As respostas rápidas ganham o motor `antigravity`**, que sem modelo usa o Claude Sonnet mais
   leve da conta; no Automático (as contas dos agentes), ele é a última alternativa.
5. **As tarefas de fundo têm o Antigravity como reserva**: se o Claude não responder, a revisão,
   a nota do dia e as automações vão pela conta Google, e a pesquisa ganha um terceiro caminho
   (Codex, Claude, Antigravity). A consulta não usa as ferramentas do Zé; a pesquisa e as
   automações usam a busca do agy. Sem modelo, ela vai pelo Gemini mais leve, porque a cota do
   Gemini é separada da do Claude. Um erro dentro da resposta do Claude (o limite, o crédito)
   agora é erro, não texto; o fim por número de turnos segue com o que já veio.

## Consequências

- Com as duas assinaturas, o trabalho continua quando uma acaba: no cérebro (ADR 0152), nas
  sessões, nas respostas rápidas e no fundo.
- A primeira troca de uma sessão do Claude sem esforço fixado agora vai para o Antigravity, e não
  para "Escolha um modelo e esforço". A troca entre contas do mesmo agente continua exigindo
  modelo e esforço explícitos.
- A conferência do limite do Antigravity custa um `agy usage` (uns 3 s, numa linha de execução à
  parte), só quando a tela mostra um dos sinais.
- A pesquisa pelo Antigravity é mais lenta que a do Codex, mas só entra quando os outros dois
  caminhos falham.
