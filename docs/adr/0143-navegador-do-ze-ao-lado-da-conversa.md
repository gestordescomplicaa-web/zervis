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
- A coluna do navegador no Início (a tela, o passo atual, os botões e o Ampliar; no celular,
  acima do chat) é o próximo PR, depois das imagens aprovadas.
