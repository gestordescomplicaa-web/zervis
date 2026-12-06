# 0157 — Rede própria na sessão protegida: a internet sim, a máquina não

- Data: 05/12/2026
- Status: **Aceito** (provado nesta máquina com o Zé rodando, o Claude Code e o Codex de verdade
  dentro do isolamento; testes em `tests/test_rede_da_sessao.py`).
- Corrige o item 3 do [ADR 0074](0074-sessoes-protegidas.md) ("a rede continua").

## Contexto

A sessão protegida (ADR 0074) escondia os arquivos e os processos da máquina, mas usava a rede
dela. Pelo `127.0.0.1`, o agente alcançava tudo o que fica aberto só para o próprio computador.
Em 05/12/2026, de dentro do bubblewrap, com as mesmas opções do isolamento:

1. `GET /` no painel devolveu a página com o token (`<meta name="ze-token">`);
2. com esse token, uma rota da API passou da conferência (`{"erro": "não existe"}` em vez de
   `{"erro": "token"}`).

O painel trata o pedido local como "o próprio PC" (`_local()` só confere o `Host`), e o PC pode
todos os ajustes, inclusive os de acesso: o oposto do item 5 da [essência](../essencia.md). Um
texto com uma ordem escondida num repositório bastava para o agente sair do isolamento pelo
painel. Pela mesma rede ficavam ao alcance a Imersão, o navegador do Zé pelo CDP, o modelo local,
o roteador e o resto da rede de casa.

## Decisão

1. **O isolamento tem rede própria** (`bwrap --unshare-net`): só o `127.0.0.1` de dentro, onde o
   agente sobe e testa o que quiser. Sem a rede própria, não há sessão protegida
   (`isolamento.disponivel()` testa as duas coisas).
2. **Três caminhos para fora**, cada um um socket Unix numa pasta privada (0700) do
   `XDG_RUNTIME_DIR`, servidos por um processo do lado de fora (`zervis/oficina/rede.py`), pai do
   bubblewrap e com a vida da sessão:
   - **saída:** um proxy HTTP que só conecta a endereço público, em qualquer porta, resolvendo o
     nome uma vez e conectando ao IP conferido (o critério da trava das capturas, ADR 0058).
     O agente o recebe em `HTTPS_PROXY`/`HTTP_PROXY`, com o `127.0.0.1` fora (`NO_PROXY`).
   - **Zé:** só as rotas da sessão no painel (`/sessoes/permissao` e `/sessoes/conectores/`),
     com `Connection: close` (um pedido por conexão: nenhum segundo pedido escondido atrás do
     primeiro). O resto responde 403 sem chegar ao Zé.
   - **memória:** o ai-memory inteiro, como antes: a memória longa é comum às sessões (ADR 0016).
3. **Dentro, um repasse sem lógica** (`zervis/oficina/rede_dentro.py`, só a biblioteca padrão,
   montado sozinho e só para leitura): abre as mesmas portas no `127.0.0.1` de dentro (a do
   painel, a do ai-memory e a 3128 do proxy) e liga cada conexão ao socket de fora. Depois vira o
   agente (`exec`). O repasse fica num processo sem terminal e acaba junto com o isolamento. Os
   endereços que o agente já recebe (o gancho, os conectores) não mudam.
4. **A conferência das tarefas** (ADR 0150) roda com a mesma rede própria e só a saída.
5. **O fim da sessão não muda:** o terminal encerra pelo grupo (`SIGTERM`), o processo de fora
   repassa e sai com o mesmo código ou sinal do bubblewrap, e apaga a pasta dos sockets. Se ele
   morrer, o isolamento morre junto (`--die-with-parent`).

## Como foi provado (05/12/2026, nesta máquina)

Com o Zé rodando da `master` (painel na 8796, Imersão na 8794), de dentro do isolamento novo,
por `curl`: a página do painel e a API, 403; o gancho sem chave, `{"erro": "chave"}` do próprio
painel (a rota chega); a Imersão direto, sem conexão; `https://` e `http://` da internet pela
trava, 200; o roteador (`192.168.0.1`) e o painel pela trava, 403; a internet sem a trava, sem
conexão. O código de saída do comando (7) voltou igual e a pasta dos sockets sumiu.

O `claude -p` desta máquina respondeu de dentro, com um gancho HTTP e um conector MCP por HTTP
apontados para um painel falso: os dois chegaram a ele pelo caminho do Zé, sem passar pela trava.
O `codex exec --ephemeral` também respondeu. Sem `--ephemeral`, o Codex falha ao gravar o estado
da conversa ("File exists"), igual na `master` sem esta mudança: é outro problema.

## Consequências

- O que não usa proxy fica sem internet dentro da sessão protegida (falha fechada): UDP, QUIC,
  DNS direto, um programa que ignora `HTTPS_PROXY`. O Claude Code, o Codex, o `curl`, o `git`
  por HTTPS, o `npm`, o `pip` e o `uv` usam; o `fetch` do Node usa com `NODE_USE_ENV_PROXY=1`,
  que o repasse define.
- Um proxy da empresa no ambiente de quem usa é trocado pela trava: a sessão protegida sai
  direto para a internet.
- Serviços da máquina (um banco local, um servidor de desenvolvimento de fora) não são alcançados
  de dentro. O que o agente sobe dentro da sessão, sim.
- A sessão sem proteção continua com a rede da máquina, como antes.
- Um processo Python a mais por sessão protegida (o lado de fora), com a vida dela.
