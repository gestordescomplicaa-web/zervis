# 0164 — Observabilidade por missão na Atividade

- Data: 29/12/2026
- Status: **Aceito**
- Relacionado: [0025](0025-atividade-e-diagnostico.md) (`atividade.db`),
  [0163](0163-mcp-code-mode.md) (MCP Code Mode).

## Contexto

O `atividade.db` já registra toda execução de ferramenta, recusa, falha e pedido, mas de forma
plana (uma linha por evento). Quando uma missão encadeia vários passos (Skydive, Code Mode,
navegador, MCPs externos ou falha no meio), o usuário precisava correlacionar linhas soltas ou
abrir o `journalctl` para entender o que aconteceu, quanto tempo levou, quanto custou e como
repetir o pedido.

## Decisão

1. **Correlação leve em `zervis/atividade.py`:**
   - `Atividade.iniciar_missao()` gera um identificador curto de missão (`12` hex chars) no início
     de cada `EnviarAoCerebro` e o anexa automaticamente a todos os eventos registrados durante o
     turno (`execucao`, `negada`, `falha`, `code_mode`, `pedido`), encerrando ao final em
     `_registrar_turno`.
2. **Metadados e agregação em `zervis/missoes.py`:**
   - `metadados_missao(gasto)` grava provedor, modelo, cobrança (`api`, `assinatura`, `local`),
     custo estimado em USD e duração (`duracao_ms`) no registro do `pedido`, sem alterar o contrato
     de `da_atividade()`.
   - `agrupar()` reconstrói a linha do tempo cronológica de cada missão (por `missao` exata nos
     eventos novos e por janela de `120 s` nos registros legados, preservando falhas/recusas
     avulsas).
3. **Aba **Missões** em `#atividade` + botão **Repetir missão**:**
   - Rotas `atividade/missoes` (leitura) e `atividade/repetir` (escrita, que reenvia pelo caminho
     padrão `escrever()` com toda a política `fail-closed` intacta).

## Consequências

- Zero tabela nova e compatibilidade total com `atividade.db` existente.
- Diagnóstico humano imediato de passos, erro exato, latência e custo por missão direto no painel.
