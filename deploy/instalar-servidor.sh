#!/bin/sh
# Instala o Zé num servidor Linux sem tela nem áudio (VPS), como serviço do usuário que continua
# de pé depois de sair do SSH e sobe com a máquina (ADR 0034). Rode no repositório, como usuário
# comum, numa sessão SSH desse usuário:
#   deploy/instalar-servidor.sh
# No fim, ele mostra um endereço HTTPS (Cloudflare) e um código de primeiro acesso: abra o
# endereço, crie a senha e ligue o código do autenticador, sem túnel SSH. Guia: docs/vps.md.
set -eu
MODO=servidor
DESENVOLVIMENTO=
for argumento in "$@"; do
  case "$argumento" in
    --pc) MODO=pc ;;
    --desenvolvimento) DESENVOLVIMENTO=1 ;;
    *) echo "Uso: $0 [--pc] [--desenvolvimento]" >&2; exit 1 ;;
  esac
done
UV_VERSAO=0.11.32
# Sem a variável, fica a porta que o serviço já usa (reinstalar não troca o endereço do painel).
EM_USO=$(systemctl --user show zervis -p Environment --value 2>/dev/null | tr ' ' '\n' \
  | sed -n 's/^[A-Z]*_PAINEL_PORTA=\([0-9]*\)$/\1/p' | tail -n1)
PORTA=${ZERVIS_PAINEL_PORTA:-${JARVIS_PAINEL_PORTA:-${EM_USO:-8795}}}
REPO=$(cd "$(dirname "$0")/.." && pwd)
USUARIO=$(id -un)

# --- a versão publicada (ADR 0089) -------------------------------------------------------------
# O `git clone` do README traz a master, que é desenvolvimento. Numa instalação nova (sem
# configuração do Zé), o instalador volta para a última versão publicada e recomeça já nela, como
# o `zervis update` faz depois. Reinstalar um Zé que já existe não mexe na versão;
# --desenvolvimento fica na master.
fixar_versao() {
  [ -z "$DESENVOLVIMENTO" ] && [ -z "${ZERVIS_VERSAO_FIXADA:-}" ] || return 0
  [ ! -e "${XDG_CONFIG_HOME:-$HOME/.config}/zervis" ] || return 0
  [ "$(git -C "$REPO" symbolic-ref --quiet --short HEAD 2>/dev/null)" = master ] || return 0
  [ -z "$(git -C "$REPO" status --porcelain 2>/dev/null)" ] || return 0
  topo=$(git -C "$REPO" rev-parse HEAD 2>/dev/null) || return 0
  [ "$topo" = "$(git -C "$REPO" rev-parse '@{u}' 2>/dev/null)" ] || return 0
  versao=$(git -C "$REPO" tag --list 'v[0-9]*' --sort=-v:refname | head -n1)
  [ -n "$versao" ] || return 0
  alvo=$(git -C "$REPO" rev-parse "$versao^{commit}")
  [ "$alvo" != "$topo" ] || return 0
  git -C "$REPO" merge-base --is-ancestor "$alvo" HEAD || return 0
  echo "Instalando a versão publicada $versao (para a master: --desenvolvimento)."
  git -C "$REPO" reset --hard --quiet "$alvo"
  ZERVIS_VERSAO_FIXADA=1 exec "$REPO/deploy/instalar-servidor.sh" "$@"
}
fixar_versao "$@"

falta() {
  echo "Falta: $*" >&2
  exit 1
}

# --- o que precisa existir antes -------------------------------------------------------------
[ "$(uname -s)" = Linux ] || falta "Linux."
[ "$(id -u)" -ne 0 ] || falta "um usuário comum. Como root, os agentes de código teriam acesso \
total ao servidor. Crie um (sudo adduser ze) e entre por SSH com ele."
glibc=$(getconf GNU_LIBC_VERSION 2>/dev/null | awk '{print $2}')
case "$glibc" in
  2.2[89]* | 2.[3-9]* | [3-9].*) ;;
  *) falta "glibc 2.28 ou mais nova (achei: ${glibc:-nenhuma}; Alpine não serve)." ;;
esac
for programa in git make curl; do
  command -v "$programa" >/dev/null || falta "$programa (sudo apt install $programa)."
done
command -v systemctl >/dev/null || falta "systemd."
systemctl --user show-environment >/dev/null 2>&1 || falta "o systemd do usuário. Entre por SSH \
direto como $USUARIO (su e sudo -u não abrem a sessão do usuário)."
if [ "$MODO" = pc ]; then
  [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] || falta "uma sessão gráfica. Rode no terminal do PC."
  navegador=
  for programa in chromium chromium-browser google-chrome google-chrome-stable xdg-open; do
    if command -v "$programa" >/dev/null; then navegador=$programa; break; fi
  done
  [ -n "$navegador" ] || falta "um navegador e xdg-utils (sudo apt install xdg-utils)."
  for programa in parec paplay pactl; do
    command -v "$programa" >/dev/null || echo "Aviso: falta $programa para o áudio local. \
No Ubuntu: sudo apt install pulseaudio-utils. O painel continua disponível."
  done
fi

# --- uv, dependências e modelos --------------------------------------------------------------
PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null; then
  echo "Instalando o uv $UV_VERSAO em ~/.local/bin"
  # Baixado antes de rodar: com `curl | sh`, um download que falha passa como sucesso.
  instalador=$(mktemp)
  curl -fLsS "https://astral.sh/uv/$UV_VERSAO/install.sh" -o "$instalador" \
    || falta "acesso a astral.sh para baixar o uv."
  sh "$instalador"
  rm -f "$instalador"
  command -v uv >/dev/null || falta "o uv (a instalação dele não terminou)."
fi
cd "$REPO"
# O autodesenvolvimento trabalha numa cópia isolada do código (git worktree) e precisa do Git.
# O código enviado como pacote (git archive + scp) chega sem o .git: aqui ele ganha um histórico
# local. Cada reinstalação registra o código novo como mais um commit, e nada sai da máquina.
GIT="git -c user.name=Zérvis -c user.email=zervis@localhost"
[ -e .git ] || $GIT init -q
if [ -n "$(git status --porcelain 2>/dev/null)" ] || ! git rev-parse -q --verify HEAD >/dev/null; then
  git add -A
  $GIT commit -qm "Zé instalado neste servidor" || echo "Aviso: o histórico Git local não foi criado; \
o autodesenvolvimento não vai abrir."
fi
uv sync --frozen
echo "Preparando o Go para o WhatsApp e as ligações..."
GO_BIN=$(uv run python -m zervis.atendimento.preparar_go) \
  || falta "Go verificado para o WhatsApp e as ligações. Confira o acesso a go.dev."
PATH="$GO_BIN:$HOME/.local/bin:$PATH"
echo "Preparando o Node 22 para o navegador do Zé..."
if NODE_BIN=$(uv run python -m zervis.navegador.preparar_node); then
  PATH="$NODE_BIN:$PATH"
else
  echo "Aviso: o Node 20+ não foi preparado agora; o navegador do Zé precisa dele."
fi
export PATH
uv run python -m zervis.preparar || echo "Aviso: os modelos de som não baixaram. O Zé sobe sem \
voz e baixa de novo no próximo início."
# Claude Code e Codex prontos, também como comandos no terminal (ADR 0035).
uv run python -m zervis.cerebro.agentes_nativos

# --- serviço -----------------------------------------------------------------------------------
make instalar PORTA="$PORTA"
DROPIN="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/zervis.service.d"
if [ "$MODO" = servidor ]; then
  # Modo servidor explícito (ADR 0158): não confunde a VPS com PC mesmo se `parec` existir.
  install -d "$DROPIN"
  printf '[Service]\nEnvironment=ZERVIS_MODO=servidor\n' > "$DROPIN/modo.conf"
  systemctl --user daemon-reload
fi
# Sem linger, o systemd encerra os serviços do usuário quando a última sessão SSH fecha.
if [ "$MODO" = servidor ] && ! loginctl enable-linger "$USUARIO" 2>/dev/null; then
  echo "Para o Zé continuar depois de sair do SSH, rode uma vez: sudo loginctl enable-linger $USUARIO"
fi
if [ "$MODO" = pc ]; then
  # O serviço precisa da sessão gráfica atual para abrir as janelas locais.
  for variavel in DISPLAY WAYLAND_DISPLAY XAUTHORITY XDG_CURRENT_DESKTOP; do
    printenv "$variavel" >/dev/null 2>&1 || continue
    systemctl --user import-environment "$variavel"
  done
fi
# No servidor o Zé fica sempre de pé. No PC ele é um programa (ADR 0079): liga agora para a
# configuração inicial e depois só ao abrir o atalho; fechar a última janela o desliga.
if [ "$MODO" = servidor ]; then
  systemctl --user enable zervis
fi
systemctl --user restart zervis

# --- conferência -------------------------------------------------------------------------------
printf "Esperando o painel"
i=0
until curl --fail --silent --max-time 2 -o /dev/null "http://127.0.0.1:$PORTA/"; do
  i=$((i + 1))
  if [ $i -ge 120 ] || ! systemctl --user is-active --quiet zervis; then
    echo
    echo "O Zé não subiu. Últimas linhas do registro:" >&2
    journalctl --user -u zervis -n 30 --no-pager >&2 || true
    exit 1
  fi
  printf "."
  sleep 1
done
echo " pronto."

if [ "$MODO" = servidor ]; then
  navegador=
  for programa in chromium chromium-browser google-chrome-stable google-chrome; do
    if command -v "$programa" >/dev/null; then navegador=$programa; break; fi
  done
  if [ -z "$navegador" ]; then
    echo "Opcional: Chromium/Chrome, para o navegador do Zé abrir sites (veja docs/vps.md)."
  fi
fi
echo
if [ "$MODO" = pc ]; then
  echo "Zérvis instalado. Painel: http://127.0.0.1:$PORTA/"
  echo "Abra também pelo atalho Zérvis no menu de aplicativos."
  echo "Comando: zervis status, doctor, update e logs (em ~/.local/bin)."
  setsid -f "$REPO/deploy/abrir-painel.sh" >/dev/null 2>&1
  exit 0
fi
echo "O Zé está rodando neste servidor (serviço zervis do usuário $USUARIO)."
echo "Preparando o acesso ao painel (endereço seguro do Cloudflare)..."
echo
# Endereço HTTPS e convite de uso único: o primeiro acesso dispensa o túnel SSH.
uv run python -m zervis.portal.primeiro_acesso
echo
echo "Comando: zervis status, doctor, update e logs (em ~/.local/bin)."
