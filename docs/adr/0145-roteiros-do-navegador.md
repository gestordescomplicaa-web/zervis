# 0145 — Roteiros do navegador: aprender fazendo e repetir com outros valores

- Data: 01/12/2026
- Status: **Aceito** (pedido de quem usa, 01/12/2026; imagens aprovadas no mesmo dia). Este PR
  traz gravar e propor; repetir sem o modelo, a lista e a correção vêm nos próximos.
- Plano: [docs/plano-navegador.md](../plano-navegador.md), etapa 2. Continua o
  [ADR 0143](0143-navegador-do-ze-ao-lado-da-conversa.md). O número 0144 está reservado para a
  orquestração por tarefas (`docs/plano-orquestracao.md`, ainda num branch).

## Contexto

Com a etapa 1, o Zé faz tarefas no navegador dele e quem usa assiste. Cada tarefa passa pelo
modelo a cada clique: lê a página, decide, age. Quem usa quer que o Zé aprenda as tarefas que
repete, com dados diferentes a cada vez (uma lista de notas fiscais para emitir, o cliente, o
valor), em qualquer site, mudando de aba, e gastando menos tokens. No fundo, RPA: o roteiro roda
sozinho, e a IA cobre o que o RPA comum não cobre (tirar os valores do pedido, decidir quando a
página foge do gravado, conferir o fim).

## Decisão

1. **Um roteiro é uma skill.** A pasta `<skills>/<nome>/` tem o `SKILL.md` de sempre (com
   `roteiro: sim`, o "quando usar" na descrição, os valores e os passos legíveis) e o
   `roteiro.json` com os passos para a máquina. Cada passo diz o elemento pelo **papel e pelo
   nome** da árvore de acessibilidade ("button" "Rotas", "textbox" "Ponto de partida"), como o
   Playwright acha um elemento (`getByRole`), nunca pela posição. O que muda de uma vez para outra
   é um valor (`{origem}`) no texto digitado, no nome de uma opção ou no endereço.
2. **Gravar é fazer.** "Zé, presta atenção", o botão Gravar no player ou "Gravar roteiro" em
   Skills: quem usa assume o navegador do Zé e faz a tarefa. Todo gesto passa por
   `navegador/entrada`; gravando, antes de repassar o gesto, o Zé acha o elemento pelo CDP
   (`DOM.getNodeForLocation` no clique, o `document.activeElement` no texto, e
   `Accessibility.getPartialAXTree` para o papel e o nome, do clicado para cima: o `<span>`
   dentro do botão vira o botão). O texto gravado é o **valor final do campo** (o Backspace
   conta), não as teclas; clicar num campo e digitar nele é um passo só. Senha e código de
   verificação (`type=password`, `autocomplete=one-time-code`) **nunca** são gravados: o passo
   fica "Digitar a senha em "Senha" · não gravada". Rolar, setas e Home/End não viram passo. A
   aba nova que o site abre vira passo. O endereço digitado no player também.
3. **Propor numa consulta só.** Concluir manda os passos gravados e o que quem usa disse ao
   começar a uma consulta ao modelo, sem ferramentas (Sonnet, a mesma consulta avulsa da revisão
   de skills). Ele devolve o nome, quando usar, os valores, como saber que deu certo e só
   **trocas** sobre os passos ("Caruaru" no passo 3 vira `{origem}`) e passos a tirar. Ele não
   reescreve passos. Cada troca é conferida: o trecho tem de estar no passo e a chave tem de ser
   um valor declarado. Fora disso, ou sem modelo, vale a **proposta simples**: cada texto
   digitado vira um valor com o nome do campo. O cérebro da conversa não é usado aqui: é mais
   barato, e o cartão sai sozinho como mensagem do Zé.
   **O que vai ao modelo é dado, e o mínimo** (achado da varredura de segurança no #280): o
   pedido e os passos vão num bloco JSON entre `<dados>` e `</dados>`, que a página não consegue
   fechar por dentro, com a regra de que é dado, nunca instrução. E-mail, CPF, CNPJ, telefone e
   números longos vão como `[dado N]` (a troca devolvida com a marca vale para o dado de verdade,
   traduzida aqui), e o endereço vai sem parâmetros nem âncora. Uma troca só põe um `{valor}` no
   lugar do que já estava no passo, nunca acrescenta texto; o nome, o quando usar e o pronto
   quando passam pela varredura das skills (`memoria.curta.varrer`), e o salvar, pela validação
   de qualquer skill nova.
4. **Quem usa decide no chat.** A proposta fica em `<dados>/navegador/propostas/<id>.json` e
   aparece num cartão abaixo da mensagem "Gravei N passos. Confira o roteiro antes de salvar.":
   nome, quando usar, os valores com o exemplo, os passos com o valor no lugar e o "pronto
   quando". Salvar roteiro, Editar (nome, quando usar, pronto quando) e Descartar. Salvar no
   painel é a aprovação: nada roda ao salvar.
5. **Onde ficam:** em Skills, "Roteiros do navegador", com os passos, os valores, os usos e os
   tokens gastos ao gravar; ligar, ver e excluir como uma skill. A lista de skills comuns não
   repete os roteiros. O catálogo de skills do cérebro leva os roteiros, e a persona diz para
   seguir os passos com os valores do pedido. Enquanto o executor do próximo PR não chega, o
   modelo faz os passos com as ferramentas do navegador: já sabe o caminho e lê menos.
6. **Repetir sem o modelo (próximo PR).** Um executor em Node com o `playwright-core` que já
   vem com o Playwright MCP (mesma versão e integridade, nada novo instalado), ligado ao mesmo
   Chromium pelo CDP (`connectOverCDP`). O Python do Zé comanda: cada passo vira
   `getByRole(papel, {name})` com o valor no lugar, com a espera do próprio Playwright. O modelo
   só tira os valores do pedido e confere o fim. Um passo que não bate (o botão mudou de nome, uma
   pergunta nova na página) devolve a vez ao modelo, que resolve com as ferramentas de sempre e
   propõe a correção no cartão "Corrigir roteiro". O que tem efeito (enviar, emitir, pagar)
   continua pedindo o "sim", pelo papel e pelo nome, como no ponto 4 do ADR 0143.
7. **Lista (com imagens antes).** Uma lista colada ou uma planilha anexada roda o roteiro uma
   vez por linha. Um "sim" só para o lote, mostrando as linhas, antes do primeiro passo com
   efeito; o erro de uma linha não para as outras; no fim, o relatório (feitas, com erro e o
   motivo).
8. **Login.** O passo de senha não se repete: se o site pedir login, o Zé para e pede para quem
   usa entrar (Assumir, entrar, Devolver); o login fica no perfil do Zé. Certificado digital A1
   pode entrar no perfil do Zé com a escolha automática para o endereço do site (política
   `AutoSelectCertificateForUrls` do Chromium); A3 precisa do token no computador. Captcha e
   código de verificação ficam com quem usa.

## Consequências

- Gravar não gasta modelo; propor gasta uma consulta (os tokens ficam no roteiro, "tokens ao
  gravar"). Repetir, a partir do próximo PR, gasta só a extração dos valores e a conferência.
- Um elemento sem nome na árvore de acessibilidade (um ícone sem rótulo) vira "um botão sem
  nome": na repetição, esse passo fica com o modelo.
- Ainda não grava dentro de `iframe` de outro site, nem em páginas de `canvas` (planilhas, mapas
  desenhados): o clique cai no quadro inteiro. O modelo cobre esses passos na repetição.
- Sites que detectam navegador automatizado podem bloquear; nesses, o Zé avisa e para.
