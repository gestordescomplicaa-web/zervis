// Paleta de comando rápida (Ctrl+K / ⌘K): navega em 1 segundo para páginas, ajustes e ações
// do painel, respeitando os módulos ativos.
import { ACOES } from "./acoes.js";
import { ICONES, alternarRecolhido, icone } from "./casca.js";
import { compartilhado } from "./estado.js";
import { esc } from "../painel.js";

/** @typedef {{id: string, titulo: string, subtitulo: string, grupo: string, icone: string, busca: string, modulo?: string, acao: () => void}} ItemPaleta */

/** @type {[string, string, string, string, string, string][]} */
const PAGINAS_BASE = [
  ["inicio", "Início", "Conversa, voz e resumo do dia", "Navegar", "inicio", "chat conversa falar home"],
  ["pc", "Controle do PC", "Skydive e Estação Remota", "Navegar", "pc", "skydive mouse teclado tela desktop estacao remota"],
  ["sessoes", "Sessões", "Sessões de código com agentes", "Trabalho", "sessoes", "codigo terminal claude codex antigravity opencode git"],
  ["foco", "Foco", "Frentes de trabalho em andamento", "Trabalho", "foco", "metas prioridades projetos"],
  ["automacoes", "Automações e Webhooks", "Agendamentos e webhooks externos", "Trabalho", "automacoes", "cron agenda webhook gatilho alerta"],
  ["canais", "Canais", "WhatsApp, Telegram e Instagram conectados", "O Zé", "canais", "whatsapp zap telegram bot instagram canais mensageiros"],
  ["memoria", "Memória", "Fatos, notas e lembranças do Zé", "O Zé", "memoria", "lembrar notas fatos perfil"],
  ["pesquisas", "Memória · Pesquisas", "Pesquisas profundas salvas", "O Zé", "pesquisas", "web busca relatorio pesquisas"],
  ["integracoes", "Integrações", "Conectores MCP, Apps Composio e Skills", "O Zé", "integracoes", "integracoes mcp apps composio skills navegador"],
  ["conectores", "Integrações · Conectores MCP", "Servidores MCP e Code Mode", "O Zé", "conectores", "mcp n8n code mode integracoes"],
  ["apps", "Integrações · Apps", "Apps externos conectados via Composio", "O Zé", "apps", "composio gmail notion sheets calendar"],
  ["skills", "Integrações · Skills e Navegador", "Skills, roteiros RPA e cofre", "O Zé", "skills", "roteiros cofre navegador rpa vault"],
  ["modelos", "Modelos", "Cérebros, Switch Auto, contas e APIs", "O Zé", "modelos", "llm claude codex gemini openai anthropic switch auto orcamento"],
  ["atividade", "Atividade e Missões", "Histórico, tokens e linha do tempo", "O Zé", "atividade", "log missoes auditoria custo tokens"],
  ["melhorias", "Autodesenvolvimento", "Diagnóstico e melhorias do próprio Zé", "O Zé", "melhorias", "diagnostico melhorias codigo"],
  ["ajustes", "Ajustes", "Hub geral de configurações", "Ajustes", "ajustes", "configuracoes opcoes"],
  ["voz", "Ajustes · Voz e Acesso", "Voz, microfone, Live e túnel Cloudflare", "Ajustes", "voz", "piper fish elevenlabs deepgram tunel cloudflare celular app"],
  ["perfil", "Ajustes · Perfil", "Nome, fuso horário e abertura do dia", "Ajustes", "perfil", "usuario nome fuso abertura"],
  ["modulos", "Ajustes · Módulos", "Ligar ou desligar módulos opcionais", "Ajustes", "modulos", "opcionais empresas atendimento marketing prospeccao imersao"],
  ["atualizacoes", "Ajustes · Atualizações", "Versão atual, canal e update", "Ajustes", "atualizacoes", "versao update canal"],
];

/** @type {[string, string, string, string, string, string, string][]} */
const PAGINAS_MODULOS = [
  ["empresas", "Empresas", "Grupos WhatsApp/Telegram, memória isolada e áudio", "Negócio", "empresas", "harness grupo telegram whatsapp audio memoria vitrine", "empresas"],
  ["atendimento", "Redes sociais", "WhatsApp conectado, atendimento e Instagram", "Negócio", "atendimento", "whatsapp zap instagram direct atendimento ligacao", "atendimento"],
  ["marketing", "Marketing", "Carrosséis, comentários e Direct do Instagram", "Negócio", "marketing", "carrossel post instagram direct comentarios", "marketing"],
  ["prospeccao", "Prospecção", "Busca, qualificação e envio pelo WhatsApp", "Negócio", "prospeccao", "leads prospeccao apify", "prospeccao"],
  ["imersao", "Imersão 3D", "Avatar holográfico e gestos", "Módulos", "imersao", "holograma 3d avatar gestos", "imersao"],
  ["projetos3d", "Projetos 3D", "Peças, fatiamento e impressão 3D", "Módulos", "projetos3d", "stl impressora fatiar 3d", "projetos3d"],
  ["dispositivos", "Dispositivos", "Câmera, impressora e TV local", "Módulos", "dispositivos", "camera tv impressora casa", "dispositivos"],
];

/** Sem acento e em minúsculas. @param {string} texto */
const normalizar = (texto) => texto.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

/** @type {HTMLElement | null} */
let raiz = null;
/** @type {ItemPaleta[]} */
let filtrados = [];
let indiceAtivo = 0;

const ESTILO_PALETA = `
.botao-paleta{display:inline-flex;align-items:center;gap:8px;height:38px;padding:0 12px;border-radius:19px;border:1px solid var(--borda-forte);background:var(--vidro);color:var(--suave);font:500 13px var(--sans);cursor:pointer;transition:background .15s,color .15s,border-color .15s}
.botao-paleta:hover{background:var(--realce);color:var(--texto);border-color:#33454f}
.botao-paleta svg{width:15px;height:15px}
.botao-paleta kbd,.paleta-campo kbd,.paleta-rodape kbd{font:500 11px/1 var(--mono);padding:3px 6px;border-radius:5px;background:var(--fundo-2);border:1px solid var(--borda-forte);color:var(--suave)}
@media(max-width:900px){.botao-paleta .rotulo-paleta,.botao-paleta kbd{display:none}.botao-paleta{width:38px;padding:0;justify-content:center}}
.paleta-veu{position:fixed;inset:0;z-index:80;display:flex;align-items:flex-start;justify-content:center;padding:min(12vh,96px) 16px 16px;background:rgb(4 8 12/.72);backdrop-filter:blur(6px);animation:entrar-paleta .15s var(--saida)}
@keyframes entrar-paleta{from{opacity:0}}
.paleta-caixa{width:min(560px,100%);max-height:min(72vh,520px);display:flex;flex-direction:column;overflow:hidden;border-radius:14px;background:var(--vidro-forte);border:1px solid var(--borda-forte);box-shadow:var(--sombra)}
.paleta-campo{display:flex;align-items:center;gap:10px;padding:12px 14px;border-bottom:1px solid var(--borda);color:var(--suave)}
.paleta-campo svg{width:17px;height:17px;color:var(--acento);flex:none}
.paleta-campo input{flex:1;border:0;background:transparent;padding:2px 0;font-size:15px;color:var(--texto);outline:none}
.paleta-campo input:focus{outline:none;border-color:transparent}
.paleta-lista{flex:1;min-height:0;overflow-y:auto;padding:6px;display:grid;gap:2px;scrollbar-width:thin}
.paleta-grupo{padding:8px 10px 4px;font-size:11px;font-weight:500;letter-spacing:.06em;text-transform:uppercase;color:var(--apagado)}
.paleta-item{display:flex;align-items:center;gap:11px;width:100%;padding:9px 10px;border:0;border-radius:9px;background:transparent;color:var(--texto);text-align:left;cursor:pointer;font:inherit;transition:background .12s}
.paleta-item>svg:first-child{width:17px;height:17px;color:var(--suave);flex:none}
.paleta-item>svg:last-child{width:15px;height:15px;color:var(--apagado);opacity:0;flex:none;margin-left:auto}
.paleta-item:hover,.paleta-item[aria-selected="true"]{background:var(--realce)}
.paleta-item[aria-selected="true"]>svg:first-child{color:var(--acento)}
.paleta-item[aria-selected="true"]>svg:last-child,.paleta-item:hover>svg:last-child{opacity:1}
.paleta-texto{display:grid;min-width:0}
.paleta-texto strong{font-size:13.5px;font-weight:500}
.paleta-texto small{font-size:12px;color:var(--suave);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.paleta-vazio{margin:18px 12px;text-align:center;color:var(--suave);font-size:13.5px}
.paleta-rodape{display:flex;gap:14px;padding:8px 14px;border-top:1px solid var(--borda);font-size:12px;color:var(--apagado);background:rgb(0 0 0/.16)}
.paleta-rodape span{display:inline-flex;align-items:center;gap:5px}
`;

function garantirEstiloPaleta() {
  if (document.getElementById("paleta-estilo")) return;
  const st = document.createElement("style");
  st.id = "paleta-estilo";
  st.textContent = ESTILO_PALETA;
  document.head.appendChild(st);
}

function montarBotaoTopo() {
  garantirEstiloPaleta();
  if (document.getElementById("botao-paleta")) return;
  const barra = document.querySelector(".topo-direita");
  if (!barra) return;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "botao-paleta";
  btn.id = "botao-paleta";
  btn.dataset.acao = "paleta-abrir";
  btn.setAttribute("aria-label", "Busca rápida (Ctrl+K)");
  btn.title = "Busca rápida (Ctrl+K)";
  btn.innerHTML = `${icone("search")}<span class="rotulo-paleta">Buscar</span><kbd>Ctrl K</kbd>`;
  barra.prepend(btn);
}

/** @returns {ItemPaleta[]} */
function coletarItens() {
  const mods = compartilhado.modulos;
  /** @type {ItemPaleta[]} */
  const lista = [];
  for (const [secao, titulo, subtitulo, grupo, ic, palavras] of PAGINAS_BASE) {
    lista.push({
      id: `pag:${secao}`,
      titulo,
      subtitulo,
      grupo,
      icone: ICONES[ic] || "chevron-right",
      busca: normalizar(`${titulo} ${subtitulo} ${grupo} ${palavras}`),
      acao: () => { location.hash = `#${secao}`; },
    });
  }
  for (const [secao, titulo, subtitulo, grupo, ic, palavras, modulo] of PAGINAS_MODULOS) {
    if (mods && mods[modulo] === false) continue;
    lista.push({
      id: `mod:${secao}`,
      titulo,
      subtitulo,
      grupo,
      icone: ICONES[ic] || "chevron-right",
      busca: normalizar(`${titulo} ${subtitulo} ${grupo} ${palavras}`),
      modulo,
      acao: () => { location.hash = `#${secao}`; },
    });
  }
  lista.push({
    id: "acao:alternar-tema",
    titulo: "Alternar tema claro / escuro",
    subtitulo: "Muda a aparência do painel entre claro e escuro",
    grupo: "Ações rápidas",
    icone: "sun",
    busca: normalizar("alternar tema claro escuro light dark aparencia modo"),
    acao: () => { void import("./tema.js").then((m) => m.alternarTema()); },
  });
  lista.push({
    id: "acao:recolher-menu",
    titulo: "Alternar menu lateral",
    subtitulo: "Recolhe ou expande a barra lateral",
    grupo: "Ações rápidas",
    icone: "panel-left-close",
    busca: normalizar("alternar recolher expandir menu lateral barra sidebar"),
    acao: () => { alternarRecolhido(); },
  });
  return lista;
}

function desenharLista() {
  if (!raiz) return;
  const listaEl = raiz.querySelector(".paleta-lista");
  if (!listaEl) return;
  if (!filtrados.length) {
    listaEl.innerHTML = `<p class="paleta-vazio">Nenhum resultado. Pressione Esc para fechar.</p>`;
    return;
  }
  indiceAtivo = Math.max(0, Math.min(indiceAtivo, filtrados.length - 1));
  let ultimoGrupo = "";
  const blocos = [];
  for (let i = 0; i < filtrados.length; i++) {
    const it = filtrados[i];
    if (it.grupo !== ultimoGrupo) {
      blocos.push(`<div class="paleta-grupo">${esc(it.grupo)}</div>`);
      ultimoGrupo = it.grupo;
    }
    const sel = i === indiceAtivo;
    blocos.push(
      `<button type="button" role="option" class="paleta-item" data-paleta-idx="${i}" aria-selected="${sel}">`
      + `${icone(it.icone)}`
      + `<span class="paleta-texto"><strong>${esc(it.titulo)}</strong><small>${esc(it.subtitulo)}</small></span>`
      + `${icone("chevron-right")}</button>`,
    );
  }
  listaEl.innerHTML = blocos.join("");
  const ativo = listaEl.querySelector(`[data-paleta-idx="${indiceAtivo}"]`);
  ativo?.scrollIntoView({ block: "nearest" });
}

/** @param {string} termo */
function filtrar(termo) {
  const todos = coletarItens();
  const limpo = normalizar(termo.trim());
  const partes = limpo.split(/\s+/).filter(Boolean);
  if (!partes.length) {
    filtrados = todos.slice(0, 12);
  } else {
    /** @param {ItemPaleta} it */
    const ponto = (it) => {
      const tit = normalizar(it.titulo);
      if (tit === limpo) return 0;
      if (tit.startsWith(limpo)) return 1;
      if (tit.includes(limpo)) return 2;
      return 3;
    };
    filtrados = todos
      .filter((it) => partes.every((p) => it.busca.includes(p)))
      .sort((a, b) => ponto(a) - ponto(b));
  }
  indiceAtivo = 0;
  desenharLista();
}

/** @param {number} idx */
function executar(idx) {
  const alvo = filtrados[idx];
  if (!alvo) return;
  fecharPaleta();
  alvo.acao();
}

export function fecharPaleta() {
  if (!raiz) return;
  raiz.remove();
  raiz = null;
}

export function abrirPaleta() {
  garantirEstiloPaleta();
  if (raiz) {
    /** @type {HTMLInputElement | null} */ (raiz.querySelector("#paleta-busca"))?.focus();
    return;
  }
  const el = document.createElement("div");
  el.className = "paleta-veu";
  el.innerHTML = `<div class="paleta-caixa" role="dialog" aria-modal="true" aria-label="Busca rápida">
    <label class="paleta-campo">
      ${icone("search")}
      <input type="search" id="paleta-busca" placeholder="Ir para página, ajuste ou ação…" autocomplete="off" spellcheck="false" aria-label="Buscar no painel">
      <kbd>Esc</kbd>
    </label>
    <div class="paleta-lista" role="listbox" aria-label="Resultados"></div>
    <footer class="paleta-rodape"><span><kbd>↑</kbd><kbd>↓</kbd> navegar</span><span><kbd>Enter</kbd> abrir</span><span><kbd>Esc</kbd> fechar</span></footer>
  </div>`;
  el.addEventListener("click", (ev) => {
    const alvo = /** @type {HTMLElement} */ (ev.target);
    if (alvo === el) { fecharPaleta(); return; }
    const btn = /** @type {HTMLElement | null} */ (alvo.closest("[data-paleta-idx]"));
    if (btn) executar(Number(btn.dataset.paletaIdx));
  });
  const campo = /** @type {HTMLInputElement} */ (el.querySelector("#paleta-busca"));
  campo.addEventListener("input", () => filtrar(campo.value));
  campo.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      if (filtrados.length) { indiceAtivo = (indiceAtivo + 1) % filtrados.length; desenharLista(); }
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      if (filtrados.length) { indiceAtivo = (indiceAtivo - 1 + filtrados.length) % filtrados.length; desenharLista(); }
    } else if (ev.key === "Enter") {
      ev.preventDefault();
      executar(indiceAtivo);
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      fecharPaleta();
    }
  });
  document.body.append(el);
  raiz = el;
  filtrar("");
  campo.focus();
}

document.addEventListener("keydown", (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && ev.key.toLowerCase() === "k") {
    ev.preventDefault();
    if (raiz) fecharPaleta();
    else abrirPaleta();
  } else if (ev.key === "Escape" && raiz) {
    ev.preventDefault();
    fecharPaleta();
  }
});

Object.assign(ACOES, {
  "paleta-abrir": () => abrirPaleta(),
});

montarBotaoTopo();
