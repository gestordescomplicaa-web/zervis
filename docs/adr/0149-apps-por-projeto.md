# 0149 — Apps por projeto: as contas do cliente nas sessões de código dele

- Data: 03/12/2026
- Status: **Aceito** (pedido de quem usa, 03/12/2026: o Zé é assistente pessoal e harness para
  tocar projetos de empresas; o desenho foi aprovado em imagens antes de montar). Estende o
  [ADR 0148](0148-apps-pelo-composio.md).

## Contexto

O ADR 0148 trouxe os Apps (Gmail, Notion e mais de 2 mil serviços pelo Composio) para a conversa
com o Zé, com as contas de quem usa. Nas sessões de código, onde o Zé toca o projeto de uma
empresa, as contas que importam são as do cliente: a planilha, o CRM, o Notion daquele cliente.
Levar as contas pessoais às sessões seria errado duas vezes: o agente de um cliente veria o
e-mail de quem usa, e não veria as contas do cliente.

## Decisão

1. **Escopos.** O Pessoal (as contas de quem usa, na conversa) e um por projeto, a pasta das
   sessões dele ou a de uma empresa cadastrada. Cada projeto é outro usuário (`zervis_…`) no
   mesmo projeto Composio, com a própria sessão do Tool Router, as próprias contas e as próprias
   permissões, em `apps.json` (`projetos[pasta]`). Um projeto não vê as contas de outro nem as
   pessoais; a mesma chave serve a todos, sem custo novo. A sessão de um projeto nasce no primeiro
   uso; trocar a chave as refaz.
2. **Na página Apps, um seletor:** Pessoal ou um projeto. O que se conecta, desconecta ou ajusta
   vale para o escolhido; o projeto vazio diz o que fazer. O painel só aceita projetos conhecidos
   (as pastas das sessões e das empresas).
3. **Nas sessões, pela ponte dos conectores (ADR 0076).** Com o Composio configurado, toda sessão
   de projeto ganha um servidor `apps`, servido pelo próprio Zé na rota da ponte, com a chave da
   sessão: o agente não leva segredo nenhum. Ele vem mesmo antes da primeira conta, porque o
   agente só lê os servidores ao abrir e as ferramentas leem as contas na hora (03/12/2026: o
   primeiro app de um projeto só chegava a uma sessão aberta depois de reabri-la); sem conta, a
   lista vem vazia, com onde conectar. As mesmas ferramentas da conversa, sem a escolha do escopo: a sessão só
   alcança o projeto dela (a pasta vem dos conectores do projeto, `Externos.projeto`).
4. **A permissão do app decide antes da pessoa.** Listar e ver ferramentas vão livres ao agente;
   executar passa pelo gancho de permissão da sessão (ADR 0039), que agora consulta uma regra
   antes de perguntar (`Permissoes.politica`): livre aprova, bloqueada nega com o motivo, o resto
   pergunta a quem usa (painel, voz), com a frase do Zé ("usar o HubSpot, conta vendas: update
   deal"), não o nome da ferramenta. A execução confere a permissão de novo na ponte.
5. **A sessão mostra os apps do projeto** no quadro Conectores, só para ver; quem gerencia é a
   página Apps.

## Consequências

- O app conectado a um projeto vale na próxima vez que o terminal da sessão abre (como um
  conector novo).
- Como nos conectores (ADR 0076), um agente que chamasse a ponte direto, com a chave da sessão,
  pularia a pergunta de "pede aprovação"; bloqueada é recusada na própria execução.
- A conversa com o Zé continua só com o Pessoal; o `apps_listar` conta quais projetos têm apps.
- Fica para depois: conectar pela voz e os gatilhos de app.
