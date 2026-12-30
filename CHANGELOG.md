# Mudanças

## 0.15.0 (30/12/2026)

- **Trilha de UX e navegação do painel (#434–#437, #440):**
  - Paleta rápida `Ctrl+K` / `⌘K` sob demanda, ícones Lucide corrigidos no menu e hub de busca em
    Ajustes (#434).
  - Perfis rápidos de módulos em 1 clique (*Pessoal & Código*, *Pessoal + Mensageiros*, *Empresas
    & Agência* e *Completo*) e checklist guiado de primeiro acesso no Início (#435).
  - Menu lateral enxuto agrupando **Integrações** (*MCP · Apps · Skills*), **Canais** (*WhatsApp
    · Telegram · Instagram*) e **Memória** (*Memória · Pesquisas*), mantendo 100% de
    compatibilidade com hashes antigos (#436).
  - Polimento visual WCAG AA (`painel.css`), estados vazios orientados a ação em 13 telas,
    responsividade mobile (`390×844`), logos oficiais em Canais e carregamento sem delay em Apps
    Composio (#437, #440).
- **Tema claro opcional sob demanda (#441, #442):**
  - Novo modo claro (`/tema-claro.css` + `/modulos/tema.js`) mantendo o tema escuro como padrão,
    com botão no rodapé do menu lateral, atalho no `Ctrl+K`, persistência em `localStorage`,
    suporte na tela de login e na gaveta de Avisos, preservando a Imersão e o terminal escuros.
- **Marketing enxuto: foco em Carrosséis e Comentários/Direct do Instagram (#443, #444):**
  - Removidos o motor interno de criação automática de vídeos (`zervis/video/`), Blog / Conectar
    site e Métricas do site (~14.000 linhas a menos).
  - Carrosséis, Marca (nome, `@`, cores e fotos configuráveis sem site) e Comentários/Direct do
    Instagram desacoplados e organizados em 3 abas diretas ao ponto.
- **Harness Corporativo 2.0 e segurança Docker (#433, #438, #439):**
  - Melhorias no Harness Corporativo de Empresas (#433), estabilização dos testes Chromium na CI
    (#438) e isolamento de volume de dados das sessões no Docker da VPS (`dados:/var/lib/zervis`,
    `projetos:/workspace` e `casa:/home/ze`, #439).

## 0.14.0 (29/12/2026)

- **Estação `zervis-estacao` nativa nos 3 sistemas operacionais (#425):**
  - **Windows (`driver_windows.go`):** captura de tela em RAM via Win32 `BitBlt`/`GetDIBits`,
    `SetProcessDpiAwarenessContext` (Per-Monitor V2), mouse/teclado Unicode via `SendInput`
    (validação ABI 40 bytes em tempo de compilação), janelas via Win32 e clipboard nativo —
    **zero `powershell.exe`**.
  - **macOS (`driver_darwin.go`):** cliques, arraste, janelas e teclado via CoreGraphics/AppKit
    nativo em JXA (`osascript -l JavaScript`), calibração Retina 2x → 1x e **zero `cliclick`**.
  - **Linux (`driver_linux.go`):** fallback automático para GNOME/KDE Wayland (`grim` →
    `spectacle` → `gnome-screenshot` → XDG Desktop Portal) + helpers X11, mantendo binários
    portáteis Go (`CGO_ENABLED=0`, ~6,7–7,3 MB) nos 5 alvos.
- **Skydive: precisão HD `0..1000`, assinatura enxuta e workspace instantâneo (#428, #429):**
  - `pc_agir` adota `escala="norm"` por padrão (elimina deslocamento vertical de 1,875× quando o
    modelo omitia a escala), visão sobe para **HD `1280×720`** (JPEG q76) com grade translúcida
    `0..1000` nas bordas inferior/direita (sem cobrir Waybar/menus laterais), cursor pré-injetado
    em `0..1000` e suporte a `id` em `focar` + aliases `Super_L`/`Control_L`/`Alt_L`/`Shift_L`.
  - Novo modo **Assinatura enxuta · Cérebro principal** (`modo="principal"`): abre sessão Skydive
    dedicada (`enxuto=True`) do próprio cérebro de assinatura (Antigravity, Claude Code, Codex ou
    API) com só as 5 ferramentas de PC, auto-reset a cada 4 turnos e 0 gasto de API Gemini.
  - *"Clique [agora] na área de trabalho N"* vira comando instantâneo `workspace N` (20 ms, 0
    tokens) em `desktop_rapido.py`, e o verbo `"vá"` mantém o pedido dentro do Skydive.
- **Filtro espectral de eco de mídia do headset (#426, #427, #430):**
  - Novo `zervis/voz/eco_midia.py`: monitora `@DEFAULT_SINK@.monitor` (16 kHz mono via `parec`,
    fechado em repouso e no-op em VPS) e protege chamado (`"Ei Zé"`), recorte e modo Ao Vivo
    contra vazamento de YouTube/músicas/áudios do fone sem alterar a cadeia de áudio do SO.
  - Calibrado em gravação real (Dell WH1022 + `omarchy_mic_fx` + WebRTC APM): apara cauda de
    silêncio do Silero VAD, avalia apenas quadros ativos e guarda perfil acústico recém-medido
    (`15 s`) para barrar até sílabas finais soltas (`0,10–0,36 s`), mantendo voz real por cima.
- **Auditoria de modelo/origem na conversa e CI 4× mais rápida (#423, #424):**
  - A aba **Início → Conversa e interação com Zé** exibe agora o papel (`Cérebro` / `Resposta
    rápida`), provedor e modelo exato junto aos tokens gastos em cada turno.
  - Workflow `.github/workflows/check.yml` paralelizado em 5 jobs concorrentes (`qualidade`,
    `painel`, `contratos`, `imersivo`, `go-e-instalador`) sob o mesmo portão `check` (~4 min).
- **MCP Code Mode nas sessões de código da Oficina (#422):**
  - Estende o Code Mode em sandbox `bwrap` para a ponte de conectores das sessões (`oficina/ponte.py`)
    com aprovação *fail-closed* dentro de `mcp_executar`.

## 0.13.0 (29/12/2026)

- **Observabilidade por missão com linha do tempo e replay (#417, ADR 0164):**
  - Agrupa cada pedido em uma missão com `missao_id`, passos encadeados (incluindo chamadas Code
    Mode), duração real, provedor, modelo, cobrança (`assinatura`/`api`), tokens e custo USD em
    `atividade.db`.
  - Nova aba **Missões** em **Atividade** (`#atividade`) com detalhamento passo a passo e botão
    **Repetir** (`POST /api/atividade/repetir`) respeitando integralmente as aprovações.
- **Webhooks genéricos autenticados com filtro inteligente (#418, ADR 0165):**
  - Recebe eventos externos em `POST /webhook/<slug>` (Stripe, Kiwify, n8n, GitHub, sistemas
    próprios) com autenticação Bearer/`X-Zervis-Token` ou HMAC-SHA256, segredos em `0600`, limite
    de taxa (`30/min`), teto de 64 KB e registro em `webhooks.db` (SQLite WAL).
  - Filtros determinísticos em código (campo JSON, contém texto, valor mínimo) e modos
    `registrar`, `avisar` e `resumir` para avisar só o que importa sem gastar tokens à toa.
  - Nova aba **Webhooks** em **Automações** (`#automacoes`) para criar, testar e gerenciar gatilhos.
- **Bot oficial do Telegram no Harness Corporativo e conversa pessoal (#419, ADR 0166):**
  - Integração nativa em stdlib pura via Bot API (long polling, token `0600`, download de anexos
    `.xlsx`/`.csv`/`.pdf`, zero risco de banimento) com suporte a grupos corporativos (`tg:<chat_id>`)
    no `EmpresasHarness` e conversa pessoal `fail-closed` (aprovação explícita de novos remetentes).
  - Cartão **Telegram** na tela **Empresas** para parear o bot, autorizar usuários e vincular grupos.
- **Troca manual de sessão protegida para Antigravity com confirmação (#420):**
  - Mantém o bloqueio automático em fallbacks (`desligar_protecao=False`), mas libera a troca manual
    de sessões existentes para o Antigravity no painel (com confirmação explícita) e por voz.

## 0.12.1 (29/12/2026)

- **MCP Code Mode universal em todos os cérebros (#414, ADR 0163):** estende o Code Mode em sandbox
  `bubblewrap` (antes no `ApiBrain` e `EmpresasHarness`) para **Claude Code** (servidor MCP SDK
  in-process `zervis_code`), **Antigravity**, **OpenCode** (via ponte `agy_ferramentas`), **Codex**
  (`dynamicTools` + repasse `inputImage`) e **Local/Ollama** (`/api/chat`), preservando 100% da
  política `fail-closed` e reduzindo em produção até **-99,4%** o payload de schemas MCP (`252 → 2`
  ferramentas no PC; `101 → 2` na VPS, `-97,7%`).
- **Acerto de 1ª tentativa no Code Mode (#415):** torna `json.loads` idempotente na sandbox para
  retornos JSON já decodificados como `dict`/`list` e explicita o comportamento na descrição de
  `mcp_executar`, eliminando chamadas duplicadas.
- **Documentação e vitrine atualizadas:** adiciona resumo direto *"Em resumo"* no topo do
  `README.md`, destaca o MCP Code Mode universal com medições reais e atualiza
  `docs/matriz-comparativa.md` e `docs/plano-maturidade.md` (nota **8,7**).

## 0.12.0 (29/12/2026)

- **MCP Code Mode em sandbox `bwrap` com política `fail-closed` (#409, #412, ADR 0163):**
  - Introduz `CatalogoCodeMode`, `MotorCodeMode`, `code_mode_worker.py` (100% stdlib Python com
    validação AST bloqueando `import`/dunders/builtins perigosos e `RLIMIT_CPU=5s`) e
    `PonteCodeModeApi` rodando em `bubblewrap` (`--unshare-net --unshare-pid --tmpfs $HOME`).
  - Reduz em >90% o payload de schemas MCP enviados às APIs trocando dezenas/centenas de JSON
    Schemas por `mcp_buscar` + `mcp_executar`, mantendo catálogos enxutos (como o Skydive) em
    modo direto e preservando integralmente `prechecar`, `aprovar`, `de_fora` e `atividade.db`.
  - Ativado automaticamente no `ApiBrain` (`> 20` ferramentas) e no `EmpresasHarness` (`> 10`
    ferramentas) para filtrar, cruzar e somar listas grandes de ERP/MCP/Composio em 1 rodada.
- **Estação `zervis-estacao` no Hyprland 0.57+ (#407):** corrige o despacho Lua do Hyprland 0.57+
  (`hl.dsp.cursor.move`, `focus`, `fullscreen`, `resize`, `exec_cmd`), autodetecta
  `YDOTOOL_SOCKET`, mapeia modificadores `super` → `logo` no `wtype` e registra erros de ação no
  terminal da estação.
- **Primeira experiência e documentação atualizadas (#408, #410, #411):** adiciona cartão **Comece
  em 1 minuto** no `#inicio` antes de conectar o primeiro cérebro (e oculta sugestão de prospecção
  quando o módulo está desligado), atualiza `README.md` (Docker pronto em 30 s pelo `ghcr.io`,
  Skydive Remoto e guia de 1º minuto), `docs/matriz-comparativa.md` e `docs/plano-maturidade.md`.

## 0.11.0 (28/12/2026)

- **Skydive Remoto — VPS controlando seu PC sem instalar o Zérvis nele (#402, #403, #404, #405,
  ADR 0162):**
  - **Ponte Central ↔ Estação (`zervis/sistema/estacao.py` + `estacao_http.py`):** pareamento em
    `POST /estacao/parear` por código único de 8 letras (10 min, 5 erros invalida, SHA-256 em
    `0600`, modo `--temporario` só em RAM) e canal bidirecional `GET /estacao/ws` (Bearer) sobre
    o mesmo HTTPS do painel, sem abrir portas nem mexer em roteador, com catálogo fechado de 21
    ações RPC e revogação imediata.
  - **`DriverRemoto` plugado ao Skydive (`zervis/sistema/desktop_remoto.py` +
    `desktop_arquivos.py`):** em modo servidor (VPS), o `ControladorDesktop` usa automaticamente
    a estação conectada com visão em memória, zoom 1:1, `mover`/`arrastar` em chamada única sobre
    WAN e `pc_arquivos_recentes` com filtragem fail-closed dupla na Central.
  - **Binário portátil `zervis-estacao` em Go puro (`zervis/estacao/` +
    `.github/workflows/estacao.yml`):** executável único sem dependências externas (~6,5–7,2 MB)
    publicado automaticamente na Release para **Linux (`amd64`/`arm64`)**, **Windows (`amd64`,
    `.exe`)** e **macOS (`arm64`/`amd64`)**, com trava local fail-closed de janelas sensíveis,
    atalhos proibidos e parada imediata no `Ctrl+C`.
  - **Painel Controle do PC (`zervis/portal/web/paginas/pc.js`):** novo cartão **Computadores
    conectados** com botão **Conectar computador** (código único + link de download + comando
    pronto `--temporario`), seleção do PC ativo (**Usar este**) e revogação (**Remover**).

## 0.10.0 (28/12/2026)

- **Controle do PC (Skydive) completo, autônomo e seguro (#378, #379, #380, #382, #383, #384,
  #386, #387, #388, #389, #390, #391, #392, #393, #394, #396, #397, #398, #399, #400):**
  introduz o operador de desktop multiplataforma (Linux/Wayland/Hyprland 0.57+ Lua e `ydotool`,
  macOS e Windows) com concessão temporária explícita (`PermissaoPC` + TTL + kill switch), caixa
  dedicada **Controle do PC** com seletor próprio de cérebro (`Rápido`, `Mais inteligente`,
  `Máximo`, `Ao vivo` e `Principal`), comandos instantâneos em 0 tokens (`desktop_rapido`),
  captura de tela em memória na 1ª rodada (`grim`), cliques calibrados com escala por passo e
  zoom nativo 1:1 com régua (`pc_tela(regiao=[x, y])`), `pc_arquivos_recentes` fail-closed,
  `arrastar` via `EV_REL`, `maximizar`/`redimensionar` nativos no Hyprland, modo **Skydive Live**
  por WebSocket (`BidiGenerateContent`) com `frame-diff`, execução contínua silenciosa,
  `VigiaDeriva`, auditoria completa e bloqueio automático de janelas sensíveis e senhas.
- **Gemini API 3, Navegador Turbo/RPA e correções do painel (#377, #385, #395):** migra o
  `ApiBrain` do Gemini para a família **Gemini 3** preservando `thought_signature`, adiciona
  **Modo Turbo** em lote, inspeção de front-end local e roteiros agendados (RPA) no navegador do
  Zé, e corrige o preenchimento automático oculto (`#endereco`) ao salvar modelos da via rápida.
- **Voz mais rápida, Orquestração, Empresas e Avaliação roteirizada (#373, #374, #375, #376):**
  reduz a latência percebida na voz (eliminando o "só um momento" em ações curtas e trazendo
  lembrança automática), adiciona aviso imediato de posição na fila e retorno no limite por hora
  nas Empresas, inclui vigia de PR/CI via `gh` e revisor sob pedido na Orquestração, e publica o
  placar da v0.9.1 (99%) com avaliação roteirizada sem tokens e retomada.

## 0.9.1 (17/12/2026)

- **Harness Corporativo completo — execução com aprovação, relatórios e LGPD (#358, #359):**
  adiciona modo `execucao_com_aprovacao` fail-closed com aprovação no painel, permissões granulares
  por setor e operador (`acoes_diretas`, `acoes_bloqueadas`, `operadores_diretos`), painel
  consolidado da empresa com envio imediato/agendado de relatórios da vitrine, histórico de
  conversas e exportação/remoção LGPD (ADR 0160).
- **WhatsApp corporativo resiliente — fila durável, cadência anti-ban e documentos (#360, #364,
  #369):** introduz fila SQLite WAL (`FilaMensagens`) com FIFO por chat e debounce por operador,
  `PoolAquecido`, transcrição de áudio em grupos via Deepgram, cadência anti-ban no `wacalls`
  (`cadencia.go`), resposta citada (`reply_to`), aviso automático "em andamento", formatação nativa
  para WhatsApp (`whatsapp_texto.py`) e leitura sob demanda de documentos `.xlsx`, `.csv` e `.pdf`
  nos grupos ativos (via menção na legenda ou envio em dois passos).
- **Aba Empresas unificada, consumo enxuto, camada executiva e cota semanal (#361, #362, #363,
  #367, #370, #371):** redesenha a aba **Empresas** em workspace com 4 abas (Grupos e acessos, MCP
  e Apps, Dados da empresa, Relatórios e histórico), gestão direta de conectores MCP e Apps
  Composio por empresa (corrigindo a rota `conector/importar`), modo enxuto nos CLIs (`enxuto=True`)
  com atalho de saudações simples, pré-prompt executivo individual por grupo ocultando IDs e
  jargão técnico, e cota semanal de tokens por grupo e por empresa (`limite_tokens_semana`) com
  alerta em 80% e bloqueio configurável em 100%.
- **Confiabilidade de MCP, cota do Antigravity e cache frio das Sessões (#365, #366, #368, #371):**
  intercepta banners de cota/login do `agy acp` para failover limpo do Switch Auto, reforça PT-BR,
  corrige `prechecar` em ferramentas livres e schemas de `app_ferramentas`/`app_executar`, compacta
  saídas longas de MCP (`12 KB`), adiciona `FreioTurno` (`16` chamadas / `55 s`), evita ocultar o
  Antigravity no seletor das Sessões durante cache frio e pré-aquece cota e modelos (`-low`) no
  boot do serviço.

## 0.9.0 (14/12/2026)

- **Paridade universal de modelos, Switch Auto com fila ordenável e Central Unificada (#351, #352,
  #354, #355, #356):** completa os 10 provedores oficiais com `OpenCodeBrain` / `MotorOpenCode`
  (75+ provedores via `opencode acp` / `--standalone`), **Anthropic API** direta e `MotorLocal`;
  introduz fonte única de roteamento (`zervis/cerebro/roteamento.py` + `despacho.py`) com 8 papéis
  unificados, fila ordenável no **Switch Auto**, cooldown inteligente por causa (`limite_de_uso`,
  `acesso_invalido`, `tempo_esgotado`), APIs pagas em opt-in por padrão e isolamento de API por
  empresa; migra Atendimento, Empresas, Vídeos, Automações, Pesquisa (com fallback SearXNG + LLM),
  Sessões e Avaliação para o despacho único; promove **Modelos** ao menu lateral (`O Zé → Modelos`)
  com redesenho completo (abas nativas, lista unificada de papéis, cascata visual ao vivo e
  arrastar-e-soltar na fila) e adiciona trava AST na CI (`tests/test_paridade_funcionalidades.py`,
  ADR 0161).
- **Harness Corporativo — multi-grupo, cotas e conectores por setor (#349, #350):** empresas agora
  suportam múltiplos grupos de WhatsApp por setor com controle e alertas de cota de tokens por
  grupo (`zervis/empresas_consumo.py`), escolha de motor/modelo por empresa (incluindo
  Antigravity/Gemini e APIs) e execução sob demanda (`zervis/empresas_harness.py`) com Conectores
  MCP e Apps Composio estritamente escopados ao projeto da empresa e filtrados por setor em modo
  somente leitura fail-closed.
- **Sessões mais rápidas, grade paralela e passagem de contexto corrigida (#345, #347, #353):**
  elimina o travamento de 15–20 s ao abrir a aba **Sessões** com cache stale-while-revalidate e
  listagem leve; adiciona **Time de sessões** (grade de sessões paralelas com aprovação rápida no
  painel); corrige o `git log` na passagem de contexto, inclui `.gemini/skills` e orienta o uso de
  `ai-memory` no OpenCode.
- **Foco interativo, multi-perfil CLI, captura FTS5 e Imersão sob demanda (#344, #346, #348):**
  **Foco** ganha espaços interativos (checklists, valores e micro-ferramentas) com zero-config;
  CLI passa a aceitar múltiplos perfis (`-p`), captura FTS5 para Antigravity/OpenCode e `zervis
  doctor` consciente de APIs; o servidor da **Imersão** sobe e para automaticamente ao alternar o
  módulo no painel.

## 0.8.3 (10/12/2026)

- **Cérebro universal por chave de API + Via rápida Gemini (#337):** novo motor `ApiBrain`
  (`zervis/cerebro/api_brain.py`) compatível com `/chat/completions` em streaming SSE e function
  calling incremental para **Gemini API** (`GEMINI_API_KEY`, endpoint oficial do Google AI Studio),
  **OpenRouter** (`OPENROUTER_API_KEY`) e **OpenAI API** (`OPENAI_API_KEY`), com paridade total de
  ferramentas MCP, aprovação falada, Cofre, anti-injeção `de_fora` e teto mensal de API
  (`zervis/cerebro/orcamento.py`); adiciona **Gemini API** também nas **Respostas rápidas**
  compartilhando a mesma chave `0600`, e elimina a race condition no teste do sino em
  `test_painel_no_navegador.py`.
- **OpenCode completo como 4º agente das Sessões (#338, #340, #342):** `zervis/oficina/opencode.py`
  integra o **OpenCode** (`opencode`, MIT, 75+ provedores) com detecção automática no padrão Orca,
  repasse das chaves salvas no Zérvis (`GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `OPENAI_API_KEY`,
  `ANTHROPIC_API_KEY`), isolamento `bwrap` + `git worktree` em modo `--standalone`, conectores MCP
  do projeto via `OPENCODE_CONFIG_CONTENT` (pela ponte de segredos, fora do Git) e aprovação por
  voz/painel via plugin temporário `.opencode/plugins/zervis.js` (`permission.evaluate`) +
  `permissoes.py`; corrige `logins.py` para nunca cair no Codex ao acionar outro agente.
- **Logos de empresas e diferenciação visual Assinaturas vs Chave de API (#339, #341):** novo
  módulo sob demanda `zervis/portal/web/modulos/logos.js` com logos SVG (Anthropic/Claude,
  OpenAI/Codex, Google/Antigravity, Google Gemini, OpenRouter, OpenCode, OmniRoute, Local e Ponte),
  ícone dinâmico por agente nas Sessões (lista lateral e cabeçalho atualizados ao trocar de agente)
  e agrupamento visual **Assinaturas** vs **Chave de API** vs **Gateway / Local** em **Modelos** e
  **Nova sessão**.

## 0.8.2 (08/12/2026)

- **Login OAuth do Antigravity sem tela na VPS (#331):** colapsa divisórias largas da TUI antes
  de fatiar a saída, extrai links OAuth do buffer completo e evita reescrever o DOM de `#login-links`
  durante o polling.
- **Navegador pronto por padrão + correções de painel na VPS (#332):** Node 22 LTS baixado sem
  `sudo` com conferência SHA-256 (`zervis/navegador/preparar_node.py`), guard de `Node >= 20` em
  `instalacao.py`, isolamento de falha de MCP externo em `codex_mcp.py`, Chromium + Node 22 +
  `@playwright/mcp` embutidos no `Dockerfile`, checagem **Navegador** no `zervis doctor`, fim dos
  ícones piscando na VPS (`Cache-Control` para `.svg/.webp/.woff2` + estabilidade de DOM em
  `voz.js` e `navegador-player.js`), `TCP_NODELAY` no WebSocket e módulos exclusivos de PC
  agrupados/recolhidos no modo `servidor`.
- **Cofre do navegador / Vault (#333):** `zervis/navegador/cofre.py` (`0600`) com trava estrita de
  domínio HTTPS, gerador TOTP RFC 6238 em stdlib pura, preenchimento direto no Chromium via CDP
  (`Input.insertText`) sem expor segredos ao modelo, aprovação obrigatória e cartão **Cofre do
  navegador** em **Skills** (protegido em `SO_NO_PC`).
- **Memória anti-envenenamento (#334):** `zervis/memoria/protecao.py` rastreia dados externos em
  Claude, Codex e Antigravity; a revisão em segundo plano nunca grava automaticamente fatos sem
  apoio literal de uma fala do usuário em conversas com conteúdo externo; `varrer()` bloqueia o
  bloco Unicode Tags (`U+E0000..U+E007F`) e padrões de exfiltração; aprovação avisa explicitamente
  a origem externa.
- **Teto mensal de gasto de API + imagem pré-compilada no `ghcr.io` (#335):**
  `zervis/cerebro/orcamento.py` estima USD por família de modelo, alerta em 80% e bloqueia novas
  chamadas pagas por chave de API ao atingir 100% (assinaturas nunca são bloqueadas), com cartão
  em **Modelos**; `.github/workflows/imagem.yml` publica automaticamente
  `ghcr.io/gestordescomplicaa-web/zervis:<tag>` e `:latest` em toda tag `v*` com `compose.ghcr.yaml`
  pronto para Linux, macOS e Windows.

## 0.8.1 (07/12/2026)

- **Detecção automática de CLIs e atalho oficial em Modelos → Contas:** quando um CLI compatível
  (como o `agy` do Antigravity numa VPS limpa) não está instalado na máquina, o painel oculta o
  botão *Entrar* quebrado e mostra link oficial, comando copiável (**Copiar comando**) e
  **Conferir de novo** (sem executar scripts de terceiros pelo painel).
- **Polimento de VPS Ubuntu 24.04:** `zervis doctor` passa a verificar `Isolamento (bwrap)`
  diagnosticando o AppArmor do Ubuntu 24.04 e lê `zervis.service.d/modo.conf` para refletir o
  modo `servidor` via SSH; `docs/vps.md` documenta `bubblewrap` e o perfil `/etc/apparmor.d/bwrap`;
  o modo imersivo só sobe quando o módulo `imersao` está ativo; o log repetido de OmniRoute ausente
  foi silenciado e a persona base deixa de citar módulos opcionais desligados.

## 0.8.0 (07/12/2026)

- **Núcleo limpo com módulos opcionais e modo explícito PC/servidor:** instalações novas nascem
  apenas com o núcleo universal no menu e nas ferramentas do cérebro; *Redes sociais, Empresas,
  Marketing, Prospecção, Imersão 3D, Projetos 3D* e *Dispositivos* ficam em **Ajustes → Módulos**
  (ou `[modulos]` no `config.toml`). O modo da máquina agora pode ser fixado por `ZERVIS_MODO` ou
  `[maquina].modo` (`auto`, `pc`, `servidor`), aplicado automaticamente no Docker e no instalador
  de VPS (ADR 0158).
- **`zervis doctor` consciente de servidor, módulos e Antigravity:** mostra o ambiente
  (`PC` / `Servidor` respeitando `ZERVIS_MODO`) e os módulos ativos, reconhece o Antigravity e
  marca áudio local e WhatsApp (Go) como "Não se aplica" quando não cabem no ambiente.
- **Conectores do projeto e Apps nas sessões do Antigravity:** ao abrir ou trocar uma sessão para o
  Antigravity, os conectores ativos daquele projeto (e os Apps configurados) agora são entregues ao
  `agy` via plugin temporário fora do Git (`.agents/plugins/zervis-conectores/mcp_config.json`,
  0600), passando segredos pela ponte HTTP do Zé (ADR 0076), ocultando ferramentas bloqueadas,
  aprovando na hora as ferramentas livres no `PreToolUse` e limpando o plugin ao fechar o terminal
  (ADR 0151). A ponte MCP sem estado agora responde `405` em `GET` SSE, eliminando o travamento no
  handshake do `agy`.
- **Tarefas de fundo com reserva no Codex:** revisão periódica, nota do dia e automações agora
  caem para o Codex (`Claude → Antigravity → Codex`) quando não há Claude nem Antigravity na
  máquina (como numa VPS só com Codex).
- **Sessão protegida endurecida (rede própria + seccomp BPF):** o isolamento tem rede própria
  bloqueando o painel e endereços locais (ADR 0157), recria links simbólicos intermediários do
  Python dentro do `bwrap` e aplica filtro `seccomp` BPF em biblioteca padrão bloqueando 25
  syscalls de superfície de kernel e ABIs não-x86-64 (ADR 0159).

## 0.7.0 (05/12/2026)

- **Menos memória e menos escrita em disco em repouso:** o modo Live e a sala do LiveKit passaram
  a subir sob demanda na primeira conexão (reduzindo a memória do processo principal em ~712 MB e
  eliminando 37 threads ociosas no boot), o SQLite reutiliza conexões por thread em WAL, e o laço
  só regrava `status.json`, `presenca.json` e `agenda-avisada.json` quando mudam ou ao renovar o
  batimento (-98% de chamadas de escrita em repouso, ADR 0156).
- **A pesquisa do próprio Antigravity com a mesma proteção do Claude:** se o modelo usar a busca
  do Antigravity em vez da do Zé, o que ele leu conta como texto de fora, e uma ação depois disso
  pede a sua aprovação pela voz, como no cérebro do Claude (ADR 0155).
- **O mesmo Zé em todo cérebro:** as regras de cada ferramenta (o vigia do navegador, a aprovação
  pela voz, a Atividade) agora passam por um caminho só no Claude, no Codex, no Antigravity e no
  modelo local, e um teste confere que todos se comportam igual. O cérebro local ganhou o vigia
  antes da ferramenta, e todos avisam o vigia quando uma ferramenta cai no meio (ADR 0154).
- **O Antigravity nas sessões, nas respostas rápidas e no fundo:**
  - Em Modelos → Sessões de código, escolha o agente das sessões novas: Automático, Claude, Codex
    ou Antigravity. Vale também para as que você abre pela voz.
  - Quando uma sessão do Claude ou do Codex chega ao limite e não há outra conta, ela continua
    sozinha no Antigravity, com o mesmo Claude pela cota do Google quando for o caso. A do
    Antigravity no limite volta para o Claude. O aviso diz para onde foi.
  - As respostas rápidas ganham o Antigravity, com o Claude Sonnet da sua conta Google, quase tão
    rápido quanto o Claude pela assinatura.
  - Se o Claude não responder, a nota do dia, a revisão, as automações e a pesquisa na internet
    seguem pela conta Google.
  - A nota do dia não sai mais com o aviso de limite do Claude no lugar do texto (ADR 0153).
- **O navegador do Zé abre no cérebro do Antigravity e no do Codex:** "abre o navegador" falhava
  nesses cérebros ("não conseguiu se conectar à tela") e só funcionava no do Claude. As
  ferramentas que rodam como programa à parte, como o navegador, agora recebem o ambiente do Zé
  com a tela, como no cérebro do Claude.
- **O Antigravity como cérebro:** em Modelos → Cérebro, escolha Antigravity ao lado do Claude e do
  Codex, ou diga "muda para o Antigravity". O Zé passa a entender os pedidos e a usar as
  ferramentas pela sua conta Google AI Pro, com o modelo que você escolher entre os da conta,
  inclusive o Claude Sonnet e o Opus pela cota do Google. As aprovações pela voz e a Atividade são
  as mesmas. Quando o Claude chega ao limite, o Antigravity assume a resposta, e o contrário
  também. As conversas do cérebro não aparecem na sua lista do Antigravity (ADR 0152).
- **Antigravity nas sessões:** com a assinatura Google AI Pro, abra uma sessão de código com o
  Antigravity, o agente do Google, ao lado do Claude Code e do Codex ("abre uma sessão com o
  Antigravity na loja"). O Zé usa o programa oficial com o seu login, como os termos do Google
  permitem: os comandos pedem a sua aprovação pela voz ou pelo painel, e o fim de cada pedido vira
  aviso. A sessão do Antigravity não é protegida, porque o login dele fica no chaveiro do sistema
  (ADR 0151).
- **A conta do Antigravity no painel:** em Ajustes → Modelos → Contas, o Antigravity aparece como
  o Claude e o Codex, com a sua conta Google, se está conectada e quanto resta da cota do Gemini na
  semana e nas 5 horas. A sessão mostra "Antigravity · Conta Google" no seletor de agente e conta,
  e o modelo se escolhe ali mesmo, entre os da sua conta. Sem login, "Entrar" mostra o link do
  Google e um campo para colar o código, como no Claude e no Codex (ADR 0151).
- **O primeiro app de um projeto chega à sessão aberta:** conectar o primeiro app de um projeto
  com uma sessão do Claude já aberta não exigia mais fechar e reabrir a sessão para ela enxergar
  o app. Com os Apps configurados, toda sessão de projeto já vem com as ferramentas de apps, e o
  app novo aparece na hora (ADR 0149).
- **Tarefas conferidas:** peça "corrige o checkout e depois revisa, me avisa no fim" e o Zé
  monta o plano, passa cada passo a uma sessão de código e confere com os testes do projeto
  (`make check`, `npm run build`), rodados na pasta da sessão, isolados e sem os seus segredos.
  Se não passar, o erro volta à sessão para corrigir, até duas vezes, sem chamar você. Você
  recebe um aviso só, no fim, com o que foi conferido, separado do que a sessão disse, ou na hora,
  se ela precisar de algo seu (login, uma escolha). "Como está a tarefa?" e "para a tarefa"
  funcionam pela voz (ADR 0150).

## 0.6.0 (03/12/2026)

- **Sessões do blog não se acumulam mais:** cada pedido de artigo ou de mudança no site deixava
  uma sessão para sempre, e a automação diária ia empilhando. Agora, publicado (ou com o PR
  mesclado ou fechado no GitHub), o pedido sai sozinho, com a cópia. E excluir uma sessão de
  cópia isolada não trava mais por dependências e build (`node_modules`, `.next`, venv): o que o
  projeto refaz sozinho não conta como alteração; um `.env` ou outro arquivo seu continua
  protegido.
- **Apps por projeto:** na página Apps, um seletor escolhe de quem são as contas: Pessoal (as suas,
  na conversa com o Zé) ou um projeto (as do cliente). As contas de um projeto valem só nas
  sessões de código dele, que passam a usar a planilha, o CRM ou o Notion do cliente sem ver as
  suas contas nem as de outro cliente. Ler livre roda direto, agir pede o seu sim pelo painel ou
  pela voz, bloqueada nunca roda. O quadro Conectores da sessão mostra os apps do projeto
  (ADR 0149).
- **Apps:** uma página nova para conectar Gmail, Notion, Google Calendar, WhatsApp e mais de 2 mil
  serviços pelo Composio, com a sua própria chave de projeto (o plano grátis basta para uso
  pessoal). Escolha o app no catálogo, dê um nome à conta (pessoal, trabalho) e faça o login no
  site do serviço; o Zé passa a usar o app nas tarefas, pela voz e pelo chat. Por padrão, ler é
  livre e agir (enviar, criar, apagar) pede o seu sim; dá para mudar por app e por ferramenta, ou
  bloquear. Contas vencidas aparecem para reconectar (ADR 0148).
- **O Zé aprende com o resultado:** no fim de uma tarefa no navegador, embaixo da resposta,
  "Funcionou?". Sim guarda o caminho como roteiro, sem nada para revisar: da próxima vez, o
  mesmo tipo de pedido roda sem a IA a cada clique e gasta bem menos. Em parte pergunta o que
  faltou, e o Zé faz assim da próxima vez; Não não guarda nada. Depois de três acertos seguidos
  ele para de perguntar, e um roteiro que falha duas vezes seguidas é pausado. Vale para
  qualquer site, inclusive tarefas que enviam o arquivo que você mandou no chat e esperam o site
  terminar (uma conversão). Em Skills, cada roteiro mostra se foi aprendido ou gravado, quantas
  vezes funcionou e os tokens da primeira vez contra a média por uso. Pela voz, "funcionou" ou
  "guarda isso" faz o mesmo (ADR 0147).
- **Arquivos nos sites:** mande um arquivo no chat e diga para anexar ("anexa esse contrato no
  cadastro"): o Zé envia ao site. O que o site gera (PDF, XML, planilha, comprovante) aparece na
  resposta dele, marcado "Do site", para baixar; o PDF que o site abriria numa aba também. Uma
  tarefa que termina sem arquivo vem com o print da tela que confirma, como comprovante. Arquivo
  mandado só para ele ler não vai a site nenhum, e o navegador só abre quando o pedido manda
  fazer algo num site (ADR 0145).
- **O Zé segue o seu comando no navegador:** quando você manda fazer algo ("tira a nota",
  "cadastra", "preenche e envia", "invente os dados até dar certo"), ele faz a tarefa inteira
  sozinho, corrige o que der erro e tenta de novo, sem pedir o seu sim a cada passo. Ele para e
  avisa só no login, no captcha, quando precisa de algo que só você tem, ou quando não consegue.
  Pagar, comprar, apagar ou cancelar continuam pedindo o sim, a menos que o pedido diga isso;
  senha, nunca. O captcha e o Assumir acontecem no player, dentro do Zérvis: a janela do
  navegador não aparece mais por cima (ADR 0143).
- **Captcha que aceita a sua resposta:** no computador, o navegador do Zé passa a ser uma janela de
  verdade, numa área de trabalho só dele no Omarchy, e não se anuncia mais como automatizado. O
  reCAPTCHA recusava até a resposta certa, porque o navegador se apresentava como robô. Num
  captcha ou login, e quando você toca em Assumir, a janela aparece e você resolve com o seu
  mouse; ao devolver, ela sai da frente. Na VPS, nada muda (ADR 0143).
- **Uma lista pelo roteiro:** mande uma planilha em CSV (ou cole as linhas) e diga o que fazer
  ("cadastra esses clientes", "tira essas notas"): o Zé monta o lote com o roteiro, mostra no
  chat as linhas e o botão ("Cadastrar 30 clientes") e só começa com o seu sim. Ele faz uma
  linha de cada vez, com pausa entre elas e o limite do site; se o site pedir captcha ou login,
  ele avisa e continua de onde parou quando você devolve; o erro de uma linha não para as
  outras, e no fim o relatório mostra o que deu erro e o motivo, com "Refazer" (ADR 0145).
- **O Zé repete um roteiro sozinho:** "Zé, a distância de Garanhuns a Petrolina" roda o roteiro
  salvo com os valores novos, sem a IA a cada clique; o player mostra "Passo 3 de 5" e os passos
  que faltam. Para não ser bloqueado: uma pausa de gente entre os passos, no máximo 30 vezes por
  hora e 200 por dia no mesmo site, e o roteiro para em captcha, login ou acesso negado (você
  assume, resolve, e ele continua do mesmo passo). Com um passo que tem efeito (emitir, enviar,
  pagar), pede o seu "sim" uma vez. Skills mostra os tokens ao gravar e a média por uso (ADR 0145).
- **Segurança nas ligações do WhatsApp:** o WaCalls passa a usar o `pion/dtls` 3.1.13, que corrige
  uma falha crítica no aperto de mão do DTLS (um par podia se passar por outro; GHSA-7c2r-jhm9-43vf).
- **O navegador do Zé vem ligado:** o Zé instala o Playwright MCP (versão e integridade fixas) e
  o liga sozinho quando a máquina tem Node e Chromium, com um perfil próprio que guarda os logins.
  Os passos de uma tarefa que não têm efeito fora da tela (abrir, ler, clicar num link, digitar
  o que você pediu, enviar uma busca) rodam sem perguntar; enviar, comprar, pagar, publicar,
  emitir, salvar e apagar continuam pedindo o "sim" (ADR 0143).
- **O navegador como um player no Início:** quando o Zé usa o navegador, a tela dele aparece na
  conversa, com o cursor, o clique e o campo que ele preenche. Três tamanhos: mini sobre o chat,
  lado a lado e tela cheia; no celular, uma barra acima do campo. Pausar, Assumir (o clique e o
  teclado vão para a página), Devolver, Parar e Fechar; no chat, o cartão com os passos.
- **Gravar um roteiro no navegador:** diga "Zé, presta atenção", toque em Gravar no player ou em
  "Gravar roteiro" em Skills, e faça a tarefa no navegador do Zé. Cada clique e campo vira um
  passo pelo nome do elemento; senha nunca é gravada. Em Concluir, o Zé propõe o roteiro num
  cartão no chat: o nome, quando usar, o que muda de uma vez para outra e como saber que deu
  certo. Salvo, ele aparece em Skills, "Roteiros do navegador" (ADR 0145).
- **A barra do navegador no celular** volta a ocupar a largura do campo (estava cortada em 80 px).
- **O cartão "Navegador" no chat** não se desmonta mais depois de abrir as Sessões: o "e mais N"
  ficava espremido por cima de "Ver navegador". As classes do player passam a ser só dele, e um
  teste vigia que nenhuma folha do painel mexa nelas.

## 0.5.2 (27/11/2026)

- **Dispensar no sino:** cada item do "Precisa de você" ganha o ×, menos a aprovação do WhatsApp.
  No lead, é o "já vi" (para de lembrar, também no celular); os outros saem da lista até mudar.
- **"Responder" não tira mais o painel do lugar:** no PC, o link para fora abre numa guia nova do
  seu navegador (o WhatsApp no WhatsApp Web), não na janela do Zé, que não tem como voltar. Fora
  do PC, numa guia nova (ADR 0142).
- **As Automações mandam no que roda sozinho:** cada automação abre em "Editar", com o nome,
  quando (dias da semana e hora, uma vez, ou um intervalo) e o que ela faz (os temas, a duração,
  o texto, "Publicar sozinho"). Pela voz, `automacao_editar` muda o que for pedido. A agenda
  aparece como gente diz ("Segunda, quarta e sexta, 9h"). Os cartões de agendar saem do
  Marketing; agendar Reels, artigos e carrosséis que publicam sozinhos passa a funcionar pela voz
  (o "publicar sozinho" do #251), e "a cada 3d" passa a valer (ADR 0141).
- **Prospecção mais enxuta:** as empresas aparecem por ramo (o da Configuração que as buscou),
  recolhidas e com a contagem no título, numa linha cada: nome, número e estado. As descartadas
  saem da lista e ficam só na contagem (continuam guardadas para ninguém receber duas vezes).
  Saem "Reunião marcada" e "Sem interesse" da página e da voz: a Prospecção cuida da primeira
  mensagem, e a conversa depois é de quem usa (ADR 0140).
- **O histórico inteiro no Início:** rolando o chat para cima, vêm as conversas dos dias
  anteriores, até a primeira; antes, o chat mostrava só o dia de hoje e esvaziava à meia-noite.
  Cada dia abre com a data ("Hoje", "Ontem", "Segunda-feira, 23 de novembro"), presa no topo
  enquanto ele passa, e a hora de cada fala mostra a data completa ao parar o mouse (ADR 0139).
- **O sino com visto e lido:** o número conta só o que é novo e zera ao abrir o sino; cada item
  fica com um ponto até ser clicado, e "Marcar todas como lidas" tira todos. Os avisos do Zé da
  última semana ficam no sino, por dia. As marcas ficam no Zé: o computador e o celular veem o
  mesmo (ADR 0139).
- **Visuais no chat:** o Zé monta apresentações, diagramas, gráficos e painéis animados, com
  controles que mudam os números na hora, e o chat mostra cada um num cartão que abre em tela
  cheia e se baixa em HTML, PNG ou PDF. Rodam isolados, sem rede e sem acesso ao painel
  (ADR 0138).
- **Enquadramento no PC:** com o menu recolhido (ou aberto), a coluna das páginas fica no meio da
  área, sem sobrar tudo à direita. As páginas de tela cheia (Sessões, Autodesenvolvimento) ocupam
  a altura inteira, com o texto no tamanho certo: a barra de uso da Memória passou a se chamar
  `.ocupacao` e não pega mais o conteúdo dessas páginas.
- **Imagem e arquivo no chat:** o "+" do campo (ou colar, ou arrastar) anexa imagens, PDF e texto,
  até 5 por mensagem e 20 MB cada; o chat mostra a miniatura ou o nome. O Zé lê só o que foi
  anexado (a ferramenta nova `anexo_ler`): vê a imagem e lê o texto do PDF. Os anexos ficam 30
  dias na pasta de dados do Zé (ADR 0137).
- **O Início é a conversa com o Zé:** o chat abre no Início, com a saudação, o campo de escrever
  (microfone e enviar) e sugestões quando o dia começa; ao lado, o que precisa de você, o que o
  Zé está fazendo, o foco e os números de hoje. A Conversa sai do menu, e o endereço antigo leva
  ao Início (ADR 0136).
- **Ajustes mais limpos:** cada assunto é um cartão com o ícone, o título, uma linha de descrição e
  a lista dos ajustes; os cartões se encaixam em colunas, sem buracos. A busca mostra só os
  ajustes com o nome buscado e acha o assunto também pelo que não cabe na descrição ("n8n",
  "Deepgram", "assinatura"). O mapa de contratos ignora o tempo relativo nos nomes ("41 d").
- **Ajustes num lugar só:** um item Ajustes no rodapé do menu abre a página com todos os assuntos
  (Voz, Modelos, Perfil, Conectores, Redes sociais, Marketing, Prospecção, Atualizações) e uma
  busca; cada ajuste leva ao cartão certo da página dele (ADR 0135).
- **Marketing em abas:** Visão geral (o que espera o seu sim e as métricas), Blog, Vídeos,
  Instagram e Ajustes. Os ajustes saíram dos cartões de trabalho e ficam por assunto (Site e
  blog, Vídeos, Instagram, Marca, Chaves e contas); os cartões de criar mostram o pedido pela voz
  (ADR 0134).
- **Início pela voz e central de avisos:** o anel do Zé, pedidos de exemplo, "Precisa de você"
  (aprovações, leads, sessões paradas, prospecção, vídeos e posts para revisar, melhorias e
  versão nova, cada um com o botão que resolve) e "O Zé agora". O sino no topo conta o que
  espera você e guarda os avisos de hoje; o aviso do Zé entra na tela com o anel e Fechar. O Zé
  responde "o que precisa de mim?" pela voz (ADR 0133).
- **Painel com a identidade nova:** menu por áreas com ícones, que recolhe para só os ícones; a
  barra do topo com o Zé (o estado e o modo de fala), Conectar voz e Falar em toda página; a fonte
  Geist e um visual escuro sólido, sem vidro; avisos entrando pela direita (ADR 0132).
- **Notificações e foto do Zé Voz:** as notificações ganham a cor do Zé e textos curtos ("Sem
  conexão. Nova tentativa em 5 s."); a foto da câmera abre em tela cheia com "Fechar" e
  "Compartilhar" no mesmo visual das telas (ADR 0131).
- **Zé Voz com cara de produto:** o app ganha as cores do painel e três telas: Parear (os passos
  e o erro embaixo do campo), Início (o Zé no centro mostrando se está ouvindo, pensando ou
  falando, o modo de ouvir e o botão que muda com o estado) e Ajustes (escuta de perto com o
  nível do microfone, áudio, atualização e desconectar). O Zé passa a mandar o estado pelo canal
  de voz (ADR 0131).
- **Ícone do Zé no celular:** o Zé Voz e o painel instalado no celular passam a usar o ícone do
  painel, recortado no formato de cada celular e de uma cor nos ícones temáticos do Android 13+;
  as notificações também.
- **Prospecção que fala com quem atende:** no número da loja, a mensagem pede para encaminhar ao
  dono, pelo nome; a saudação automática do WhatsApp Business não conta como resposta nem vira
  lead; "manda a próxima agora" pela voz sai pela fila, dentro do limite do dia (ADR 0130).
- **Avisos da Prospecção e do Instagram:** vão à central de avisos, com prioridade; os urgentes
  (prospecção pausada, Apify sem crédito, alguém querendo falar com você no direct) chegam também
  ao seu WhatsApp (ADR 0130).
- **Mensagem da prospecção com convite e agenda:** diz o que você faz, por que a empresa foi
  escolhida e convida para o diagnóstico, com o link de agendamento e as vagas, se houver; mudar a
  estratégia reescreve as mensagens que ainda não saíram (ADR 0129).
- **O Zé conhece todas as suas páginas:** pela voz, ele diz o que está acontecendo na Prospecção
  (envios, aprovações, respostas) e age nela, lista as Empresas, conta o funil do Instagram e
  busca qualquer acontecimento na Atividade; página nova sem lugar no mapa não passa (ADR 0128).
- **Prospecção sem cara de disparo:** horários sorteados, até 5 por dia, nada é reenviado se o Zé
  cair no meio e duas recusas na semana pausam a prospecção (ADR 0127).
- **Prospecção:** a página nova acha empresas da cidade no Google Maps (Apify), identifica quem
  decide pelo quadro de sócios da Receita e envia a primeira mensagem ao dono pelo WhatsApp, no
  máximo algumas por dia, em dias úteis, com aprovação ou sozinho; a resposta vira aviso (ADR 0127).
- **WhatsApp sem recusa por tamanho:** mensagens com mais de 1.200 caracteres vão em partes, em vez
  de serem recusadas inteiras (ADR 0127).
- **Publicar sozinho:** as automações de Reels, de artigos e a nova de carrosséis têm a opção
  "Publicar sozinho": pronto, vai ao ar sem esperar a aprovação; cada publicação fica na
  Atividade e vira aviso. Nova agenda "Segunda, quarta e sexta". A trava de temas também
  considera os vídeos feitos antes dela (ADR 0126).
- **Vídeos sem tema repetido:** cada vídeo guarda o processo e o assunto; nos vídeos em que o Zé
  escolhe o tema, ele não repete o processo dos dois últimos nem um assunto já feito (ADR 0125).
- **Fala que se entende ouvindo:** frases completas, conectivos entre as partes, pausas longas no
  gancho, na conta e na virada; a solução é mostrada como fluxo animado, com o logo de cada
  ferramenta; a duração bate com a pedida; nada de ícone gigante sozinho na tela (a coisa real
  em foto ou a frase); a automação aparece usando o sistema que a empresa já tem (ADR 0125).
- **Capa do Reels sobre o tema:** uma peça à parte do vídeo, com o título do tema enorme, o ícone
  e o seu retrato fundido no fundo da marca; vai ao Instagram como capa (ADR 0123).
- **Roteiros que resolvem:** gancho com imagem e frase de impacto, a história de uma empresa com
  a conta na tela e a solução de quem fala ("a gente faria"), a ponte para outros negócios e o
  convite pela palavra do problema ("comenta COBRANÇA"); temas de qualquer processo da empresa;
  sem passo a passo; a duração bate com a pedida (ADR 0123).
- **Fotos do Pixabay nos vídeos:** com a chave no cartão Vídeos, as fotos vêm primeiro do Pixabay
  (sem crédito); sem ela, segue o Commons. Fotos com gente ou de arquivo ficam de fora (ADR 0124).
- **Contas ignoradas no Instagram:** no cartão Comentários do Instagram, uma lista de contas
  (amigos, família) que nunca recebem resposta automática: nem no comentário, nem no direct.
- **Marketing mais leve:** as prévias dos vídeos só baixam o MP4 quando você dá play (antes,
  cada abertura da página baixava todos os vídeos inteiros); o cartão Comentários do Instagram
  não lista mais quem comentou ou mandou mensagem, só as conversas que o Zé passou para você.
- **Projetos 3D e Marketing abrem na hora:** a lista de projetos não varre mais a `.venv` nem
  os caches de cada projeto (de quase um segundo para milésimos); no Marketing, os PRs abertos e
  as métricas chegam depois da página, sem segurá-la, e as vozes dos vídeos pedem ao Fish só as
  suas (uma consulta, não duas).
- **Comentários respondidos na hora:** com os webhooks da Meta configurados em Marketing, cada
  comentário e mensagem no direct chega ao Zé no momento em que é feito; a conferência a cada
  dois minutos vira uma rede de segurança de 30 em 30 (ADR 0122).
- **Legenda do Reels sem lista de fontes:** os vídeos só usam fotos livres que dispensam o
  crédito (domínio público, CC0), e a legenda não leva mais "Fotos: ..." (ADR 0121).
- **Qualidade da voz dos vídeos:** o cartão Vídeos escolhe o modelo do Fish do vídeo (S2.1 Pro,
  Drama 3, S2 Pro ou o grátis), independente do da voz do Zé na página Voz.
- **As escolhas do cartão Vídeos ficam guardadas** (para quem, duração, diretor, estilo, voz e
  narração), e valem também para os vídeos agendados e os pedidos pela voz; os ajustes da conversa
  no direct se salvam ao sair do campo.
- **O fim dos vídeos convida para a conversa:** "comenta o seu ramo que eu te chamo no direct e te
  mostro como automatizaria a sua empresa", sem palavra-chave nem brinde técnico (ADR 0120).
- **Comentários do Instagram viram conversa:** ligado em Marketing, todo comentário novo recebe
  uma resposta e uma mensagem no direct que puxa o diagnóstico do negócio (ADR 0118).
- **Conversa no direct até a reunião:** quando a pessoa responde, o Zé entende o negócio e manda o
  link de agendamento; passa a conversa para você quando precisa, com o resumo (ADR 0119).
- **Paleta dos vídeos de um site:** cole um endereço e o Zé tira as cores do site (fundo, texto e
  destaques, exatos) para os vídeos; a tela inteira na cor aparece no máximo uma vez (ADR 0117).
- **A copy manda na tela:** cada coisa dita vira imagem real na palavra (logos de marcas, fotos
  livres ou da marca, prints de site); o Editorial usa as cores da marca, com um sistema de tipo
  e layout; sai o "caos virando ordem" (ADR 0115).
- **Linhas e entrega:** vídeos para empresários ou sobre uma ferramenta, sempre fechando com
  "comenta PALAVRA" e a entrega prometida, que o painel mostra (ADR 0116).
- **Estilo Editorial nos vídeos:** papel, cartões brancos, legenda serifada palavra por palavra,
  uma lista cujo cartão fica e só troca o conteúdo, com um placar que acende a cada item, e o
  fecho "comenta". O crédito das fotos livres vai só na legenda (ADR 0114).
- **Vídeos menos repetitivos:** oito formatos editoriais (POV, mito, erro, lista...), ganchos com
  técnica, um corte a cada 2 a 4 s, palavras em cortes e carimbo, fecho alternativo, música que
  muda a cada vídeo e som nas transições. **Voz do vídeo** escolhida no cartão Vídeos (ADR 0113).
- **Fotos nos vídeos:** as fotos da marca e fotos livres da Wikimedia, em tela cheia, como polaroid
  ou numa janela com um ícone; o crédito vai na tela e na legenda. Sem foto que sirva, a cena vira
  um ícone (ADR 0112).
- **Vídeos automáticos:** o Zé cria os vídeos na agenda (temas seus ou escolhidos pelo site e
  pelos artigos), avisa no app e publica no Instagram só com a sua aprovação. O diretor vê os
  últimos vídeos e muda a receita a cada um (ADR 0111).
- **Edição dos vídeos:** as cenas entram de jeitos diferentes (desfoque, queda, cortina, giro em
  perspectiva), a câmera dá um soco na palavra de destaque em vez de um zoom lento, as transições
  têm causa (íris do ponto em foco, zoom através, chicote, a cor da marca inundando a tela), o logo
  aparece em 3D girando no fecho, e a legenda destaca a palavra da vez numa pílula (ADR 0110).
- Vídeos: os 1.539 ícones da Lucide, achados pelo objeto que a fala diz; transições de cena
  inteira (carta, baralho, cubo e fatias) e fundo escuro, claro ou na cor da marca por cena (ADR 0110).

- **Reels no Instagram:** o vídeo pronto ganhou "Publicar no Instagram" em Marketing. Ele vai
  como Reels, com a legenda que o Zé escreveu, e o link aparece no cartão. Também dá para pedir
  "faz um vídeo sobre X" pela voz, pela Conversa ou pelo WhatsApp; publicar sempre pede o seu
  "sim" (ADR 0109).

- **Vídeos com direção:** o Opus 5.5 passa a dirigir os vídeos (objetivo, público, composição,
  câmera e transição de cada cena) e o tempo de cada palavra vem da própria voz, medido pelo
  Deepgram: a legenda e o que entra na tela caem na palavra certa. A tela não repete mais a fala,
  as cenas ganharam movimento de câmera e transições de verdade, e dá para escolher a duração
  (15 a 60 s) e o modelo que dirige (ADR 0107).
- **O Zé nos grupos das empresas:** no grupo de uma empresa ligada, o Zé responde quando é chamado
  (uma menção ao número dele, "Zé," no começo da mensagem ou uma resposta a ele), só com o que
  está em "O que o grupo pode saber" e nos arquivos da vitrine. Pedido de ação não é feito: ele
  responde "Encaminhei para o gestor." e o pedido chega a você, falado e no seu WhatsApp
  (ADR 0108).

- **Vídeos em Marketing:** o Zé cria Reels explicativos com a sua marca, sobre qualquer tema ou a
  partir de um artigo do blog. Ele escreve o roteiro, narra com a voz escolhida em Voz e monta o
  vídeo com cenas animadas, legenda palavra por palavra e trilha própria, em uns 5 minutos. Você
  assiste no cartão Vídeos, refaz com um ajuste ou baixa. O visual vem de estilos: o Zé traz o
  "Zérvis", e qualquer um pode criar o seu (ADR 0106, `docs/video/README.md`).

- **Empresas:** a página nova, em Trabalho, cadastra as empresas que você gere, cada uma com o seu
  grupo de WhatsApp (dos grupos em que o número do Zé está), a pasta do projeto e a vitrine, onde
  fica o que pode ser mostrado a ela. Por enquanto, só o cadastro: nada é enviado aos grupos
  (ADR 0105).

- **Uma conversa só, com a aprovação no painel:** o Zé do WhatsApp sabe o que foi dito pela voz
  e pelo painel, e o da voz sabe o que foi dito pelo WhatsApp; na Conversa, os pedidos de lá vêm
  marcados "WhatsApp". O que você pedir pelo WhatsApp com efeito aparece na Conversa com
  **Aprovar** e **Negar** e só roda se aprovado ali, em até 10 minutos. Anotar na memória passa
  direto (ADR 0104).

- **Áudio na conversa com o Zé:** o áudio que você manda do seu número ao Zé pelo WhatsApp é
  transcrito e respondido como uma mensagem escrita (ADR 0103). Usa a chave do Deepgram da
  escuta. Os áudios dos outros contatos continuam sem ser baixados.

- **Conversa com o Zé pelo WhatsApp:** conecte um número para o Zé e informe o seu em "Conversa
  com o Zé", na página Redes sociais. A mensagem do seu número ao número do Zé vai a ele, e a
  resposta chega na mesma conversa, com notificação, mesmo com o computador bloqueado. Ações com
  efeito continuam pedindo a voz ou o painel (ADR 0102). Por enquanto, só texto.
- **Conversa com o Zé sem aviso a mais:** depois de cada resposta, o Zé mandava "Por enquanto,
  só mensagens de texto." por causa das mensagens de controle que o WhatsApp envia junto. Agora
  o aviso sai só para áudio, foto, vídeo, documento ou figurinha.
- **Mensagens do WhatsApp sem espera:** cada mensagem chega ao Zé na hora, e não mais em lotes
  a cada 5 segundos.

- **Câmera ao vivo, as 3 lentes:** as lentes 2 e 3 mostravam a imagem da lente 1, porque o RTSP
  desta câmera só traz a primeira. Agora cada lente vem pelo protocolo dela, como no app iCSee, e
  "Todas" mostra as três lado a lado (ADR 0101).

- **Câmera ao vivo:** a página Câmera mostra o vídeo de cada lente, em qualidade alta (720p) no
  PC e leve fora dele, só enquanto a página está aberta (ADR 0101). Precisa do ffmpeg.

- **Foto de reserva da câmera:** quando a câmera não entrega a foto pelo protocolo dela, o Zé
  tira pelo vídeo, agora em 720p. Antes, essa reserva falhava sempre.

- **Imersão de qualquer aparelho:** com o Zé numa VPS, a aba Imersão mostra o Zé animado e os
  cards no navegador de quem abre o painel, sem câmera (ADR 0100). Do PC, nada muda; no celular,
  segue o holograma leve.

- **Cards apresentados aparecem:** quando o Zé apresentava um card novo (o diff de uma skill para
  aprovar, por exemplo), o palco destacava o anel do Zé no lugar dele. Agora o card abre.

- **Live sem gasto no silêncio:** com o app ou o navegador conectado no Ao vivo, o áudio só vai
  ao Deepgram quando há fala; depois de 2 minutos em silêncio, a conexão fecha e abre de novo
  quando você volta a falar, sem perder a primeira palavra (ADR 0099).

- **Atualização bloqueada explicada:** quando uma melhoria do próprio Zé está só neste
  computador, a página Atualizações mostra "Bloqueada", o que está só aqui, quantas mudanças
  esperam na origem e o botão para abrir o PR a mesclar. O Zé avisa uma vez quando isso segura
  uma atualização.

- **Memória com validade:** uma entrada que termina em "· até DD/MM/AAAA" sai da memória no dia
  seguinte e vai para o arquivo; a página Memória a marca como "Vencida". Um fato sobre você que
  o Zé aprende sozinho só entra com a sua frase que o sustenta; sem ela, vira sugestão (ADR 0098).

- **O Zé gasta menos para pensar:** cada chamada ao modelo levava a descrição de todas as ~100
  ferramentas; agora as mais usadas ficam à mão e as outras são achadas quando precisa, com as
  mesmas ferramentas e a mesma resposta. E a via rápida que bate no limite da conta espera a
  janela renovar, em vez de atrasar cada pedido (ADR 0097).

- **O Zé pelo Docker numa VPS:** uma alternativa ao instalador, com tudo o que é seu num volume e
  as sessões de código presas no contêiner. `docker compose up -d --build` e o primeiro acesso
  pelo endereço seguro, como no instalador (docs/vps.md, ADR 0096).

- **Placar da versão:** o placar publicado mostra a versão atual e avisa quando a última rodada de
  avaliação é de uma versão anterior; publicar uma versão sem regerá-lo não passa no `make check`.

- **Latência da voz medida direito:** o tempo do modelo conta até a primeira palavra da resposta,
  não até o "Só um momento." (que saía sempre aos 3 s), e falar por cima no Ao vivo não conta mais
  como falha. O placar mostra o tempo do modelo por caminho.

- **O Zé não se interrompe com a própria voz:** com headset ou caixa de som, a fala dele chegava
  ao microfone e disparava o "Ei Zé" no meio da resposta, com o bipe. Agora, quando o chamado é
  só a fala dele voltando, ele segue falando; o seu "Ei Zé" por cima continua interrompendo
  (ADR 0095).

- **Copiar de uma sessão para outra:** abrir uma sessão não troca mais o que você copiou pela
  última cópia antiga do histórico dela.

- **Copiar do agente em tela cheia:** quando o Claude Code copia a seleção ("copied N chars to
  clipboard"), o texto agora chega à área de transferência do seu computador. Antes, o Ctrl+V
  fora do painel trazia o que estava copiado antes.

- **Copiar do terminal das sessões:** com texto selecionado, Ctrl+C (Cmd+C no Mac) copia para
  usar fora do terminal; sem seleção, continua interrompendo o agente.

- **Colar no terminal das sessões:** Ctrl+V (Cmd+V no Mac) cola o texto do seu computador no
  terminal, e a imagem colada sobe para a pasta da sessão e entra no pedido, como ao arrastar.
  Antes, o Ctrl+V ia ao agente, que procurava a área de transferência do servidor.

- **Métricas do site:** em Marketing, "Métricas do site" mostra os últimos 28 dias do Google
  (cliques, impressões, as buscas que trazem gente) e das visitas (visitantes, páginas mais
  vistas, tempo médio), pelo Search Console e pelo Google Analytics, só leitura. Pela voz: "o
  blog está sendo lido?", "quantos clicaram no WhatsApp?". A configuração está em
  `docs/metricas-site.md` (ADR 0094).

- **Carrossel com visual:** cada slide pode ganhar um ícone, um fluxo de passos, um "antes e
  depois", uma lista ou uma conversa ilustrativa, desenhados com as cores da sua marca. Em
  Marketing, "Fotos da marca" guarda as suas fotos, e o Zé escolhe uma para a capa quando
  combina com o tema (ADR 0093).

- **Posts do Instagram:** em Marketing, o Zé cria um carrossel (de 3 a 7 slides e a legenda) a
  partir de um tema ou de um artigo do blog, com o logo, as cores e as fontes da sua marca. Você
  vê a prévia, pede ajuste ("deixa o slide 2 mais curto") e aprova; só então ele publica no
  Instagram e mostra o link. A paleta vem do site e pode ser trocada em "Marca". Pela voz: "cria
  um post sobre X" (ADR 0093).

- **Renomear sessões:** o ✎ ao lado do nome da sessão (ou "Zé, chama a sessão X de Y") troca o
  nome, e o Zé passa a achar a sessão por ele. O nome aparece inteiro, em até duas linhas na
  lista, e um nome longo é cortado no fim de uma palavra, com até 80 caracteres. O pedido de
  marketing não corta mais o tema no meio.

- **Correção: o menu "Fala" com sessão trabalhando.** Enquanto uma sessão trabalhava, o painel
  fechava todos os menus abertos a cada segundo, e não dava para trocar de Silencioso para
  Normal ou Live. Agora só os ajustes da própria sessão ficam travados.

- **Aprovação falada curta:** quando uma sessão pede aprovação para um comando ou uma edição, o
  Zé diz só "Tem uma aprovação do pedido X. Aprovo?", sem ler o comando. O detalhe fica no
  painel (ADR 0039).

- **Sessões protegidas sem interrupção:** o Zé aprova sozinho, em silêncio, os comandos e as
  edições que ficam presos na cópia do projeto, e registra cada um na Atividade. O perigoso, os
  conectores (que agem fora, como publicar um fluxo), as perguntas e os planos continuam pedindo
  o seu sim. Desliga com `oficina.aprovar_sozinho = false` (ADR 0039).

- **Sessões de código pela voz de verdade:** o comando longo ou composto que a sessão pede passa
  a ser dito pelo que faz ("quer rodar um comando que lê arquivos e roda o npm. Aprovo?") e se
  aprova com "sim" ou "aprova tudo". Só o perigoso (apagar em massa, `sudo`, `push --force`)
  continua na tela. Numa sessão protegida, ler arquivos não pede mais aprovação (ADR 0039).
- **Marketing:** a sessão do artigo instala com o comando que o site declara, um comando por
  vez, para rodar sem pedir aprovação.

- **Blog no piloto automático:** em Marketing, "Artigos automáticos" (ou "Zé, escreve dois
  artigos por semana") agenda os artigos. O Zé escreve sem parar para pedir aprovação, abre o PR
  sozinho e avisa. Com o seu "aprovado" ("Publicar" no painel), ele tira o rascunho, encaixa as
  suas respostas às perguntas de experiência, se houver, publica direto na branch do site e avisa
  quando o deploy termina ou se ele falhar (ADR 0092).

- **Marketing: o site se declara ao Zé.** O blog passa a vir do `zervis.json` na raiz do site: o
  manual, a pasta dos artigos, o modelo, o comando que valida e os campos do cabeçalho. Nada de
  um site em particular fica no Zé (`docs/integrar-site.md`).

- **Marketing:** a aba nova cuida do site e do blog. Aponte a pasta do site e a branch base; em
  "Escrever artigo" ou "Mudar o site", uma sessão faz o trabalho numa cópia isolada, seguindo o
  manual do blog do próprio site, e "Abrir PR" leva ao GitHub como rascunho. Você revisa no
  preview e publica no merge. Também pela voz: "escreve um artigo para o blog" (ADR 0091).

- **Pelo app, o Zé espera você terminar:** a espera depois de uma pausa segue a opção "Espera" da
  página Voz (Rápida 0,4 s, Normal 0,8 s, Longa 1,2 s). Antes eram 0,4 s em todas, e em
  novembro 343 de 969 falas ao vivo foram fechadas no meio.
- **No PC, o vídeo no fone não chama o Zé:** o volume mínimo do "Ei Zé" se ajusta à sua voz no
  microfone do computador, depois de dez chamados. De 09 a 13/11, 46 das 108 ativações no PC não
  viraram pedido; abaixo de -30 dBFS, foram 30 de 40.

- **O Zé aprende sem esperar aprovação:** o fato novo que ele aprende numa conversa, sobre você
  ou sobre o ambiente, entra na memória sozinho e aparece na página Memória com "Aprendido",
  para remover se não servir. Trocar ou tirar algo da memória e criar ou corrigir skill continuam
  pedindo o seu sim (ADR 0090).
- **Sessões protegidas por padrão:** toda sessão nova (painel, voz, Projetos 3D, atendimento e
  autodesenvolvimento) nasce protegida, com o agente enxergando só a pasta do projeto. Para uma
  sessão sem proteção, desmarque "Protegida" no painel ou peça pela voz. Sem o bubblewrap, a
  sessão nasce sem proteção e o painel mostra "Indisponível". As sessões que já existem não
  mudam (ADR 0074).

## 0.5.1 (13/11/2026)

A sexta versão publicada: os aparelhos da casa numa seção só (câmera, impressora 3D e Modo TV),
e quem instala do zero recebe a versão publicada, não a `master`.

- **Câmera: a foto fica no celular.** A foto de quem passa é salva sozinha na galeria do celular
  (Imagens/Zervis), com a hora em que foi tirada e "Compartilhar". Se o app estava desconectado,
  ela espera e chega assim que ele conectar.
- **Correção: a página da câmera abre de novo.** Ela usava a conversa pela câmera sem declarar o
  serviço, e o painel recusava. Um teste novo confere, em todas as páginas, que cada serviço
  usado está declarado.
- **Dispositivos:** a câmera, a impressora 3D e o Modo TV saíram das abas próprias, de Projetos
  3D e de Perfil, e foram para uma seção só. Ela mostra os aparelhos adicionados, com o estado de
  cada um, e "Adicionar dispositivo". Quem não tem nenhum não vê aba de aparelho. Por voz:
  "quais dispositivos você tem?" (ADR 0089).
- **Quem instala recebe a versão publicada:** o `git clone` traz a `master`, que é
  desenvolvimento. Agora, numa instalação nova, o instalador volta para a última versão publicada
  antes de instalar. `--desenvolvimento` fica na `master`, e reinstalar um Zé que já existe não
  mexe na versão (ADR 0089).
- **Câmera: fotos só das lentes que você escolher:** em "Lentes com fotos por movimento", a lente
  em que a câmera detecta "pessoa" sem ninguém na imagem deixa de mandar foto.
- **Câmera: falar com você:** se quem está na câmera pedir para falar com você, o Zé pergunta pelo
  app ("Pode atender?") e, com o seu "sim", a câmera vira uma ligação com o celular. Sem
  resposta, ele anota o recado.
- **Conversa pela câmera:** "Atender pela câmera" (painel, ou "Zé, atende a porta") abre uma
  conversa ao vivo com quem está na entrada. Fala pelo alto-falante da câmera e ouve pelo
  microfone dela. O Zé de lá roda isolado na Central, sem ferramentas nem memória, com um prompt
  que não conta nada da casa e só anota recados. O resumo e as falas ficam no painel.
- **Câmera: a foto do movimento no celular:** cada pessoa que passa chega no app Zé Voz como
  notificação com a foto e a lente, sem o Zé falar nada. Desliga em "Enviar ao celular".
- **Câmera: girar a lente invertida:** no cadastro da câmera, "Girar imagem 180°" por lente.
  A foto dessa lente sai de pé, com a hora legível no alto.
- **Câmera de vigia:** quando a câmera iCSee detecta movimento ou uma pessoa, o Zé guarda uma
  foto com a data e a hora, da lente que viu. Ele não fala nem manda nada ao celular sem pedido.
  Na seção Câmera do painel ficam o cadastro, a galeria e o botão "Tirar foto agora". Por voz,
  "me mostra a câmera".
- **Zé Voz ouve só você:** a escuta de perto (ligada por padrão) só aceita quem fala junto do
  microfone do celular, como numa ligação; conversa da sala, TV e rua ficam de fora. Com fone,
  passa tudo. Na tela do app, o nível do microfone ao vivo e o mínimo para ouvir, e a opção de
  ouvir o Zé pelo fone da orelha.
- **A foto da impressora no celular:** "me manda uma foto da impressão" e a foto chega como
  notificação no Zé Voz (tocar abre inteira) ou abre no painel, no navegador. Os avisos da
  impressora com foto (erro, primeira camada, fim) também chegam com ela.
- **Dois aparelhos sem briga:** quando outro aparelho assume a voz, o primeiro não reconecta mais
  sozinho; mostra "Voz em uso em outro aparelho" e "Retomar".

- **O Zé de olho na impressora:** ele fica ligado à impressora o tempo todo e avisa na hora, com o
  motivo: pausou porque o filamento acabou, falhou, terminou, a primeira camada ficou pronta. Vale
  até para impressões que não foram mandadas por ele. Num erro, tira uma foto pela câmera da
  impressora; "Ver câmera" no painel e "me mostra a impressora" pela voz.
- **Imprimir mais seguro:** o Zé liga o suporte sozinho quando a peça tem partes no ar, e o
  painel mostra o fatiamento camada por camada antes de imprimir.

- **Imprimir de verdade:** o envio para a impressora travava no fim e o Zé desistia sem começar a
  impressão, com o arquivo já no cartão. Agora o envio termina em segundos e a impressão começa.

- **Imprimir pelo Zé:** a aba Projetos 3D acha a impressora Bambu Lab na rede, mostra o status e
  o filamento de cada bandeja, fatia a peça dizendo o tempo e os gramas, e imprime com o seu sim
  (pela voz ou confirmando no painel). Quando a impressão termina, o Zé avisa.
- **Modo TV:** peça pelo celular "mostra na TV o suporte de celular" e a peça aparece na TV da
  sala, sólida e girando, com o nome e as medidas; o anel pulsa enquanto o Zé fala. Liga em
  Perfil → Modo TV, com a página do Zé como página inicial do navegador da TV.

- **Projetos 3D:** uma aba nova (em Trabalho) para peças e artes de impressão 3D. Peça "cria um
  suporte de celular em 3D" ou crie pelo painel, com uma imagem para as artes: o Zé abre uma
  sessão que modela a peça e entrega os STLs na pasta do projeto, com as medidas na aba. A peça
  aparece como sólido na Imersão, de frente ou de pé.

- **Os formulários das sessões pela voz:** quando uma sessão do Claude pergunta algo com opções, o
  Zé lê a pergunta e as opções e você responde falando ("a segunda", o nome da opção ou "outra
  resposta: ..."); no painel, um botão por opção. A aprovação do plano também segue pela voz.
  Antes, o Zé dizia que aprovou e o formulário ficava parado no terminal.

- **A abertura completa:** ao abrir o programa, o Zé apresenta e lê sozinho a hora, o clima com a
  curva do dia, a agenda numa linha do dia, o Foco, as sessões, o WhatsApp, o Instagram (com as
  visualizações das últimas publicações) e as manchetes, em cards com gráficos pequenos.
- **Os avisos esperam a abertura:** nada mais entra no meio da apresentação; a oferta vem no fim,
  sem repetir "um aviso, um aviso e um aviso". As falas da própria abertura não voltam mais como
  aviso fora de hora, e a música dela não é confundida com o "Ei Zé".
- **A abertura em cenas:** o dia agora vem em cinco cenas, agrupadas como o menu: Agora (hora e
  clima), Hoje (agenda e Foco num mostrador do dia), Redes sociais (WhatsApp e Instagram juntos),
  Atividade (o que o Zé fez) e Pendências (o que espera você, com a seção de cada item). Cada cena
  entra grande enquanto o Zé fala dela e encaixa num mosaico; as manchetes passam numa faixa. O Zé
  avisa quando chove na hora de um compromisso e não lê mais números de telefone.
- **A abertura sem "O resto está na tela":** o Zé fala cada cena inteira, com falas mais curtas; o
  detalhe fica no painel.
- **A abertura com o dia inteiro:** ao abrir o programa, ela não começa mais antes de o Zé buscar o
  clima, o Instagram e as manchetes (abria só com três cards).
- **As cenas no ritmo da voz:** quando o Zé explica algo na tela, cada parte aparece quando ele
  chega a ela na fala, em vez de correr na frente e limpar a tela enquanto ele ainda fala.
- **O Zé com a qualidade do laboratório:** o macaco holográfico ganhou o brilho de verdade, as
  cores certas e mais resolução, e ocupa mais o espaço dele no anel.

## 0.5.0 (11/11/2026)

A quinta versão publicada: o Zé mais seguro e mais fácil de manter. Fecha a Fase B do
[plano de maturidade](docs/plano-maturidade.md). Destaques:

- **Sessões protegidas:** na Nova sessão, a opção "Protegida" faz o agente (Claude ou Codex) rodar
  no bubblewrap, enxergando só a pasta do projeto. As chaves SSH, o resto da configuração, os
  dados do Zé, as outras sessões e os outros processos da máquina ficam fora.
- **Os segredos ficam com o Zé:** nenhum agente recebe os tokens de outros serviços que estão no
  seu ambiente. Os conectores com senha passam pela ponte do Zé, e o agente leva só uma chave da
  sessão, que deixa de valer quando o terminal fecha.
- **Texto de terceiros não manda no Zé:** depois de ler uma mensagem do WhatsApp, uma página ou
  uma ligação, nada que mude algo acontece sem o seu sim falado. Uma bateria de 570 tentativas de
  injeção roda a cada mudança, com zero ações executadas.
- **Código mais fácil de manter:** nenhum módulo passa de 800 linhas, e o painel virou módulos
  ES, sem variáveis globais divididas entre arquivos.

O detalhe de cada mudança:

- Segurança: quando uma ferramenta devolve texto de terceiros (WhatsApp, ligações, internet,
  Instagram, histórico, a resposta de uma sessão de código, conectores), o turno vira "de fora"
  até o fim. Nele, tudo o que muda algo pede a aprovação falada, inclusive o que antes era livre,
  e a política de risco não libera nada sozinha. Vale para os três cérebros (ADR 0073).
- Segurança: `tests/test_bateria_injecao.py`, no `make check`, faz um cérebro que obedece a
  qualquer texto de fora tentar cada ação do Zé depois de cada fonte: das 570 combinações,
  nenhuma executa sem o sim falado.
- Sessões: a sessão protegida roda o agente no bubblewrap, com o sistema só para leitura e a
  pasta pessoal vazia. Voltam o projeto, a pasta da sessão e o login do agente (com escrita) e o
  que faz os programas rodarem (só leitura). `git push` por SSH e `gh` não funcionam lá dentro,
  de propósito. Ligada sessão por sessão (ADR 0074).
- Sessões: na sessão protegida, o `/run/user` (D-Bus, chaveiro, ssh-agent, gpg-agent) fica
  vazio, e o agente não vê os outros processos da máquina.
- Sessões: o agente recebe o ambiente sem as variáveis de segredo do Zé, protegida ou não; leva
  só o próprio login (ADR 0075). Antes, um token do n8n chegava a todas as sessões.
- Sessões: um conector do projeto com segredo passa pela ponte do Zé no painel. O segredo fica no
  processo do Zé, as ferramentas bloqueadas não aparecem nem rodam, e a chave da sessão só abre
  os conectores daquele projeto, enquanto o terminal está aberto (ADR 0076).
- Sessões: no Arch, a sessão protegida não abria (`Can't mount on symlink destination`); e o
  Codex instalado pelo instalador dele não abria protegido.
- Arquitetura: `sessoes.py`, `estados.py`, `laco.py`, `rapido.py`, `whatsapp.py` e `ligacao.py`
  divididos sem mudar comportamento; `tests/test_tamanho_dos_modulos.py` não deixa nenhum módulo
  passar de 800 linhas.
- Painel: cada arquivo é um módulo ES, com o estado compartilhado num lugar só e as páginas
  carregadas sob demanda, sem build (ADR 0077).

## 0.4.0 (09/11/2026)

A quarta versão publicada: o Zé mais confiável e medido. Fecha a Fase A do
[plano de maturidade](docs/plano-maturidade.md). Destaques:

- **Reiniciar o Zé não derruba as sessões:** os agentes (Claude e Codex) rodam num supervisor à
  parte e voltam ao painel com a mesma tela depois de uma atualização, um ajuste ou uma queda.
- **Nada se perde num reinício:** as automações retomam o que ficou no meio, e os avisos,
  pendências, leads e ligações ficam num banco que não perde escrita.
- **Voz:** o pedido não fica mais preso esperando um minuto quando o botão "Falar" ficou travado.
- **Placar público:** a nota do Zé por área (93% na primeira rodada), a latência da voz por
  caminho e o gasto em tokens, em [docs/placar.md](docs/placar.md).
- **Quanto cada coisa gasta:** cada pedido e cada tarefa das sessões mostra os tokens na Atividade.

O detalhe de cada mudança:

- Sessões: reiniciar o Zé (atualização, ajuste, queda) encerrava todas as sessões no meio do
  trabalho. Agora os terminais ficam num serviço próprio (`zervis-oficina`), e o Zé reencontra
  cada um ao subir, com a mesma tela e sem repetir avisos (ADR 0068).
- Sessões: quando o Claude pergunta se retoma a conversa anterior, o Zé avisa e deixa você
  escolher no terminal, em vez de responder sozinho.
- Automações: cada execução é gravada com estado e tentativas. Num reinício, o lembrete e a
  pergunta voltam; a ligação agendada não é refeita sozinha, vira um aviso (ADR 0069). A ligação
  agendada que não saiu fica como erro (antes, era marcada como feita antes de discar).
- Avisos, pendências, leads, a lista de prioridade e as ligações saem do JSON regravado inteiro
  para o SQLite: dois processos não perdem a escrita um do outro, e um arquivo cortado não vira
  lista vazia. O que havia é importado uma vez (ADR 0070).
- Voz: o botão "Falar" travado (um toque rápido no espaço, no painel) e o painel fechado faziam
  todo pedido seguinte, até pelo "Ei Zé", esperar o teto de 60 s. O botão agora vale para um
  pedido só. O registro diz "pelo teto de 60 s" quando é o teto que fecha o pedido.
- Autodesenvolvimento: a fala comum não vai mais para a sessão de código com o modo manutenção
  ligado; o pedido a ela é explícito ("manda para o autodesenvolvimento corrigir…"). O papel
  dele passa a ser corrigir as falhas do próprio Zé (ADR 0072). "Propor como PR" faz uma
  proposta por vez e não abre PR repetido.
- Painel: um arquivo novo do painel vale sem reiniciar o Zé.
- Avaliação: 103 cenários em oito áreas, com a nota de cada área; `zervis avaliar --noturna`
  (três vezes cada, e um aviso se uma área cair mais de 5 pontos) e `zervis placar`.
- Latência da voz medida do fim da fala ao primeiro som, por caminho (via rápida, cérebro,
  comando local; recorte e Ao vivo): `python -m zervis.voz.latencia --caminhos 7`.
- Atividade: cada pedido leva o total de tokens e as partes (via rápida, cérebro, pesquisa); cada
  tarefa de uma sessão, o que o agente gastou no turno.
- WhatsApp: com um nome que serve a duas pessoas, o Zé pergunta qual antes de responder.
- Foco até a 0.5.0: voz e oficina; o resto só recebe correção (ADR 0071).

## 0.3.0 (06/11/2026)

A terceira versão publicada: o Zé que atende e faz ligações por você. Destaques:

- **Ligações pelo WhatsApp:** o Zé liga para dar um recado seu, agora ou agendado, e conta como
  foi; quando alguém pede para falar com você, a ligação passa para o celular sem cair; ao fim de
  cada ligação, ele avisa quem ligou e o que foi falado; a voz das ligações pode ser a do Zé; e
  a ligação não cai mais quando a pessoa fica em silêncio.
- **Voz:** com o app conectado, os avisos chegam a ele mesmo no Silencioso; no Ao vivo, uma voz
  ao fundo não cancela mais o pedido em andamento.
- **Propor como PR:** as melhorias do autodesenvolvimento vão para o GitHub, conferidas antes
  para não levar dados seus.
- **WhatsApp:** os contatos salvos na agenda do celular, mesmo quem nunca escreveu.
- **Sessões:** cabeçalho organizado em duas linhas e largura ajustável da lista e dos arquivos.

O detalhe de cada mudança:

- Sessões: o cabeçalho fica em duas linhas (nome, estado e pasta com as ações ao lado; agente,
  conta e modelo embaixo) e não embaralha mais quando falta espaço. A lista de sessões e os
  arquivos têm uma borda para arrastar e ajustar a largura (duplo clique volta ao padrão).
- Avisos com o app de voz no Silencioso: o Zé conversava pelo app, dizia "eu te aviso" e o aviso
  (o fim de uma sessão, o resultado de uma ligação) ia só para a tela do computador. O Silencioso
  é do PC: com o app conectado, os avisos vão para ele. Os leads seguem como antes: no Silencioso,
  a notificação do celular é o aviso.
- Ao vivo: uma fala por cima com menos de duas palavras ("Amor", "Ah", uma voz ao fundo) não
  interrompe mais o que o Zé está fazendo. Antes, o pedido em andamento era cancelado e se
  perdia ("um instante" e mais nada).
- A via rápida que estoura o tempo no meio da marca de passar a vez não fala mais "complet": o
  pedido segue para o cérebro completo.
- Frases de bastidor que o modelo às vezes escreve em inglês ("Session is now stopped; read it.")
  não viram voz.
- Ligações: o agente desligava na cara uns 13 s depois da saudação quando a pessoa ficava em
  silêncio. A escuta (Deepgram) fecha sem receber áudio, e o WhatsApp quase não manda pacote no
  silêncio; a Central tratava isso como o fim da ligação. Agora a escuta é mantida viva e, se cair,
  reabre sem derrubar a ligação. O motivo de cada fim sem despedida fica no registro.
- Ligações no modo teste: quem ligava de um número de teste às vezes não era atendido (o telefone
  tocava até cair), porque o WhatsApp mandava só o identificador interno, sem o número. Agora o
  número vem da agenda ou é conferido com os números de teste.
- Atendimento: "Voz do Zé" em Voz nas ligações não ficava escolhida. A escolha era gravada, mas
  o perfil do agente publicado voltava com a voz local, e as ligações seguiam com o Cadu. Agora
  todos os ajustes da página valem sobre a versão publicada.
- O Zé faz ligações com um recado seu, como um recado de caixa postal: "liga para a Ana e diz que
  a reunião mudou", ou agendado, "às 17h liga para o João e pede para ele comprar o pão". Com o
  seu "sim", ele liga pelo WhatsApp, se apresenta como seu assistente, dá o recado, responde só
  com o que está nele e ouve uma resposta. Depois, avisa como foi: atendeu e o que disse, recusou,
  não atendeu ou não deu para ligar (ADR 0067).
- Voz nas ligações (Atendimento): Local (o Cadu, no computador) ou a voz do Zé (a escolhida em
  Voz). Vale para as ligações que o agente atende e para as que o Zé faz.
- Ligação passada ao app: o áudio saía travado e com a voz alterada. O Zé respondia ao "sim"
  pelo modo Ao vivo com a ligação já no celular, e a fala dele trocava a taxa do áudio e
  silenciava o microfone por instantes. Agora, enquanto a ligação está no celular, só ela fala
  com o app. A sua voz vai sem o filtro do Zé (o celular já tira o eco), e os dois sentidos têm
  uma folga contra os soluços da rede (ADR 0066).
- Ligações do WhatsApp: quando alguém pede para falar com você, o agente põe em espera e o Zé
  pergunta pelo app de voz ("a Ana está na linha e quer falar com você sobre o orçamento. Pode
  atender?"). Com o "sim", falado ou no botão "Atender" da notificação, a ligação passa para o
  celular sem cair, e você fala direto com a pessoa. Com "agora não", ou sem resposta em 45 s, o
  agente diz que você não pode e anota o recado. Durante a ligação, os avisos esperam (ADR 0066).
- Ligações do WhatsApp: o Zé fica sabendo do que foi falado. Ao fim de cada ligação que o agente
  atendeu, ele avisa quem ligou (pelo nome da agenda, ou o número), quanto durou e um resumo
  ("você recebeu uma ligação da Ana, de 3 minutos. Quer fechar o pacote e pediu retorno hoje").
  "Quem ligou?" e "o que a Ana falou na ligação?" respondem com a conversa guardada. Antes, ele
  só sabia que houve uma ligação.
- Propor como PR: as melhorias do autodesenvolvimento vão para o GitHub. "Manda essa melhoria
  como PR", pela voz, ou Melhorias → "Propor como PR", no painel. Antes de publicar, o Zé confere
  os testes e se a mudança não leva dados seus: os números e nomes da sua agenda do WhatsApp,
  suas chaves e tokens, sua pasta pessoal. Achando algo, ele diz o tipo e o lugar e não publica.
  O painel mostra quantas melhorias estão só nesta máquina (ADR 0065).
- O nome de um contato real que tinha entrado nos testes e na persona foi trocado por um
  inventado.
- WhatsApp: o Zé acha os contatos salvos na agenda do celular, mesmo quem não escreveu desde a
  conexão. "Responde a Marta Quintela" procura na agenda (pelo nome inteiro, uma palavra, parte
  dele ou os últimos dígitos), diz o número e manda com o seu "sim". Antes, ele só conhecia quem
  já tinha conversa no arquivo e dizia não saber da agenda.
- A barra de carregamento fica só na Imersão: saiu do painel.

## 0.2.0 (06/11/2026)

A segunda versão publicada: o Zé que trabalha pela voz, de verdade, no dia a dia. Destaques:

- **WhatsApp como recepcionista:** caixa de entrada e arquivo de tudo o que passa (conversas e
  grupos), leads falados com lembrete, lista de prioridade, responder e começar conversas pela
  voz com o seu "sim", e os contatos da agenda reconhecidos por parte do nome ou pelo final do
  número.
- **Pesquisa profunda** com buscador próprio (SearXNG) e leitor de páginas, CNPJ, pesquisas
  guardadas e o vigia semanal das fontes.
- **Cérebro local** pelo Ollama (Gemma 4 E4B), com as mesmas ferramentas e aprovações, sem
  gastar os planos.
- **Voz em todo lugar:** o Live (conversa como numa ligação), vozes da nuvem opcionais, o app
  Zé Voz no Android com a tela bloqueada e sem eco no viva-voz, e o endereço fixo para usar de
  qualquer lugar.
- **Imersão:** cenas que explicam ("me explica X"), hologramas e modelos 3D, mapas de verdade,
  fotos e vídeos reais com crédito, o Zé em constelação, o fundo escuro e a barra de
  carregamento em holograma.
- **Oficina:** aprovar pela voz e pelo painel o que as sessões do Claude e do Codex pedem,
  outros modelos nas sessões e o autodesenvolvimento mais seguro.
- **Instagram** só leitura, o Zé que se conhece ("o que você sabe fazer?"), atualizações pelo
  painel e a bateria de avaliação do cérebro.

O detalhe de cada mudança:

- Autodesenvolvimento: quando os testes falham depois de juntar as melhorias, o Zé desfaz a
  junção (a pasta volta ao código que está rodando, e a cópia continua com as melhorias para a
  sessão corrigir) e diz quais testes falharam. A saída inteira fica em
  `~/.local/state/zervis/manutencao/testes.log`. Antes, a junção ficava na pasta com o Zé no
  código antigo, e o motivo se perdia.
- WhatsApp: o Zé reconhece os contatos pelo nome salvo na agenda (antes, só pelo nome de perfil,
  e quem não tinha ficava com o número) e acha por nome inteiro, palavra ou parte, sem acento,
  ou pelos 4 ou mais últimos dígitos. Com mais de um possível, ele pergunta qual. Feito pelo
  próprio Zé, no autodesenvolvimento.
- Barra de carregamento em holograma, como as apresentações do Zé: um painel no topo que se
  materializa, com o passo, a porcentagem, células que acendem como num jogo, os passos já
  feitos e um feixe até o Zé. Um pedido novo sempre começa do zero.
- Barra de carregamento no topo da Imersão e do painel: enquanto o Zé pensa, ela mostra o que ele
  está fazendo ("Pesquisando na internet… 12 s", "Lendo a página", "Montando a cena") e anda como
  num jogo, pelo tempo que cada coisa costuma levar (as médias reais do seu Zé); completa quando a
  resposta começa.

- Cérebro local mais leve: recebe só as ferramentas do próprio Zé (o navegador completo e os
  conectores ficam para o Claude e o Codex), então a leitura inicial é mais curta. Só o
  gemma4:e4b aparece para escolher: o qwen3:8b não cabe na memória livre desta máquina com o
  contexto do Zé. O painel mostra "Preparando…" enquanto ele lê, e o Zé avisa quanto tempo leva.

- Imersão: a janela do Zé não liga mais o servidor antigo do JARVIS (o `barehands.service`), que
  disputava a porta com a Imersão do Zé e, num reinício, ficava com ela: a janela mostrava a
  página velha, sem o fundo escuro nem a troca entre anel e Zé. Ao subir, o Zé tira o antigo da
  porta, e a janela abre numa unidade própria (`zervis-janela`), no mesmo perfil do navegador.

- Cérebro local: a lista de modelos mostra só os que funcionam como cérebro do Zé, medidos nesta
  máquina com as ferramentas dele (o gemma4:e4b primeiro, como recomendado; o qwen3:8b como mais
  lento). O functiongemma e os modelos sem ferramentas (como o gemma2) não aparecem mais.

- Cérebro local: trocar de modelo, desligar ou interromper corta na hora o que o Ollama estava
  fazendo (antes, a leitura inicial antiga seguia por minutos com a GPU em 99%, e os pedidos
  novos ficavam na fila). E o "Testar conexão" só confere que o modelo carrega, sem entrar na
  fila atrás da leitura.

- Cérebro local: o Zé pode responder por um modelo do seu computador (o Gemma 4, pelo Ollama),
  sem gastar os planos do Claude e do Codex. Ele conversa e usa as mesmas ferramentas (WhatsApp,
  pesquisa, CNPJ, lembretes...), com o mesmo "sim" falado para o que tem efeito. Escolha em
  Modelos → Cérebro → Local, ou diga "muda para o local". A primeira resposta demora um minuto;
  as seguintes começam a falar em menos de um segundo. Código e sessões continuam nos agentes.

- App de voz no celular: o Zé não se ouve mais no alto-falante, em qualquer volume. Sem fone
  Bluetooth, a fala passa a sair como numa ligação no viva-voz (igual ao WhatsApp), onde o próprio
  celular tira o eco; o volume é o de ligação. E o que ainda escapar, se for um trecho do que ele
  acabou de dizer, é descartado antes de virar pedido. Vale para o "Ei Zé" e para o Ao vivo.

- WhatsApp: o Zé começa conversas novas. "Manda um oi para essa empresa no WhatsApp" (o número
  que a pesquisa achou) ou "manda para o 11 98765-4321: ..." pergunta antes "é para a Empresa X
  mesmo, no número tal?" e, com o seu sim, envia. Celular com ou sem o nono dígito, conferido no
  WhatsApp antes de enviar; quando a pessoa responder, ele avisa.

- Pesquisas guardadas: toda pesquisa do Zé (a profunda e a resumida) fica guardada no seu
  computador com as fontes. A página Pesquisas do painel lista todas, busca ("embalagens") e abre
  cada uma com os links e os trechos lidos, também no celular. Pela voz: "o que achamos sobre
  embalagens?" ou "me mostra a pesquisa dos concorrentes" responde da pesquisa guardada, sem
  pesquisar de novo.

- Pesquisa profunda: "pesquisa a fundo os concorrentes da loja X", "levanta tudo sobre esse
  fornecedor", "qual o CNPJ e quem são os sócios?". O Zé busca de vários jeitos no buscador próprio
  dele (o SearXNG, gratuito, rodando no seu computador), lê as melhores páginas e responde com as
  fontes e as datas; o cadastro da empresa vem da Receita, pela BrasilAPI. "Lê esse link" traz o
  texto limpo da página. Pessoa comum não se pesquisa: só empresas e figuras públicas.
- O Zé vigia as fontes de fora que ele usa (o buscador, o leitor de páginas, o CNPJ, a Wikimedia,
  o WhatsApp e o Instagram): uma vez por semana ele testa todas e avisa quando alguma quebra ou
  volta. "Está tudo funcionando?" testa na hora.

- O Zé não diz mais "vou ver aqui" a cada pedido: a frase de espera ("Só um momento", "Um
  instante") só sai quando a resposta demora mais de 3 segundos.
- Foto de pessoa na Imersão mais rápida e certeira: quando a página da Wikipédia é exatamente quem
  foi pedido, a foto principal dela já vem pronta (busca e download em cerca de 1,5 s), sem o Zé
  precisar olhar as prévias, e ele pesquisa os fatos e a foto ao mesmo tempo.
- Imersão: a foto aparece sempre inteira (antes, uma foto em retrato num painel largo perdia o
  rosto), com a sobra preenchida pela própria foto desfocada; e o Zé fica menor no canto durante a
  apresentação, deixando mais espaço para a cena.
- Fotos e vídeos de verdade na Imersão: "quem é fulano e o que ele faz na política?" mostra a foto
  real dele (da Wikipédia), com o crédito, ao lado da linha do tempo e dos fatos; um fenômeno vem
  em vídeo livre do Wikimedia Commons; "mostra o site da loja" tira o print da página. Tudo
  gratuito, e o print nunca alcança a rede de casa.
- WhatsApp: "não me avisa mais desse contato" silencia de vez (ele continua no arquivo, até "pode
  voltar a avisar"); "já vi" segura o contato por 6 horas; e a loja mandando o resumo de um pedido
  seu deixa de ser tratada como lead.
- Conectar o Instagram: o resultado aparece embaixo do campo (antes, num aviso que sumia em 2 s), e
  colar o ID ou a chave secreta do app no lugar do token diz isso.
- Instagram no Zé, só para análise: cole o token na página Redes sociais (antes Atendimento) e
  pergunte "qual post me rendeu mais visualizações?", "meus reels com mais alcance no mês" ou "como
  está meu Instagram?". Ele lê o perfil e as métricas de cada publicação pela API oficial da Meta e
  nunca publica, comenta ou responde.
- O Zé guarda tudo o que passa pelo seu WhatsApp desde que foi conectado, conversas e grupos, no
  seu computador e para sempre, e lembra quando você pergunta: "o que a Ana falou do orçamento?",
  "o que falaram no grupo da equipe hoje?". Em grupo ele só lê; responder é só no privado.
  "Esquece a conversa com a Ana" apaga do arquivo.
- "Quem me mandou mensagem?", "tem alguém esperando?", "quem está na lista?" e "lê a mensagem da
  Ana" agora são respondidas na hora, sem gastar token. "Zérvis, ..." também vale como chamado.
- Na Conversa, o gasto de cada resposta mostra os tokens novos separados dos do cache.
- Lista de prioridade no WhatsApp: "Zé, monitora a Ana" (ou um número) e ele avisa na hora, lendo,
  qualquer mensagem dela, com lembrete até você responder, até você dizer "não monitora mais a
  Ana". E quando o Zé responde alguém por você, ele escuta a resposta: "a Ana respondeu: ...".
- O Zé como recepcionista do seu WhatsApp, pela voz: "quem me mandou mensagem?", "tem alguém
  esperando resposta?", "o que a Ana disse?" e "responde para ela: ...", com o seu sim. Ele vê as
  conversas privadas dos últimos 7 dias (grupo nunca), inclusive que chegou um áudio ou uma foto,
  e responde na própria conversa, também a quem não mostra o número. Os dados ficam no
  computador e somem sozinhos em 7 dias.
- Responder pelo WhatsApp voltou a funcionar (pela voz e no agente de atendimento): com a versão
  nova do WhatsApp, o Zé mandava a resposta para um identificador errado. Quando o WhatsApp
  recusa um envio, o Zé diz o motivo em vez de "sem conexão".
- Conectar o WhatsApp sem tropeços: o "Conectar" clicado enquanto o Zé prepara a conexão espera
  por ela em vez de desistir, o botão não volta mais antes de o QR aparecer, o "Cancelar" do QR
  fica longe de onde estava o "Conectar", e a conexão que caiu volta sozinha em vez de deixar a
  tela em "Iniciando".
- O "Conectar" do WhatsApp voltou a mostrar o QR: o WhatsApp passou a recusar a versão da
  biblioteca que o Zé usava. Quando o WhatsApp recusar o pareamento, o motivo aparece na tela.
- Leads do WhatsApp pela voz: quando um lead qualificado escreve no privado, o Zé diz quem é e lê
  a mensagem ("Marta, Ana é um lead qualificado e lhe mandou esta mensagem: …"), e lembra de 10
  em 10 minutos, por até 1 hora, enquanto você não responder. Responder pelo celular encerra.
  Grupo nunca entra. Precisa do WhatsApp conectado ao Zé (página Atendimento).
- No celular (Zé Voz), cada lead esperando resposta vira uma notificação com o nome e a mensagem,
  que toca de novo a cada lembrete e some quando você responde. Botões: Ouvir (o Zé lê a
  mensagem, mesmo no Silencioso), Abrir no WhatsApp e Já vi.
- Responder lead pela voz: "Zé, responde para a Ana: posso te ligar às 10". O Zé lê o destinatário
  e o texto e só envia com o seu sim. Também: "quem está esperando resposta?", "lê a mensagem da
  Ana" e "já vi a da Ana".
- "Zé, mostra o Hubble em 3D": naves, sondas, foguetes e astronautas agora vêm dos modelos oficiais
  da NASA (domínio público), e a Imersão abre os modelos comprimidos. Para os outros objetos, o Zé
  olha a prévia de cada modelo antes de escolher e diz quando não achou um bom, em vez de mostrar
  um modelo tosco.
- Com o Zé numa caixa de som (app do celular ou navegador), ele não ouve mais a própria voz: o Zé
  tira do microfone o que ele mesmo falou, com cancelamento de eco e redução de ruído. Dá para
  falar de longe do celular e interromper pela voz enquanto ele fala.
- Mapas: "só o Nordeste" mostra só os nove estados, sem o resto do Brasil, em 2D e em relevo. A
  região é lida como se fala ("Nordeste brasileiro", "região Sul", "Bahia", "Coreia do Sul"):
  antes, um jeito diferente de escrever fazia aparecer o mapa do mundo inteiro. "O mapa do
  Nordeste" já acende a região sozinho, e uma região que não existe volta para o Zé corrigir.
- "Zé, mostra o mapa do Brasil": ele mostra o mapa de verdade, com os contornos oficiais dos 27
  estados (IBGE) e dos países (Natural Earth), em vez de um esboço. Acende estados, regiões e
  países pelo nome, pinta pelo valor ("a população de cada estado"), marca cidades com arcos
  entre elas e, pedido "em 3D", faz o mapa em relevo, com cada lugar subindo pelo valor, para
  girar com a pinça. A tecla E mostra os exemplos do Brasil e dos voos saindo de São Paulo.
- Os hologramas montados e o mapa em relevo agora aparecem vistos de cima; antes o cartão os
  mostrava por baixo.
- "Zé, mostra um cavalo em 3D": ele busca um modelo pronto e livre (CC0) no 3DAssets.dev, baixa
  para o Acervo e mostra em holograma, com as cores do modelo, para travar com a pinça e girar.
  Serve para objetos reais (animais, carros, aviões, órgãos); esquemas como o sistema solar
  continuam montados com peças. O download só aceita a fonte permitida e arquivos `.glb` válidos,
  e guarda a licença e o autor ao lado.
- Hologramas 3D de verdade na Imersão: "Zé, mostra o sistema solar em 3D" e ele monta o objeto com
  peças (esferas, cilindros, cones, anéis, hélices, ligações, partículas), com cores, rótulos e
  movimento (órbitas, giro, pulso). Ele vira um cartão holográfico: a pinça trava e gira em todos
  os eixos, as duas mãos ampliam, e "tira a animação" o remove. A tecla E mostra os exemplos do
  sistema solar e da molécula de água.
- "Tira a animação", "limpa a tela" e "fecha tudo" agora tiram a cena e a apresentação da
  Imersão e o Zé volta ao lugar e ao tamanho de antes. Antes ele dizia que tinha tirado, mas a
  cena ficava: o "fecha tudo" só fechava as telas e as notas.
- O Zé da Imersão virou uma constelação de luz: o chimpanzé feito de pontos ligados aos vizinhos,
  com pulsos correndo pelas ligações, brilho na borda, varredura, falhas de sinal e a montagem
  quando ele aparece, na cor do tema, sobre um projetor com feixe de luz e anéis na base. Gestos,
  boca, piscar, emoções e tontura seguem iguais.
- O Zé se apresenta na Imersão (tecla A, Configurações → Apresentação ou "Zé, se apresenta"): ele
  vai para o canto, vira para o quadro, e os painéis holográficos aparecem um a um, ligados a ele
  por feixes de luz, com uma legenda: Identidade, Atividade (com os números e os registros por
  dia), Conexões (num grafo vivo), Mais executadas e Recentes. Tudo vem do autoconhecimento dele.
  Os painéis são cartões: a mão pega, move, amplia e arremessa para fechar.
- "Zé, me explica X": com a Imersão aberta, ele monta uma cena animada para explicar o assunto.
  Vai para o canto, e os blocos aparecem um a um, ligados a ele: título, número que conta,
  barras, linha, rosca, etapas acendendo, rede com pacotes, ondas que se somam, formas 3D (hélice
  do DNA, átomo, rede neural, galáxia, superfície ondulando), globo com arcos, comparação, lista e
  linha do tempo. Número sem fonte aparece como ILUSTRATIVO. A tecla E mostra os exemplos. Perguntas
  sobre ele mesmo ("mostra num gráfico o que você fez", "quanto você falha") viram cena com os
  números dele.
- A Imersão não tem mais o Núcleo em volta do Zé: tocar nele não abre os círculos. Mapa, Hoje,
  Trabalho, Acervo e Guia abrem pelo nome ("abre o Mapa", "mostra o meu dia"), como antes pela voz.
  "Abre o Núcleo" e "fecha o Núcleo" deixaram de ser comandos.
- Fundo da Imersão: a câmera, como antes, ou o escuro animado (grade em perspectiva e uma rede de
  pontos que se conectam), na tecla F ou em Configurações → Fundo. No escuro a câmera continua
  lendo as mãos; só a imagem some. A escolha fica guardada.
- Os testes da Imersão (`make check-imersivo`) voltaram a abrir a página: desde a troca de nome do
  pacote, procuravam a pasta antiga e nada provava os gestos, as mãos e o avatar.
- Em Modelos → Respostas rápidas, "Só no Live" e "Sempre" voltam a funcionar e valem no
  clique, sem o Salvar. O botão não fazia nada: ficava sempre em "Só no Live".
- A bateria de avaliação (`zervis avaliar`) roda com o cérebro escolhido no Zé (Claude ou Codex,
  `--cerebro`) e com as respostas rápidas na frente (`--rapidas`), e anota os tokens de cada
  cenário: a nota e o custo juntos, comparados com a rodada anterior do mesmo cérebro. Três
  cenários novos: conversa simples, "quantas sessões temos?" e pesquisa na internet. Primeira
  rodada no Codex (28/10/2026): 100%, 38 mil tokens por cenário; com as rápidas, 93% (a falha é
  do próprio Codex, que também erra 1 em 3 sem elas) e a conversa simples cai de 15,9 mil para
  1,4 mil tokens.
- A Conversa mostra o que cada resposta gastou de tokens: uma linha curta embaixo dela ("27 mil
  tokens · 73% em cache") e, ao abrir, cada parte, com o modelo (as respostas rápidas, o cérebro e
  a pesquisa na internet) e as ferramentas usadas. No topo, o dia: respostas, total, média por
  resposta, o que saiu sem modelo e o que rodou em segundo plano (avisos, notas, revisões).
- A conta de tokens ficou certa. O Codex somava só a última chamada ao modelo de cada resposta, e
  uma resposta com ferramentas faz várias (na prova, 15,9 mil contados de 31,6 mil). A via rápida
  que passava a vez ao cérebro não entrava, nem a pesquisa, nem as respostas rápidas pela chave.
- As sessões pesquisam e abrem páginas sem pedir aprovação: só leem a internet. Uma sessão de
  pesquisa pedia aprovação a cada busca e a cada site (nove pedidos numa só).
- "Aprova tudo" pela voz aprova de uma vez os pedidos da sessão que cabem numa frase; o resto
  fica no painel. "Aprovo" e "aprove" também valem a qualquer momento. Antes, "pode aprovar tudo"
  ia ao cérebro, que respondia "aprovado" sem aprovar nada; agora ele nunca diz isso.
- O autodesenvolvimento volta a funcionar depois de o Zé mudar de pasta. A sessão de antes
  ficava presa à pasta antiga e o modo manutenção respondia sempre "a cópia central está
  indisponível". Agora ela fica no painel com o histórico, e a próxima abre na pasta atual.
- O Zé pesquisa na internet sozinho, com qualquer cérebro e sem abrir sessão: notícia de agora,
  um fato recente, um preço ou um assunto resumido, com as fontes na tela (ADR 0044). A pesquisa
  roda numa consulta à parte, que só lê a internet, então passa sem aprovação. Vai pela conta do
  Codex e, sem ela, pelo Claude. Antes, com o Codex, ele dizia que não conseguia pesquisar.
- A Conversa funciona como um chat. A mensagem escrita aparece na hora, o campo limpa e surge o
  "digitando" do Zé (três pontinhos). A resposta aparece enquanto o Zé responde, frase a frase:
  a troca em curso vem do núcleo antes de ir para o histórico, que só a grava no fim. Enquanto
  isso, a tela lê o fio a cada 0,3 s, e parada a cada 1,5 s. Um envio recusado fica marcado como
  "Não enviado" e o texto volta ao campo.
- No Live, o Zé não bipa mais a cada "sua vez" (depois de um aviso, de uma pergunta de
  confirmação ou do chamado sozinho): numa conversa em tempo real, como numa ligação, o bipe
  atrapalhava. Fica só o bipe de quando a voz conecta.
- O botão "Ao vivo", embaixo do menu, passa a se chamar "Conectar voz" (e "Voz conectada", quando
  ligado). Ele liga o microfone e o alto-falante deste aparelho ao Zé; o modo (Live, Normal) é a
  outra escolha, logo acima. O nome antigo confundia com o modo Live.
- O Zé se conhece (ADR 0043). Ele responde, por voz também, sobre a própria configuração, sem
  inventar: qual modelo responde agora, a voz, o modo, o Live, as contas, o acesso e a versão.
  Também diz onde mudar cada coisa. O cérebro completo (Claude, Codex ou outro) consulta a
  ferramenta nova `ze_sobre`, a via rápida recebe o resumo ao subir e a nota "Quem sou" usa o
  mesmo retrato. Nada de segredo entra.
- O Live mais rápido, com as correções do teste de 27/10/2026, em que cada resposta levava de 9 a
  11 s:
  - as respostas rápidas pela assinatura não usam mais a chave da Anthropic do painel (sem
    crédito, ela derrubava todo turno);
  - uma falha da via rápida não espera mais 5 s antes do cérebro completo;
  - frases curtas, como "Deixa eu ver.", vão à voz na hora, sem esperar o resto da resposta.
- Live com o cérebro rápido (ADR 0042, etapa 2).
  - As respostas rápidas passam a valer só no Live, o novo padrão; dá para escolher "Sempre" em
    Modelos → Respostas rápidas.
  - No Live, a conversa simples responde pelo motor leve. Pela assinatura, o mais rápido medido
    foi o Sonnet 5.5, com a primeira palavra entre 0,8 e 1,2 s. O que precisa de ferramenta segue
    ao cérebro completo, com um "Deixa eu ver.".
  - O motor entra e sai com o Live sem reiniciar o cérebro.
  - No Live, "entendi", "beleza" e "tá bom" sozinhos não viram pedido, a não ser que respondam a
    uma pergunta do Zé.
- Live: a conversa em tempo real, como numa ligação, com o revezamento do LIGATIA (ADR 0042,
  etapa 1). Os modos passam a ser Silencioso, Normal ("Ei Zé") e Live, e o Mãos livres vira o
  Live (o nome antigo continua valendo).
  - Com a voz conectada ao vivo (o navegador ou o app no Ao vivo), uma sessão do LiveKit Agents
    roda dentro do Zé: ouve sem parar, transcreve com o Deepgram e percebe o fim da fala também
    pelo texto, com o detector do LiveKit em português, em cerca de 0,4 s (antes, 1,05 s).
  - Falar por cima corta o Zé em cerca de 0,5 s e interrompe o cérebro, e a sua fala vira o
    próximo pedido.
  - O que você emenda enquanto ele pensa vai junto no mesmo pedido.
  - Confirmações, avisos e a voz escolhida (Fish, ElevenLabs ou Cadu) seguem iguais.
  - O detector (LiveKit Model License) baixa na primeira subida; sem ele ou sem a chave do
    Deepgram, a voz ao vivo segue como antes.
  - No app do celular, cortar falando por cima chega numa próxima atualização do app.
- Vozes da nuvem, opcionais (ADR 0041): ElevenLabs e Fish Audio, no lugar do Cadu. Na página
  Voz, escolha o motor e cole a chave de API. O Zé confere a chave e já passa a falar por ele,
  com uma frase de amostra. Dá para trocar a voz ou voltar ao Cadu com um clique.
  - ElevenLabs: `eleven_v4_turbo`, em português. As vozes da conta aparecem com as de português
    primeiro.
  - Fish Audio: S2.1 Pro com latência baixa, como no LIGATIA. A tela mostra o saldo de API e, sem
    saldo, usa o S2.1 Pro Free, que é grátis. Aparecem as suas vozes e as mais usadas em
    português, e qualquer outra entra colando o link dela.
  - Sem crédito, sem rede ou com a chave revogada, o Cadu fala no lugar e a Atividade diz por quê.
  - A conexão abre enquanto o cérebro pensa, para a primeira frase não esperar o aperto de mão com
    o servidor.
  - A página mostra os caracteres do dia, e a latência de cada turno registra quem falou
    (`voz_por`).
- Outros modelos nas sessões pelo próprio Claude Code (ADR 0040), começando pela DeepSeek: em
  Contas, cole a chave de API e o Zé testa a chave, lista os modelos dela (`deepseek-v4-pro`,
  `deepseek-flash`) e cria uma conta do Claude Code com pasta própria. Escolhida no agente e
  conta da sessão, ela abre o Claude Code com a API e o modelo da DeepSeek, pago por uso. A
  voz, o painel, a aprovação e os conectores ficam iguais. A chave fica num arquivo 0600 e vai só
  no ambiente do agente. A conta vale só nas sessões (o cérebro do Zé segue no Claude) e a troca
  automática por limite não a escolhe. Provado com o Claude Code 2.1.291 real e a API da DeepSeek.
- Digitar no terminal das sessões fica rápido também pela VPS: a tela do agente passa a voltar
  pelo mesmo WebSocket das teclas, assim que sai. Antes ela voltava pela leitura HTTP, e cada
  pedaço do redesenho do Claude Code ou do Codex esperava o navegador abrir outra leitura (uma
  viagem inteira até a VPS por pedaço). Com uma rede simulada de 80 ms de ida e volta, da tecla
  ao redesenho completo caiu de 170 ms para 88 ms (com 200 ms: de 411 para 207), uma viagem só.
  Se o WebSocket não abrir ou cair, a leitura HTTP de sempre continua. Embaixo do terminal, um
  medidor mostra a resposta (mediana das últimas teclas) e se está em tempo real ou no modo
  compatível.
- Aprovar pela voz e pelo painel também nas sessões do Codex (ADR 0039, item 9): o mesmo
  gancho `PermissionRequest`, por um comando fixo do Zé que repassa o pedido à rota do painel
  (o Codex só aceita gancho de comando). A chave, o endereço, o prazo e o arquivo de eventos vão
  no ambiente, então o comando é sempre o mesmo e a pessoa confia nele uma vez por conta do
  Codex; quando a tela "Hooks need review" aparece, o Zé avisa para escolher "Trust all". As
  ferramentas do conector passam a ir todas ao Codex do terminal: as livres já aprovadas
  (`approve`), as que pedem aprovação perguntando pelo Zé (`prompt`) e as bloqueadas fora
  (`disabled_tools`); sem terminal, só as livres. O Esc no Codex retira o pedido (gancho
  `Interrupt`, pelo turno). Prazo de 2 minutos, porque o Codex só mostra a pergunta dele depois
  que o gancho volta. Provado com o Codex 0.159 real.
- Aprovar pela voz o que as sessões do Claude pedem (ADR 0039, etapa E2): o Zé pergunta em voz
  alta, com o que acontece se aprovar ("A sessão meu-n8n quer publicar o fluxo X: ele passa a
  rodar de verdade. Aprovo?"), e ouve a resposta sem o "Ei Zé". O "sim" e o "não" logo depois
  viram um comando local, sem passar pelo cérebro, e respondem só a essa pergunta, por 45
  segundos. Para não aprovar por engano: só uma resposta curta (até cinco palavras), que não seja
  uma pergunta; o sim precisa vir no começo e ser claro ("sim", "pode publicar", "ok, manda";
  "vai chover amanhã?" e "faz um resumo" não decidem); um "não", "espera" ou "mas" nega; "não
  entendi" repete a pergunta. Silêncio não nega: o pedido fica no painel e no terminal. A
  qualquer momento, "Ei Zé, aprova" ou "nega" respondem ao pedido que espera (com pedidos de
  várias sessões, o Zé pede o painel). Pela voz, o Zé diz o nome do fluxo quando o pedido traz,
  ou em que n8n, nunca um ID; um comando com caminhos, redirecionamento ou aspas (que a fala
  encurtaria) só avisa: está no painel e no terminal. No Silencioso, pergunta pelo app de voz;
  sem o app, só a tela. A pergunta que esperou na fila sai quando o pedido é respondido em outro
  lugar, e não sobrevive a um reinício; o aviso genérico "está esperando sua aprovação" não se
  repete quando a pergunta já foi feita.
- Aprovar pelo painel o que as sessões do Claude pedem (ADR 0039, etapa E1): o pedido de
  permissão chega ao Zé pelo gancho `PermissionRequest` (uma rota local do painel, com uma chave
  por sessão no ambiente do terminal, nunca na linha de comando) e aparece no cartão da sessão,
  com o que acontece se aprovar ("publicar o fluxo X: ele passa a rodar de verdade") e os
  argumentos, com Aprovar e Negar; pelo celular também. O terminal pergunta ao mesmo tempo e o
  primeiro que responde decide: respondido no terminal, o pedido sai do painel sozinho (pela
  assinatura da ferramenta que rodou, já que o pedido não traz o `tool_use_id`). Sem resposta
  em 5 minutos, fica só no terminal, como antes. Cada pedido entra na Atividade, com quem decidiu
  e por onde. Os comandos de teste (`make check`, `make test`, `npm test`, `npm run test`,
  `npm run lint`, `uv run pytest`, `pytest`) rodam sem pergunta, para a sessão iterar sozinha.
  A voz vem na E2.
- Skill `fluxos-n8n` no mesmo fluxo, pedido após pedido: cada chamada ao modelo relê a conversa
  inteira, e uma sessão longa ficava mais cara a cada pedido (medido: listar os fluxos numa
  conversa de uma semana custou quase o mesmo que construir o fluxo). O que importa vai para um
  mapa curto do fluxo (`n8n/<id do fluxo>.md` no projeto: nós, decisões, versão publicada), o
  pedido seguinte começa numa conversa nova, e o `versionId` diz se alguém mexeu no n8n desde
  então. Investigar uma falha lê primeiro um item por nó e depois a entrada do nó que falhou.
  A economia nunca vem antes do resultado: a conversa nova só é sugerida com o pedido terminado
  e o próximo sendo outro assunto, nunca no meio de uma construção ou correção; o tipo de nó é
  consultado também para um parâmetro que o fluxo ainda não usa, e um erro de um item
  específico é lido com todos os itens.
- Skill `fluxos-n8n` por versão do n8n: cada cliente pode ter o seu n8n numa versão, e a skill
  passa a seguir as ferramentas que aquele n8n mostra, com uma tabela do que fazer sem cada uma
  (testar no editor, pedir o número da execução, guardar o fluxo antes de editar). A versão
  recomendada sobe da 2.18.4, que não tinha várias das ferramentas usadas, para a 2.36. O fluxo
  já nasce na pasta do cliente, e `get_instance_context` depende de um recurso ligado na
  instância. Uma ferramenta que aparece na lista do n8n vale mesmo fora da documentação, que
  atrasa: `create_folder`, `move_workflows_to_folder` e `get_data_table_rows` existem no n8n
  real (58 ferramentas) e ainda não na referência oficial.
- Zé Voz com o microfone do celular e a fala numa caixa de som Bluetooth: o Zé ouvia o final da
  própria fala e o tomava por um pedido (a conversa contínua volta a ouvir quando o Zé termina de
  mandar a fala, e a caixa ainda tocava o resto, pelo buffer e pelo atraso do Bluetooth). Agora,
  ao fim de cada fala, o app manda silêncio no lugar do microfone até a saída terminar, com 0,8 s
  de folga no Bluetooth como mídia e 0,3 s nos outros. Durante a fala, o "Ei Zé" segue interrompendo.
- Zé Voz: tela de ajustes (pelo ícone ou tocando na notificação) com o modo de ouvir, o microfone
  de cada aparelho Bluetooth (o do aparelho ou o do celular, com a fala sempre pelo aparelho,
  guardado pelo nome) e a atualização: o app procura versão nova uma vez por dia e avisa; "Atualizar"
  baixa e entrega ao instalador do Android. A CI publica o `versao.json` junto do APK. Com a fala
  no alto-falante ou na caixa, liga o cancelamento de eco do Android.
- App de voz no Silencioso: o Silencioso passa a valer para o PC. Com o app conectado, o Zé ouve
  e responde pelo celular ("Ei Zé", botão do fone, ao vivo); os avisos continuam só na tela, e ao
  desconectar o PC segue mudo, com o microfone fechado. Antes, o Zé recusava o app e ele ficava
  reconectando com "Sem conexão". No app, a dica diz "Diga “Ei Zé” ou toque em Falar".
- App de voz numa caixa de som Bluetooth: sem fone com microfone, a fala sai como mídia (caixa de
  som, fone com fio ou alto-falante) e o microfone é o do celular. Antes, o modo de ligação mandava
  a fala para o fone da orelha do celular, e a caixa ficava muda. A troca vale ao conectar ou
  desconectar um aparelho.
- Endereço fixo do acesso de qualquer lugar, num domínio da pessoa no Cloudflare (Voz → Acesso de
  qualquer lugar → "Usar um endereço fixo"): cola-se o comando que o Cloudflare mostra ao criar o
  túnel e digita-se o endereço. O token vai para `~/.config/zervis/tunel-token` (0600) e o
  `cloudflared` o lê pelo `--token-file`, nunca na linha de comando. O Zé confere se o endereço
  chega mesmo ao painel e, se não, diz o que ajustar no Cloudflare. "Voltar ao automático" retorna
  ao endereço que muda a cada reinício. É a base do app de voz e das notificações do celular.
- App de voz do Android (`android/`, "Zé Voz"): fala com o Zé com o celular bloqueado, pelo fone,
  sem tela (uma notificação com Falar, Ao vivo e Desconectar). Pareia pelo QR do painel (Voz →
  App de voz), que a câmera do celular abre no app; o Zé dá uma chave só de voz, guarda apenas o
  resumo dela e aceita a voz do app em `/voz-app/ws` com essa chave, sem entrar no painel. No modo
  chamado, o áudio do app vale como o microfone do PC ("Ei Zé" e o botão do fone, que abre e
  envia o pedido); ao vivo, como o navegador. Trocar o navegador ao vivo pelo app também troca o
  modo. A CI compila o APK (`app-voz.yml`) e, na master, publica em `releases/download/app-voz`.
- Excluir uma sessão com cópia isolada: os atalhos `zervis-*` que o próprio Zé põe na cópia (as
  skills marcadas para as sessões, em `.claude/skills` e `.agents/skills`) saem antes da
  conferência. Antes, só eles, ignorados pelo Git, travavam a exclusão com "A cópia isolada tem
  alterações", e o "Descartar" da cópia não resolvia, porque preserva os arquivos ignorados.
- Atualizações pelo painel (Ajustes → Atualizações): o Zé procura uma vez por dia e só avisa
  (bolinha no menu e um aviso); "Atualizar agora" mostra o que muda, tirado do CHANGELOG, e roda o
  mesmo `zervis update` numa unidade própria do systemd (`zervis-atualizar`), fora do Zé, que
  reinicia no meio. Se a versão nova não subir, ele volta sozinho para a anterior. O painel
  recarrega quando o Zé volta, mostra o resultado, e o Zé avisa uma vez. O canal é "Versões
  publicadas" (padrão) ou "Desenvolvimento". Não atualiza com uma sessão trabalhando nem durante
  o autodesenvolvimento. Pela voz, "tem atualização?" responde (ferramenta `atualizacoes_ver`, só
  leitura); atualizar é no painel.
- Porta do painel: o `zervis` (`status`, `doctor` e a espera do `update`), o `make instalar` e o
  instalador passam a ler a porta que o systemd dá ao serviço, contando os ajustes em
  `zervis.service.d`, e a reinstalação sem porta mantém a que já está em uso. Antes, com a
  porta num ajuste, o `update` esperava o painel na porta errada e voltava para a versão
  anterior sem motivo, e o atalho do menu abria uma porta vazia.
- Nota do dia, revisão das conversas e automações: com a chave da Anthropic do painel recusada
  (sem crédito ou inválida) e o login da assinatura do Claude disponível, a consulta roda de
  novo pela assinatura, fica registrada uma vez na Atividade e as próximas vão direto. Antes, a
  chave sem crédito parou a nota do dia e a revisão por dias, enquanto a conversa (pelo Codex)
  seguia normal; as notas que faltam são escritas na próxima manhã, a partir das conversas.
- Testes do terminal no painel: esperam a conexão em tempo real desistir antes de digitar (eram
  instáveis na CI).

- O pacote se chama `zervis` (era `jarvis`): `python -m zervis`, `from zervis import …`, a pasta
  `zervis/`. As instalações de antes continuam subindo: a unidade antiga (`python -m jarvis`) e
  a Central antiga (`python -m jarvis.atendimento`) repassam para o `zervis` até o próximo
  `make instalar`, que grava a unidade nova. Os dados, a trava do serviço e os nomes que o
  cérebro usa (o servidor MCP `jarvis`, o alvo de memória `jarvis`) não mudam.

- Variáveis: `ZERVIS_PAINEL_PORTA`, `ZERVIS_PERFIL`, `ZERVIS_RAIZ`, `ZERVIS_FUSO` e
  `ZERVIS_PONTE_API_KEY` são os nomes; os `JARVIS_*` de antes continuam valendo quando o novo não
  existe (as unidades já instaladas têm `JARVIS_PAINEL_PORTA`). O instalador e o atalho gravam o
  nome novo.

- Nome: o assistente é o Zé em toda parte do código, da interface, das descrições das
  ferramentas e dos documentos atuais (eram 268 "JARVIS"); a persona passa a ser `ZE.md` (o
  caminho antigo continua como link) e o prefixo dos pedidos de manutenção, `[Zé · modo
  manutenção · pedido <id>]`. "Hey Orca" vira "Ei Zé" nos textos. ADRs, CHANGELOG e auditorias
  ficam como foram escritos. Os nomes técnicos (o pacote `jarvis`, as variáveis `JARVIS_*`, o
  arquivo de memória `JARVIS.md`) mudam depois, com transição.
- Dados expostos: uma imagem do avatar levava nos metadados o caminho do arquivo de origem, com
  o usuário da máquina; o fuso de quem desenvolve saiu de uma auditoria. O teste de dados
  pessoais passa a olhar também `.toml`, `.sh` e os metadados das imagens PNG.
- Documentos: o registro do serviço é `journalctl --user -u zervis` (estava `jarvisd`, que não
  existe), e a arquitetura antiga ganha o aviso do que mudou.

- Bateria de avaliação do cérebro (`zervis avaliar`, `docs/avaliacao.md`): cenários em TOML com
  o pedido, o que as ferramentas respondem e o que se espera (ferramentas, argumentos e
  resposta); o cérebro de verdade com as ferramentas simuladas, repetições para a taxa de
  acerto, relatório comparado com a rodada anterior e rodadas sem resposta fora da nota.
  Referência de 20/10/2026: 91% em 11 cenários.
- Conversas: a fala de quem usa passa a ser gravada como `pessoa`. Antes, a chave era o nome de
  uma pessoa, no código público. As conversas já gravadas continuam legíveis, sem migração, e o
  teste de dados pessoais passa a procurar sem distinguir maiúsculas.

## 0.1.0 (19/10/2026)

A primeira versão publicada. Destaques:

- **Instalação:** no PC (`deploy/instalar-pc.sh`) e na VPS (`deploy/instalar-servidor.sh`, com
  HTTPS, senha e código do autenticador), e o comando `zervis` (`status`, `doctor`, `update`,
  `logs`, `abrir`, `uninstall`). O `update` segue as versões publicadas e volta sozinho se o
  painel não subir.
- **Voz:** "Ei Zé" treinado com a voz de quem usa, interrupção, fim de turno pela entonação e voz
  local (Piper, Cadu), pelo PC ou pelo navegador do celular.
- **Oficina:** sessões Claude Code e Codex num terminal real, com cópia isolada, troca de conta
  sem perder a conversa e os conectores do projeto.
- **Integrações:** conectores MCP colados do serviço (JSON ou curl), login OAuth, permissão por
  ferramenta, separação por cliente; skills `integrar-sistema` e `fluxos-n8n`; vigia do n8n.
- **Memória, skills, automações, Foco e central de avisos**, com aprovação no que é sensível e
  tudo registrado na Atividade.
- **Controle da máquina** no Omarchy, com nível de risco por ação.
- **Atendimento no WhatsApp**, em teste.

O registro completo, item por item:

- Instalador do PC (`deploy/instalar-pc.sh`): serviço do usuário, atalho no menu e o painel aberto
  na configuração inicial, com o Go verificado para o WhatsApp.
- Comando `zervis`: `status`, `doctor` (cada função disponível ou não, com o motivo e como
  resolver), `update` (avança só um caminho limpo e volta sozinho se o painel não subir), `logs`,
  `abrir` e `uninstall` (os dados ficam, a não ser com `--apagar-dados` e a frase de confirmação).
- Conversa com o Zé: o conector ligado a um projeto (o n8n de um cliente) passa a valer só nas
  sessões daquele projeto, e a conversa recebe só os conectores gerais. Antes, todos iam para a
  conversa: pela voz, o Zé usava o n8n sem dizer de qual cliente, e as ferramentas de todos
  custavam tokens em todo turno. A chave "Também na conversa", no cartão, traz um de volta.
- O Zé acha a sessão certa: `sessoes_listar` mostra os conectores de cada sessão. Pergunta sobre
  o n8n com uma sessão ligada a ele vai para ela; com mais de uma, o Zé pergunta qual.
- Atividade: as ferramentas dos conectores MCP usadas pela conversa (Claude e Codex) passam a
  ser registradas, como as do próprio Zé (essência, item 6).
- `conectores_listar` traz o estado do vigia em cada n8n (de pé ou fora do ar), e o lembrete
  avisa ao cérebro que não confere nada: "quando o n8n voltar, me avise" não vira mais um
  lembrete repetido a cada 5 minutos, porque o vigia já avisa.
- Vigia do n8n (ADR 0038): todo conector do MCP de um n8n é vigiado sozinho, uma vez por minuto,
  pelo `/healthz` e pelo `/healthz/readiness` da instância, sem chave e sem modelo. Depois de três
  falhas seguidas, o aviso "<n8n> fora do ar: sem resposta" (ou "erro do servidor", "banco fora")
  vai para a tela e para a Atividade, e é falado conforme o modo de fala; a volta avisa
  "<n8n> voltou". Um aviso por mudança, guardado em SQLite: reiniciar o Zé não repete.
- Skill inicial `fluxos-n8n` (ADR 0038), também nas sessões: criar, editar, testar, publicar e
  investigar fluxos pelo MCP do n8n, na ordem que ele pede (boas práticas, tipos dos nós,
  validação, criação, teste com dados de exemplo). Produção só muda com aprovação; editar guarda
  a versão para voltar; todo fluxo publicado tem um fluxo de erro; credenciais só no n8n.
  A `integrar-sistema` aponta para ela e passa a mandar ligar o conector pelo botão da sessão.
- Sessões: o botão "Conectores", no topo da sessão (e a lista na criação), liga e desliga os MCPs
  do projeto ali mesmo. A escolha vale para todas as sessões daquela pasta; cada conector mostra
  em que outros projetos ele já está ("Também em: …"), e salvar reabre o agente com a conversa.
- Conectores por projeto pelo caminho completo da pasta: dois clientes com pastas de mesmo nome
  em lugares diferentes não se misturam. O nome sozinho, como era antes, continua valendo.
- Conectores: etiqueta "MCP" em cada cartão; "Nome" no formulário de colar, e colar o mesmo JSON
  para outro cliente pede outro nome em vez de sobrescrever. Os projetos saíram do formulário e
  do cartão (lá, só leitura): quem escolhe é a sessão.
- Conectores: "Adicionar" agora pede só para colar a configuração que o serviço fornece, o JSON
  do MCP (`mcpServers`, como o do n8n, do Claude ou do Cursor) ou o comando `curl`, e os
  projetos. "Salvar e testar" cria o conector, guarda tokens e chaves como segredos (nunca no
  arquivo de configuração), testa e mostra as ferramentas na hora. Colar de novo num conector
  existente ("Editar") troca a configuração e mantém as permissões. Os campos ficam em
  "Preencher campos", para quem precisar.
- Conectores: uma linha de cabeçalho fora do formato (`Authorization: N8N_AUTH`) era descartada
  sem aviso, e o conector ficava sem o cabeçalho (no n8n, HTTP 401). Agora o painel avisa
  "Cabeçalho inválido" e não salva; o valor pode ter `:` depois do primeiro. O token colado no
  lugar do nome da variável é recusado sem ser repetido na mensagem. O campo mostra o exemplo.
- Conectores: "Editar" no cartão abre o formulário com o que está gravado (endereço, cabeçalhos,
  segredos, projetos); os segredos guardados e as permissões continuam. Antes só dava para
  remover, o que apagava também os segredos.
- Conectores: "Ferramentas" com HTTP 401 ou 403 mostra "Acesso negado" e, quando o
  `Authorization` está sem o tipo (o token sem `Bearer `, como pede o n8n), diz isso, sem
  mostrar o segredo.
- Skill `integrar-sistema`: numa sessão de código, o agente não instala o conector por conta
  própria (`claude mcp add`, `.mcp.json`): diz à pessoa para pedir ao Zé ou cadastrar em
  Conectores, com o projeto marcado. Quem já instalou a skill atualiza o texto em Skills.
- Integração com sistemas (ADR 0037): a skill inicial `integrar-sistema` traz o método (pesquisar,
  escolher entre MCP e API, credenciais só pelo nome, provar com uma leitura real, registrar o que
  aprendeu) e vale também nas sessões de código. O Zé lista, cadastra (com aprovação) e testa
  conectores pela conversa; o painel mostra o conector novo como pendente. Valor de segredo nos
  argumentos ou no endereço de um conector é recusado.
- Conectores nas sessões de código: cada conector diz em que projetos vale (nome da pasta, ou
  `*`), e as sessões do Claude e do Codex daquele projeto o recebem com os segredos fora da linha
  de comando. Sem projetos, o conector fica só na conversa (o sistema de um cliente não aparece no
  projeto de outro).
- Conectores com login (OAuth): um MCP remoto que pede login (Notion, Linear e outros) entra
  com "Entrar" no cartão do conector, no navegador, sem chave. O Zé guarda os tokens (0600) e uma
  ponte local os renova sozinha, sem recomeçar a conversa nem as sessões. Fora do PC, a volta do
  login chega pelo endereço do painel; se não chegar, cola-se o endereço em que o navegador parou.
- Conectores com login: "Entrar" abre direto a aba de login do fornecedor, sem passo escondido;
  quando o login termina, a aba fecha (ou leva de volta ao painel) e o cartão passa a
  "Conectado" sozinho. Se o navegador bloquear a nova aba, aparece o botão "Abrir login".
- Conectores com login: servidores que não aceitam o registro automático do cliente passam a
  funcionar com um app próprio. O Client ID (e o secret, se houver) é guardado nos detalhes do
  conector (0600, nunca devolvido) e o cartão mostra o endereço de retorno a cadastrar no app;
  o secret segue no corpo do pedido ou em `Authorization: Basic`, como o servidor pedir.
- Servidor (VPS): primeiro acesso sem túnel SSH. O instalador termina com um endereço HTTPS
  (Cloudflare) e um código de uso único para criar a senha; num servidor, quem entra com a senha
  e o código do autenticador faz os ajustes de fora (chaves, contas, autodesenvolvimento), menos
  desligar as proteções. Com só a senha, o endereço continua de pé depois de um reinício.
- Acesso pelo celular: um túnel que ficou de pé sem o endereço anotado (reinstalação) sobe de
  novo, em vez de falhar.
- Código aberto: CONTRIBUTING, SECURITY, CODEOWNERS, modelo de PR e o ADR 0036 (contribuições
  por pull request, `master` protegida, atualização de quem personaliza o Zé em aberto); o guia
  de VPS passa a clonar o repositório público e explica o acesso sem o túnel SSH.
- Voz ao vivo: o que se diz enquanto o Zé pensa não é ouvido, e agora isso aparece na Atividade
  ("Fala não ouvida enquanto o Zé pensava"); buracos no áudio do navegador (rede, tela apagada)
  vão para o registro do serviço.
- Sessões: a sessão nova pelo painel começa no agente que tem conta conectada (antes, sempre
  no Claude), e o Zé cria a sessão numa pasta nova a pedido, sem mandar a pessoa ao painel.
- Painel: a troca de aba mostra na hora o que a página já tinha e se atualiza quando o Zé
  responde; longe do servidor (VPS), cada aba deixa de esperar uma ida e volta de rede. Gravar
  qualquer ajuste invalida o que estava guardado.
- Servidor (VPS): o autodesenvolvimento abre num Zé instalado de um pacote. O instalador cria o
  histórico Git local que a cópia isolada exige, e sem ele o painel diz o que fazer em vez de
  "não foi possível unificar pelo Git".
- Escuta: quando o Deepgram recusa a conexão, o registro e a Atividade dizem o motivo (chave,
  crédito, limite, e a explicação do próprio Deepgram), e uma recusa passageira, inclusive o 401
  intermitente, tenta de novo uma vez sem perder o que foi dito.
- Sessões por voz: cada sessão nova ganha a própria pasta em `~/projetos`, sem precisar dizer o
  caminho; o agente padrão é o que tem conta conectada. Projeto novo numa máquina sem nome no git
  já sai com o primeiro commit.
- Cérebro Codex: as ferramentas do Zé (sessões, lembretes, memória) funcionam com os modelos
  novos do Codex. O Zé baixa, junto com o Codex, o auxiliar que executa essas ferramentas.
- Sessões: a lista de pastas sugeridas não repete as pastas de `~/projetos`.
- Contas: "Entrar" faz o login do Claude Code e do Codex pelo próprio painel (link e código na
  tela), sem terminal na máquina: funciona numa VPS e pelo celular.
- Agentes: o Claude Code e o Codex vêm com o Zé (o Codex oficial, conferido por SHA-256); o
  Codex aceita a chave da OpenAI pelo painel, inclusive a mesma das Respostas rápidas.
- Modelos de som: o download tenta primeiro o espelho do projeto (`ZE_MODELOS_URL`) e cai para a
  fonte original, sempre conferindo o SHA-256; `deploy/publicar-modelos.sh` publica os modelos
  numa release do GitHub, para a voz Cadu não depender de uma única fonte.
- Servidor (VPS): `deploy/instalar-servidor.sh` instala o Zé como serviço que continua depois
  de sair do SSH; guia em `docs/vps.md`. O Zé sobe sem áudio na máquina (a voz chega pelo
  navegador) e sem os modelos de som que não baixaram (painel e texto funcionam).
- O cérebro sabe em que máquina está (Omarchy, outro Linux ou servidor) e, fora do Omarchy,
  não oferece suspender o computador.
- Sessões de código funcionam sem o Claude Code instalado à parte: usam o que vem com o Zé.
- Sessões: excluir uma sessão não trava mais num contêiner sem init (Docker sem `--init`), onde
  os processos encerrados do agente ficavam como zumbis.
- Qualidade: a CI do GitHub roda o `make check` completo a cada envio, com o painel num Chromium
  de verdade, os modelos de som e o Go; teste pulado conta como falha.
- Autodesenvolvimento: a unificação reconhece rascunhos já reconciliados na central e evita
  repetir o mesmo conflito a cada tentativa; conteúdo ou base novos continuam sendo conferidos.

- Autodesenvolvimento: sessão central independente de conta, agente e modelo, com recuperação
  persistente e bloqueio de duplicações. O painel unifica cópias antigas preservando commits,
  rascunhos, histórico e pendências; conflitos interrompem a migração e as origens ficam guardadas.

- Sessões: um evento de conclusão repetido não registra outra resposta nem dispara um segundo aviso.

- Sessões por voz: confirmação curta pelo nome, com o prompt completo no envio e destino fixado
  antes do sim. Cada resultado inclui um resumo em Normal e Mãos livres; várias sessões avisam
  separadamente, sem exigir "próximo". O resumo preserva pendências e tem alternativa sem modelo.

- Atualização: novos pedidos e teclas do terminal ficam bloqueados desde a aprovação até o
  resultado, inclusive no autodesenvolvimento. Conversas e saídas continuam disponíveis para
  leitura; falha ou cancelamento liberam o envio e preservam tarefas pendentes.

- Autodesenvolvimento: trocar Claude, Codex ou conta mantém a mesma sessão, a cópia e os pedidos.
  O limite semanal é reconhecido mesmo quando o aviso chega em partes. Interromper, com
  confirmação, encerra o agente preservando a conversa e libera a troca; a atualização bloqueia
  essas operações enquanto estiver em andamento.

- Atualização: andamento visível em todas as páginas, com etapas, tempo decorrido e estimativa.
  O resultado continua visível depois do reinício; falhas e retorno à versão anterior aparecem
  na tela. Pedidos repetidos não iniciam outra aplicação.

- Atendimento (ADR 0031): página nova para conectar um número de WhatsApp ao Zé pelo QR. Com os
  avisos de lead quente ligados, as mensagens desse número passam a ser a fonte dos avisos, sem
  precisar do WhatsApp aberto no computador. É a base do atendente no WhatsApp e nas ligações
  (docs/plano-atendente.md). Requer o Go na primeira conexão.
- Atendimento: o agente que responde clientes no WhatsApp, separado do Zé, com persona própria
  (nome, empresa, como atender, o que sabe, quando passar para você), Testar sem enviar, modo
  teste só para números escolhidos e a lista "Com você" das conversas passadas para você.
- Atendimento: o agente virou um projeto (`~/projetos/agente-de-atendimento`) com README,
  persona, conhecimento e testes de conversa. "Abrir sessão" cria uma sessão de código nele, e
  "Publicar" só coloca a versão nova para os clientes com todos os testes passando.
- Atendimento: página revista, com um cartão por função. Interruptores claros para responder no
  WhatsApp e atender ligações; o cérebro em destaque, com as chaves de API (Salvar, Testar,
  Remover) na própria página; e o cartão Memória, que mostra o que o agente guarda e apaga.
- Atendimento: nas ligações, o agente fala como numa ligação (as regras de fala do Ligatia),
  sem abreviação ("oito horas", "cento e cinquenta reais") e sem frase de bastidor. Pré-aquecimento,
  geração antecipada e uma reação curta ("Uhum.") enquanto o modelo pensa. A página Atendimento
  mostra e deixa escolher o cérebro do agente; com chave de API, as ligações respondem mais rápido.
- Atendimento: o agente atende ligações do WhatsApp em tempo real (opção "Ligações do WhatsApp"
  no cartão Agente): ouve pelo Deepgram, responde com a mesma persona e fala com a voz do Cadu.
  O cliente pode interromper; quando precisa de você, ele avisa que alguém retorna e encerra.
- Atendimento: o agente só responde em conversa privada. Grupos, status e canais ficam de fora,
  com três travas independentes.
- Atendimento: a Central de Atendimento roda num serviço próprio (`zervis-atendimento`).
  Reiniciar o Zé, inclusive para aplicar melhorias, não derruba mais o WhatsApp nem o agente.
- Avisos do WhatsApp: o Zé lê as notificações do WhatsApp deste computador e avisa só de lead
  quente (quem quer comprar ou mostra interesse real). Desligado por padrão; liga em Voz > WhatsApp ou dizendo
  "liga os avisos do WhatsApp". Nunca responde nem abre a conversa.
- Voz: o Zé não corta mais quem pausa para pensar. Frase que termina pela metade ("e", "que",
  "pra", vírgula) espera o silêncio longo, e a nova escolha Espera (Rápida, Normal, Longa) na
  página Voz define as pausas; Normal espera 1 s em vez de 0,64 s.
- Acesso pelo celular: o túnel roda num serviço próprio; reiniciar o Zé não troca mais o endereço
  (e o celular não pede login de novo). O endereço só muda quando o computador reinicia.
- Confirmação por voz: uma pergunta que demora a tocar (pelo celular) não expira antes de dar
  tempo de responder, e um "sim" atrasado não trava mais o Zé.
- Tarefa interrompida: se o Zé reinicia no meio de um pedido a uma sessão, ele avisa e oferece
  continuar de onde parou (pela voz ou pela faixa na sessão).
- Sessões: o × do topo virou o botão "Excluir", com a confirmação numa faixa abaixo do cabeçalho.
- Autodesenvolvimento: a autorização de ferramentas do Codex também é zona protegida.
- Automações: criação e alteração simultâneas preservam os agendamentos; temporários exclusivos.
- Sessões: Aplicar e Descartar para cópias isoladas, com prévia, confirmação e falhas Git verificadas.
- Sessões: o modelo de cada sessão se escolhe no cabeçalho dela, com a versão; a conversa continua.
- Skills: só as marcadas "Também nas sessões de código" vão para os agentes de código; as outras
  valem só para o Zé.
- Skills: o editor virou formulário (Nome, Quando usar, Do meu jeito, Passos, Pronto quando); o
  arquivo é montado por trás, e "Editar como texto" continua disponível.
- Skills: a página mostra também as skills já instaladas no Claude Code e no Codex (só leitura).
- Memória: cartão "Memória dos projetos" com o estado do ai-memory e quantas páginas ele guarda.
- Memória: o que muda no meio da conversa (painel, aprovação, voz) vale já no próximo pedido.
- Memória: as sugestões que o Zé aprende numa conversa aparecem no painel, com Aprovar e Descartar.
- OmniRoute no painel: Cérebro → OmniRoute, com o endereço e a chave do OmniRoute de quem usa
  (local por http ou num servidor por https) e a lista de modelos dele; também nas Respostas rápidas.
- Respostas rápidas: o modelo vem da lista com a versão (Claude, Codex, Anthropic); o Codex do
  cérebro mostra "Padrão da conta" quando não há modelo escolhido.
- Modelos: o modelo do cérebro se escolhe no painel (a mesma lista das sessões) e vale na hora;
  "Voz rápida" passa a se chamar "Respostas rápidas" e fica junto do Cérebro.
- O modo de fala "Avisos" passa a se chamar "Normal" ("modo avisos" por voz continua valendo).
- Chamado universal: o "Ei Zé" vem treinado no repositório, com vozes sintéticas, e funciona para
  qualquer pessoa sem gravar a própria voz. A gravação pessoal virou ajuste opcional.
- O chamado ignora silêncio e som de fundo: precisa de volume de alguém falando ao microfone
  (configurável em `ativacao.nivel_minimo_dbfs`).
- Silencioso trava o microfone: nem "Ei Zé", nem o botão, nem o Ao vivo; a conversa é pela tela.
- O Zé tem a vez: enquanto ouve, pensa ou fala, vídeo e música (navegador e players) pausam e
  voltam depois. Chamado sem ninguém falar depois fecha a escuta em 6 s.
- "Repete" (ou "não entendi", "fala de novo") repete a última fala do Zé inteira, na hora.
- Central de avisos (ADR 0029): o Zé narra as sessões em vez de ler a resposta delas ("A sessão
  Loja terminou. Ela corrigiu o login."), com um toque antes; aprovação e falha passam na frente;
  vários avisos viram uma oferta ("Duas novidades… Começo pela Site?") e a pessoa conduz com
  "começa", "próximo", "depois" e "o que ela disse?". A Conversa mostra o que espera.
- Conversa no painel: o fio do dia com o Zé (pedidos, respostas e avisos) e o campo para escrever.
  No Silencioso, o que o Zé não falou aparece também como notificação em qualquer página.
  Conectores passa a carregar só quando aberto.
- Revisão do painel: as sessões no terminal (Claude e Codex) passam a receber as skills do
  usuário, como a página promete. Reiniciar o Zé não registra mais "o túnel caiu" nem erros de
  conexão do painel; o diagnóstico ignora o encerramento normal do agente.
- Segurança: aplicar ou reiniciar o Zé só do próprio PC. A voz do celular e o texto digitado não
  aplicam, e a zona protegida nunca entra pela voz, só pelo painel com a revisão marcada.
- Manutenção é um estado do Zé (ADR 0028): liga por voz ou no Autodesenvolvimento, deixa o
  painel em laranja, e só nele valem Diagnosticar e Aplicar. Aplicar espera as sessões de outros
  projetos terminarem, sem interromper ninguém.
- Reinício e atualização: o painel mostra "Reconectando…" e recarrega sozinho quando o Zé volta.
  A volta automática desiste em segundos quando a versão nova cai ao subir, e a cópia isolada
  volta a ficar igual ao Zé em uso. Volta testada de ponta a ponta (13/10/2026).
- A página Melhorias passa a se chamar Autodesenvolvimento, assim como a sessão do Zé.
- Imersão no PC só roda à vista: sair dela ou esconder o painel desliga a câmera e o holograma.
- Diagnóstico de uso: o túnel do acesso de fora sobe de novo sozinho quando cai e revoga o
  endereço antigo; a voz do navegador reconecta após queda de rede e separa "desligou" de "caiu";
  o modo imersivo guarda a própria saída e o vigia mostra o código de saída, sem chamar de queda
  a saída ordenada; escuta vazia fecha com o bip em vez de "não entendi"; o relatório agrupa cada
  erro não tratado pela exceção final e onde ela nasceu.
- Regras de fala (ADR 0027): aviso falado em no máximo 30 palavras, com o resto na tela; o fim
  da sessão de melhorias é uma frase; aviso cortado volta uma vez só; o mesmo aviso não se repete
  em 2 minutos.
- O Zé começa aqui como projeto aberto, para instalar do zero. Ele herda o núcleo já existente:
  voz (Deepgram e Piper), cérebro trocável, via rápida, memória curta e longa, skills, Foco,
  automações, sessões de agentes de código e o painel.
- Pastas de dados e serviços com o nome `zervis`, fuso do sistema, e nada de nome, caminho ou
  serviço de alguém fixo no código (um teste vigia isso).
- Licença AGPL-3. A voz vem junto: o Piper roda dentro do Zé e a voz Cadu é baixada e conferida
  na primeira subida. Primeiro som em ~150 ms (antes ~320 ms pelo serviço à parte).
- Configuração inicial no painel: sem perfil, o painel abre nela. Perfil (nome, sobre e fuso),
  acesso ao Claude (assinatura ou chave de API, com teste de conexão) e reconhecimento de fala.
  Perfil e acesso também ficam em Ajustes; mudanças valem sem reiniciar (o fuso, no próximo início).
- A chave do Deepgram colada no painel agora liga também a palavra de ativação, sem reiniciar.
- O modo imersivo agora é parte do Zé (ADR 0014): o holograma com as expressões e a boca que
  acompanha a voz, o Núcleo com os orbes e a tela movida pelas mãos vêm no repositório, e o Zé
  sobe o servidor junto com ele. Os testes da página rodam em `make check-imersivo`.
- Modo imersivo limpo para quem começa do zero: as esferas são Mapa, Hoje, Trabalho, Acervo e
  Guia, cada uma alimentada pelo próprio Zé e visível só quando tem conteúdo. Sem Orca nem lista
  de ferramentas no Mapa; medidores técnicos só no modo desenvolvedor (docs/imersivo/ESFERAS.md).
- O Acervo é a pasta do Zé nos dados de quem usa (`acervo/imagens` e `acervo/3d`), sem arquivos de
  exemplo; o orbe só aparece quando há imagem ou modelo 3D nela.
- Guia do modo imersivo em português, sobre o Zé: primeiros passos, gestos, atalhos, as esferas e
  os comandos de voz. Os atalhos de teclado também ficam no menu de configurações (tecla D), e o
  anel mostra o estado em português.
- Modelos em três camadas (ADR 0015): Voz rápida (conversa simples, em menos de um segundo),
  Cérebro (pedidos com ação; agente, com o acesso) e Sessões de código (agentes que continuam
  depois). O Codex aparece como próxima opção do cérebro e das sessões.
- O modo manutenção não depende mais do Orca: o Zé abre uma sessão própria de código no próprio
  repositório ("Zé · manutenção"), a reaproveita nas próximas vezes e fala o resumo do agente. A
  zona protegida, os testes e o reinício seguro continuam iguais.
- Acesso como no Orca: o Zé mostra os agentes instalados nesta máquina (Claude, Codex) e o login
  feito em cada um, sem fazer login de assinatura. Sai o campo de token da assinatura; a chave de
  API da Anthropic fica como alternativa.
- O Orca saiu do núcleo: o cérebro delega trabalho de código às sessões próprias do Zé pelas
  ferramentas `sessoes_listar`, `sessao_criar`, `sessao_enviar`, `sessao_ler` e `sessao_parar`
  (ler é livre; criar, mandar e parar pedem aprovação). Persona e arquitetura acompanham.
- O ai-memory vem embutido (ADR 0016): o Zé usa o da máquina ou baixa o binário oficial (versão
  e SHA-256 fixos) e o roda junto. As sessões de código do Zé alimentam a memória pelos hooks dele
  e, ao começar, recebem a passagem do que a sessão anterior fez no mesmo projeto.
- Contas dos agentes (ADR 0016): em Modelos, cada agente (Claude, Codex) lista as contas desta
  máquina com o login, o e-mail mascarado e o plano; dá para adicionar outra conta (uma pasta de
  login própria), entrar nela pelo próprio agente (o Zé abre o terminal), escolher a conta em uso
  e remover. O cérebro e as sessões usam a conta escolhida.
- O Codex é motor das sessões de código: ao criar uma sessão, escolhe-se Claude ou Codex; o Codex
  roda pelo `codex exec` na conta da sessão, escreve só na pasta do projeto e continua a mesma
  conversa nos pedidos seguintes. O cabeçalho da sessão mostra o agente e a conta.
- Troca de agente ou de conta no meio da sessão, sem perder a conversa (ADR 0016): na mesma
  agente, a conversa nativa vai para a conta nova e continua inteira; noutro agente, ele recebe a
  passagem do que já foi feito e, ao voltar, retoma a própria conversa com o que mudou. Botão
  Trocar na sessão, ferramenta `sessao_trocar` no cérebro e aviso quando a conta bate o limite.
- Créditos esgotados avisados na tela: quando a conta do agente bate o limite, a sessão mostra
  "Créditos esgotados" com botões "Continuar com <outra conta>", que trocam de conta e mandam de
  novo o pedido que ficou sem resposta. O agente e a conta da sessão se trocam ali mesmo, num
  seletor no cabeçalho.
- O ícone do Zé (o chimpanzé holográfico) no topo do menu lateral do painel e na aba do navegador;
  acende e pulsa quando o Zé está ativo.
- A sessão de código é o terminal real do agente (ADR 0017): o `claude` ou o `codex` rodando na
  pasta e na conta da sessão, com todos os comandos dele (`/model`, `/effort`, `/compact`...). O
  cabeçalho mantém agente e conta (a troca reabre o terminal sem perder a conversa), o aviso de
  créditos esgotados, os arquivos e os anexos (arrastar, colar ou "+": o caminho vai para o
  terminal). O que se digita e o que o agente responde continuam na conversa do Zé, para a
  passagem entre agentes e para o cérebro acompanhar.
- Trocar de agente não dispara mais um pedido automático: o resumo do que já foi feito entra como
  contexto do agente novo (ou fica no campo, junto com o próximo pedido), sem gastar um turno.
- Modos de fala (ADR 0018): Silencioso (nada falado, chamado desligado), Avisos (padrão: fim de
  sessão em uma frase, aprovação, créditos e erros) e Mãos livres (também a resposta da sessão,
  resumida para ouvir). Troca no menu lateral, na página Voz, com Alt+M ou por voz. O que está
  aberto na tela não é falado.
- Mãos livres de verdade: o Zé sabe de qual sessão se fala (a do último aviso, a aberta na tela
  ou pelo nome), e "diz pra ela rodar os testes" vai para ela; depois de um aviso de sessão ele já
  fica ouvindo a resposta, sem "Ei Zé"; "como está a Loja?" conta os comandos e os arquivos que o
  agente mexeu.
- Voz em qualquer Linux (ADR 0021): a escolha "Escuta" na página Voz, "Sempre" ou "Com a janela
  aberta" (esta só com Hyprland). Sem Hyprland o Zé escuta o chamado enquanto estiver rodando, e
  usa o microfone padrão do sistema quando o MIC FX do Omarchy não existe.
- Voz pelo navegador (plano da voz remota, etapa 1): o botão "Conectar voz" no menu lateral liga o
  microfone do navegador ao Zé por uma sala LiveKit que o próprio Zé baixa, confere e mantém, só
  no endereço local. Conectado, o microfone do PC fecha e a voz do Zé sai pelo navegador.
- Cérebro Codex voltou a subir: o Codex 0.162 recusava o nome do MCP entre aspas no `-c`.
- O chamado repetido ("Ei Zé" de novo, ou o "Eis é" que o Deepgram às vezes escreve) não vira mais
  "Não consegui entender": o Zé segue ouvindo, e o chamado sai do começo do pedido. Pela voz no
  navegador, a fala que começa durante o bip fica no pedido (o navegador já cancela o eco).
- Segurar para falar (ADR 0022): botão no menu lateral e espaço; segurar envia ao soltar, um toque
  começa e outro envia. Nova escolha "Ativação" na página Voz: "Ei Zé" ou Só o botão (no celular,
  o microfone só transmite com o botão apertado). O Silencioso agora só cala o Zé.
- Voz pelo navegador: uma reconexão deixava duas faixas de microfone escrevendo juntas e o Zé
  ouvia frases trocadas; agora vale só a mais recente.
- Voz ao vivo (ADR 0023): com a voz conectada o Zé ouve sem parar, sem "Ei Zé", até desconectar;
  silêncio, "ok" e ruído não encerram nem pedem repetição, e os avisos saem nas pausas. O botão de
  falar virou um pedido só: depois da resposta, o Zé espera o botão de novo.
- Menu lateral com grupos recolhíveis (Trabalho, O Zé, Ajustes), lembrados no navegador; o grupo
  da página aberta fica sempre aberto. A voz virou uma barra no rodapé do menu: modo de fala, Ao
  vivo e Falar. No celular, o menu vira uma barra no topo e o conteúdo não fica mais por baixo.
- O ícone do Zérvis no menu mostra o estado do Zé com animação: ondas ouvindo, brilho girando na
  borda pensando, pulso falando, âmbar esperando o "sim"; apagado quando inativo. O texto do estado
  saiu do menu (fica na dica do ícone), e o painel confere o estado a cada segundo.
- Acesso pelo celular (plano da voz remota, etapa 2): na página Voz, Ativar publica o painel e a
  sala de voz na rede privada do Tailscale (`tailscale serve`, HTTPS válido), e a mídia da voz passa
  a usar o endereço da máquina nessa rede. Nada fica aberto na internet.
- Voz pelo celular em casa: o Chrome do Android não manda o áudio pela VPN do Tailscale; o servidor
  de voz passa a oferecer também o endereço do PC na rede de casa, e o cartão "Acesso pelo celular"
  mostra o comando que libera o firewall só para essa rede. O registro do LiveKit fica em
  `livekit.log`, na pasta de estado.
- Senha de acesso (roteiro, passo 4.1): o próprio PC entra direto; qualquer outro aparelho passa
  pela tela Entrar, uma vez por aparelho ("lembrar este aparelho": 30 dias). A senha é guardada só
  como resumo (scrypt), cinco erros bloqueiam por 15 minutos, e trocar a senha ou "Encerrar
  acessos" desconecta todos. Ativar o acesso pelo celular exige a senha definida.
- Voz pelo HTTPS (ADR 0024): o Ao vivo do navegador manda o microfone e recebe a voz do Zé pelo
  WebSocket do próprio painel, sem WebRTC: onde o painel abre, a voz funciona, sem porta nem firewall.
  A tela fica ligada durante o ao vivo. O painel não carrega mais o cliente do LiveKit.
- Acesso de qualquer lugar sem nada no celular (roteiro, passo 4.3): em Voz > Acesso pelo celular,
  Ativar abre um túnel do Cloudflare que o Zé baixa e confere, e mostra o endereço e um QR; o
  celular abre no navegador, entra com a senha e fala pelo ao vivo, em casa ou no 4G. O painel vira
  app instalável (ícone na tela inicial). Pedido que chega por túnel ou proxy nunca vale como o
  próprio PC. O Tailscale fica como alternativa, só se estiver instalado.
- Segurança do acesso de fora: código do autenticador (verificação em duas etapas, TOTP) obrigatório
  para o acesso de qualquer lugar; bloqueio de tentativas por endereço de origem (quem ataca não
  tranca quem usa); aviso falado e na tela quando um aparelho entra, com a lista de aparelhos e
  Desconectar em cada um; ajustes de acesso (senha, código, túnel) só pelo próprio PC.
- Imersão no celular: em outro aparelho, a aba Imersão mostra o holograma do Zé em tela cheia,
  reagindo à conversa (ondas ouvindo, que crescem com a sua voz; brilho girando pensando; pulso no
  volume real da fala; âmbar esperando o "sim"), com Ao vivo e Falar grandes embaixo. A Imersão
  completa, com as mãos e o Núcleo, continua só no PC.
- Painel no celular refeito: barra no topo com o menu, menu deslizante com os grupos e a voz numa barra
  fixa embaixo (Fala, Ao vivo, Falar); em Sessões, uma coisa por vez (a lista ou a sessão, com
  "Sessões" para voltar) e o cabeçalho da sessão em duas linhas. Holograma em resolução cheia.
- Depois de reiniciar o computador, o Zé dizia que o Codex não estava instalado: o serviço sobe com
  um PATH mínimo, antes de a sessão carregar o ambiente da pessoa. Agora o Zé completa o PATH na
  subida com o do shell de login e as pastas pessoais de programas (~/.local/bin, mise, npm, bun…).
- Atividade (ADR 0025): tudo o que o Zé executa fica registrado, com o comando, como foi autorizado
  (livre, aprovado, frase exata), de onde veio o pedido e o resultado; também as negadas, as falhas,
  o que ele não entendeu (com o que ouviu), as correções e os pedidos atendidos. Nova página
  Atividade, com o registro técnico do serviço e "Copiar diagnóstico". Nova ação: suspender o
  computador (confirmação falada).
- Essência do Zé (`docs/essencia.md`, ADR 0026): o que ele é e não deixa de ser. A sessão de
  manutenção passa a ler a essência, só trabalha no próprio Zé (recusa o resto) e tem a zona
  protegida ampliada com a segurança nova (senha, túnel, atividade, WebSocket) e a persona.
- Sessão "Zé · melhorias" (ADR 0026, passo 2): fixa no topo de Sessões, trabalha numa cópia isolada
  do Zé (git worktree) e mostra o que mudou; "Aprovar e aplicar" roda os testes na cópia, junta ao
  Zé em uso e reinicia com o reinício seguro (zona protegida exige a revisão marcada; só pelo
  próprio PC); "Descartar" volta a cópia ao Zé em uso. "Reinicia o Zé" por voz também aplica.
- Página Melhorias (ADR 0025 e 0026): a sessão do Zé sai de Sessões e mora aqui, só no próprio PC.
  Diagnosticar monta o relatório do que deu errado (falhas, não entendi, correções, negadas e os
  erros que mais se repetem no registro técnico, agrupados por causa) e o entrega à sessão, que
  propõe as correções sem implementar até a pessoa escolher.
- Sessão de código aberta e fechada sem nenhum pedido não trava mais ao reabrir ("No conversation
  found"): o Zé só retoma conversas do Claude que existem e, se não existir, começa uma nova.
