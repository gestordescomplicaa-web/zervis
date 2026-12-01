# Plano do navegador do Zé

Pedido de quem usa (01/12/2026): o Zé com um navegador próprio, como o Manus e o navegador do
Claude. Ele lê a página, tira print quando precisa e executa; quem usa assiste ao lado da conversa
e pode assumir a qualquer momento. Com o tempo, ele aprende as tarefas que repete e passa a
gastar menos tokens. É a porta de entrada para automações no estilo RPA.

Decisões: [ADR 0143](adr/0143-navegador-do-ze-ao-lado-da-conversa.md). Na
[matriz comparativa](matriz-comparativa.md), o navegador está "◐ sem validação"; Hermes e
OpenClaw têm ●.

## O que já decidimos

- **Navegador próprio, não o de quem usa.** Um Chromium do Zé, com perfil próprio nas pastas
  dele, controlado pelo Playwright MCP (Microsoft, Apache-2.0). Nada de extensão no Chrome de quem
  usa nem de serviço de terceiros: funciona com o Claude e com o Codex, no PC e na VPS. O Chrome de
  quem usa fica de fora porque tem as contas dela (banco, e-mail).
- **Ao lado da conversa.** No Início, o navegador ocupa a coluna ao lado do chat enquanto está
  aberto. O painel mostra a tela ao vivo do Chromium do Zé (os sites não deixam ser embutidos);
  no celular, ele fica acima do chat.
- **Quem executa é o Zé.** "Abre o Maps e mostra a distância de Caruaru a Recife": ele abre,
  preenche, lê o resultado, responde no chat e pela voz e deixa a página aberta.
- **Quem usa manda:** Pausar, Assumir (os cliques e a digitação vão para a página), Devolver
  (ele continua de onde parou) e Parar. Pela voz, "Zé, para".
- **Uma confirmação só, onde importa.** Os passos de uma tarefa pedida rodam sem perguntar
  (abrir, ler, clicar em links e abas, digitar, escolher). Pergunta antes do que tem efeito fora
  da tela: enviar, comprar, pagar, publicar, emitir, salvar, apagar.
- **Logins:** por padrão, quem usa entra (assume, digita, devolve); o login fica salvo no perfil do
  Zé. Opcional, site por site: o cofre do Zé, em que a senha nunca vai ao modelo e só é preenchida
  no endereço cadastrado. Código de verificação fica sempre com quem usa.

## Etapas

Cada etapa é um PR na `master`, nesta ordem. Só conta como feita com a prova.

### 1. Navegador ao lado da conversa

- [x] **Base** (sem mudança na tela, 01/12/2026): o Zé instala o Playwright MCP com versão e integridade
  fixas, liga o navegador sozinho quando há Chromium e Node, mantém o perfil com os logins,
  transmite a tela ao vivo, recebe os cliques e teclas de quem assume, conta o passo atual e
  segura as ferramentas enquanto está pausado ou assumido. Nova regra de aprovação. A ferramenta
  `navegador_estado` e o Início no mapa do Zé (ADR 0128).
- [x] **O player no Início** (imagens aprovadas em 01/12/2026): mini, lado a lado e tela cheia;
  no celular, a barra acima do campo que abre como folha; o cursor do Zé na página; Assumir com
  clique, rolagem e teclado; o cartão dos passos no chat.
- Pronto quando: o pedido do Maps funciona do começo ao fim pela voz e pelo chat, no PC e no
  celular, e Assumir/Devolver funcionam no meio da tarefa.

### 2. Aprender para gastar menos

- [ ] Toda tarefa que deu certo vira um **roteiro**: os passos pelo nome de cada campo e botão
  (o Playwright MCP já devolve o código de cada passo com o papel e o nome do elemento), o que
  muda de uma vez para outra (cliente, valor, cidade) e como saber que deu certo.
- [ ] **Ensinar fazendo:** "Ensinar uma tarefa" no painel ou "Zé, presta atenção". Quem usa faz a
  tarefa no navegador do Zé; ele grava páginas, cliques e campos (nunca a senha) e propõe a skill.
- [ ] **Repetir sem pensar a cada clique:** um pedido parecido repete o roteiro com os valores
  novos; o modelo só entra para tirar os valores do pedido e conferir o fim. Se o site mudou, o
  modelo resolve o passo e propõe corrigir o roteiro (a mesma aprovação das skills).
- Pronto quando: a segunda vez da mesma tarefa gasta bem menos tokens que a primeira, medido no
  consumo do dia (cada tarefa mostra o gasto da primeira vez e das seguintes).

### 3. Sessões de código veem o front

- [ ] Cada sessão (Claude ou Codex) ganha uma aba só dela no navegador do Zé: abre o
  `localhost` do projeto, tira print e lê os erros do console. Quem usa acompanha no Início.
- Pronto quando: uma sessão corrige um erro de tela vendo a própria página.

### 4. Fazer sozinho (RPA)

- [ ] Uma tarefa aprendida vira **Automação** (ADR 0141), com a confirmação do passo que não volta
  chegando no celular, com o print.
- [ ] **Cofre de logins**, site por site: a senha fica cifrada no Zé e só é preenchida no endereço
  exato cadastrado (o `--secrets` do Playwright MCP troca o nome pelo valor dentro do navegador;
  o modelo só vê o nome). Sem print, gravação nem registro da senha.
- Pronto quando: uma tarefa real de quem usa (por exemplo, tirar uma nota no sistema dele) roda
  na hora marcada e só pede o "sim" no fim.

## Riscos

- **Página que tenta mandar no Zé** (texto escondido). O que vem de uma página é dado, nunca
  instrução; o que tem efeito continua pedindo o "sim", e a senha só vai ao endereço cadastrado.
- **Site que muda.** O roteiro é pelo nome do campo, não pela posição; quando quebra, o modelo
  resolve e propõe a correção.
- **Memória e CPU.** O Chromium só sobe quando é usado e fecha depois de um tempo parado; a tela ao
  vivo só é transmitida enquanto alguém assiste.
