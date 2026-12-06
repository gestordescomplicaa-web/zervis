# 0158 — Zérvis Core, módulos opcionais e modo explícito (PC / servidor)

- Data: 06/12/2026
- Status: **Aceito** (coberto por `tests/test_modulos.py` e pelo teste de navegador em
  `tests/test_painel_no_navegador.py`).
- Complementa o [ADR 0034](0034-instalacao-vps.md) (instalação em VPS) e o
  [ADR 0089](0089-dispositivos-locais.md) (dispositivos locais fora do núcleo).

## Contexto

O Zérvis cresceu para servir tanto o uso diário do fundador quanto novas instalações limpas no PC
Linux e em VPS. Com o tempo, duas dores ficaram evidentes para quem instala do zero:

1. **Menu e ferramentas inchados por domínios pessoais/verticais:** numa instalação limpa, o painel
   exibia abas como *Marketing, Prospecção, Empresas, Projetos 3D, Dispositivos, Imersão 3D* e
   *Redes sociais*, e o cérebro recebia dezenas de ferramentas dessas áreas mesmo quando a pessoa
   só queria o núcleo universal (voz, sessões de código, navegador/RPA, memória, skills, apps e
   conectores).
2. **Detecção frágil de PC vs. servidor (`zervis/sistema/maquina.py`):** `Maquina.servidor`
   dependia apenas de não existir `omarchy`, sessão gráfica nem `/usr/bin/parec`. Instalar
   `pulseaudio-utils` numa VPS fazia o Zérvis acreditar que era um PC local, alterando o
   comportamento do painel remoto e da persona.

## Decisão

1. **Zérvis Core limpo por padrão (`zervis/modulos.py`):** toda instalação nova nasce apenas com o
   núcleo universal ativo (*Início, Sessões, Foco, Automações, Pesquisas, Memória, Skills, Apps,
   Conectores, Atividade, Autodesenvolvimento e Ajustes*).
2. **Sete módulos opcionais desligados por padrão:** `atendimento` (*Redes sociais*), `empresas`,
   `marketing`, `prospeccao`, `imersao`, `projetos3d` e `dispositivos`.
   - Configuráveis em `config.toml` (`[modulos]`) e pelo painel em **Ajustes → Módulos**
     (`~/.config/zervis/modulos.json`, escrita atômica `0600`, precedência: padrão < `config.toml`
     < `modulos.json`).
   - O menu lateral esconde abas de módulos desligados e oculta cabeçalhos de seção vazios
     (*Negócio*, *Casa*).
   - O cérebro omite os grupos de ferramentas dos módulos desligados (`ferramentas.por_grupo`) e o
     servidor MCP do atendente quando `atendimento` está desligado, reduzindo o contexto de
     ferramentas.
   - `mapa.texto()` lista as páginas ativas e informa em uma linha quais módulos opcionais estão
     desativados e ativáveis em **Ajustes → Módulos**.
3. **Modo explícito de máquina (`[maquina].modo` e `ZERVIS_MODO`):** aceita `"auto"`, `"pc"` ou
   `"servidor"`. `ZERVIS_MODO` no ambiente prevalece sobre `config.toml`, que prevalece sobre a
   detecção automática. O `Dockerfile` define `ZERVIS_MODO=servidor` e `deploy/instalar-servidor.sh`
   grava um drop-in systemd com `ZERVIS_MODO=servidor` no modo servidor.

## Consequências

- Quem instala o Zérvis do zero no PC ou numa VPS encontra uma interface enxuta, menos ferramentas
  no contexto do modelo e distinção confiável entre PC e servidor.
- Quem já utiliza módulos extras no localhost mantém tudo disponível em um clique em
  **Ajustes → Módulos** (ou declarando `[modulos]` em `config.toml`).
- Passo seguinte (Fase 2, fora deste PR): extrair os módulos personalíssimos (*Projetos 3D*,
  *Dispositivos*, *Marketing* e *Prospecção*) para servidores MCP e skills externos ao repositório
  do núcleo.
