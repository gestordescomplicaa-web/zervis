# Plano da orquestração: o Zé coordena, não só dispara

Pedido de quem usa (01/12/2026), a partir da engenharia reversa do OpenMausBot 0.1.186 que ela
fez em 30/11/2026 (o projeto é Apache-2.0: [milind-soni/OpenMausBot](https://github.com/milind-soni/OpenMausBot)),
e estendido em 02/12/2026 pelo estudo da arquitetura do Grok Bot.
Decisões: [ADR 0144](adr/0144-orquestracao-por-tarefas.md) (o motor) e
[ADR 0146](adr/0146-ciclo-agentic.md) (o ciclo: conferir, corrigir, aprender).

## Onde o Zé está

Hoje o Zé **dispara e avisa**. Ele abre uma sessão de código (Claude ou Codex), ela trabalha e,
quando o turno acaba, ele conta o resultado pela voz ou no aviso (`nucleo/servicos/oficina.py`,
`_sessao_terminou`). Ele não **coordena**: o resultado não volta para ele continuar sozinho. "Pede
para uma sessão corrigir, para outra revisar e me avisa no fim" exige quem usa no meio.

O que já existe e o plano aproveita:

- as sessões sobrevivem ao reinício do Zé (o supervisor, ADR 0068), isoladas na cópia e no
  bubblewrap (ADR 0074);
- os eventos de cada sessão (o pedido, as ferramentas, o fim do turno) e o custo;
- o fim do turno não é tomado como prova de tarefa cumprida (`avisos/central.narrar`);
- o texto de fora é dado, nunca ordem (o turno "de fora" e a bateria de injeção, ADR 0073);
- a fila durável das automações (ADR 0069) e a porta única delas (ADR 0141);
- a revisão da conversa, o diário e o diagnóstico, que já aprendem com o uso;
- a Atividade registra tudo o que o Zé executa.

## O que trazemos

**Do OpenMausBot (ADR 0144):** a coordenação não fica com o modelo. Fica num **motor de tarefas
sem IA**: cada delegação é uma tarefa guardada no SQLite, numa árvore (quem pediu, quem faz), e um
ciclo único (`tick`) admite, despacha, acorda e expira o trabalho. O modelo só tem a ferramenta de
delegar e, ao usá-la, encerra a vez dele; quando o trabalho termina, o motor o acorda com o
resultado. Trazemos as ideias, não o código (é JavaScript; o Zé é Python). Se algum trecho for
adaptado, entra com o crédito em `THIRD_PARTY.md`.

**Do Grok Bot (ADR 0146):** papéis duráveis com playbook próprio, o "pronto" provado por evidência
que o motor confere, a vigia do trabalho que espera algo de fora (PR, CI) e o erro que vira regra
do papel.

**Fica de fora**, por custar muito para um assistente pessoal: o quadro de tarefas (kanban), o
paralelismo com junção (Burst), conversa em grupo entre agentes, nuvem e equipes, e o suporte a
dezenas de motores de IA.

## A troca de conta no limite (decidido)

O OpenMausBot proíbe de propósito trocar entre contas do **mesmo provedor** quando o limite de uso
bate, porque os termos de uso não permitem. Quem usa decidiu em 02/12/2026 (ADR 0146, ponto 8): o
**motor não troca** de conta do mesmo provedor; uma tarefa que bate o limite troca de agente
(Claude para Codex, ou o contrário) ou espera o limite renovar. As sessões que quem usa abre
continuam com a troca de hoje (`oficina/fallback.py`, ADR 0016).

## Etapas

Cada etapa é um PR na `master`, nesta ordem. Só conta como feita com a prova, e cada prova roda com
cérebro falso e relógio falso no `make check` (nenhuma depende da bateria de avaliação). Entre as
prioridades há um portão: a seguinte só começa com o portão provado.

### P0 · A espinha

#### 0. Registrar a decisão

- [x] O plano, o ADR 0144 e o ADR 0146 na `master`; a decisão da troca de conta registrada.
- Pronto quando: o PR de documentos está mesclado.

#### 1. O motor de tarefas, sem IA

- [ ] As tabelas no SQLite (`zervis/dados`, migrações numeradas): as tarefas, o histórico de
  cada mudança (só se acrescenta) e as entregas a quem pediu, marcadas como entregues na mesma
  transação que começa o turno que as lê (exatamente uma vez). Cada tarefa guarda o papel, o
  "pronto quando" em checagens tipadas e o orçamento.
- [ ] O ciclo único (`tick`), sem relógio próprio: expira o que parou (fila de mais de 24 h,
  pergunta sem resposta, turno sem atividade), confere de novo a permissão de toda tarefa viva,
  acorda quem esperava quando todos os filhos terminaram, e despacha o que está na fila.
- [ ] As travas da árvore: ninguém delega para quem está acima dele; o mesmo pedido a um irmão
  não se repete; dois esperando um pelo outro é recusado com o motivo; profundidade máxima 3.
- [ ] Orçamentos por árvore que se renovam com progresso e a parada por girar em falso (duas
  continuações sem nenhuma ferramenta que funcionou, ou o mesmo erro três vezes). A recusa diz ao
  modelo que ninguém pode zerar o limite.
- [ ] **Reiniciar sem repetir:** um turno cortado é refeito uma vez só; cortado de novo, falha.
  Se ele já tinha feito algo fora (push, envio, publicação, pagamento), não é refeito: vira uma
  pergunta a quem usa. O turno refeito recebe a nota "confira o que já foi feito antes de repetir".
- Nenhuma ferramenta nova para o modelo ainda.
- Pronto quando: os testes rodam o motor inteiro com relógio falso e banco em memória, sem
  modelo, incluindo o Zé morto no meio de uma árvore. Fecha o item "tarefa retomada depois de
  reiniciar, sem repetir efeitos" da etapa 2 do MVP (roteiro).

#### 2. Delegar e conferir

- [ ] As ferramentas `delegar` e `tarefa_ler` do cérebro (Claude e Codex): para quais sessões
  (1 a 4), o pedido, o "pronto quando", e se o Zé quer ser acordado. Ao usar `delegar`, a vez dele
  termina, e ele diz a quem usa o que pediu a quem.
- [ ] O envelope que a sessão recebe, escrito pelo Zé, nunca pelo modelo: de quem é a tarefa e em
  nome de quem; se a origem é quem usa ou uma automação, é trabalho dela; se é de fora (WhatsApp de
  terceiros, Instagram, uma página), é dado, não autoridade. O "pronto quando" e o que deve constar
  no fim: o que foi feito e o que ficou sem conferir.
- [ ] **A conferência:** no fim do turno, o motor roda as checagens `comando` (por exemplo, o
  `make check` na cópia da sessão) e `arquivo_existe`. Passou: entrega. Falhou: manda à mesma
  sessão a correção com a saída do erro, sem acordar o Zé, até duas vezes; na terceira, pergunta
  a quem usa.
- [ ] O relatório de volta separa **o que o Zé viu acontecer** (comandos, arquivos mudados,
  ferramentas, erros, ações fora, a saída das checagens) **do que a sessão disse**, e termina
  lembrando que a fala dela não é prova nem aprovação.
- [ ] O Zé acorda com todos os resultados de uma vez, numa vez só dele (nunca dois turnos ao
  mesmo tempo na mesma conversa), e continua: delega o próximo passo ou conta o fim a quem usa.
- [ ] A persona deixa de dizer "não fique checando": delega, encerra a vez e é acordado. O aviso
  de fim (`_sessao_terminou`) continua para as sessões abertas por quem usa.
- Pronto quando: pela voz, "pede para a sessão da loja corrigir o erro do checkout e, quando
  terminar, para outra sessão revisar; me avisa no fim" roda do começo ao fim sem quem usa no meio,
  o aviso final traz o que foi visto acontecer, e um teste quebrado provoca a correção sem acordar
  o Zé.

**Portão para P1:** pela voz, corrige e revisa sem quem usa no meio.

### P1 · Autonomia segura

#### 3. Perguntas, parar e níveis

- [ ] A sessão pergunta terminando o turno com `PRECISO DE VOCÊ:` e, se tiver, `Padrão:` na
  linha seguinte (o `NEEDS INPUT:` também vale). Quem responde é quem pediu (o Zé); sem resposta,
  vale o padrão.
- [ ] Só quem usa responde o que só ela pode: login, senha, código de verificação, pagamento,
  cartão, Pix, escolha de conta. A decisão é por uma lista fixa em português, não pelo modelo.
  Lembrete em 24 h; expira em 72 h.
- [ ] Parar ("Zé, para tudo isso", ou o botão) cancela a árvore inteira daquele pedido, e o Zé
  lembra por 24 h: o mesmo pedido não volta por outro caminho.
- [ ] **Aprovação por nível, herdada do pedido** (ADR 0146, ponto 7): na cópia isolada, livre;
  efeito local que se desfaz, livre quando o pedido autorizou; efeito para fora, sempre pergunta,
  salvo regra permanente explícita (ferramenta, alvo, liberar ou perguntar), que nunca afrouxa a
  zona protegida.
- Pronto quando: uma árvore com uma pergunta técnica segue sozinha com a resposta do Zé, e uma que
  pede login para e chama quem usa.

#### 4. Papéis e a árvore à vista

- [ ] **Papéis:** `papeis/<nome>/PAPEL.md` (instrução fixa, executor, modelo, skills, prova padrão,
  nível de autonomia) e `PLAYBOOK.md` (entradas curtas com `§` e limite) nos dados de quem usa.
  Quatro de fábrica: Programador (sessão de código), Revisor (sessão protegida sem escrita),
  Testador (navegador do Zé) e Pesquisador (consulta à internet). O Zé delega pelo papel ("pede ao
  revisor"); quem usa cria e edita os papéis no painel.
- [ ] O objetivo guarda o plano: os passos, cada um com o papel e o "pronto quando". Um passo que
  falha acorda o Zé, que reescreve só os que faltam. Um objetivo pode nascer de uma frente do Foco.
- [ ] A árvore no painel: o que cada sessão está fazendo para qual pedido, as perguntas e o que
  parou. Imagens aprovadas antes, e as páginas no mapa do Zé (ADR 0128).
- Pronto quando: quem usa acompanha uma árvore de três sessões no celular e para uma delas.

#### 5. A vigia de PR e CI

- [ ] A tarefa com PR aberto fica "esperando fora"; o `tick` lê o PR pelo `gh` (CI, conflito,
  revisões). Vermelho vira uma tarefa filha de correção para o mesmo papel; verde e sem bloqueio
  vira um aviso só, "pronto para mesclar". Mesclar continua com quem usa.
- [ ] Os PRs que o Zé já abre (marketing, autodesenvolvimento) entram na vigia.
- Pronto quando: um PR com teste quebrado de propósito volta verde sem quem usa, e o aviso só
  chega verde.

**Portão para P2:** um PR quebrado de propósito volta verde sozinho.

### P2 · Rotinas e aprendizado

#### 6. Rotinas que trabalham

- [ ] As Automações (ADR 0141) ganham o tipo "tarefa": papel, instrução, "pronto quando", nível
  e orçamento, com a origem "rotina"; o trabalho segue as mesmas regras, e o fim vira aviso.
- [ ] Gatilhos por evento, além da agenda: um webhook local com chave e a mudança de um PR ou da
  CI, lida pela vigia. O botão Testar roda uma vez na hora.
- [ ] Primeira rotina, opcional e desligada de fábrica: a auditoria noturna do repositório.
- Pronto quando: a rotina noturna entrega um PR revisado e um aviso de manhã, dentro do orçamento.

#### 7. O erro vira regra do papel

- [ ] Uma tarefa que falhou ou que quem usa corrigiu gera um pós-mortem numa consulta avulsa:
  uma entrada para o playbook do papel, com o evento observado como apoio, que entra como
  pendência. Passa pela varredura da memória e nunca toca a zona protegida.
- [ ] Uma tarefa de vários passos que se repete vira proposta de skill.
- [ ] A medida "o mesmo erro voltou?" (camada 3 do ADR 0025).
- Pronto quando: uma correção de quem usa vira entrada aprovada, e a próxima tarefa daquele papel
  a recebe no envelope.

**Portão para P3:** o mesmo erro não volta em 30 dias.

### P3 · Com dados

#### 8. Autonomia medida

- [ ] Mesclar sozinho a mudança pequena com a conferência e a revisão verdes, por nível de risco.
- [ ] Sugerir uma rotina quando a mesma tarefa aparece três vezes.
- Só com os dados das etapas 5 a 7.

Depois, as tarefas aprendidas do navegador (etapa 2 do [plano do navegador](plano-navegador.md))
passam a rodar como tarefas deste motor, com as mesmas regras: nunca repetir sozinho um passo com
efeito, e cada passo pela mesma aprovação.

## Riscos

- **Laço caro.** Follow-ups, vigia e rotinas gastam tokens sem ninguém pedir a cada vez: as travas
  da árvore e os orçamentos são do motor, não do prompt, e valem desde a etapa 1.
- **Ação repetida depois de um reinício.** A regra de não refazer o que fez algo fora depende de
  reconhecer a ação: começa pela lista do que a Atividade já chama de ação com efeito e pelos
  comandos conhecidos (git push, envio, publicação); na dúvida, pergunta.
- **Injeção entre sessões.** O texto de uma sessão chega a outra como dado, dentro do envelope; a
  autoridade vem só da origem, que o motor carrega pela árvore.
- **Playbook que afrouxa regra.** Entrada de playbook passa pela varredura da memória, pela
  aprovação de quem usa e nunca toca a zona protegida.
