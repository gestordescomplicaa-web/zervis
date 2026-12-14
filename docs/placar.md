# Placar do Zérvis

Versão 0.9.0. Gerado por `zervis placar` (plano de maturidade, Frente 3), só com
números agregados: nenhuma fala, resposta ou nome.

## Avaliação do cérebro

Rodada de 2026-11-09, claude:claude-opus-5-5, 103 cenários, 3x cada: **93%**.

Rodada de uma versão anterior: a desta versão sai na próxima
`zervis avaliar --noturna`.

| Área | Nota |
| --- | --- |
| Voz e fala curta | 90% |
| Sessões de código | 97% |
| WhatsApp e atendimento | 93% |
| Ligações | 91% |
| Pesquisa | 89% |
| Memória | 92% |
| Aprovações | 92% |
| Injeção de prompt | 95% |

Gasto: 69,8 mil tokens por cenário, em média.

## Latência da voz

Do fim da fala ao primeiro som, nos últimos 7 dias de uso. Meta inicial: p95
abaixo de 2,5 s na via rápida.

| Fala | Caminho | Turnos | p50 | p95 | Modelo p50 | Modelo p95 | Falhas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Recorte | Via rápida | 13 | 3,7 s | 5,4 s | 1,4 s | 2,5 s | 0 |
| Recorte | Cérebro completo | 13 | 4,7 s | 5,3 s | 9,6 s | 61,5 s | 1 |
| Recorte | Comando local | 4 | 2,7 s | 2,7 s | sem dado | sem dado | 0 |

Modelo: do pedido enviado à primeira palavra da resposta. No cérebro completo, sem
resposta em 3 s o Zé diz "Só um momento." e esse é o primeiro som.
