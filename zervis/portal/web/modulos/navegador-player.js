// O navegador do Zé no Início (ADR 0143): um player, como o de um vídeo em segundo plano. Mini
// (flutua sobre o chat), lado a lado (no lugar do resumo) ou tela cheia (a conversa no campo
// embaixo); no celular, uma barra acima do campo que abre como folha. Aparece sozinho quando o Zé
// usa o navegador; quem usa pausa, assume (os cliques e o teclado vão para a página), devolve,
// para ou fecha. A tela é a transmissão do Chromium do Zé (/fluxo/navegador/tela), com o cursor
// dele desenhado na própria página (zervis/navegador/cursor.js).
import { api, esc, toast } from "../painel.js";
import { ACOES } from "./acoes.js";
import { icone } from "./casca.js";
import { compartilhado } from "./estado.js";

/** @typedef {{ n: number, frase: string, hora: number }} Passo */
/** @typedef {{ disponivel: boolean, falta: string, aberto: boolean, endereco: string, titulo: string, modo: string, parado: boolean, passo: Passo | null, passos: Passo[] }} EstadoNavegador */

const TAMANHO = "ze-navegador-tamanho";
const PERIODO_MS = 1500;
const CELULAR = matchMedia("(max-width: 720px)");
const LARGA = matchMedia("(min-width: 1181px)"); // lado a lado só cabe ao lado do chat largo
const PENSANDO = new Set(["pensando", "falando", "confirmando", "ouvindo"]);
const TECLAS = new Set(["Enter", "Backspace", "Tab", "Escape", "Delete", "Home", "End", "PageUp", "PageDown", "ArrowLeft", "ArrowUp", "ArrowRight", "ArrowDown"]);

/** @type {EstadoNavegador | null} */
let estado = null;
let tamanho = lerTamanho();
let dispensado = 0; // a hora do último passo quando quem usa fechou o player: só volta com outro
let fonte = 0; // muda para reabrir a transmissão
let estavaAberto = false;
let texto = ""; // o que quem assumiu digitou e ainda não foi
/** @type {ReturnType<typeof setTimeout> | undefined} */
let envio;
let rolagem = 0;

function lerTamanho() {
  try { return localStorage.getItem(TAMANHO) || "mini"; } catch { return "mini"; }
}

/** @param {string} t */
function guardarTamanho(t) {
  tamanho = t;
  try { localStorage.setItem(TAMANHO, t); } catch { /* sem armazenamento: vale até recarregar */ }
}

/** O tamanho que cabe na tela de agora. */
function tamanhoReal() {
  if (CELULAR.matches) return tamanho === "mini" ? "mini" : "cheia";
  if (tamanho === "lado" && !LARGA.matches) return "cheia";
  return tamanho;
}

const zePensando = () => PENSANDO.has(/** @type {HTMLElement | null} */ (document.querySelector(".topo .icone-ze"))?.dataset.estado || "");
const ultimaHora = () => estado?.passo?.hora || 0;

/** Visível: navegador aberto, com uma tarefa (ou com quem usa) e não dispensado. */
function visivel() {
  if (!estado?.disponivel || !estado.aberto) return false;
  if (estado.modo !== "ze") return true;
  return estado.passos.length > 0 && ultimaHora() > dispensado;
}

/** O selo e a linha do passo. @returns {[string, string, string]} */
function situacao() {
  const e = /** @type {EstadoNavegador} */ (estado);
  if (e.modo === "voce") return ["voce", "Você no controle", "O Zé espera você devolver."];
  if (e.modo === "pausado") return ["pausado", "Pausado", "O Zé espera você continuar."];
  if (e.parado) return ["parado", "Parado", `${e.passos.length} passos`];
  if (e.passo && zePensando()) return ["ze", "Zé no controle", `Passo ${e.passo.n} · ${e.passo.frase}`];
  return e.passos.length ? ["pronto", "Concluído", `${e.passos.length} passos`] : ["pronto", "Aberto", ""];
}

/** @param {string} nome @param {string} rotulo @param {string} acao @param {string} [classe] @param {string} [dados] @param {boolean} [comRotulo] */
const botao = (nome, rotulo, acao, classe = "", dados = "", comRotulo = true) =>
  `<button type="button" class="botao-nav ${comRotulo ? "" : "so-icone"} ${classe}" data-acao="${acao}" ${dados} aria-label="${rotulo}" title="${rotulo}">${icone(nome)}${comRotulo ? `<span>${rotulo}</span>` : ""}</button>`;

/** Os botões do que o Zé está fazendo. @param {boolean} comRotulo */
function controles(comRotulo) {
  const [tipo] = situacao();
  if (tipo === "voce") return botao("arrow-left", "Voltar", "nav-voltar", "", "", false) + botao("play", "Devolver", "nav-devolver", "principal", "", comRotulo) + botao("square", "Parar", "nav-parar", "parar", "", comRotulo);
  if (tipo === "pausado") return botao("play", "Continuar", "nav-continuar", "principal", "", comRotulo) + botao("hand", "Assumir", "nav-assumir", "", "", comRotulo) + botao("square", "Parar", "nav-parar", "parar", "", comRotulo);
  if (tipo === "ze") return botao("pause", "Pausar", "nav-pausar", "", "", comRotulo) + botao("hand", "Assumir", "nav-assumir", "", "", comRotulo) + botao("square", "Parar", "nav-parar", "parar", "", comRotulo);
  return botao("hand", "Assumir", "nav-assumir", "", "", comRotulo) + botao("x", "Fechar", "nav-fechar", "", "", comRotulo);
}

/** Os botões de tamanho. @param {string[]} quais */
const janela = (quais) => quais.map((q) => ({
  mini: botao("picture-in-picture-2", "Minimizar", "nav-tamanho", "leve", 'data-tamanho="mini"', false),
  lado: botao("panel-right", "Lado a lado", "nav-tamanho", "leve", 'data-tamanho="lado"', false),
  cheia: botao("maximize", "Tela cheia", "nav-tamanho", "leve", 'data-tamanho="cheia"', false),
  sair: botao("minimize", "Sair da tela cheia", "nav-tamanho", "leve", `data-tamanho="${LARGA.matches ? "lado" : "mini"}"`, false),
  dispensar: botao("x", "Esconder", "nav-esconder", "leve", "", false),
  abrir: botao("chevron-up", "Abrir", "nav-tamanho", "leve", 'data-tamanho="cheia"', false),
  baixar: botao("chevron-down", "Minimizar", "nav-tamanho", "leve", 'data-tamanho="mini"', false),
})[q]).join("");

const endereco = () => esc((estado?.endereco || "").replace(/^https?:\/\/(www\.)?/, ""));
const tela = (pequena = false) => `<div class="tela-nav${pequena ? " pequena" : ""}" data-tela><img src="/fluxo/navegador/tela?v=${fonte}" alt="A tela do navegador do Zé" draggable="false"></div>`;
const onde = () => `<div class="onde-nav">${icone("globe")}<div><strong>Navegador</strong><small>${endereco()}</small></div></div>`;
const selo = () => { const [tipo, nome] = situacao(); return `<span class="selo-nav ${tipo}">${nome}</span>`; };
const linhaPasso = () => `<span class="texto-passo">${esc(situacao()[2])}</span>`;

function listaPassos() {
  const e = /** @type {EstadoNavegador} */ (estado);
  const agora = situacao()[0] === "ze" ? e.passo?.n : -1;
  const itens = e.passos.map((p) => `<li class="${p.n === agora ? "agora" : "feito"}"><span class="n">${p.n === agora ? p.n : icone("check")}</span>${esc(p.frase)}</li>`).join("");
  return e.passos.length ? `<details class="passos-nav"><summary>${e.passos.length} passos</summary><ol>${itens}</ol></details>` : "";
}

/** O player no tamanho de agora. */
function desenhar() {
  const pagina = /** @type {HTMLElement | null} */ (document.querySelector(".pagina-inicio"));
  let player = document.getElementById("navegador-ze");
  if (!pagina || !visivel()) {
    player?.remove();
    pagina?.classList.remove("com-navegador", "nav-cheia");
    document.getElementById("barra-navegador")?.remove();
    return;
  }
  const t = tamanhoReal(), celular = CELULAR.matches;
  const aberto = /** @type {HTMLDetailsElement | null} */ (player?.querySelector(".passos-nav"))?.open;
  const html = celular && t === "mini"
    ? `${tela(true)}<div class="textos"><strong>Navegador · ${esc(situacao()[1])}</strong><small>${esc(situacao()[2])}</small></div>${controles(false).split("</button>")[0]}</button>${janela(["abrir"])}`
    : t === "mini"
    ? `<div class="cabeca-nav">${onde()}${janela([...(LARGA.matches ? ["lado"] : []), "cheia", "dispensar"])}</div>${tela(true)}<div class="passo-nav">${selo()}${linhaPasso()}</div><div class="botoes-nav">${controles(false)}</div>`
    : t === "lado"
    ? `<div class="cabeca-nav">${onde()}<div class="botoes-nav">${controles(true)}<span class="separa"></span>${janela(["mini", "cheia"])}</div></div><div class="passo-nav">${selo()}${linhaPasso()}</div>${tela()}${listaPassos()}`
    : `<div class="cabeca-nav">${onde()}${celular ? "" : `<div class="passo-nav">${selo()}${linhaPasso()}</div>`}<div class="botoes-nav">${celular ? janela(["baixar"]) : `${controles(true)}<span class="separa"></span>${janela(LARGA.matches ? ["mini", "lado", "sair"] : ["mini", "sair"])}`}</div></div>${celular ? `<div class="passo-nav">${selo()}${linhaPasso()}</div>` : ""}<div class="palco-nav">${tela()}</div>${celular ? `<div class="botoes-nav cheios">${controles(true)}</div>${listaPassos()}` : ""}`;
  // "barra-celular", não "barra": a .barra do painel é a barrinha de progresso (80 px, cortada).
  const classe = `navegador-ze ${celular && t === "mini" ? "barra-celular" : t} ${situacao()[0] === "voce" ? "com-voce" : ""}`;
  if (!player) {
    player = Object.assign(document.createElement(t === "lado" ? "aside" : "section"), { id: "navegador-ze" });
    player.setAttribute("aria-label", "Navegador do Zé");
  }
  // A imagem fica: trocar o HTML todo reabriria a transmissão a cada leitura do estado.
  const img = player.querySelector("img");
  player.className = classe;
  player.tabIndex = situacao()[0] === "voce" ? 0 : -1;
  player.innerHTML = html;
  const lugar = player.querySelector("[data-tela] img");
  if (img && lugar && img.src.endsWith(`v=${fonte}`)) lugar.replaceWith(img);
  const passos = /** @type {HTMLDetailsElement | null} */ (player.querySelector(".passos-nav"));
  if (passos) passos.open = aberto ?? t === "lado";
  pagina.classList.toggle("com-navegador", t === "lado");
  pagina.classList.toggle("nav-cheia", t === "cheia");
  const destino = celular && t === "mini" ? pagina.querySelector(".pe-chat") : t === "mini" ? pagina.querySelector(".coluna-chat") : pagina;
  if (destino && player.parentElement !== destino) destino.prepend(player);
  if (t === "cheia" && !celular) ultimaFala(pagina);
  else document.getElementById("ultima-fala-nav")?.remove();
}

/** Na tela cheia, a última resposta do Zé acima do campo. @param {HTMLElement} pagina */
function ultimaFala(pagina) {
  const ultima = [...document.querySelectorAll("#fio .fala.ze:not(.digitando) > p")].at(-1)?.textContent?.trim() || "";
  let caixa = document.getElementById("ultima-fala-nav");
  if (!ultima) { caixa?.remove(); return; }
  if (!caixa) {
    caixa = Object.assign(document.createElement("div"), { id: "ultima-fala-nav", className: "ultima-fala-nav" });
    pagina.querySelector(".pe-chat")?.prepend(caixa);
  }
  caixa.innerHTML = `<img src="/ze.webp" alt="" width="22" height="22"><span>${esc(ultima)}</span>`;
}

/** Lê o estado de tempos em tempos enquanto o Início está aberto. @param {number} vez */
export async function vigiarNavegador(vez) {
  while (vez === compartilhado.navegacao) {
    try {
      estado = await api("navegador");
      if (estado.aberto && !estavaAberto) fonte++; // abriu de novo: a transmissão recomeça
      estavaAberto = estado.aberto;
      desenhar();
    } catch { /* sem resposta agora: tenta na próxima */ }
    // Sem navegador nesta máquina, ou com a aba escondida, lê bem menos.
    const devagar = document.hidden || (estado && !estado.disponivel);
    await new Promise((r) => setTimeout(r, devagar ? PERIODO_MS * 10 : PERIODO_MS));
  }
}

/** A posição do evento como fração da imagem (0 a 1). @param {MouseEvent} ev */
function ponto(ev) {
  const img = /** @type {HTMLElement} */ (ev.target).closest("[data-tela]")?.querySelector("img");
  if (!img) return null;
  const r = img.getBoundingClientRect();
  return { x: Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width)), y: Math.min(1, Math.max(0, (ev.clientY - r.top) / r.height)) };
}

/** Um gesto de quem assumiu vai para a página. @param {Record<string, unknown>} gesto */
async function gesto(gesto) {
  try { await api("navegador/entrada", gesto); } catch (erro) { toast(String(/** @type {Error} */ (erro).message || erro)); }
}

function enviarTexto() {
  clearTimeout(envio);
  if (texto) { const t = texto; texto = ""; gesto({ tipo: "texto", texto: t }); }
}

const assumido = () => estado?.modo === "voce";

document.addEventListener("click", (ev) => {
  if (!assumido()) return;
  const tela_ = /** @type {HTMLElement} */ (ev.target).closest("#navegador-ze [data-tela]");
  const p = tela_ && ponto(/** @type {MouseEvent} */ (ev));
  if (!p) return;
  enviarTexto();
  gesto({ tipo: "clique", ...p });
  document.getElementById("navegador-ze")?.focus();
});

document.addEventListener("wheel", (ev) => {
  if (!assumido() || !/** @type {HTMLElement} */ (ev.target).closest("#navegador-ze [data-tela]")) return;
  ev.preventDefault();
  const p = ponto(ev);
  const agora = Date.now();
  if (!p || agora - rolagem < 120) return;
  rolagem = agora;
  gesto({ tipo: "rolar", ...p, dy: Math.max(-1200, Math.min(1200, ev.deltaY * 2)) });
}, { passive: false });

document.addEventListener("keydown", (ev) => {
  if (!assumido() || document.activeElement?.id !== "navegador-ze") return;
  if (ev.ctrlKey || ev.metaKey || ev.altKey) return; // colar e atalhos do navegador de quem usa
  if (ev.key.length === 1) {
    ev.preventDefault();
    texto += ev.key;
    clearTimeout(envio);
    envio = setTimeout(enviarTexto, 120);
  } else if (TECLAS.has(ev.key)) {
    ev.preventDefault();
    enviarTexto();
    gesto({ tipo: "tecla", tecla: ev.key });
  }
});

document.addEventListener("paste", (ev) => {
  if (!assumido() || document.activeElement?.id !== "navegador-ze") return;
  const colado = ev.clipboardData?.getData("text") || "";
  if (!colado) return;
  ev.preventDefault();
  enviarTexto();
  gesto({ tipo: "texto", texto: colado.slice(0, 2000) });
});

/** Uma escrita e o estado novo na tela. @param {string} rota */
async function pedir(rota) {
  try { estado = await api(rota, {}); desenhar(); } catch (erro) { toast(String(/** @type {Error} */ (erro).message || erro)); }
}

/** O cartão do navegador junto da resposta do Zé, no chat. @param {{ passos: string[], total: number } | undefined} nav */
export function cartaoNavegador(nav) {
  if (!nav?.passos?.length) return "";
  const lista = nav.passos.slice(0, 4).map((p) => `<li>${esc(p)}</li>`).join("");
  const mais = nav.total > 4 ? `<li class="mais">e mais ${nav.total - 4}</li>` : "";
  return `<div class="cartao-nav">${icone("globe")}<div><strong>Navegador</strong><small>${nav.total} ${nav.total === 1 ? "passo" : "passos"}</small><ol>${lista}${mais}</ol><button type="button" class="acao discreta" data-acao="nav-ver">Ver navegador</button></div></div>`;
}

Object.assign(ACOES, {
  "nav-pausar": () => pedir("navegador/pausar"),
  "nav-continuar": () => pedir("navegador/continuar"),
  "nav-assumir": async () => { await pedir("navegador/assumir"); document.getElementById("navegador-ze")?.focus(); },
  "nav-devolver": () => pedir("navegador/devolver"),
  "nav-parar": () => pedir("navegador/parar"),
  "nav-fechar": () => pedir("navegador/fechar"),
  "nav-voltar": () => gesto({ tipo: "voltar" }),
  "nav-esconder": () => { dispensado = ultimaHora(); desenhar(); },
  /** @param {HTMLButtonElement} b */
  "nav-tamanho": (b) => { guardarTamanho(b.dataset.tamanho || "mini"); desenhar(); },
  "nav-ver": () => {
    if (!estado?.aberto) { toast("O navegador está fechado."); return; }
    dispensado = 0;
    guardarTamanho(LARGA.matches ? "lado" : "cheia");
    desenhar();
  },
});

CELULAR.addEventListener("change", desenhar);
LARGA.addEventListener("change", desenhar);

document.head.appendChild(Object.assign(document.createElement("style"), { textContent: `
.navegador-ze { --raio-nav: 10px; color: var(--texto); font-size: 13px; }
.navegador-ze:focus { outline: none; }
.navegador-ze .i { width: 15px; height: 15px; }
.tela-nav { position: relative; width: 100%; aspect-ratio: 1280 / 800; border-radius: var(--raio-nav); overflow: hidden; background: #fff; border: 1px solid var(--borda-forte); }
.tela-nav img { display: block; width: 100%; height: 100%; object-fit: contain; background: var(--fundo); user-select: none; }
.com-voce .tela-nav { border: 2px solid var(--alerta); box-shadow: 0 0 0 4px rgb(239 190 124 / .12); cursor: pointer; }
.cabeca-nav { display: flex; align-items: center; gap: 10px; min-width: 0; }
.onde-nav { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; }
.onde-nav .i { width: 18px; height: 18px; color: var(--suave); flex: none; }
.onde-nav div { display: grid; min-width: 0; }
.onde-nav strong { font-size: 14px; font-weight: 600; }
.onde-nav small { color: var(--suave); font-size: 12px; font-family: var(--mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.botoes-nav { display: flex; align-items: center; gap: 6px; flex: none; }
.botoes-nav.cheios { display: grid; grid-template-columns: repeat(3, 1fr); }
.botoes-nav.cheios .botao-nav { justify-content: center; height: 40px; }
.botao-nav { height: 32px; padding: 0 12px; display: inline-flex; align-items: center; gap: 7px; border-radius: 9px; font: 500 13px var(--sans); color: var(--texto); background: var(--vidro-forte); border: 1px solid var(--borda-forte); cursor: pointer; white-space: nowrap; transition: background .15s, border-color .15s; }
.botao-nav:hover { background: var(--realce); }
.botao-nav.so-icone { width: 32px; padding: 0; justify-content: center; }
.botao-nav.parar { color: var(--erro); }
.botao-nav.principal { color: var(--sobre-acento); background: var(--acento); border-color: var(--acento); font-weight: 600; }
.botao-nav.leve { background: none; border-color: transparent; color: var(--suave); }
.botao-nav.leve:hover { color: var(--texto); background: var(--realce); }
.separa { width: 1px; height: 20px; background: var(--borda-forte); margin: 0 2px; }
.passo-nav { display: flex; align-items: center; gap: 10px; min-width: 0; }
.texto-passo { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.selo-nav { display: inline-flex; align-items: center; gap: 6px; height: 22px; padding: 0 9px; border-radius: 11px; font-size: 12px; font-weight: 600; white-space: nowrap; color: var(--acento); background: var(--acento-suave); flex: none; }
.selo-nav::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
.selo-nav.ze::before { box-shadow: 0 0 0 3px rgb(70 217 222 / .18); animation: pulso-nav 1.6s infinite; }
.selo-nav.voce, .selo-nav.pausado { color: var(--alerta); background: rgb(239 190 124 / .12); }
.selo-nav.parado { color: var(--erro); background: rgb(240 135 126 / .12); }
.selo-nav.pronto { color: var(--bom); background: rgb(95 214 160 / .12); }
@keyframes pulso-nav { 50% { opacity: .45; } }
@media (prefers-reduced-motion: reduce) { .selo-nav.ze::before { animation: none; } }
.passos-nav { color: var(--suave); }
.passos-nav summary { cursor: pointer; }
.passos-nav ol { margin: 8px 0 0; padding: 0; list-style: none; display: grid; gap: 6px; }
.passos-nav li { display: flex; gap: 10px; align-items: center; }
.passos-nav .n { width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; font-size: 11px; background: var(--realce); flex: none; }
.passos-nav .n .i { width: 12px; height: 12px; }
.passos-nav li.feito .n { background: var(--acento-suave); color: var(--acento); }
.passos-nav li.agora { color: var(--texto); }
/* Mini: flutua sobre o chat. */
.coluna-chat { position: relative; }
.navegador-ze.mini { position: absolute; right: 24px; bottom: 150px; width: min(380px, 100% - 48px); display: grid; gap: 10px; padding: 10px; border-radius: 14px; background: rgb(14 21 26 / .96); border: 1px solid var(--borda-forte); box-shadow: var(--sombra); z-index: 5; animation: entrar-nav .25s var(--saida); }
.navegador-ze.mini .onde-nav strong { font-size: 13px; }
.navegador-ze.mini .onde-nav .i { width: 15px; height: 15px; }
.navegador-ze.mini .onde-nav div { display: flex; gap: 8px; align-items: baseline; }
@keyframes entrar-nav { from { opacity: 0; transform: translateY(8px); } }
/* Lado a lado: no lugar do resumo do dia. */
.pagina-inicio.com-navegador { grid-template-columns: minmax(360px, .82fr) minmax(0, 1.3fr); }
.pagina-inicio.com-navegador .lado-inicio { display: none; }
.pagina-inicio.com-navegador .coluna-chat { grid-column: 1; grid-row: 1; }
.pagina-inicio.com-navegador .miolo-chat, .pagina-inicio.com-navegador .pe-chat { max-width: 560px; }
.navegador-ze.lado { grid-column: 2; grid-row: 1; min-height: 0; overflow-y: auto; display: grid; align-content: start; gap: 14px; padding: 18px 20px; border-left: 1px solid var(--borda); background: var(--fundo-2); }
.navegador-ze.lado .tela-nav { box-shadow: var(--sombra); }
/* Tela cheia: o navegador ocupa a página; a conversa fica no campo embaixo. */
.pagina-inicio.nav-cheia { display: block; position: relative; }
.pagina-inicio.nav-cheia .lado-inicio, .pagina-inicio.nav-cheia .rolagem-chat, .pagina-inicio.nav-cheia .pedidos { display: none; }
.pagina-inicio.nav-cheia .coluna-chat { position: absolute; left: 0; right: 0; bottom: 0; z-index: 6; display: block; pointer-events: none; }
.pagina-inicio.nav-cheia .pe-chat { pointer-events: auto; }
.navegador-ze.cheia { position: absolute; inset: 0; display: grid; grid-template-rows: auto minmax(0, 1fr); gap: 12px; padding: 16px 24px 150px; background: var(--fundo); }
.navegador-ze.cheia .cabeca-nav .passo-nav { flex: 0 1 auto; }
.palco-nav { display: grid; place-items: center; min-height: 0; }
.palco-nav .tela-nav { height: 100%; width: auto; max-width: 100%; box-shadow: var(--sombra); }
.ultima-fala-nav { display: flex; gap: 10px; align-items: flex-start; padding: 10px 14px; border-radius: 12px; background: rgb(14 21 26 / .94); border: 1px solid var(--borda-forte); box-shadow: var(--sombra); max-height: 4.5em; overflow: hidden; }
.pagina-inicio:not(.nav-cheia) .ultima-fala-nav { display: none; }
/* No chat: o cartão do navegador junto da resposta. */
.cartao-nav { display: flex; gap: 10px; padding: 12px 14px; margin-top: 6px; border-radius: 12px; border: 1px solid var(--borda-forte); background: var(--vidro); font-size: 13px; max-width: 420px; }
.cartao-nav > .i { width: 16px; height: 16px; color: var(--acento); margin-top: 2px; flex: none; }
.cartao-nav > div { display: grid; gap: 4px; min-width: 0; }
.cartao-nav small { color: var(--suave); }
.cartao-nav ol { margin: 4px 0; padding-left: 18px; color: var(--suave); display: grid; gap: 2px; }
.cartao-nav li.mais { list-style: none; margin-left: -18px; }
.cartao-nav .acao, .cartao-nav .acao.discreta { justify-self: start; padding: 2px 0; color: var(--acento); font-weight: 500; }
/* Celular: a barra acima do campo; aberta, ocupa a tela como uma folha. */
.navegador-ze.barra-celular { display: flex; min-width: 0; align-items: center; gap: 10px; padding: 8px; margin-bottom: 4px; border-radius: 14px; background: var(--vidro-forte); border: 1px solid var(--borda-forte); box-shadow: var(--sombra); }
.navegador-ze.barra-celular .tela-nav { width: 104px; flex: none; border-radius: 8px; }
.navegador-ze.barra-celular .textos { display: grid; min-width: 0; flex: 1; gap: 2px; }
.navegador-ze.barra-celular small { color: var(--suave); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
@media (max-width: 720px) {
  .navegador-ze.cheia { position: fixed; inset: 64px 0 0; z-index: 30; grid-template-rows: auto auto auto auto 1fr; align-content: start; padding: 12px 14px 20px; border-radius: 18px 18px 0 0; border-top: 1px solid var(--borda-forte); background: var(--fundo-2); box-shadow: 0 -18px 40px rgb(0 0 0 / .5); overflow-y: auto; }
  .navegador-ze.cheia .palco-nav .tela-nav { width: 100%; height: auto; }
  .pagina-inicio.nav-cheia .coluna-chat { display: none; }
}
` }));
