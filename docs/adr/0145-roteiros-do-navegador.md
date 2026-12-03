# 0145 — Roteiros do navegador: aprender fazendo e repetir com outros valores

- Data: 01/12/2026
- Status: **Aceito** (pedido de quem usa, 01/12/2026; imagens aprovadas no mesmo dia). Gravar e
  propor entraram no #280; repetir sem o modelo (ponto 6), no PR seguinte; a lista e a correção
  proposta vêm depois.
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
6. **Repetir sem o modelo.** A ferramenta `roteiro_usar(nome, valores, a_partir_de)` roda o
   `executor.mjs`, em Node, com o `playwright-core` que já vem com o Playwright MCP (mesma versão
   e integridade, nada novo instalado), ligado ao mesmo Chromium pelo CDP (`connectOverCDP`):
   quem assiste vê a mesma aba, com "Roteiro · Distância no Maps · Passo 3 de 5" e os passos que
   faltam em cinza. Cada passo vira `getByRole(papel, {name})` com o valor no lugar, com a espera
   do próprio Playwright; combobox e busca recebem o texto tecla a tecla (as sugestões aparecem).
   O Python do Zé (`executor.py`) dá a vez a cada passo, e é aí que ficam as proteções que quem
   usa pediu contra bloqueio:
   - **ritmo de gente:** uma pausa sorteada de 1 a 2,5 s entre os passos, nunca uma rajada;
   - **limite por site:** no máximo 30 repetições por hora e 200 por dia no mesmo site
     (`<dados>/navegador/ritmo.json`);
   - **parar e chamar:** um captcha na tela (hCaptcha, reCAPTCHA, Cloudflare), acesso negado,
     HTTP 403 ou 429 e o campo de senha param o roteiro antes do passo; o modelo pede para quem
     usa assumir, resolver e devolver, e chama de novo com `a_partir_de`. Nunca tenta passar;
   - Pausar e Assumir seguram o próximo passo; Parar encerra.
   O modelo só tira os valores do pedido e confere o fim (o "pronto quando"). Um passo que não
   bate (o botão mudou de nome) devolve a vez ao modelo, que continua com as ferramentas do
   navegador e conta o que mudou; a correção vai ao cartão "Corrigir roteiro" (ponto 6c).
   **Aprovação:** a regra do ponto 4 do ADR 0143 vale para o roteiro inteiro. Roda sem perguntar
   quando nenhum passo tem efeito (nenhum elemento com nome de enviar, emitir, pagar e afins; o
   Enter só depois de uma busca) e cada valor veio do pedido; senão, pede o "sim" uma vez, com a
   frase dizendo os valores e o que tem efeito ("ele clica em "Emitir nota""). Cada pedido que
   usa um roteiro guarda o gasto nele, e Skills mostra os tokens ao gravar e a média por uso.
6b. **O Zé descobre, e o caminho vira roteiro.** Gravar é só um dos jeitos: o principal é o Zé
   navegar sozinho com o modelo (etapa 1) e, quando a tarefa dá certo, guardar o caminho. Cada
   ferramenta do navegador que passa pelo controle vira passo pelo papel e pelo nome do elemento
   na última leitura da página (`controle.como_passos`): abrir, clicar, digitar (a senha nunca),
   escolher uma opção, o Enter, voltar; ler, procurar e olhar não viram passo. Um elemento que não
   estava na leitura deixa a tarefa sem guardar (o caminho não se repetiria). Tarefa feita por um
   roteiro, parada no meio ou só de abrir também não. No fim do pedido, a tarefa fica guardada
   (`<dados>/navegador/tarefas`, as últimas 50) e o cartão "Navegador" ganha "Guardar como
   roteiro"; pela voz, `navegador_guardar_roteiro`. Os passos vão à mesma proposta da gravação
   (ponto 3) e ao mesmo cartão. Com cinco passos ou mais, o Zé oferece guardar uma vez, no fim da
   resposta.
6c. **Corrigir o roteiro** (imagem aprovada em 01/12/2026; feito em 02/12/2026). Quando um passo
   não bate, o Zé guarda de onde o modelo continuou (`controle.roteiro_parou`), e o caminho que
   ele faz dali com as ferramentas do navegador entra no lugar dos passos que faltavam. No fim do
   pedido, sem consulta ao modelo, a proposta sai junto da resposta, no cartão "Corrigir roteiro":
   só os passos que mudaram ("Passo 2", o de antes riscado e o de agora), "Salvar correção" e
   "Manter como está". Os valores desta vez voltam a ser `{chave}` (no texto digitado e no
   endereço, só os de três letras ou mais), para o roteiro servir aos próximos. Salvar reescreve o
   `roteiro.json` e o SKILL.md, com a mesma validação e varredura de qualquer skill, e o SKILL.md
   anterior fica no histórico das skills; a correção só vale sobre o roteiro que ela viu (se ele
   mudou depois, salvar recusa). Não há correção quando um elemento do caminho não estava na
   leitura, quando quem usa parou ou quando o modelo não fez nada no navegador.
7. **Lista** (imagens aprovadas em 01/12/2026). Vale para qualquer roteiro e qualquer lista:
   nada é de um site. `roteiro_lote` lê uma planilha em CSV anexada (UTF-8 ou o Windows-1252 do
   Excel, com vírgula, ponto e vírgula ou tab) pelo mapa que o modelo monta lendo o cabeçalho, ou
   linhas coladas, e monta o lote (`zervis/navegador/lote.py`). O cartão no chat mostra as
   colunas (os valores do roteiro), as primeiras linhas, o tempo estimado e o botão com o verbo
   do passo com efeito e o que cada linha é ("Emitir 12 notas", "Cadastrar 30 clientes"; sem
   efeito, "Rodar 12 vezes"). **Um "sim" só para o lote:** o botão, ou a aprovação falada de
   `roteiro_lote_rodar` (nunca livre), antes de qualquer passo. O lote roda numa linha própria,
   uma linha de cada vez pelo executor: o ritmo de gente entre os passos e uma pausa de 4 a 9 s
   entre as linhas; o limite por site conta cada linha e, cheio, o lote espera a janela
   ("Esperando o limite de vezes deste site"). Captcha, login ou bloqueio: a linha espera, o
   player diz "Precisa de você", o Zé avisa no chat, e quando quem usa assume e devolve a mesma
   linha continua do mesmo passo (até 30 minutos). Um aviso de erro na página depois do último
   passo (`role="alert"` e afins, com palavras como inválido, obrigatório, já cadastrado) marca
   a linha com o motivo e o lote segue; o site que mudou para o lote, e o modelo resolve. No fim,
   o relatório (as com erro primeiro) e "Refazer as com erro"; `roteiro_lote_refazer` troca um
   valor corrigido antes. O que vem da página fica no cartão e no registro, nunca na instrução ao
   modelo.
   **A planilha do Excel** (`.xlsx`, 02/12/2026) também vale: o chat a aceita e o Zé lê a
   primeira aba como CSV (`zervis/memoria/planilha.py`, só a biblioteca padrão, com teto de
   tamanho em cada parte do zip): textos, números como o Excel os guarda (ponto decimal), datas
   como DD/MM/AAAA pelo formato da célula e o último resultado de cada fórmula. O `.xls` antigo e
   a planilha com senha ficam de fora. O CSV que o Excel em português salva (Windows-1252), que o
   lote já lia, também passa a entrar pelo chat.
8. **Login.** O passo de senha não se repete: se o site pedir login, o Zé para e pede para quem
   usa entrar (Assumir, entrar, Devolver); o login fica no perfil do Zé. Certificado digital A1
   pode entrar no perfil do Zé com a escolha automática para o endereço do site (política
   `AutoSelectCertificateForUrls` do Chromium); A3 precisa do token no computador. Captcha e
   código de verificação ficam com quem usa.

9. **Arquivos entre o chat e os sites** (`zervis/navegador/arquivos.py`, 02/12/2026). Vale para
   qualquer site e qualquer arquivo:
   - **Enviar.** Um anexo do chat vai a um site só quando o pedido manda ("anexa esse contrato no
     cadastro", "sobe o meu RG no formulário"). O arquivo que quem usa manda para o Zé ler
     continua só para ler. `navegador_anexar` aceita só anexos dos últimos pedidos, num pedido
     que manda fazer, e copia o arquivo, com o nome original, para a pasta do navegador; o
     `browser_file_upload` só envia essas cópias (a política recusa qualquer outro caminho, e o
     próprio Playwright MCP só lê a pasta dele). Soltar arquivo (`browser_drop`) continua
     bloqueado.
   - **Receber.** O que um site baixa (PDF, XML, planilha, comprovante) sai da pasta do navegador
     para `<dados>/navegador/baixados`, separada dos anexos de quem usa, e vai na resposta do Zé,
     marcado "Do site", para baixar. O painel entrega sempre como download, nunca abre (um HTML
     de um site não roda no painel). O modelo só fica sabendo que o arquivo está na conversa.
   - **A prova de que concluiu.** O PDF que um site abre numa aba é baixado (a preferência
     `plugins.always_open_pdf_externally` no perfil do Zé) e vai ao chat como os outros. Uma
     tarefa que fez algo e não gerou arquivo termina com o print da página que confirma
     (`navegador_comprovante`), no mesmo cartão "Do site". Tarefa que só olhou não tem prova.
   - **Só o pedido de quem usa conta.** A política lê o pedido como quem usa escreveu, sem a
     memória, os avisos e o foco que o núcleo junta antes do cérebro: um "envie" na memória não
     autoriza nada.
   - **O que um roteiro baixa** (02/12/2026). Quem salva continua sendo o Playwright MCP, dono do
     navegador. O executor se liga ao Chromium com `noDefaults`: sem isso, o Playwright dele trocava
     a pasta de downloads do navegador pela sua, e desde o primeiro roteiro o MCP não salvava mais
     nada até o Zé reiniciar (medido com um Chromium de teste; um teste de verdade vigia). O
     executor sabe do download pelo CDP da página (`Page.downloadWillBegin` e
     `Page.downloadProgress`), espera o MCP pôr o arquivo na pasta dele e o diz ao Zé, que o leva
     para os baixados: num roteiro avulso, à resposta ("Do site"); num lote, à linha que o gerou.
     Antes do fim de cada linha, espera os downloads em andamento, para o arquivo não cair na
     linha seguinte. O lote concluído com arquivos ganha "Baixar as notas" (o que cada linha é, no
     plural): um zip só, com o número da linha na frente de cada nome.

## Consequências

- Gravar não gasta modelo; propor gasta uma consulta (os tokens ficam no roteiro, "tokens ao
  gravar"). Repetir, a partir do próximo PR, gasta só a extração dos valores e a conferência.
- Um elemento sem nome na árvore de acessibilidade (um ícone sem rótulo) vira "um botão sem
  nome": na repetição, esse passo fica com o modelo.
- Ainda não grava dentro de `iframe` de outro site, nem em páginas de `canvas` (planilhas, mapas
  desenhados): o clique cai no quadro inteiro. O modelo cobre esses passos na repetição.
- Sites que detectam navegador automatizado podem bloquear; nesses, o Zé avisa e para.
