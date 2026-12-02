# 0146 — O ciclo agentic: delegar, conferir, corrigir e aprender

- Data: 02/12/2026
- Status: **Aceito** (pedido de quem usa, 02/12/2026; implementação pelas etapas do
  [plano da orquestração](../plano-orquestracao.md)). Estende o [ADR 0144](0144-orquestracao-por-tarefas.md).
- Origem: estudo da arquitetura do Grok Bot (xAI) feito em 02/12/2026, pela documentação oficial
  e pelo guia em que um engenheiro da xAI descreve a equipe de agentes que desenvolve o próprio
  Grok Bot ([Grok Bot for Engineering](https://grok.com/guides/bot/grok-bot-for-engineering),
  10/09/2026). Trazemos padrões, não o produto.

## Contexto

O Zé tem as peças de um sistema de agentes: sessões de código duráveis e isoladas, automações com
fila durável, memória em camadas, skills aprendidas e a Atividade. Falta o ciclo que as liga: o
cérebro dispara uma sessão e o fim do turno vira aviso a quem usa (`_sessao_terminou`); a persona
diz "não fique checando". O resultado não volta para o Zé continuar, conferir ou corrigir.

O ADR 0144 resolve a espinha: um motor de tarefas sem IA, em que delegar encerra a vez e o motor
acorda quem pediu com o resultado. O estudo do Grok Bot mostrou o que pendurar nela. Lá, a
coordenação é quase toda conversacional; o rigor vem de três hábitos:

1. **Papéis duráveis.** Um bot principal coordena bots de um trabalho só, cada um com memória,
   regras e skills próprias ([How Grok Bot works](https://docs.grok.com/grok-bot/how-grok-bot-works)).
2. **Estado de trabalho fora do contexto do modelo.** No guia, uma tabela de PRs com estados é a
   memória de trabalho comum dos bots, porque o contexto de cada um é limitado.
3. **Laços que conferem evidência.** O pedido ao agente de código diz a prova exigida; a cada 30
   minutos, cada bot varre os seus PRs (CI vermelha, conflito, achado de revisão) e manda o
   agente corrigir; pronto dispara uma revisão separada; o erro de um bot vira análise de causa e
   uma atualização do playbook que todos seguem.

Onde o Zé já está à frente do Grok Bot e não muda: o isolamento por sessão (o Grok Bot diz que
os seus bots "não são fronteira de segurança"), o registro de tudo na Atividade, os roteiros que
repetem sem modelo e a trava de segurança determinística.

## Decisão

1. **"Pronto" é evidência que o motor observa, nunca a fala da sessão.** O "pronto quando" de
   cada tarefa vira uma lista de checagens tipadas que o motor roda sem modelo, na cópia da
   sessão: `comando` (por exemplo, o `make check`), `arquivo_existe`, `ci_verde`, `print`,
   `url_responde` e `revisao` (uma tarefa para o papel Revisor). Passou: entrega a quem pediu,
   com a saída das checagens como evidência. Falhou: o motor manda à mesma sessão o pedido de
   correção com a saída do erro, sem acordar o Zé, até duas vezes; na terceira, pergunta a quem
   usa.
2. **O trabalho que espera algo de fora fica sob vigia.** Uma tarefa com PR aberto fica
   "esperando fora", e o `tick` lê o PR pelo `gh` (CI, conflito, revisões). Vermelho vira uma
   tarefa filha de correção; verde e sem bloqueio vira um aviso só: "pronto para mesclar". Mesclar
   continua com quem usa.
3. **Especialistas são papéis sobre as sessões que já existem.** Um papel é uma pasta
   `papeis/<nome>/` nos dados de quem usa, com `PAPEL.md` (instrução fixa, executor, modelo,
   skills, prova padrão, nível de autonomia) e `PLAYBOOK.md` (entradas curtas separadas por `§`,
   com limite, como a memória curta). O executor é o que já existe: sessão de código, sessão
   protegida só para leitura, navegador do Zé ou consulta à internet. Vêm quatro de fábrica
   (Programador, Revisor, Testador e Pesquisador), e quem usa cria e edita os seus no painel.
   Não há tipo novo de agente nem processo novo.
4. **O plano fica guardado.** O objetivo é a tarefa raiz e guarda os passos, cada um com o papel
   e o "pronto quando". Quando um passo falha, o Zé acorda e reescreve só os passos que faltam. Um
   objetivo pode nascer de uma frente do Foco.
5. **As automações começam tarefas.** Um tipo novo de automação, "tarefa" (papel, instrução,
   "pronto quando", nível e orçamento), entra no motor com a origem "rotina" e segue as mesmas
   regras. Além da agenda, ganham gatilhos por evento: um webhook local com chave e a mudança de
   um PR ou da CI, lida pela vigia. Continua uma porta só, a página Automações (ADR 0141).
6. **O erro vira regra do papel.** Uma tarefa que falhou ou que quem usa corrigiu gera um
   pós-mortem numa consulta avulsa, como a revisão da conversa: uma entrada para o playbook do
   papel, com o evento observado como apoio, que entra como pendência para quem usa aprovar. A
   entrada passa pela varredura da memória e nunca toca a zona protegida. Uma tarefa de vários
   passos que se repete vira proposta de skill. O playbook do papel vai no envelope de cada tarefa
   dele.
7. **A aprovação segue o raio de impacto e é herdada do pedido.** Dentro da cópia isolada da
   sessão, tudo é livre. Efeito local que se desfaz é livre quando o pedido o autorizou (o que o
   ADR 0143, ponto 12, já faz no navegador). Efeito para fora (enviar para a `master`, mandar
   mensagem, publicar, pagar, apagar) sempre pergunta, salvo uma regra permanente explícita.
   Regras permanentes são estruturadas (ferramenta, alvo, liberar ou perguntar), ficam no painel
   e nunca afrouxam a zona protegida.
8. **O motor não troca entre contas do mesmo provedor** (decisão de quem usa, 02/12/2026, que
   fecha a pendência do ADR 0144). Uma tarefa do motor que bate o limite troca de agente (Claude
   para Codex, ou o contrário) quando houver outro conectado, ou espera o limite renovar. As
   sessões que quem usa abre continuam com a troca de hoje (`oficina/fallback.py`, ADR 0016).
9. **Ficam de fora:** conversa em grupo entre agentes (um dono por etapa, como o próprio Grok Bot
   recomenda); revisão por modelo como trava principal (pode vir depois, como segunda camada);
   centenas de agentes em paralelo (o teto de três sessões trabalhando continua); computador
   compartilhado sem isolamento; estado em serviço externo.

## Consequências

- O plano da orquestração passa a ter nove etapas em quatro prioridades, com um portão de prova
  entre elas; nenhuma autonomia entra antes do orçamento (etapa 1) e da conferência (etapa 2).
- A persona deixa de dizer "não fique checando": o Zé delega, encerra a vez e é acordado pelo
  motor. O aviso de fim continua para as sessões abertas por quem usa.
- Os follow-ups, a vigia e as rotinas gastam tokens sem ninguém pedir a cada vez: o orçamento é
  por árvore e por rotina, e a parada por girar em falso vale desde a etapa 1.
- Cada portão se prova com cérebro falso e relógio falso no `make check`; nenhuma etapa depende da
  bateria de avaliação.
- A página Tarefas e a dos Papéis entram no mapa do Zé (ADR 0128) no mesmo PR em que aparecem.
