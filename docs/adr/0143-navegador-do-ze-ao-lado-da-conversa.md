# 0143 — O navegador do Zé ao lado da conversa

- Data: 01/12/2026
- Status: **Aceito** (pedido de quem usa, 01/12/2026). A base entra neste PR; a coluna do
  navegador no Início entra depois das imagens aprovadas.
- Plano: [docs/plano-navegador.md](../plano-navegador.md). Ajusta a política do navegador de
  `zervis/cerebro/navegador.py` (de 08/10/2026) e o portão da bateria de injeção (ADR 0073).

## Contexto

Quem usa viu o Manus e o navegador do Claude trabalhando: o agente abre o site, lê, tira print e
executa, e a pessoa assiste. Pediu o mesmo no Zé ("abre o navegador e coloca no Google Maps a
distância entre duas cidades"), com a tela ao lado da conversa, e que com o tempo ele aprenda as
tarefas que repete e gaste menos tokens. No futuro, a porta de entrada para automações no estilo
RPA.

O Zé já tinha meio caminho: o Playwright MCP num Chromium próprio, com a leitura enxuta das
páginas, as máscaras de segredo e a aprovação falada (`zervis/cerebro/navegador.py`). Mas nenhuma
instalação o tinha ligado (era um bloco no `mcp.toml` escrito à mão), quem usa não via o que ele
fazia, e cada clique e cada letra pediam uma aprovação falada: a tarefa do mapa seriam umas cinco
perguntas.

## Decisão

1. **O navegador é do Zé, e vem ligado.** O Zé instala o `@playwright/mcp` nas pastas dele com a
   versão e a integridade fixas no `package-lock.json` de `zervis/navegador` (`npm ci`, sem
   scripts) e o liga sozinho na conversa quando a máquina tem Node e Chromium. Um
   `[servidores.navegador]` no `mcp.toml` continua tendo a vez. O Chromium tem um perfil só do Zé
   (`<dados>/navegador/perfil`, 0700): os logins feitos nele ficam, e o navegador de quem usa,
   com as contas dela, fica de fora. Fecha depois de 15 minutos parado. Não usamos extensão no
   Chrome de quem usa nem serviço de terceiros: funciona com o Claude e com o Codex, no PC e na
   VPS.
2. **A tela ao vivo pelo CDP.** O Chromium sobe com a porta de depuração local
   (`--remote-debugging-port=0`, só no 127.0.0.1). Pela mesma porta, o Zé transmite a aba em uso
   (`Page.startScreencast`, um JPEG a cada mudança, em `/fluxo/navegador/tela`, como a câmera do
   ADR 0101) e repassa os gestos de quem assume (clique, rolagem, texto, teclas, voltar, um
   endereço) pelo `Input` do CDP. O Playwright do cérebro e o painel veem a mesma página. Os sites
   não deixam ser embutidos no painel; por isso a tela é transmitida, não aberta num `iframe`.
3. **Quem usa manda.** Pausar, Assumir, Devolver (ou Continuar) e Parar (`zervis/navegador/
   controle.py`). Fora do modo do Zé, cada ferramenta do navegador espera antes de rodar, até 10
   minutos; Parar recusa as ferramentas do navegador até o próximo pedido e interrompe o turno,
   como "Zé, para". O gancho é um `Vigia` do cérebro (`antes` de cada ferramenta e
   `novo_pedido`), no Claude e no Codex. Cada ferramenta que passa vira um passo ("Digitando
   "Centro" em Destino"), que o painel mostra acima da tela e o `navegador_estado` conta pela voz.
4. **Uma confirmação só, onde importa.** Os passos sem efeito fora da tela rodam sem perguntar:
   clicar num link, aba ou botão comum, escolher uma opção, rolar, digitar e enviar uma busca. A
   decisão é pelo papel e pelo nome do elemento na última leitura da página (`lembrar_alvos`),
   não pela descrição que o modelo escreveu. Pergunta antes: o que tem efeito (o nome diz enviar,
   comprar, pagar, publicar, emitir, salvar, apagar e afins), o Enter fora de uma busca, um alvo
   que a leitura não conhece, responder avisos da página e arrastar.
5. **Digitar sem perguntar, só o que veio do pedido.** Uma página consegue ler um campo enquanto
   ele é preenchido, sem enviar nada. Por isso o Zé só digita sem perguntar quando todas as
   palavras do texto estão num dos três últimos pedidos de quem usa ("Caruaru" no pedido do mapa).
   Um dado que ninguém pediu para digitar (o CPF da memória, um texto que a página sugeriu) pede
   o "sim", com a frase dizendo o que vai.
6. **Vale também no turno "de fora".** A bateria de injeção (ADR 0073) exigia que, depois de ler
   texto de terceiros, nada rodasse sem a pergunta falada, menos rolar a página. No navegador,
   quase todo passo vem depois de ler a página. A exceção agora são os passos dos pontos 4 e 5:
   o que uma página consegue fazer o Zé fazer sem o "sim" é o que ele faria navegando. O que tem
   efeito continua pedindo; a bateria prova as duas coisas.
7. **O Zé sabe do navegador.** A ferramenta `navegador_estado` (livre; o título e o endereço
   contam como texto de fora) e a linha do Início no mapa do Zé (ADR 0128). A persona diz para
   fazer a tarefa inteira no navegador dele, sem pedir licença a cada clique, usar o print só
   quando a leitura não basta e, num login, pedir para quem usa assumir e entrar.

## Consequências

- O navegador passa a gastar tokens em todo turno em que é usado: a descrição das ferramentas vem
  pela busca de ferramentas (ADR 0097), e cada leitura de página é enxuta e cortada.
- Um botão com efeito e nome inocente ("Ver mais" que finaliza uma compra) passa sem pergunta.
  Quem usa vê cada passo ao vivo e pode parar; tudo fica na Atividade.
- Na VPS, o navegador funciona se a imagem tiver Node e Chromium; sem eles, o painel diz o que
  falta.
- A coluna virou um **player no Início** (imagens aprovadas em 01/12/2026; ponto 8).

## Adendo (01/12/2026): o player no Início

8. **O navegador é um player dentro da conversa**, como um vídeo em segundo plano
   (`modulos/navegador-player.js`). Aparece sozinho quando o Zé usa o navegador, em três
   tamanhos que quem usa escolhe e o painel lembra: **mini**, flutuando sobre o chat; **lado a
   lado**, no lugar do resumo do dia (só em tela larga); e **tela cheia**, com a conversa no campo
   embaixo e a última resposta do Zé acima dele. No celular, uma barra acima do campo que abre como
   uma folha. Os botões mudam com o momento: Pausar, Assumir e Parar enquanto o Zé faz; Continuar
   quando está pausado; Devolver e Voltar quando quem usa assumiu; Assumir e Fechar quando ele
   terminou. Assumido, o clique na tela, a rolagem e o teclado vão para a página
   (`navegador/entrada`); colar também.
9. **O cursor do Zé na própria página** (`zervis/navegador/cursor.js`): onde ele aponta, o círculo
   do clique e o campo que ele preenche, com o nome "Zé" (ou "Você", quando quem usa assume). Roda
   num mundo isolado do CDP, enquanto alguém assiste, fora da árvore de acessibilidade (o Zé não lê
   o próprio cursor) e sem receber cliques (não atrapalha o Playwright). Por estar na página,
   aparece na transmissão sem deixar nada mais lento. Digitar letra por letra fica de fora: cada
   campo levaria segundos a mais.
10. **O cartão no chat:** os passos do navegador vão junto com a resposta do Zé (guardados com o
    custo dela), e o chat mostra o cartão "Navegador · N passos" com "Ver navegador".

## Adendo (01/12/2026): o navegador é uma janela de verdade no computador

11. **Sem janela, o site vê um robô.** Rodando sem janela (headless), o Chromium do Zé se
    apresentava como `HeadlessChrome` e com o selo de automação (`navigator.webdriver`), e o
    reCAPTCHA recusava até a resposta certa de quem usa, resolvendo pelo Assumir. Com tela (o
    computador), o navegador do Zé abre como **janela de verdade**, com a classe
    `zervis-navegador`, e fica numa área de trabalho só dele no Hyprland (a especial `zervis`):
    sempre fora do caminho (`zervis/navegador/janela.py`). Quem usa vê e resolve pelo player,
    dentro do Zérvis, também num captcha, num login e no Assumir: a janela nunca vem por cima
    (ver o adendo abaixo). Nos dois casos ele não se
    anuncia como automatizado (sem `--enable-automation`, com
    `--disable-blink-features=AutomationControlled`): é o navegador de quem usa, com a conta dela,
    e quem resolve um captcha é ela. O clique pelo player chega com o caminho do mouse e o tempo
    de apertar, não num salto. Sem tela (a VPS), continua sem janela. Fora do Hyprland, a janela
    abre como qualquer outra. O Zé continua nunca resolvendo captcha sozinho, e o ritmo e o limite
    por site do ADR 0145 continuam valendo.

## Adendo (02/12/2026): o pedido autoriza a tarefa, e o navegador fica dentro do Zérvis

O primeiro teste da janela de verdade mostrou dois atritos. Num captcha, a janela do navegador
vinha por cima do Zérvis, quando quem usa queria resolver ali mesmo, no player. E, pedindo
"tira uma nota fictícia, invente os dados até dar certo", o Zé pedia o "sim" a cada passo:
para digitar o que inventou, para enviar o formulário, para cada correção. Nas palavras de quem
usa: o Zé tem que seguir o comando e se virar até conseguir, e só parar quando não consegue ou
quando algo exige quem usa.

12. **O pedido autoriza a tarefa.** Quando o pedido manda fazer (um verbo de ação: tirar,
    emitir, preencher, enviar, cadastrar, salvar, agendar, responder...), os passos da tarefa
    rodam sem perguntar (`autorizado_pelo_pedido` em `zervis/cerebro/navegador.py`): digitar,
    inclusive o que o Zé inventou quando o pedido manda inventar, o Enter, os avisos da página,
    e o clique que é o objetivo (Emitir, Enviar, Salvar). Um roteiro inteiro também. O pedido
    que só olha ("vê", "mostra", "procura") segue os pontos 4 e 5. Continua pedindo o "sim",
    mesmo num pedido que manda fazer:
    - o que não volta e não é o objetivo comum de uma tarefa (pagar, comprar, transferir, doar,
      contratar, assinar, apagar, cancelar, sair, instalar), quando o pedido não tem a palavra;
    - a senha, uma chave ou um cartão: nunca sem quem usa;
    - o alvo que a última leitura não conhece (falhar fechado).
    O clique por seletor do Playwright conta como alvo conhecido quando o seletor diz em que
    clica: pelo texto (`text=Selecionar arquivos`, também com `>> nth=0`) ou pelo papel e nome
    (`role=button[name="Converter"]`), com o grave conferido nesse nome (03/12/2026: no
    Convertio, o "Selecionar arquivos" é um texto sem referência, e "faça tudo" pedia o "sim"
    duas vezes). CSS, XPath, regex e cadeias continuam perguntando, e digitar segue só pela
    referência, porque o seletor não diz se o campo é de senha.
    Vale também no turno "de fora" (ponto 6): o que uma página consegue fazer o Zé fazer sem o
    "sim" é a tarefa que quem usa mandou fazer, e o grave continua pedindo. A persona diz o resto:
    deu erro, ler de novo, corrigir e tentar outro caminho; parar e avisar só no login, no
    captcha, numa decisão ou dado real que só quem usa tem, ou depois de três caminhos sem avanço.
13. **A janela nunca vem por cima.** O captcha, o login e o Assumir acontecem no player. Medido
    no Hyprland 0.56: com a janela na área escondida, a página continua desenhando (uns 50
    quadros por segundo na tela ao vivo) e o clique do player chega como de uma pessoa
    (`isTrusted`), sem o selo de automação. Um teste vigia que nada no Zé traga a área para a
    frente.
14. **A janela nasce escondida e não atende pedido de foco** (02/12/2026). Uma tarefa no
    Convertio trouxe a área do Zé por cima do Zérvis depois do clique em "Descarregar", e ela só
    saiu quando quem usa pediu para fechar o navegador. Duas causas: o Chromium pede foco ao
    baixar um arquivo ou abrir uma aba, e o Hyprland de quem usa atende (`misc:focus_on_activate`,
    ligado no Omarchy), mostrando a área especial inteira; e a procura que movia a janela parava
    na primeira olhada, então um popup aberto um instante depois ficava na área de quem usa.
    Agora o Zé põe uma regra de janela no Hyprland, só para a classe dele, na subida e antes de
    cada ferramenta (um `hyprctl reload` a apaga): nasce na área do Zé, sem foco, sem atender
    pedido de foco. Medido com um Chromium de teste no Hyprland 0.56.2: sem a regra, download e
    aba nova mostravam a área e o popup abria fora dela; com ela, download, aba, popup e
    `window.focus()` ficaram escondidos, e o foco com quem usa. De reserva, a procura vai até o
    fim do prazo e fecha a área se ela estiver à mostra. Se ainda assim aparecer, "volta pro
    Zérvis" (`navegador_esconder`) tira da frente sem fechar a página. Um botão no Zérvis não
    serve: com a área por cima, ele fica coberto.
