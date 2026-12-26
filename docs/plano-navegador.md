# Plano do navegador do Zé

Pedido de quem usa (01/12/2026): o Zé com um navegador próprio, como o Manus e o navegador do
Claude. Ele lê a página, tira print quando precisa e executa; quem usa assiste ao lado da conversa
e pode assumir a qualquer momento. Com o tempo, ele aprende as tarefas que repete e passa a
gastar menos tokens. É a porta de entrada para automações no estilo RPA.

Decisões: [ADR 0143](adr/0143-navegador-do-ze-ao-lado-da-conversa.md) (etapa 1) e
[ADR 0145](adr/0145-roteiros-do-navegador.md) (etapa 2). Na
[matriz comparativa](matriz-comparativa.md), o navegador passou de "◐ sem validação" a ● com a
etapa 1 provada (01/12/2026), como Hermes e OpenClaw.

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
- [x] Pronto quando: o pedido do Maps funciona do começo ao fim pela voz e pelo chat, no PC e no
  celular, e Assumir/Devolver funcionam no meio da tarefa. **Provado por quem usa em 01/12/2026**,
  depois do #278. A barra do celular, cortada pela `.barra` do painel, foi corrigida no #279.

### 2. Aprender para gastar menos (ADR 0145)

Um **roteiro** é uma skill com os passos pelo papel e pelo nome de cada campo e botão, o que muda
de uma vez para outra (os valores: cliente, valor, cidade) e como saber que deu certo. Serve para
dados que mudam a cada vez e para listas: no fundo, RPA, com a IA só onde precisa pensar.

- [x] **Gravar e propor** (imagens aprovadas em 01/12/2026): "Zé, presta atenção", Gravar no
  player ou "Gravar roteiro" em Skills. Quem usa faz a tarefa no navegador do Zé; cada gesto vira
  passo pelo elemento (nunca a senha); Concluir manda os passos a uma consulta ao modelo, que
  propõe o nome, os valores e o "pronto quando". O cartão no chat salva, edita ou descarta; os
  salvos ficam em Skills, "Roteiros do navegador".
- [x] **Repetir sem o modelo a cada clique:** `roteiro_usar` e um executor com o `playwright-core`
  que já vem com o Playwright MCP, no mesmo Chromium. O modelo só tira os valores do pedido e
  confere o fim. Ritmo de gente (1 a 2,5 s entre os passos), limite por site (30 por hora, 200
  por dia), parada em captcha, bloqueio e login (quem usa assume e o roteiro continua do mesmo
  passo). Pede o "sim" uma vez só se tiver passo com efeito. Skills mostra o gasto ao gravar e a
  média por uso.
- [x] **Corrigir roteiro** (ADR 0145, ponto 6c): um passo que não bate volta ao modelo, que
  resolve; o caminho dele vira a correção, salva quando quem usa diz que funcionou (ADR 0147).
- [x] **O download na repetição:** o que um roteiro baixa sem o Playwright MCP também vai ao chat.
- [x] **Lista** (imagens aprovadas em 01/12/2026): uma planilha em CSV anexada ou linhas coladas
  rodam o roteiro uma vez por linha, para qualquer tarefa. Um "sim" só para o lote, o progresso
  no chat e no player, a pausa entre as linhas e o limite por site, a parada em captcha e login
  que continua do mesmo passo, o erro de uma linha que não para as outras e o relatório no fim.
- [x] **Baixar o que cada linha gera** (PDF, XML): o que um roteiro baixa vai ao chat ou à linha
  do lote, e "Baixar as notas" junta tudo num zip (ADR 0145, ponto 9).
- [x] **A planilha em Excel** (`.xlsx`) como lista, além do CSV, e anexada ao chat.
- [x] **Aprender com o resultado** (ADR 0147, imagens aprovadas em 03/12/2026): toda tarefa que o
  Zé faz no navegador guarda o caminho, com o clique pelo texto, o envio do anexo do pedido e a
  espera; embaixo da resposta, "Funcionou?" (Sim, Em parte, Não). O Sim salva o roteiro sozinho,
  Em parte guarda o que faltou, e o placar em Skills mostra "Funcionou 6 de 7" e os tokens da
  primeira vez contra a média por uso. É o jeito principal: gravar fica para o que ele não acha
  sozinho.
- [x] **Modo Turbo (`navegador_passos` e `rapido=True`)**: até 10 ações encadeadas executadas
  localmente via CDP em ritmo rápido (`0,08–0,22 s`, `zervis/navegador/turbo.py` e
  `zervis/navegador/executor.py`) num único turno do cérebro, preservando as mesmas travas
  *fail-closed* (sem senhas/segredos, sem cliques graves silenciosos).
- Pronto quando: a segunda vez da mesma tarefa gasta bem menos tokens que a primeira, medido no
  consumo (cada roteiro mostra o gasto ao gravar e o de cada uso), e uma lista de dez linhas roda
  com um "sim" só.

### 3. Sessões de código veem o front

- [x] **Inspeção local de front (`navegador_ver_front` / `zervis/navegador/front.py`)**: abre
  exclusivamente `localhost`, `127.0.0.1` ou `[::1]` numa aba do Chromium do Zé via CDP, captura
  o print PNG (`0600`), coleta erros do console, exceções JS não tratadas, falhas HTTP (`>= 400`)
  e resumo mascarado do DOM. Bloqueia qualquer endereço externo (*fail-closed*).
- Pronto quando: uma sessão corrige um erro de tela vendo a própria página.

### 4. Fazer sozinho (RPA)

- [x] **Roteiro como Automação agendada (`roteiro_agendar` / `zervis/navegador/rpa.py`)**: uma
  tarefa aprendida vira job durável `tipo="roteiro"` em `Jobs` (SQLite), rodando na hora marcada
  sem chamar o modelo a cada clique; se tiver ação com efeito fora da tela e `confirmar_antes=True`,
  bloqueia (*fail-closed*) até receber confirmação com o print da tela.
- [x] **Cofre de logins**, site por site (`zervis/navegador/cofre.py`): a senha fica em
  `~/.config/zervis/cofre.json` (`0600`) e só é preenchida pelo servidor após conferir o domínio
  real da aba via CDP, com suporte a geração de TOTP na hora; o modelo vê só o índice (chave,
  rótulo e domínios), sem print, gravação nem registro da senha.
- Pronto quando: uma tarefa real de quem usa (por exemplo, tirar uma nota no sistema dele) roda
  na hora marcada e só pede o "sim" no fim.

## Riscos

- **Página que tenta mandar no Zé** (texto escondido). O que vem de uma página é dado, nunca
  instrução; o que tem efeito continua pedindo o "sim", e a senha só vai ao endereço cadastrado.
- **Site que muda.** O roteiro é pelo nome do campo, não pela posição; quando quebra, o modelo
  resolve e propõe a correção.
- **Certificado digital, captcha e bloqueio de robô.** O A1 pode ficar no perfil do Zé com a
  escolha automática para o site; o A3 precisa do token no computador. Captcha e código de
  verificação ficam com quem usa (Assumir). Site que bloqueia navegador automatizado: o Zé avisa e
  para.
- **Memória e CPU.** O Chromium só sobe quando é usado e fecha depois de um tempo parado; a tela ao
  vivo só é transmitida enquanto alguém assiste.
