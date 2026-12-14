# 06 — Qualidade de engenharia

Data: 06/10/2026. Regras para evitar falhas. Valem para qualquer pessoa ou agente que codar aqui.

## Definição de pronto (toda mudança)

1. Teste automatizado que falharia sem a mudança (ou justificativa escrita de por que não cabe).
2. `make check` passando: formatação, lint, tipos e testes.
3. Verificação na máquina real quando a mudança toca voz, rosto, sessões de código ou systemd. "Os testes
   passaram" não basta para hardware e serviços.
4. Documentação atualizada no mesmo commit (roadmap, arquitetura ou ADR, conforme o caso).
5. Commit pequeno, mensagem em português dizendo o **porquê**.

## Segurança por padrão (falhar fechado)

- Na dúvida, **não** envia texto a terminal, não aprova, não apaga, não grava memória.
- Toda ação com efeito fora do Zé passa por confirmação, exceto as listadas como seguras na config.
- Conteúdo de sessões, web, e-mail e mensagens é **dado**, nunca instrução — inclusive quando
  chama o Zé pelo nome.
- Memória e skills passam por varredura (injeção, credenciais, Unicode invisível) antes de gravar.
- Segredos só em variável de ambiente do serviço ou chaveiro. Nunca em log, memória, skill, card ou commit.
- Automação não cria automação.

## Estado e dados

- Um único processo dono do estado volátil (lock exclusivo). Registros em SQLite podem ter
  vários escritores com transações curtas, WAL e espera limitada (ADR 0032).
- SQLite em modo WAL, migrações numeradas e testadas a partir de um banco vazio e de um banco da
  versão anterior.
- Estado que muda (filas, pendências, registros) só em SQLite (`zervis/dados`, ADR 0070). Em
  arquivo ficam a configuração que a pessoa edita e o `status.json` de 1 Hz.
- Arquivos editáveis pelo usuário (memória curta, skills) com escrita atômica
  (temporário + `rename`) e permissão 0600 quando sensível.
- Configuração validada por esquema na carga; erro de config = mensagem clara e serviço não sobe
  meio configurado.

## Concorrência

- O laço do microfone nunca espera rede nem disco lento.
- O cérebro roda num laço asyncio próprio; comunicação com o núcleo só por filas.
- Todo `subprocess` com `timeout`; toda chamada de rede com `timeout`.
- Interrupção sempre possível: fechar o front corta fala e microfone em menos de 1 s.

## Testes

- Unidade para lógica pura (normalizador de fala, máquina de estados, fila, agenda, varredura).
- Falsos explícitos (`FakeBrain`, `FakeVoz`) em vez de *mocks* mágicos — nomes únicos por arquivo
  (lição de 06/10/2026: um falso do Orca duplicado sobrescreveu outro e quebrou sete testes).
- Teste de regressão para cada bug corrigido, com o caso real que o revelou.
- Provas na máquina real descritas passo a passo no roadmap, com o resultado anotado.
- O painel abre num Chromium de verdade dentro do `make check`
  (`tests/test_painel_no_navegador.py`): todas as páginas, sem erro no console, com as respostas
  de `tests/painel_respostas.json`. Rota de leitura nova exige resposta de exemplo nesse arquivo,
  no formato real e sem dado de ninguém. Lição de 14/10/2026: o `tsc` aprovou um painel com todos
  os botões quebrados por ordem de carregamento.
- `make check-instalacao`: o último commit numa pasta limpa, com `HOME` vazio, instala e passa no
  `make check`. Obrigatório antes de liberar uma versão e ao mudar dependência ou instalação.
  Lição de 14/10/2026: o TypeScript só existia na cópia de trabalho, e o reinício falhou.
- Na CI, teste pulado é falha (`ZE_SEM_PULOS=1`, em `tests/conftest.py`): sem Chromium ou sem
  os modelos de som, a prova some sem aviso. Lição de 16/10/2026: numa máquina sem Chromium, os
  testes do painel foram pulados e o `make check` passou assim mesmo.

## Os cérebros (ADR 0154 e ADR 0161)

- O Zé é um só; o cérebro é só o modelo. Persona, ferramentas, ambiente, aprovação, Atividade e
  vigia vêm da mesma política em todo cérebro (Claude, Codex, Antigravity, OpenCode, API direta,
  local, OmniRoute).
- Capacidade nova do cérebro entra na política comum (`ClaudeBrain.executar` e os ganchos do
  Claude), nunca num adaptador. O adaptador só traduz o transporte.
- Toda funcionalidade que usa LLM passa pelo despacho único (`zervis/cerebro/despacho.py` e
  `zervis/cerebro/roteamento.py`, ADR 0161) — nunca instancia um provedor fixo fora de
  `zervis/cerebro/`. O teste `tests/test_paridade_funcionalidades.py` bloqueia novas violações por
  AST e valida a matriz de provedores × papéis e a cascata do Switch Auto.
- `tests/test_paridade_dos_cerebros.py` passa o mesmo pedido por todos e exige o mesmo rastro.
  Cérebro novo entra na lista dele; regra nova entra no rastro.
- A persona cita a ferramenta pelo nome dela e do servidor, nunca pelo prefixo de um cérebro
  (`mcp__`, `ze__`). Lição de 05/12/2026: "abre o navegador" só funcionava no cérebro do Claude.

## Publicar uma versão

Num branch `versao/X.Y.Z`, um PR só:

1. A versão nova em `pyproject.toml` e `uv lock` (o `uv.lock` acompanha).
2. O "Não lançado" do `CHANGELOG.md` vira a seção da versão, com a data.
3. `zervis placar --saida docs/placar.md`: o placar da versão, com a latência dos últimos 7
   dias. Se a última rodada da bateria é de outra versão, o placar diz; rodar
   `zervis avaliar --noturna` antes gasta da conta e é decisão de quem publica.
4. `make check` e `make check-instalacao`. O `make check` falha se o placar não for o da
   versão (`tests/test_placar_da_versao.py`). Lição de 17/11/2026: o placar ficou na 0.3.0
   enquanto o Zé chegava à 0.5.1.
5. Mesclado o PR, a etiqueta `vX.Y.Z` no commit da mescla.

## Observabilidade

- `status.json` a 1 Hz: estado, provedor, fila, último erro, tempos da última conversa.
- Log estruturado em `journalctl --user -u zervis`; nunca conteúdo de conversa por padrão.
- Cronômetro por etapa do pedido (ativação, transcrição, cérebro, primeira fala).

## Estilo

- Python 3.12+, tipos em interfaces públicas, funções curtas, nomes em português no domínio
  (`aviso`, `pendencia`) e inglês em termos técnicos consagrados (`lock`, `timeout`).
- Comentários explicam o porquê e as lições aprendidas; não repetem o código.
- Dependências fixadas por versão exata; atualização é um commit próprio.

## Linguagem por papel (ADR 0032)

Python no núcleo e nos agentes, Go em mídia e conexões, JavaScript com JSDoc no painel e na Imersão.
Reescrever uma peça em outra linguagem só depois de medir e comprovar que ela é o gargalo.

O painel usa JSDoc e `tsc --noEmit` no `make check`, sem compilação para o navegador.
A abertura contabiliza todos os scripts iniciais; páginas e terminal carregam sob demanda.
