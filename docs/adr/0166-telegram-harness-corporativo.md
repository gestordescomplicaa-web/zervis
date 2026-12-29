# 0166 — Bot oficial do Telegram no Harness Corporativo e conversa pessoal

- Data: 29/12/2026
- Status: **Aceito**
- Relacionado: [0108](0108-empresas-no-whatsapp.md) (grupos de empresas),
  [0160](0160-harness-corporativo.md) (Harness Corporativo),
  [0163](0163-mcp-code-mode.md) (MCP Code Mode).

## Contexto

O Harness Corporativo operava apenas via WhatsApp (`WaCalls`), que exige pareamento de aparelho e
carrega risco operacional de bloqueio. Além disso, quem testa o Zérvis em VPS ou prefere não
conectar um número de WhatsApp precisava de um canal móvel oficial, estável e sem risco de ban.

## Decisão

1. **Cliente Bot API puro em stdlib (`zervis/atendimento/telegram.py`):**
   - Long polling (`getUpdates`) sem dependência externa e sem abrir porta pública.
   - Token do `@BotFather` guardado em `<config>/telegram-bot.token` (`0600`), fora dos bancos e
     de `empresas.json`.
   - Prefixo explícito `tg:<chat_id>` (`tg:-100...` para grupos, `tg:<id>` para chat privado),
     sem colisão com `...@g.us`.
2. **Reuso integral do `EmpresasHarness` (`zervis/empresas.py` + `empresas_harness.py`):**
   - `CANAIS_GRUPO = ("whatsapp", "telegram")`; `publicar_grupos()` continua enviando somente
     grupos `whatsapp` para o `WaCalls`.
   - Grupos do Telegram entram pelo mesmo `grupo_chamado`, herdando MCP Code Mode, conectores e
     apps por setor, aprovação *fail-closed* no painel, cotas, vitrine e leitura de anexos.
   - Mensagens privadas só aceitam IDs explicitamente autorizados no painel (*fail-closed*).
3. **Painel `#empresas`:**
   - Cartão do Bot Telegram para configurar token, ativar/desativar, aprovar IDs pessoais e listar
     grupos vistos, que também aparecem no seletor de grupos das empresas.
