# 0162 — Ponte Skydive Central ↔ Estação (VPS controlando PC local)

- Data: 28/12/2026
- Status: **Aceito**
- Relacionado: [0034](0034-central-estacoes-e-instalacao.md) (Central e estações),
  [0024](0024-voz-pelo-https.md) (WebSocket sobre HTTPS do painel).

## Contexto

Com a conclusão do motor do **Skydive** na `v0.10.0`, o Zérvis controla desktop Linux (Wayland/Hyprland
e X11), macOS e Windows com visão em memória, zoom nativo 1:1, cliques calibrados e travas fail-closed.
Porém, quando o Zérvis roda numa **VPS** (`ZERVIS_MODO=servidor`), não há tela nem mouse local do
usuário naquela máquina.

Nenhum navegador web permite que uma página controle mouse, teclado ou janelas fora da própria aba.
Para que um Zérvis rodando 24/7 numa VPS opere o PC real do usuário sem exigir a instalação completa
do Zérvis no computador, precisamos de uma ponte leve entre a **Central** (VPS) e a **Estação**
(um executável portátil único rodando no PC).

## Decisão

1. **Conexão de saída pelo mesmo HTTPS do painel:**
   - Pareamento em `POST /estacao/parear` com código único de 8 letras (10 min de validade, 5 erros
     seguidos invalidam o código), reutilizando exatamente o modelo de segurança de
     `zervis/portal/voz_app.py`.
   - A chave secreta é devolvida uma única vez no pareamento e guardada na Central apenas como hash
     SHA-256 em `~/.config/zervis/estacoes.json` (`0600`).
   - Modo efêmero (`temporaria=True`): guarda a estação apenas em memória; ao desconectar, não sobra
     nenhum dado no disco da Central nem da Estação.
   - Canal bidirecional em `GET /estacao/ws` autenticado por `Authorization: Bearer <chave>`, sem
     abrir portas nem configurar roteador no PC (funciona com Cloudflare Tunnel, domínio próprio ou
     Tailscale).
2. **Protocolo RPC de catálogo fechado (`ACOES_ESTACAO`):**
   - A Central só despacha ações presentes em `ACOES_ESTACAO` (mesma superfície de `DriverDesktop` +
     `capturar_tela_bytes`, `arrastar`, `maximizar`, `redimensionar` e `arquivos_recentes`). Nunca há
     execução de shell livre pela ponte.
   - Frames de tela retornam como quadro binário `<req_id>\n<bytes>` ou JSON `tipo="tela"` com
     `dados_b64`, sempre limitados a `2 MiB`.
3. **Segurança em duas camadas (fail-closed):**
   - Na Central: `PermissaoPC` desligada por padrão (TTL + aprovação explícita + `VigiaDeriva`);
     revogar uma estação derruba o WebSocket imediatamente e cancela chamadas em voo.
   - Na Estação: valida localmente o catálogo fechado, bloqueia janelas sensíveis e atalhos proibidos
     e mantém parada imediata no próprio computador (`Ctrl+C` ou revogação).
4. **Entrega incremental em 4 PRs:**
   - PR 1: `EstacaoHub`, `RegistroEstacoes`, `/estacao/parear`, `/estacao/ws` e ações do painel.
   - PR 2: `DriverRemoto` plugado ao `ControladorDesktop` sem reescrever o Skydive.
   - PR 3: binário único portátil `zervis-estacao` em Go (Linux, Windows e macOS).
   - PR 4: interface *Computadores conectados* na página *Controle do PC* do painel.

## Consequências

- Quem roda o Zérvis 24/7 numa VPS ganha Skydive completo no próprio PC rodando apenas um executável
  leve, sem instalar Python, `uv`, Docker ou modelos localmente.
- A mesma ponte suporta múltiplos PCs pareados (Linux, Windows e macOS) com seleção explícita no
  painel e revogação instantânea.
