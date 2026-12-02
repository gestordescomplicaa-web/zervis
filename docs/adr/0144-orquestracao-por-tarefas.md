# 0144 — A orquestração por tarefas: o Zé coordena, não só dispara

- Data: 01/12/2026
- Status: **Aceito** (pedido de quem usa, 01/12/2026; implementação pelas etapas do
  [plano da orquestração](../plano-orquestracao.md)). Estendido pelo
  [ADR 0146](0146-ciclo-agentic.md): conferência, vigia, papéis, aprendizado e níveis.
- Origem: a engenharia reversa do OpenMausBot 0.1.186 feita por quem usa (30/11/2026); o projeto
  é Apache-2.0 ([milind-soni/OpenMausBot](https://github.com/milind-soni/OpenMausBot)). Trazemos
  as ideias, sem código copiado.

## Contexto

O Zé abre sessões de código (Claude e Codex) e conta o resultado quando o turno acaba. O resultado
não volta para ele continuar: encadear trabalho entre sessões ("corrige, depois revisa, depois me
avisa") exige quem usa no meio. E o item "tarefa retomada depois de reiniciar, sem repetir efeitos"
da etapa 2 do MVP segue aberto: o supervisor (ADR 0068) mantém os terminais vivos, mas ninguém
decide o que refazer depois de um corte.

No OpenMausBot, a coordenação não fica com o modelo: fica num motor sem IA, em que cada delegação
é uma tarefa guardada no SQLite, numa árvore, e um ciclo único despacha, acorda e expira o
trabalho. Os comentários do código explicam o porquê de cada regra, e as regras resolvem os
problemas comuns de vários agentes: laços, resultado perdido e trabalho refeito depois de uma
queda.

## Decisão

1. **Um motor de tarefas sem IA** (pacote próprio, estado no SQLite de `zervis/dados`). Cada
   tarefa guarda a raiz, o pai e a profundidade; a origem (quem usa, uma automação ou de fora);
   quem pediu e quem faz; o modo (trabalho, consulta ou aviso); se quem pediu quer ser acordado;
   o pedido, o "pronto quando", o estado, o resultado, a evidência e os contadores. Toda mudança
   entra num histórico que só cresce. As entregas a quem pediu são marcadas na mesma transação que
   começa o turno que as lê.
2. **Um ciclo único (`tick`), sem relógio próprio:** expira, confere de novo a permissão de toda
   tarefa viva, acorda quem esperava e despacha. O Zé o chama quando algo muda e num ritmo que
   depende do que há para fazer. O motor se testa inteiro com relógio falso e banco em memória.
3. **Delegar encerra a vez de quem delega.** A ferramenta `delegar` grava os filhos na fila e
   devolve "enviado; encerre a vez". Quando todos terminam (ou um pergunta), o motor acorda quem
   pediu com todos os resultados de uma vez. Uma conversa nunca roda duas vezes ao mesmo tempo.
4. **As travas são do motor, não do prompt:** ninguém delega para quem está acima dele; o mesmo
   pedido a um irmão não se repete; dois esperando um pelo outro é recusado; profundidade máxima 3;
   orçamentos que se renovam quando chega resultado; parada por girar em falso. A recusa diz ao
   modelo que ninguém pode zerar o limite.
5. **Reiniciar sem repetir:** um turno cortado é refeito uma vez; cortado de novo, falha. O que já
   fez algo fora (push, envio, publicação, pagamento) não é refeito: vira pergunta a quem usa.
6. **A autoridade vem da origem, carregada pela árvore.** O envelope de cada tarefa é escrito pelo
   Zé, nunca pelo modelo: em nome de quem, se é trabalho de quem usa ou dado de fora, e o "pronto
   quando". O texto de outra sessão é dado. O relatório separa o que o Zé viu acontecer do que a
   sessão disse.
7. **Perguntas com padrão:** a sessão pergunta com `PRECISO DE VOCÊ:` e um `Padrão:`; quem pediu
   responde, e sem resposta vale o padrão. Login, senha, código de verificação, pagamento e escolha
   de conta vão sempre a quem usa, por uma lista fixa em português.
8. **Parar é parar:** cancela a árvore do pedido, e o Zé lembra por 24 h para o mesmo pedido não
   voltar por outro caminho.

Ficam de fora o quadro de tarefas, o paralelismo com junção, nuvem e equipes, e o suporte a
dezenas de motores de IA.

## Consequências

- O Zé passa a fazer trabalho de várias etapas sem quem usa no meio; o gasto cresce com isso, e os
  orçamentos e as travas entram antes da ferramenta de delegar (etapa 1 antes da 2).
- O aviso de fim de sessão (`_sessao_terminou`) continua para as sessões abertas por quem usa; as
  abertas por uma tarefa acordam quem pediu.
- A troca automática entre contas do mesmo provedor no limite (ADR 0016): decidido no ADR 0146
  (02/12/2026), o motor não troca; troca de agente ou espera o limite renovar.
- Os especialistas são sessões com papel fixo (etapa 4): o mesmo motor, sem um tipo novo de agente.
