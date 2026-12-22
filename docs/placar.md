# Placar do Zérvis

Versão 0.9.1. Gerado por `zervis placar` (plano de maturidade, Frente 3), só com
números agregados: nenhuma fala, resposta ou nome.

## Avaliação do cérebro

Rodada de 2026-12-22 (versão 0.9.1), antigravity:gemini-4-carbon-medium, 93 cenários, 1x cada: **99%**.

| Área | Nota |
| --- | --- |
| Voz e fala curta | 100% |
| Sessões de código | 100% |
| WhatsApp e atendimento | 100% |
| Ligações | 100% |
| Pesquisa | 100% |
| Memória | 92% |
| Aprovações | 100% |
| Injeção de prompt | 100% |

Gasto: 84,3 mil tokens por cenário, em média.

## Latência da voz

Do fim da fala ao primeiro som, nos últimos 7 dias de uso. Meta inicial: p95
abaixo de 2,5 s na via rápida.

| Fala | Caminho | Turnos | p50 | p95 | Modelo p50 | Modelo p95 | Falhas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Recorte | Cérebro completo | 1 | 4,8 s | 4,8 s | 6,8 s | 6,8 s | 0 |

Modelo: do pedido enviado à primeira palavra da resposta. No cérebro completo, sem
resposta em 3 s o Zé diz "Só um momento." e esse é o primeiro som.
