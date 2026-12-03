# 0150 — Tarefas conferidas: o Zé planeja, o motor executa e confere

- Data: 03/12/2026
- Status: **Aceito** (decidido com quem usa em 03/12/2026: "só o que é sustentável e faz
  diferença"). Enxuga o [ADR 0144](0144-orquestracao-por-tarefas.md) e o
  [ADR 0146](0146-ciclo-agentic.md); o [plano da orquestração](../plano-orquestracao.md) foi
  cortado junto.

## Contexto

Os ADRs 0144 e 0146 desenharam um motor com árvore de tarefas (profundidade 3), travas entre
irmãos, o Zé acordado pelo motor a cada resultado, quatro papéis editáveis, rotinas noturnas e
aprendizado por pós-mortem. Revendo o desenho contra o uso real e o custo de manter, quem usa pediu
só o que é sustentável e faz diferença. O buraco que importa é um só: o fim de uma sessão vira
aviso para a pessoa, e "pronto" é a palavra da sessão. Encadear "corrige e depois revisa" exige a
pessoa no meio.

## Decisão

1. **O Zé planeja na hora do pedido; o motor executa e confere.** O cérebro grava o plano com
   `tarefa_criar` (com a aprovação, como `sessao_enviar`): até 4 passos em sequência, cada um numa
   sessão que já existe ou numa nova na pasta, com o pedido e o "pronto quando" em comandos.
   Daí em diante o modelo do Zé não é chamado: nenhum token a mais, e nada disputa a vez com a
   voz. Acordar o cérebro a cada resultado (ADR 0144) fica de fora: replanejar sozinho é raro, e
   um passo que não passa chama quem usa.
2. **"Pronto" é o comando que passa, rodado pelo motor.** No fim do turno da sessão, o motor roda
   os comandos na pasta dela, dentro do bubblewrap (o mesmo isolamento da sessão protegida, ADR
   0074) e sem os segredos do Zé. Sem o isolamento disponível, uma sessão protegida não tem o
   comando rodado fora dele. O comando não passa por shell e não aceita caractere de shell.
3. **Falhou, a saída volta à mesma sessão**, até 2 vezes, sem acordar ninguém. Na terceira, a
   tarefa para e avisa.
4. **Um aviso só.** Passou o último passo: o aviso separa o que o Zé viu (os comandos que
   passaram, as correções, os arquivos mudados) do que a sessão disse, e lembra que a fala da
   sessão não é prova nem aprovação. O aviso comum de fim de sessão não sai para um passo de
   tarefa.
5. **A pergunta espera quem usa.** A sessão que precisa de login, senha, pagamento ou uma escolha
   responde com "PRECISO DE VOCÊ:". A tarefa espera, o aviso sai na hora, e a resposta dada à
   sessão continua a tarefa.
6. **Reiniciar sem repetir.** As tarefas ficam no SQLite. Uma vigia a cada 30 s tenta de novo o
   passo sem vaga (três sessões trabalhando), confere o fim de turno que não chegou, refaz a
   conferência cortada por um reinício e refaz uma vez só o turno interrompido, com a nota de
   conferir o que já foi feito; interrompido de novo, a tarefa para. Tarefa com mais de 24 h para.
7. **Sessão aberta pela tarefa não troca de conta do mesmo provedor** no limite (ADR 0146, ponto
   8): para e avisa. Quem usa troca de agente ou espera.
8. **Só o Zé delega, e um nível só.** Uma sessão não abre tarefa. Sem árvore, não há ciclos,
   travas entre irmãos nem orçamento por árvore: o teto é o do próprio plano (4 passos, 2 correções
   cada, 3 tarefas ativas).

## O que ficou de fora, e por quê

- **Árvore de delegação com 3 níveis e o Zé acordado a cada resultado:** manutenção alta para um
  assistente pessoal com 3 sessões.
- **Página de papéis com 4 especialistas editáveis:** o Revisor sob pedido resolve o que importa
  (próximo passo). O Testador no navegador entra com a etapa 3 do navegador.
- **Rotinas noturnas, gatilhos por webhook e iniciativa:** gastam tokens todo dia sem pedido.
- **Merge automático:** mesclar é de quem usa.
- **Pós-mortem que vira playbook:** só se os dados mostrarem o mesmo erro voltando.

## Consequências

- "Corrige o checkout e depois pede para outra sessão revisar; me avisa no fim" roda sem quem usa
  no meio, e o aviso traz o que foi visto acontecer.
- Os próximos passos, cada um um PR: a vigia de PR e CI (os PRs que o Zé abre voltam verdes
  sozinhos, e o teste instável roda de novo uma vez) e o Revisor sob pedido. Depois, o Blog passa
  a usar o mesmo motor, e o caminho fixo dele (`_marketing_terminou`) sai.
