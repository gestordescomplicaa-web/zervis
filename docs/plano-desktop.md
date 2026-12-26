# Operador de PC do Zérvis (estilo Skydive)

Camada de controle rápido de desktop do Zérvis, projetada para operar o computador do usuário após
permissão explícita — com velocidade de execução local em lote, segurança *fail-closed* e
arquitetura multiplataforma (**Linux, macOS e Windows**).

## Como funciona

1. **Concessão explícita e temporária (`pc_controle_iniciar` / `pc_controle_parar`)**
   - O controle nasce **desligado** (`controle_ativo = False`).
   - Ativar exige aprovação falada de quem usa, com tempo limite configurável (padrão 10 min,
     máximo 30 min) e escopo opcional de aplicativos (`apps_permitidos`).
   - `pc_controle_parar` funciona como *kill switch* instantâneo (sempre livre, sem perguntar) e
     interrompe qualquer lote em andamento.

2. **Percepção leve antes de tirar print**
   - `pc_estado`: capacidades do driver, tempo restante e janela em foco.
   - `pc_janelas`: lista estruturada de janelas abertas em milissegundos.
   - `pc_arvore`: árvore de acessibilidade da janela em foco (quando disponível no SO).
   - `pc_tela`: print PNG rápido salvo com permissão `0600` quando for necessário enxergar a tela.

3. **Execução em lote ultrarrápida (`pc_agir`)**
   - Recebe até **12 passos encadeados** (`abrir_app`, `focar`, `clicar`, `mover`, `rolar`,
     `digitar`, `tecla`, `atalho`, `esperar`, `clipboard_ler`, `clipboard_escrever`) em um único
     turno do cérebro, executados localmente com intervalo de `40 ms` entre passos.

## Segurança *fail-closed*

- **Sem sessão ativa, nada roda**: `pc_agir` é recusado tanto em `prechecar` quanto dentro do
  controlador.
- **Janelas e apps sensíveis bloqueados**: cofres de senha (`1Password`, `Bitwarden`, `KeePassXC`,
  `KWallet`, `Keychain`), autenticação do SO (`polkit`, `pkexec`, `pinentry`, `sudo`) e títulos de
  senha/banco/pagamento não podem ser focados, lidos na árvore nem operados.
- **Proteção contra vazamento de segredos**: textos digitados ou gravados no clipboard são
  validados por `navegador.mascarar` (senhas, tokens e cartões são bloqueados); leitura do
  clipboard e títulos de janela também passam por máscara.
- **Zero `shell=True`**: todos os drivers invocam binários com lista fixa de argumentos e variáveis
  de ambiente isoladas.
- **Atalhos destrutivos bloqueados**: combinações como `ctrl+alt+delete`, `ctrl+alt+backspace`,
  `alt+f4`, `super+shift+q` e `cmd+q` são recusadas antes de executar.

## Drivers multiplataforma (`zervis/sistema/desktop_drivers.py`)

| Plataforma | Backend | Janelas | Tela | Mouse / Teclado | Árvore UI | Clipboard |
| --- | --- | --- | --- | --- | --- | --- |
| **Linux (Wayland/Hyprland)** | `hyprctl`, `grim`, `wtype`, `ydotool`, `wl-copy`/`wl-paste` | Sim | Sim | Sim | Fallback | Sim |
| **Linux (X11)** | `wmctrl`, `xdotool`, `scrot`, `xclip` | Sim | Sim | Sim | Fallback | Sim |
| **macOS** | `osascript` (System Events), `screencapture`, `cliclick`, `open -a`, `pbcopy`/`pbpaste` | Sim | Sim | Sim | Sim | Sim |
| **Windows** | PowerShell + Win32 `User32` / `Windows.Forms` / `UIAutomationClient` | Sim | Sim | Sim | Sim | Sim |
