# Zérvis (o Zé)

Antes de codar, leia `README.md` e `docs/roteiro.md` (para onde o projeto vai, em ordem).
Regras de engenharia: `docs/06-qualidade.md` (obrigatórias). Decisões: `docs/adr/`.
O que o Zé é e não deixa de ser: `docs/essencia.md` (nenhuma mudança pode contrariá-la).

- O Zé é para qualquer pessoa instalar do zero: nada de nome, fuso, caminho ou serviço de
  alguém fixo no código. O que é de quem usa vem da configuração (`zervis/lugares.py`,
  `zervis/usuario.py`, `zervis/fuso.py`). `tests/test_usuario.py` vigia isso.
- Dados do usuário nunca no repositório: ficam nas pastas XDG `zervis`.
- Licença AGPL-3.0-or-later (ADR 0013): código GPL-3/AGPL-3 (Piper, Barehands) pode ser
  combinado; todo código de terceiros entra com aviso de autoria em `THIRD_PARTY.md`.
- `make check` passa antes de todo commit.
- O Zé conhece todas as suas partes (ADR 0128): página nova no painel entra em `zervis/nucleo/mapa.py`
  com uma ferramenta que o Zé use para ler o estado dela, no mesmo PR. `tests/test_mapa.py` vigia.

## Maturidade e comunicação clara (regra do projeto)

O Zérvis é um produto, não um protótipo. Vale para a interface e para quem desenvolve:

- **Interface com linguagem de produto.** Títulos pelo que a função é ("Reconhecimento de
  fala"), não por frases. Estado em uma ou duas palavras ("Configurado", "Não configurado").
  Descrição de uma linha: o que é e para que serve. Ações com verbo claro ("Salvar",
  "Testar conexão", "Obter chave de API").
- **Sem tom coloquial ou personificado na tela** ("o Zé não ouve", "até lá"), sem custo,
  detalhe técnico ou justificativa no texto da interface; isso vai para a documentação.
- **Mensagens de resultado curtas e factuais** ("Chave válida.", "Chave inválida.",
  "Sem conexão com o Deepgram.").
- **Referência de qualidade:** os painéis de configuração de produtos maduros (Stripe, Vercel,
  Linear): consistentes, objetivos, sem enfeite.
- **Comunicação com o usuário:** direta e curta. O que foi feito, o que falta, e no máximo uma
  pergunta com a recomendação. Sem listas de opções longas nem explicações que ninguém pediu.
- Pedidos que começam com `[Zé · modo manutenção · pedido <id>]` vêm do usuário por voz,
  pelo próprio Zé: respeite a zona protegida escrita no pedido e, ao terminar, grave no arquivo
  indicado um resumo falado de um parágrafo, sem símbolos, caminhos nem códigos.

## Como trabalhar neste repositório (todo agente: Claude Code, Codex, Antigravity)

Este arquivo é a fonte única das regras; o `CLAUDE.md` só o importa. Vale para qualquer modelo.

- **Responda em português do Brasil**, inclusive status curto de PR e CI.
- **Trabalhe num `git worktree`** criado a partir da `master`. Não troque de branch na pasta de
  onde o Zé roda como serviço: ele lê o código dali, e a troca muda ou derruba o Zé em uso.
- **Um PR por assunto, sempre a partir da `master`**, nunca empilhado em outro branch. Não mescle:
  quem mescla é o usuário. Com mais de um PR aberto, diga a ordem de mesclar.
- **`zervis avaliar` gasta a cota dos modelos:** só rode quando o usuário pedir.
- **Mudança no núcleo** (threads, banco, processos, laço de 1 Hz, voz, sessões) pede, além dos
  testes de sempre, o teste do caso que costuma escapar: a thread que termina, o processo que
  reinicia, a chamada que cai. Em mudança de desempenho, rode o Zé alguns minutos e confira
  arquivos abertos, memória e threads (`/proc/<pid>/fd`, `ps -o rss,nlwp`) antes do PR. Lição de
  05/12/2026 (#314): a conexão por thread do banco passou na CI e vazava ~9 mil arquivos abertos
  por hora, porque o painel atende cada pedido numa thread nova.
- **Número no README ou num ADR só com a medição descrita**: como, onde e em que condição.
- **Configuração de quem usa** (`~/.claude`, `~/.codex`, `~/.gemini`, os plugins e os ganchos):
  faça uma cópia antes de mexer e restaure no fim; nunca apague. O plugin `zervis` do agy e o
  grupo `zervis` do `hooks.json` são do Zé que está rodando.
- **Antes de afirmar que algo funciona, prove**: o teste que falha sem a mudança, ou a medição
  com o programa de verdade. Diga o que não deu para provar.
