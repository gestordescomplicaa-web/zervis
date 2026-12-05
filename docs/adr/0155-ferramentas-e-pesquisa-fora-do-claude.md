# 0155 — Ferramentas e pesquisa fora do Claude: o que o Antigravity já faz, e o que faltava

- Data: 05/12/2026
- Status: **Aceito**
- Continua o [ADR 0154](0154-paridade-dos-cerebros.md) (a paridade dos cérebros), itens 5 e 6.

## Contexto

A revisão da paridade apontou duas diferenças: o Claude carrega só as ferramentas essenciais e
acha o resto pela busca do Claude Code (`carga.py`), enquanto o Codex e o Antigravity "recebiam
todas de uma vez"; e a pesquisa na internet nativa é diferente em cada cérebro.

Para o Antigravity, isso foi medido em 05/12/2026 com o agy 1.5.25 e 100 ferramentas do tamanho
das do Zé, comparando todas na lista com as 16 essenciais e uma busca servida pelo Zé
(`ferramentas_buscar` e `ferramenta_usar`):

| | Conversa simples | Pedido com ferramenta fora das essenciais |
|---|---|---|
| Gemini, todas | 4,4 s, 14 mil tokens | 13,2 s, 45 mil, ferramenta certa |
| Gemini, busca | 3,1 s, 13 mil | 49,4 s, 123 mil |
| Claude, todas | 2,0 s, 22 mil | 6,2 s, 67 mil, ferramenta certa |
| Claude, busca | 2,2 s, 20 mil | 10,2 s, 105 mil, ferramenta errada |

O agy já carrega as ferramentas sob demanda: o modelo vê a lista e lê a descrição completa só da
que vai usar (o arquivo de cada uma em `~/.gemini/antigravity-cli/mcp/`). A busca por cima só
acrescentou idas e voltas e, uma vez, a escolha errada.

Na pesquisa: o Claude tem o `WebSearch` e o `WebFetch`, que marcam o turno de fora (ADR 0073,
`EMBUTIDAS_DE_FORA`); o Codex não tem pesquisa nativa no cérebro; o Antigravity tem a dele, que
roda sem pedir permissão. A instrução do cérebro proíbe as ferramentas próprias do agy, e o
modelo obedece (provado em 05/12/2026: ele recusou pesquisar sem a ferramenta do Zé). Os três
pesquisam pela `internet_pesquisar` do Zé, que marca o turno de fora.

## Decisão

1. **O Antigravity continua recebendo a lista inteira**: o agy faz a busca sob demanda melhor que
   uma busca por cima. Não há busca de ferramentas do Zé fora do Claude Code.
2. **O Codex fica como está até ser medido**: ele recebe as ferramentas como `dynamicTools`; uma
   busca do mesmo jeito do Antigravity se mostrou pior, e outra só entra com medição que prove o
   ganho.
3. **A pesquisa nativa do Antigravity, se usada, segue a regra do Claude**: o cérebro vê a busca e
   a leitura de página pelo evento da ACP (`tool_call` dos tipos `search` e `fetch`), conta como
   `WebSearch` e `WebFetch` e põe o turno como de fora. É uma segunda proteção: a primeira é a
   instrução, que o modelo seguiu.

## Consequências

- A lentidão do Antigravity com o Gemini 4 Neon High é do modelo: o mesmo pedido com o Neon Low
  ou o Claude Sonnet pela cota do Google sai em poucos segundos.
- Se o modelo desobedecer e pesquisar sozinho, uma ferramenta que muda algo depois disso pede a
  aprovação falada, como no cérebro do Claude.
