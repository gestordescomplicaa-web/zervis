# 0148 — Apps pelo Composio, com a chave de quem usa

- Data: 03/12/2026
- Status: **Aceito** (pedido de quem usa, 03/12/2026, depois do estudo dos "Apps" do OpenMausBot;
  o desenho da página foi aprovado em imagens antes de montar).

## Contexto

Os conectores MCP (ADR 0037 e 0076) ligam o Zé a qualquer sistema, mas cada um pede um servidor,
um endereço e, muitas vezes, um app cadastrado no fornecedor. Para os serviços do dia a dia
(Gmail, Notion, Google Calendar, WhatsApp, CRMs), o difícil é o login: cada fornecedor exige um
app aprovado (o do Google leva semanas), e isso trava quem instala o Zé do zero.

O OpenMausBot resolve com o Composio: um catálogo de mais de 2 mil serviços em que o login já foi
aprovado pelo próprio Composio. Lendo o código aberto dele (`docs/composio.md` e o broker em
`cloudflare/composio-broker`), há dois modos: um broker (um servidor do OpenMaus com uma chave só,
pago por eles, para todos) e a chave de projeto de cada pessoa.

## Decisão

1. **A chave de projeto de quem usa, sem broker.** Quem usa cria a conta no Composio (o plano
   grátis tem 100 mil chamadas por mês) e cola a chave (`ak_…`) na página Apps. Um broker seria
   custo e responsabilidade de quem mantém o Zé pelos acessos de todos, e um serviço de alguém
   fixo no código. A chave fica em `~/.config/zervis/chaves/composio.key` (0600); a chave pessoal
   (`uak_…`) é recusada com a explicação.
2. **Um usuário e uma sessão por instalação.** Cada Zé é um usuário (`zervis_…`) no projeto da
   pessoa, com uma sessão do Tool Router (API v3.1) que guarda as contas e executa as ferramentas.
   Em `~/.config/zervis/apps.json` ficam só o usuário, a sessão e as permissões; o acesso às contas
   (os tokens) fica no Composio, na conta da pessoa. Tirar a chave guarda o usuário, para a mesma
   chave voltar com as mesmas contas. A sessão perdida no Composio é refeita uma vez.
3. **Várias contas por app, com nome.** O login pede um nome (pessoal, trabalho); a sessão exige
   escolher a conta quando há mais de uma. Reconectar uma conta vencida apaga a velha e pede o
   login com o mesmo nome. Desconectar revoga no fornecedor e só vale para contas deste Zé.
4. **Permissões por app, em dois grupos.** Ler (buscar, listar, abrir) e Agir (criar, enviar,
   apagar), cada um Livre, Pede aprovação ou Bloqueada; padrão Ler livre e Agir pede aprovação, e
   cada ferramenta pode ter a sua. O grupo vem das marcas do Composio (`readOnlyHint`,
   `createHint`, `updateHint`...) e, sem elas, do verbo do nome; na dúvida, é Agir.
5. **O Zé usa os apps por ferramentas próprias, não pelo MCP do Composio.** `apps_listar` e
   `app_ferramentas` só leem; `app_executar` passa pelos ganchos da aprovação (`zervis/apps.py`):
   bloqueada é recusada antes da pergunta, livre roda sem pergunta, o resto pede o sim falado com
   o app, a conta e a ação na frase. O MCP do Tool Router traria um executor genérico (e uma
   bancada que roda código no Composio) em que a permissão por app não teria como ser conferida.
   A execução confere a permissão de novo com as marcas reais: se o verbo enganou o gancho, recusa,
   e a próxima chamada já pergunta.
6. **O que um app devolve é de fora.** Depois de ler um e-mail ou uma página, o turno é "de fora"
   (Frente 2): nele, só ler continua sem pergunta; agir pede o sim mesmo que esteja livre.
7. **Conectar é no painel.** A página Apps abre uma folha ao lado: o nome da conta, as permissões
   e "Continuar no serviço", que abre o login (no PC, no navegador de quem usa, pelo Zé). A folha
   acompanha a conta até ficar conectada. O catálogo vem do Composio e fica guardado por um dia;
   os logos, guardados pelo Zé e servidos pelo painel com uma regra que não deixa nada rodar (o
   painel não busca imagem de fora).

## Consequências

- Essência, item 3: os acessos às contas ficam num terceiro (o Composio), na conta de quem usa, e
  só depois do pedido explícito dela (colar a chave e fazer o login de cada app).
- O que o Zé executa num app fica na Atividade, como toda ferramenta.
- O uso sai do plano Composio de quem usa; o Zé não mostra custo na tela.
- Fica para depois: os apps nas sessões de código (pela ponte dos conectores, ADR 0076, com a
  aprovação na sessão), conectar pela voz e os gatilhos de app (um e-mail novo dispara uma
  automação), que no Composio pedem um endereço público.
