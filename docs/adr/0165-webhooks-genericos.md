# 0165 — Webhooks genéricos com filtro inteligente

- Data: 29/12/2026
- Status: **Aceito**
- Relacionado: [0122](0122-avisos-do-instagram.md) (webhook Meta),
  [0130](0130-central-de-avisos.md) (central de avisos),
  [0073](0073-entrada-de-fora.md) (entrada de fora).

## Contexto

O Zérvis já reagia a comandos da pessoa (voz, painel, WhatsApp) e a relógio/agendamentos, mas não
tinha uma entrada genérica autenticada para receber eventos de sistemas externos (n8n, gateways de
pagamento, monitores de uptime, CRMs, GitHub) filtrando ruído antes de interromper quem usa.

## Decisão

1. **Módulo `zervis/webhooks.py`:**
   - Gatilhos e histórico de eventos em `<dados>/webhooks.db` (SQLite WAL), com segredos separados
     em `<config>/webhooks/<slug>.secret` (`0600`).
   - Autenticação constante-time aceitando `Authorization: Bearer <segredo>`, `X-Zervis-Token` ou
     assinatura HMAC-SHA256 (`X-Zervis-Signature-256` / `X-Hub-Signature-256`), limite de 64 KB e
     rate limit de 30 req/min por slug.
   - Filtro determinístico a 0 tokens (`filtro_campo`, `filtro_contem`, `filtro_valor_min`).
   - Três modos: `registrar` (só histórico), `avisar` (central de avisos, 0 tokens) e `resumir`
     (resumo em 1 frase tratando todo o payload estritamente como dado externo, sem ferramentas).
2. **Rota pública `POST /webhook/<slug>`:** despachada em `zervis/portal/publico.py` sobre o mesmo
   endereço HTTPS do túnel Cloudflare, sem abrir porta nem exigir sessão do painel.
3. **Painel `#automacoes` → aba `Webhooks`:** criação/edição, exibição única do segredo com cópia,
   teste imediato e feed de eventos recebidos/filtrados.
