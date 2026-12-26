# Plano da orquestração: o Zé coordena, não só dispara

Pedido de quem usa (01/12/2026), a partir da engenharia reversa do OpenMausBot 0.1.186 que ela
fez em 30/11/2026 (o projeto é Apache-2.0: [milind-soni/OpenMausBot](https://github.com/milind-soni/OpenMausBot)),
e estendido em 02/12/2026 pelo estudo da arquitetura do Grok Bot.
Decisões: [ADR 0144](adr/0144-orquestracao-por-tarefas.md) (o motor),
[ADR 0146](adr/0146-ciclo-agentic.md) (o ciclo: conferir, corrigir, aprender) e
[ADR 0150](adr/0150-tarefas-conferidas.md) (o corte: o que é sustentável e faz diferença).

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

Revisto em 03/12/2026 com quem usa ([ADR 0150](adr/0150-tarefas-conferidas.md)): só o que é
sustentável e faz diferença. O Zé planeja na hora do pedido, e o motor executa e confere sem
chamar o modelo dele. Cada etapa é um PR na `master`, nesta ordem, provada com sessões de mentira
no `make check` (nenhuma depende da bateria de avaliação).

### 0. Registrar a decisão

- [x] O plano, o ADR 0144 e o ADR 0146 na `master` (#291); o corte no ADR 0150.

### 1. Tarefas conferidas

- [x] `tarefa_criar` (com a aprovação), `tarefas_ver` e `tarefa_parar`; o plano de até 4 passos
  em sequência fica no SQLite (`zervis/oficina/tarefas.py`).
- [x] A conferência: os comandos do "pronto quando" rodam na pasta da sessão, no bubblewrap e
  sem os segredos do Zé. Falhou: a saída volta à mesma sessão, até 2 vezes; depois, para e avisa.
- [x] Um aviso só, no fim, com o que o Zé viu separado do que a sessão disse. "PRECISO DE VOCÊ:"
  deixa a tarefa esperando quem usa, e a resposta à sessão continua a tarefa.
- [x] Reiniciar sem repetir: a vigia a cada 30 s tenta de novo o passo sem vaga, confere o fim de
  turno que não chegou e refaz uma vez só o turno interrompido.
- [x] Sessão aberta pela tarefa não troca de conta do mesmo provedor no limite.
- Pronto quando: "corrige X e depois revisa; me avisa no fim" roda sem quem usa no meio, e um
  teste quebrado volta à sessão sem acordar ninguém.

### 2. A vigia de PR e CI

- [x] Os PRs que o Zé abre (Blog, melhorias, tarefas) ficam sob vigia pelo `gh`, sem modelo
  (`zervis/oficina/vigia_pr.py`). CI vermelha num teste que passou noutra rodada do mesmo commit:
  roda de novo uma vez (`gh run rerun --failed`). Falha de verdade: volta à sessão que fez o PR
  (até 2 vezes). Verde: um aviso só, "PR #N pronto para mesclar". Mesclar continua com quem usa.
- Pronto quando: um PR quebrado de propósito volta verde sem quem usa, e o aviso só chega verde.

### 3. O Revisor sob pedido

- [x] Um passo "revisar" (`papel = "revisar"`, `zervis/oficina/revisor.py`): uma sessão protegida
  e só de leitura revisa o que o passo anterior fez (conferido por assinatura Git da pasta); um
  veredito `VEREDITO: BLOQUEIO: ...` volta à sessão autora, até 2 vezes. Só gasta quando quem usa
  pede revisão.
- Pronto quando: "corrige e pede revisão" traz o veredito no aviso final.

### 4. O Blog no mesmo motor

- [ ] O pedido de artigo vira uma tarefa (escrever, `blog:check`, o PR sob a vigia) e o caminho
  fixo `_marketing_terminou` sai.

### Fora, até os dados pedirem

A árvore de delegação e o Zé acordado a cada resultado; a página de papéis; rotinas noturnas,
webhook e iniciativa; o merge automático; o pós-mortem que vira playbook. Depois das etapas 2 e 3,
as tarefas aprendidas do navegador ([plano do navegador](plano-navegador.md)) podem rodar como
passos deste motor, com as mesmas regras.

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
