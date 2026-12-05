# 0156 — Eficiência em repouso: Live e LiveKit sob demanda, pool SQLite e menos escrita 1 Hz

- Data: 05/12/2026
- Status: **Aceito** (medido na máquina real antes e depois, em 05/12/2026).
- Complementa o [ADR 0032](0032-arquitetura-para-crescer.md) (arquitetura para crescer) e o
  [ADR 0042](0042-modo-live-tempo-real.md) (modo Live).

## Contexto

Medindo o `zervis.service` em repouso na máquina real (AMD Ryzen 5 8500G, Linux com `/home` em
Btrfs) em 05/12/2026, apareceram quatro desperdícios evitáveis sem perda de função nem de
latência nas respostas rápidas:

1. **`Live.preparar()` carregava modelos pesados no boot (`zervis/voz/live.py`):** ao subir, o
   laço chamava `n.live.preparar()`, que abria a thread do Live e já carregava um segundo Silero
   VAD e aquecia o detector multilíngue do LiveKit (`378 MB` em disco, ~550 MB na RAM), mesmo sem
   ninguém usar o modo Live.
2. **`_ligar_voz_remota()` subia o LiveKit e a sala WebRTC no boot (`zervis/nucleo/servicos/remoto.py`):**
   mesmo sem nenhum aparelho pedindo token de sala (`token_voz_remota`), o Zé subia o
   `livekit-server` (~68 MB) e conectava a `SalaRemota` (12 threads `tokio-rt-worker`, threads
   WebRTC e abertura de `/dev/dri/renderD128` carregando `libLLVM`/`libgallium`).
3. **`Banco.conexao()` abria e fechava o SQLite a cada chamada (`zervis/dados/banco.py`):** sem
   reuso de conexão por thread, cada consulta do laço de 1 Hz reabria o arquivo, rodava os
   `PRAGMA`s e descartava o cache de páginas do SQLite.
4. **Escrita atômica a cada 1 s em repouso (`zervis/nucleo/ciclo.py`, `zervis/automacoes/calendario.py`):**
   `status.json` e `presenca.json` eram regravados todo segundo no SSD (criação de `.next` +
   `rename`), mesmo sem mudança de estado; em Btrfs isso amplificava a escrita em disco (~20 MB/min
   em repouso). `Calendario.vencidos()` também regravava `agenda-avisada.json` a cada 30 s mesmo
   quando nada mudava.

## Decisão

1. **Live sob demanda:** `Live.preparar()` mantém na thread principal apenas a verificação do
   modelo e o `import` exigido pelo registrador do `livekit-agents`, sem abrir a thread nem
   carregar os modelos ONNX. O laço e o aquecimento sobem na primeira chamada real a `Live.ligar()`.
2. **LiveKit e `SalaRemota` sob demanda:** `_ligar_voz_remota()` no boot apenas confere a rede
   Tailscale e libera o host no portal quando ativo. O `livekit-server` e a `SalaRemota` sobem
   uma única vez no primeiro pedido de token (`token_voz_remota()`). `ativar_remoto()` e
   `desativar_remoto()` só reiniciam o `livekit-server` se a sala já estiver aberta.
3. **Pool SQLite por thread em `Banco`:** cada thread mantém uma conexão persistente em
   `threading.local`, com contagem de aninhamento para `conexao()`/`transacao()`, `PRAGMA
   synchronous=NORMAL` (padrão seguro em WAL) e `PRAGMA temp_store=MEMORY`. Se o inode do arquivo
   mudar (troca do banco no disco), a conexão antiga é descartada e reaberta; `fechar()` e um
   `weakref.finalize` garantem o fechamento limpo.
4. **Escrita por mudança + renovação espaçada:**
   - `status.json`: grava imediatamente no boot e em qualquer alteração de campo (comparado por
     JSON serializado, imune a mutação em dict interno); em repouso estável, renova o batimento a
     cada `10 s` (`reinicio-seguro.sh` aguarda até `40 s`).
   - `presenca.json`: grava imediatamente no boot e em qualquer mudança de estado/microfone; em
     repouso estável, renova a cada `5 s` (`jarvis-cerebro.js` considera vivo com `< 10 s`).
   - `Calendario.vencidos()`: só grava `agenda-avisada.json` quando o conjunto de avisados mudou.

## Medição (05/12/2026)

Comparação lado a lado em perfis isolados idênticos (`ZERVIS_RAIZ` temporário com os mesmos
modelos ONNX reais e o mesmo binário do LiveKit, 15 s de subida + 10 s em repouso):

| Métrica | Antes (`master`) | Depois | Diferença |
|---|---:|---:|---:|
| RSS do processo principal (`python -m zervis`) | 1.098,7 MB | 386,2 MB | **-712,5 MB (-64,8%)** |
| RSS total da árvore de processos | 1.485,6 MB | 770,9 MB | **-714,7 MB (-48,1%)** |
| Threads do processo principal | 61 | 24 | **-37 (-60,7%)** |
| Threads totais da árvore | 97 | 57 | **-40 (-41,2%)** |
| GPU `/dev/dri/renderD128` aberta em repouso | Sim | Não | Eliminado |
| `syscw` (escritas do processo principal em 10 s) | 450 | 7 | **-98,4%** |

Em produção no `zervis.service`, soma-se ainda a economia do `livekit-server` (~68 MB) não subir
enquanto nenhum aparelho usa a sala remota.

## Consequências

- A primeira conexão ao modo Live ou à voz remota via LiveKit leva ~1 a 3 s extras para subir o
  modelo/sala naquela primeira vez; as conexões seguintes continuam instantâneas.
- O consumo da via rápida e do cérebro principal não muda (respostas rápidas continuam quentes).
- Testes em `tests/test_eficiencia.py` vigiam os quatro contratos (pool por thread + troca de
  inode, `Live.preparar()` sem subir o laço, LiveKit só no primeiro token, e redução de escritas
  de `status.json`, `presenca.json` e `agenda-avisada.json`).
