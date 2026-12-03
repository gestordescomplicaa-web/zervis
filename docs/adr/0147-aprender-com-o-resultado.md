# 0147 — Aprender com o resultado: o que deu certo no navegador vira roteiro sozinho

- Data: 03/12/2026
- Status: **Aceito** (pedido de quem usa, 03/12/2026; imagens aprovadas no mesmo dia). Continua o
  [ADR 0145](0145-roteiros-do-navegador.md) e troca os pontos 6b (o cartão "Guardar como roteiro"
  e a oferta com cinco passos) e 6c (o cartão "Corrigir roteiro").

## Contexto

O ADR 0145 prometeu que a segunda vez de uma tarefa gastaria bem menos que a primeira. Medido nos
registros em 03/12/2026, isso nunca aconteceu: nenhum pedido usou `roteiro_usar`. Duas conversões
no Convertio no mesmo dia, a mesma tarefa, gastaram igual: 16 e 13 chamadas ao modelo, 591 mil e
465 mil tokens lidos do cache. Cada clique é uma chamada, e cada chamada relê uns 28 mil tokens
fixos (a persona, as ferramentas e a base do Claude Code). A página em si pesa pouco: o corte da
leitura funciona.

Por que a segunda vez não ficou mais barata:

1. **O caminho se perdia.** O clique pelo texto (o "Selecionar arquivos" do Convertio é um
   `<span>` sem referência) e o envio de arquivo não viravam passo, e a tarefa inteira ficava sem
   guardar. O clique que deu erro virava passo.
2. **O roteiro não sabia enviar um arquivo nem esperar** a página terminar algo (a conversão).
3. **Guardar dependia de quem usa:** o cartão "Guardar como roteiro", revisar a proposta e salvar.
   Gravar (ponto 2 do 0145) também não serve para um pedido esporádico com coisas novas: ninguém
   grava antes.

Quem usa não quer ensinar cada site: quer que o Zé entenda quando o plano deu certo de ponta a
ponta e guarde, e que o reforço de quem usa (funcionou, em parte, não) melhore o que ele faz com o
tempo. Nada aqui é de um site: o Convertio foi só o caso medido.

## Decisão

1. **Toda tarefa que o Zé faz no navegador guarda o caminho**, em qualquer site. Além dos passos
   do 0145, entram:
   - **clicar pelo texto ou pelo papel e nome** do seletor (`text=…`, `role=button[name=…]`), o
     mesmo que a regra de aprovação já lê (`navegador.pelo_seletor`); o executor acha pelo texto;
   - **enviar o anexo do pedido**: o `browser_file_upload` junta-se ao clique que abriu a escolha
     de arquivo num passo só, com o nome do anexo, que vira o valor `{arquivo}` do roteiro. Ao
     repetir, o executor põe o arquivo no campo de arquivo da página (`setInputFiles`) e, sem campo,
     clica no elemento e responde à escolha; o anexo passa pelas mesmas regras do
     `navegador_anexar` (só dos últimos pedidos, num pedido que manda fazer);
   - **esperar** um texto aparecer ou sumir (`browser_wait_for`), até 60 s: o "Conversão
     concluída" antes de baixar.
   A ferramenta que voltou com erro (o clique em dois elementos iguais) não vira passo.
2. **O Zé confere antes de perguntar.** A resposta que ele marcou com `[tristeza]` (não deu para
   fazer) não pergunta nem guarda; a tarefa parada por quem usa também não.
3. **"Funcionou?" embaixo da resposta**, com Sim, Em parte e Não. Aparece quando há o que
   aprender: numa tarefa que o Zé fez sozinho (algum passo além de abrir) e num roteiro que ainda
   não acertou três vezes seguidas ou que o modelo precisou corrigir (o site mudou). Depois de três
   "Sim" seguidos, o roteiro roda sem perguntar.
4. **Sim** numa tarefa nova: a proposta do 0145 (uma consulta ao Sonnet, sem ferramentas, com o que
   vai ao modelo como dado) é salva sozinha, sem cartão para revisar, marcada "Aprendido", com os
   tokens que a tarefa gastou da primeira vez. Se já existe um roteiro com o mesmo nome no mesmo
   site, os passos dele são trocados pelos novos (e o placar continua). Sim num roteiro: conta no
   placar; se o modelo corrigiu um passo, a correção é salva ("Roteiro atualizado · 1 passo
   mudou"), com a mesma validação e o SKILL.md anterior no histórico das skills.
5. **Em parte**: "O que faltou?". A frase vira observação do roteiro (seção Observações do
   SKILL.md, que o modelo lê antes de usar), passa pela varredura das skills e fica nas últimas
   cinco. Numa tarefa nova, o roteiro é salvo com a observação; "Pular" só conta no placar.
6. **Não**: "O que deu errado?". Nada é salvo; a frase vai à Atividade como correção (a revisão em
   segundo plano aprende com ela). Num roteiro, dois "Não" seguidos o pausam (desligado em Skills,
   com o motivo) e o modelo volta a fazer a tarefa; a frase também fica nas observações.
7. **Skills** mostra em cada roteiro a origem (Aprendido ou Gravado), o placar ("Funcionou 6 de
   7"), as observações e o consumo: tokens na primeira vez e a média por uso. Desligado aparece na
   lista e liga de volta. O roteiro sem uso sai do catálogo como qualquer skill
   (`skills.arquivar_apos_dias`, 30 dias).
8. **Pela voz**, `navegador_resultado` (sim, em parte ou não, com a observação) faz o mesmo que os
   botões, para a última tarefa; "guarda isso" é o sim. Ele troca o `navegador_guardar_roteiro`.
9. **Fica como estava:** gravar (para o que o Zé não acha sozinho), o lote, as proteções do
   executor (ritmo de gente, limite por site, parada em captcha e login), senha nunca.

## Consequências

- A repetição deixa de passar pelo modelo a cada clique: no caso medido, de 13 chamadas (465 mil
  tokens lidos) para umas 3 (perto de 100 mil). A tarefa nova continua custando o mesmo na
  primeira vez; o que cai é a repetição, e o placar em Skills mostra a conta.
- O sim de quem usa é a aprovação: um caminho errado salvo com "Sim" aparece em Skills, e dois
  "Não" o pausam.
- O cartão "Corrigir roteiro" e o "Guardar como roteiro" saem do chat; as respostas antigas que os
  tinham mostram só o cartão do navegador.
