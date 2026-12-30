# O Zé numa VPS

Para instalar e operar o Zérvis num servidor Linux sem tela nem áudio (VPS ou Docker).

No servidor, o Zé nasce com o **Zérvis Core** limpo (ADR 0158): cérebro, memória, skills, Foco,
sessões de código isoladas nos projetos do servidor, navegador/roteiros, automações, apps,
conectores, avisos e painel. O instalador fixa `ZERVIS_MODO=servidor` (e a imagem Docker também),
evitando confusão com PC local mesmo se pacotes de áudio existirem no sistema.

Você fala com ele pelo navegador do computador ou pelo app Android (`Zé Voz`). Recursos opcionais
como *Redes sociais (WhatsApp/Instagram)*, *Empresas*, *Marketing*, *Prospecção* ou *Imersão 3D*
ficam desligados por padrão e podem ser ativados em **Ajustes → Módulos** (ou em `[modulos]` no
`config.toml`). O que depende de hardware local (microfone PipeWire, janela, câmera, impressora
local, ações do Omarchy) não existe no servidor, e a persona já reflete isso.

## O que precisa

| Item | Mínimo |
|---|---|
| Servidor | Linux x86-64 ou arm64 com glibc 2.28 ou mais nova (Ubuntu 22.04 ou 24.04, Debian 12). Alpine não serve |
| Memória | 2 GB; 4 GB com sessões de código. Medido em 16/10/2026: ~0,7 GB parado, sem a voz carregada, dos quais ~0,4 GB são os dois agentes do Claude. Cada sessão de código é mais um agente |
| Disco | 3 GB livres. Medido em 16/10/2026: ~1 GB instalado (ambiente Python, modelos, LiveKit e ai-memory), mais o cache do uv |
| Acesso | SSH com chave, como um usuário comum (não root) |
| Contas | Claude (assinatura, pelo token de `claude setup-token`, ou chave de API) e Deepgram para a voz |

## 1. Preparar o servidor (uma vez, como root)

```sh
apt update && apt install -y git make curl bubblewrap
adduser ze
mkdir -p /home/ze/.ssh && cp ~/.ssh/authorized_keys /home/ze/.ssh/ && chown -R ze:ze /home/ze/.ssh
```

No **Ubuntu 24.04**, o AppArmor bloqueia namespaces de usuário sem perfil (`bwrap: setting up uid
map: Permission denied`). Para sessões protegidas funcionarem (ADR 0074, 0157 e 0159), adicione
uma vez, como root, o perfil específico do `bwrap`:

```sh
cat <<'EOF' > /etc/apparmor.d/bwrap
abi <abi/4.0>,
include <tunables/global>

profile bwrap /usr/bin/bwrap flags=(unconfined) {
  userns,

  include if exists <local/bwrap>
}
EOF
apparmor_parser -r /etc/apparmor.d/bwrap
```

Para o **navegador do Zé** funcionar na VPS (abrir sites, tirar prints e rodar roteiros em modo
headless), instale o Google Chrome uma vez como root (no Ubuntu 24.04 o pacote `chromium-browser`
do `apt` é um Snap e costuma falhar sem sessão gráfica; o Node 22 e o Playwright MCP o próprio
instalador baixa sem `sudo`):

```sh
curl -fsSL https://dl.google.com/linux/linux_signing_key.pub | gpg --dearmor -o /usr/share/keyrings/google-chrome.gpg
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/google-chrome.gpg] http://dl.google.com/linux/chrome/deb/ stable main" > /etc/apt/sources.list.d/google-chrome.list
apt update && apt install -y google-chrome-stable
```

Rodar como root daria aos agentes de código acesso total ao servidor; o instalador recusa.

## 2. Instalar (como `ze`, numa sessão SSH desse usuário)

```sh
ssh ze@<servidor>
git clone https://github.com/gestordescomplicaa-web/zervis.git
cd zervis
deploy/instalar-servidor.sh
```

O repositório é público: o `git clone` não pede usuário nem token. O instalador usa a última
versão publicada; com `--desenvolvimento`, fica na `master`. Para atualizar depois, use
`zervis update` (ou "Atualizar" no painel), que vai para a versão publicada mais nova.

O instalador confere o que precisa, instala o uv e o Go se faltarem, baixa os modelos de som,
instala o serviço `zervis` do usuário, liga o *linger* (o Zé continua depois de sair do SSH e sobe
com a máquina) e espera o painel responder. Se ele pedir, rode como root uma vez:
`loginctl enable-linger ze`.

Sem acesso do servidor ao GitHub, envie o código como pacote: no seu computador,
`git archive --format=tar.gz --prefix=zervis/ -o /tmp/zervis.tgz origin/master` e
`scp /tmp/zervis.tgz ze@<servidor>:`; no servidor, `tar xzf zervis.tgz`, `cd zervis` e o instalador.
O pacote não leva o `.git`: o instalador cria um histórico local (nada sai da máquina) e registra o
código novo a cada reinstalação. O autodesenvolvimento precisa desse histórico para trabalhar numa
cópia isolada.

Entre por `ssh ze@...`, e não por `su ze` ou `sudo -u ze`: só a sessão SSH abre o systemd do
usuário, que o serviço usa.

## 3. Abrir o painel

O instalador termina assim:

```text
Abra no navegador: https://<palavras>.trycloudflare.com
Código de primeiro acesso: ABCD-EFGH (vale 1 hora)
```

1. Abra o endereço (no computador ou no celular), digite o código e crie a senha do painel.
2. O painel abre na página Voz. Em **Acesso pelo celular → Código do autenticador**, toque em
   **Ligar**, leia o QR no aplicativo autenticador (Google Authenticator, Aegis…) e confirme.
3. Saia e entre de novo com a senha e o código. A partir daí, de qualquer aparelho, os ajustes
   (chaves, contas, autodesenvolvimento) ficam liberados.

Sem túnel SSH em nenhum momento. O endereço é HTTPS, criado pelo Cloudflare sem conta e sem abrir
porta no servidor; ele muda quando o servidor reinicia (o painel mostra o novo em Voz).

**Endereço fixo, num domínio seu.** Em Voz → Acesso de qualquer lugar → "Usar um endereço fixo":
crie um túnel no Cloudflare (Zero Trust → Networks → Tunnels → Create a tunnel, tipo
Cloudflared), cole o comando de instalação que ele mostra (sem rodar) e, em Public Hostname,
aponte o endereço (por exemplo `ze.seudominio.com.br`) para HTTP `127.0.0.1:<porta do painel>`.
O token fica num arquivo `0600` e o `cloudflared` o lê pelo `--token-file`. O endereço não muda
mais: o mesmo nome serve no PC e, depois, na VPS (mude o serviço do túnel de máquina).

Num servidor, um aparelho que entrou só com a senha pode usar o Zé e ligar o código do
autenticador, mais nada; os ajustes pedem a entrada com o código. Desligar o código e desativar o
acesso de qualquer lugar ficam só pelo túnel SSH, para ninguém tirar as proteções pelas quais
entrou. Não abra a porta 8795 na internet: o painel fala HTTP simples.

### Pelo túnel SSH (alternativa)

Se o endereço não responder (rede do servidor bloqueando o Cloudflare), o instalador mostra o
comando do túnel e o mesmo código:

```sh
ssh -N -L 8795:127.0.0.1:8795 ze@<servidor>
```

e abra `http://localhost:8795`, com a mesma porta dos dois lados. Pelo túnel, o painel trata você
como o próprio computador do Zé: tudo fica liberado. Quem tem a sua chave SSH tem o Zé.

Código vencido ou perdido: rode de novo `uv run python -m zervis.portal.primeiro_acesso` na pasta
do Zé (só gera um código novo enquanto a senha não existe).

## 4. Falar com o Zé

- **Pelo navegador (computador ou celular):** no endereço `https://….trycloudflare.com`, o botão
  "Ao vivo" liga a voz até você desligar. No celular, o QR da página Voz abre o mesmo endereço.

## 5. Cérebro e sessões de código

O Claude Code e o Codex vêm com o Zé (ADR 0035). Em **Modelos**, escolha o cérebro e dê o acesso
pelo painel, sem terminal:

- **Claude:** o token de `claude setup-token` (rodado no seu PC) ou uma chave da Anthropic.
- **Codex:** uma chave da OpenAI, em "Usar chave de API da OpenAI" (ou "Usar a das Respostas
  rápidas", se você já salvou uma lá).

Para entrar com a conta da assinatura (Claude ou ChatGPT), use **Modelos → Contas → Entrar**: o
painel mostra o link para autorizar, no PC ou no celular, e um campo para colar o código, se o
agente pedir.

Os projetos ficam no servidor (`~/projetos` por padrão).

O Go 1.27.2 é instalado sem `sudo` no espaço do usuário, a partir do pacote oficial para x86-64
ou arm64; o SHA-256 é conferido antes da extração ([checksums oficiais](https://go.dev/dl/?mode=json)).
Na primeira conexão do WhatsApp, o Zé compila o WaCalls e baixa os módulos Go. O mesmo pareamento
atende mensagens e ligações.

## Pelo Docker (opcional)

Uma alternativa ao instalador (ADR 0096): o Zé num contêiner, com tudo o que é seu num volume.
As sessões de código ficam presas no contêiner, longe da casa e das chaves do servidor. Precisa
do Docker Engine com o plugin `compose` no servidor.

```sh
git clone https://github.com/gestordescomplicaa-web/zervis.git
cd zervis
git checkout "$(git tag --list 'v[0-9]*' --sort=-v:refname | head -n1)"   # a versão publicada
docker compose up -d --build
```

**Sem compilar (Linux, macOS e Windows — imagem pronta no `ghcr.io`):**

```sh
docker compose -f compose.ghcr.yaml pull && docker compose -f compose.ghcr.yaml up -d
docker compose -f compose.ghcr.yaml exec zervis python -m zervis.portal.primeiro_acesso
```

A imagem pré-compilada é publicada automaticamente em `ghcr.io/gestordescomplicaa-web/zervis:latest`
a cada etiqueta `v*`.

A imagem está disponível a partir da versão `v0.5.2`.

A primeira subida baixa os modelos de som para o volume e leva alguns minutos;
`docker compose ps` mostra `healthy` quando o painel responde. Então:

```sh
docker compose exec zervis python -m zervis.portal.primeiro_acesso
```

mostra o endereço seguro e o código de primeiro acesso, como no fim do instalador (passo 3).

| Para | Comando, na pasta do Zé |
|---|---|
| Ver se está tudo de pé | `docker compose exec zervis zervis doctor` |
| Registro ao vivo | `docker compose logs -f` |
| Atualizar | `git fetch --tags`, `git checkout` da versão nova e `docker compose up -d --build` |
| Parar e remover | `docker compose down` (com `-v`, apaga também os dados) |

O painel não é publicado numa porta do servidor: o acesso é pelo endereço seguro. Se a rede do
servidor bloqueia o Cloudflare, suba na rede do servidor e use o túnel SSH de sempre:
`docker compose -f compose.yaml -f deploy/conteiner/rede-do-servidor.yaml up -d`.

O contêiner já vem com **Chromium, Node 22 e `@playwright/mcp`** prontos para o navegador do Zé
em Linux, macOS e Windows, e separa os dados privados do Zé em volumes distintos (`dados:/var/lib/zervis`
com permissão `0700`, `projetos:/workspace` exclusivo para as sessões de código e `casa:/home/ze`
para os logins das CLIs de agentes). Contêineres antigos com um único volume `casa` migram os dados
automaticamente para `/var/lib/zervis` na primeira subida.

## Opcionais

| Para | Instale | Por quê |
|---|---|---|
| Navegador do Zé (sem Docker) | `google-chrome-stable` ou `chromium` (no passo 1 acima) | O Node 22 LTS e o `@playwright/mcp` já são instalados automaticamente sem `sudo` pelo `deploy/instalar-servidor.sh` |

## Conferir e manter

```sh
systemctl --user status zervis          # estado do serviço
journalctl --user -u zervis -f          # registro ao vivo
git pull && systemctl --user restart zervis   # atualizar
```

Avisos normais no registro de um servidor:

- `microfone local indisponível (... /usr/bin/parec): só a voz remota`: não há áudio local; a voz
  chega pelo navegador.
- `sem a chave do Deepgram: voz desligada`: até a chave ser salva no painel.
- `modelos de som faltando: ...`: um download falhou; o painel e o texto funcionam, e a voz volta
  depois de `uv run python -m zervis.preparar` e de reiniciar o serviço.

Se a rede do servidor bloqueia o HuggingFace (a voz Cadu vem de lá), há dois caminhos:

- copiar os modelos do seu PC, que já os tem:
  `scp -r ~/.local/share/zervis/modelos ze@<servidor>:.local/share/zervis/`
- apontar o Zé para um espelho com os mesmos arquivos: `ZE_MODELOS_URL=https://…/modelos`. A
  impressão digital de cada arquivo é conferida, então o espelho não precisa ser de confiança.

Para remover: `systemctl --user disable --now zervis`, apague
`~/.config/systemd/user/zervis.service` e, para apagar também os dados,
`~/.config/zervis`, `~/.local/share/zervis` e `~/.local/state/zervis`.
