// O navegador do Zé no Início (ADR 0143): um player, como o de um vídeo em segundo plano. Mini
// (flutua sobre o chat), lado a lado (no lugar do resumo) ou tela cheia (a conversa no campo
// embaixo); no celular, uma barra acima do campo que abre como folha. Aparece sozinho quando o Zé
// usa o navegador; quem usa pausa, assume (os cliques e o teclado vão para a página), devolve,
// para ou fecha. A tela é a transmissão do Chromium do Zé (/fluxo/navegador/tela), com o cursor
// dele desenhado na própria página (zervis/navegador/cursor.js). Gravar (ADR 0145): quem usa faz a
// tarefa, cada gesto vira passo, e o roteiro proposto vem num cartão no chat para salvar.
import { api, esc, toast } from "../painel.js";
import { ACOES } from "./acoes.js";
import { icone } from "./casca.js";
import { compartilhado } from "./estado.js";

/** @typedef {{ n: number, frase: string, hora: number }} Passo */
/** @typedef {{ inicio: number, passos: string[] }} Gravacao */
/** @typedef {{ passos: string[], hora: number }} Gravado */
/** @typedef {{ titulo: string, total: number, frases: string[] }} RoteiroRodando */
/** @typedef {{ titulo: string, linha: number, total: number, feitas: number, itens: string, inicio: number, espera: boolean }} LoteRodando */
/** @typedef {{ disponivel: boolean, falta: string, aberto: boolean, endereco: string, titulo: string, modo: string, parado: boolean, passo: Passo | null, passos: Passo[], gravacao?: Gravacao | null, gravado?: Gravado | null, propondo?: boolean, roteiro?: RoteiroRodando | null, lote?: LoteRodando | null }} EstadoNavegador */
/** @typedef {{ n: number, valores: Record<string, string>, estado: string, detalhe: string, arquivos?: number }} LinhaLote */
/** @typedef {{ id: string, estado: string, titulo: string, colunas: { chave: string, rotulo: string }[], botao: string, itens: string, total: number, feitas: number, erros: number, aviso: string, minutos: number, linhas: LinhaLote[], arquivos?: number }} CartaoLote */
/** @typedef {{ id: string, estado: string, nome: string, titulo: string, quando: string, valores: { chave: string, rotulo: string, exemplo: string }[], passos: string[], pronto: string, tipo?: string, trocas?: { n: number, antes: string, depois: string }[], mais?: number }} Proposta */
/** @typedef {{ tarefa: string, estado: string, resultado: string, titulo?: string, detalhe?: string, nome?: string }} Retorno */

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
const ultimaHora = () => Math.max(estado?.passo?.hora || 0, estado?.gravado?.hora || 0);
/** @param {number} n */
const nPassos = (n) => `${n} ${n === 1 ? "passo" : "passos"}`;

/** Há quanto tempo grava (m:ss). */
function relogio() {
  const s = Math.max(0, Math.floor(Date.now() / 1000 - (estado?.gravacao?.inicio || 0)));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Visível: navegador aberto, com uma tarefa (ou com quem usa) e não dispensado. */
function visivel() {
  if (!estado?.disponivel || !estado.aberto) return false;
  if (estado.gravacao || estado.lote) return true;
  if (estado.modo !== "ze") return true;
  if (estado.gravado) return ultimaHora() > dispensado;
  return estado.passos.length > 0 && ultimaHora() > dispensado;
}

/** O selo e a linha do passo. @returns {[string, string, string]} */
function situacao() {
  const e = /** @type {EstadoNavegador} */ (estado);
  if (e.gravacao) return ["gravando", "Gravando", `Você no controle · ${nPassos(e.gravacao.passos.length)} · ${relogio()}`];
  if (e.modo === "voce") return ["voce", "Você no controle", "O Zé espera você devolver."];
  if (e.modo === "pausado") return ["pausado", "Pausado", "O Zé espera você continuar."];
  if (e.parado) return ["parado", "Parado", `${e.passos.length} passos`];
  if (e.lote) {
    // Uma lista rodando: qual linha de quantas, e o passo do roteiro nela.
    const l = e.lote, conta = `${l.linha} de ${l.total}${l.itens ? ` ${l.itens}` : ""}`;
    if (l.espera) return ["precisa", "Precisa de você", `${conta} · resolva e devolva`];
    return ["ze", "Zé no controle", e.passo ? `${conta} · Passo ${e.passo.n}${e.roteiro ? ` de ${e.roteiro.total}` : ""} · ${e.passo.frase}` : conta];
  }
  if (e.passo && zePensando()) return ["ze", "Zé no controle", `Passo ${e.passo.n}${e.roteiro ? ` de ${e.roteiro.total}` : ""} · ${e.passo.frase}`];
  if (e.gravado) return ["pronto", "Gravado", e.propondo ? "Montando o roteiro…" : nPassos(e.gravado.passos.length)];
  return e.passos.length ? ["pronto", "Concluído", `${e.passos.length} passos`] : ["pronto", "Aberto", ""];
}

/** @param {string} nome @param {string} rotulo @param {string} acao @param {string} [classe] @param {string} [dados] @param {boolean} [comRotulo] */
const botao = (nome, rotulo, acao, classe = "", dados = "", comRotulo = true) =>
  `<button type="button" class="botao-nav ${comRotulo ? "" : "so-icone"} ${classe}" data-acao="${acao}" ${dados} aria-label="${rotulo}" title="${rotulo}">${icone(nome)}${comRotulo ? `<span>${rotulo}</span>` : ""}</button>`;

/** Os botões do que o Zé está fazendo. @param {boolean} comRotulo */
function controles(comRotulo) {
  const [tipo] = situacao();
  const gravar = botao("circle-dot", "Gravar", "nav-gravar", "gravar", "", comRotulo);
  if (tipo === "gravando") return botao("arrow-left", "Voltar", "nav-voltar", "", "", false) + botao("check", "Concluir", "nav-concluir", "principal", "", comRotulo) + botao("x", "Cancelar", "nav-cancelar", "", "", comRotulo);
  if (tipo === "voce") return botao("arrow-left", "Voltar", "nav-voltar", "", "", false) + botao("play", "Devolver", "nav-devolver", "principal", "", comRotulo) + gravar + botao("square", "Parar", "nav-parar", "parar", "", comRotulo);
  if (tipo === "precisa") return botao("hand", "Assumir", "nav-assumir", "principal", "", comRotulo) + botao("square", "Parar", "nav-parar", "parar", "", comRotulo);
  if (tipo === "pausado") return botao("play", "Continuar", "nav-continuar", "principal", "", comRotulo) + botao("hand", "Assumir", "nav-assumir", "", "", comRotulo) + botao("square", "Parar", "nav-parar", "parar", "", comRotulo);
  if (tipo === "ze") return botao("pause", "Pausar", "nav-pausar", "", "", comRotulo) + botao("hand", "Assumir", "nav-assumir", "", "", comRotulo) + botao("square", "Parar", "nav-parar", "parar", "", comRotulo);
  return botao("hand", "Assumir", "nav-assumir", "", "", comRotulo) + gravar + botao("x", "Fechar", "nav-fechar", "", "", comRotulo);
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
/** Onde está; com quem usa no controle, o endereço se digita (Enter abre). @param {boolean} [editavel] */
const onde = (editavel = false) => `<div class="onde-nav">${icone("globe")}<div><strong>Navegador</strong>${editavel ? `<input class="endereco-nav" data-endereco value="${endereco()}" aria-label="Endereço" spellcheck="false" autocomplete="off">` : `<small>${endereco()}</small>`}</div></div>`;
const selo = () => {
  const [tipo, nome] = situacao();
  const roteiro = estado?.roteiro && tipo === "ze" ? `<span class="etiqueta-rot">${icone("route")}${esc(estado.roteiro.titulo)}</span>` : "";
  return `<span class="selo-nav ${tipo}">${nome}</span>${roteiro}`;
};
const linhaPasso = () => `<span class="texto-passo">${esc(situacao()[2])}</span>`;

/** Quanto falta de um lote, pelo tempo de cada linha até aqui. @param {LoteRodando} l */
function faltaLote(l) {
  if (!l.feitas || !l.inicio) return "";
  const minutos = Math.max(1, Math.round((Date.now() / 1000 - l.inicio) / l.feitas * (l.total - l.feitas) / 60));
  return l.feitas >= l.total ? "" : `uns ${minutos} ${minutos === 1 ? "minuto" : "minutos"}`;
}

function listaPassos() {
  const e = /** @type {EstadoNavegador} */ (estado);
  if (e.lote) {
    const l = e.lote, pct = Math.round(l.feitas / Math.max(1, l.total) * 100);
    return `<div class="lote-nav"><div class="conta-lote"><span>Lote <strong>${l.feitas} de ${l.total} feitas</strong></span><span>${l.espera ? "esperando você" : faltaLote(l)}</span></div><div class="barra-lote"><span style="width:${pct}%"></span></div></div>`;
  }
  const gravados = e.gravacao?.passos || (situacao()[1] === "Gravado" ? e.gravado?.passos : null);
  if (gravados) {
    const itens = gravados.map((p) => `<li class="feito"><span class="n">${icone("check")}</span>${esc(p)}</li>`).join("");
    return gravados.length ? `<details class="passos-nav"><summary>${nPassos(gravados.length)} gravados</summary><ol>${itens}</ol></details>` : "";
  }
  const agora = situacao()[0] === "ze" ? e.passo?.n : -1;
  if (e.roteiro && agora !== -1) {
    // Um roteiro rodando: todos os passos dele, com os que faltam em cinza.
    const r = e.roteiro, n = e.passo?.n || 0;
    const itens = r.frases.map((frase, i) => {
      const numero = i + 1, classe = numero < n ? "feito" : numero === n ? "agora" : "falta";
      return `<li class="${classe}"><span class="n">${classe === "feito" ? icone("check") : numero}</span>${esc(numero === n && e.passo ? e.passo.frase : frase)}</li>`;
    }).join("");
    return `<details class="passos-nav"><summary>Roteiro · ${nPassos(r.total)}</summary><ol>${itens}</ol></details>`;
  }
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
  const gravando = situacao()[0] === "gravando", editavel = gravando || situacao()[0] === "voce";
  const html = celular && t === "mini"
    ? estado?.lote && !gravando
      ? `${tela(true)}<div class="textos"><strong>${esc(estado.lote.titulo)} · ${estado.lote.linha} de ${estado.lote.total}</strong><small>${estado.lote.feitas} feitas${faltaLote(estado.lote) ? ` · ${faltaLote(estado.lote)}` : ""}</small></div>${controles(false).split("</button>")[0]}</button>${janela(["abrir"])}`
      : gravando
      ? `${tela(true)}<div class="textos">${selo()}<small>${esc(situacao()[2].replace(/^Você no controle · /, ""))}</small></div>${botao("check", "Concluir", "nav-concluir", "principal sem-icone")}${janela(["abrir"])}`
      : `${tela(true)}<div class="textos"><strong>Navegador · ${esc(situacao()[1])}</strong><small>${esc(situacao()[2])}</small></div>${controles(false).split("</button>")[0]}</button>${janela(["abrir"])}`
    : t === "mini"
    ? `<div class="cabeca-nav">${onde()}${janela([...(LARGA.matches ? ["lado"] : []), "cheia", "dispensar"])}</div>${tela(true)}<div class="passo-nav">${selo()}${linhaPasso()}</div><div class="botoes-nav">${controles(false)}</div>`
    : t === "lado"
    ? `<div class="cabeca-nav">${onde(editavel)}<div class="botoes-nav">${controles(true)}<span class="separa"></span>${janela(["mini", "cheia"])}</div></div><div class="passo-nav">${selo()}${linhaPasso()}</div>${tela()}${listaPassos()}`
    : `<div class="cabeca-nav">${onde(editavel)}${celular ? "" : `<div class="passo-nav">${selo()}${linhaPasso()}</div>`}<div class="botoes-nav">${celular ? janela(["baixar"]) : `${controles(true)}<span class="separa"></span>${janela(LARGA.matches ? ["mini", "lado", "sair"] : ["mini", "sair"])}`}</div></div>${celular ? `<div class="passo-nav">${selo()}${linhaPasso()}</div>` : ""}<div class="palco-nav">${tela()}</div>${celular ? `<div class="botoes-nav cheios">${controles(true)}</div>${listaPassos()}` : ""}`;
  // "barra-celular", não "barra": a .barra do painel é a barrinha de progresso (80 px, cortada).
  // Nomes só do player: uma classe genérica de outra página o desmonta (a .barra do progresso, o
  // .mais das Sessões). tests/test_navegador_classes.py vigia.
  const classe = `navegador-ze ${celular && t === "mini" ? "barra-celular" : `player-${t}`} ${situacao()[0] === "voce" ? "com-voce" : ""} ${gravando ? "com-gravacao" : ""}`;
  if (!player) {
    player = Object.assign(document.createElement(t === "lado" ? "aside" : "section"), { id: "navegador-ze" });
    player.setAttribute("aria-label", "Navegador do Zé");
  }
  if (player.className !== classe) player.className = classe;
  player.tabIndex = editavel ? 0 : -1;
  if (player.dataset.ultimoHtml !== html) {
    const img = player.querySelector("img");
    const campo = /** @type {HTMLInputElement | null} */ (player.querySelector("[data-endereco]"));
    const digitando = campo && document.activeElement === campo ? { valor: campo.value, cursor: campo.selectionStart } : null;
    player.dataset.ultimoHtml = html;
    player.innerHTML = html;
    const novoCampo = /** @type {HTMLInputElement | null} */ (player.querySelector("[data-endereco]"));
    if (digitando && novoCampo) {
      novoCampo.value = digitando.valor;
      novoCampo.focus();
      novoCampo.setSelectionRange(digitando.cursor, digitando.cursor);
    }
    const lugar = player.querySelector("[data-tela] img");
    if (img && lugar && img.src.endsWith(`v=${fonte}`)) lugar.replaceWith(img);
    const passos = /** @type {HTMLDetailsElement | null} */ (player.querySelector(".passos-nav"));
    if (passos) passos.open = aberto ?? (t === "lado" || gravando);
  }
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
  if (caixa.dataset.ultima !== ultima) {
    caixa.dataset.ultima = ultima;
    caixa.innerHTML = `<img src="/ze.webp" alt="" width="22" height="22"><span>${esc(ultima)}</span>`;
  }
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

// O endereço digitado por quem está no controle: Enter abre a página.
document.addEventListener("keydown", (ev) => {
  const campo = /** @type {HTMLElement} */ (ev.target).closest?.("#navegador-ze [data-endereco]");
  if (!campo || ev.key !== "Enter") return;
  ev.preventDefault();
  const url = /** @type {HTMLInputElement} */ (campo).value.trim();
  if (url) gesto({ tipo: "endereco", url });
  document.getElementById("navegador-ze")?.focus();
});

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
  if (!assumido() || document.activeElement?.id !== "navegador-ze") return; // o endereço tem o dele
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

/** O cartão do navegador junto da resposta do Zé, no chat. @param {{ passos: string[], total: number, roteiro?: string, tarefa?: string } | undefined} nav */
export function cartaoNavegador(nav) {
  if (!nav?.passos?.length) return "";
  const lista = nav.passos.slice(0, 4).map((p) => `<li>${esc(p)}</li>`).join("");
  const mais = nav.total > 4 ? `<li class="mais-nav">e mais ${nav.total - 4}</li>` : "";
  return `<div class="cartao-nav">${icone("globe")}<div><strong>Navegador</strong><small>${nav.roteiro ? `Roteiro ${esc(nav.roteiro)} · ` : ""}${nav.total} ${nav.total === 1 ? "passo" : "passos"}</small><ol>${lista}${mais}</ol><div class="acoes-card"><button type="button" class="acao discreta" data-acao="nav-ver">Ver navegador</button></div></div></div>`;
}

/** O que cada estado final do "Funcionou?" diz, e o ícone. */
const FEITOS = {
  salvando: ["route", "Salvando o roteiro"],
  salvo: ["route", "Roteiro salvo"],
  atualizado: ["route", "Roteiro atualizado"],
  pausado: ["pause", "Roteiro pausado"],
  confirmado: ["check", "Confirmado"],
  anotado: ["check", "Anotado"],
  erro: ["x", "Roteiro não salvo"],
};
/** O campo do Em parte e do Não: o título e a dica. */
const CAMPOS = {
  parte: ["O que faltou?", "Vale para a próxima vez", "Ex.: o arquivo devia sair com o nome do cliente"],
  nao: ["O que deu errado?", "Nada é salvo", "Ex.: converteu para o formato errado"],
};

/** "Funcionou?" embaixo da resposta (ADR 0147): Sim guarda o caminho como roteiro; Em parte e
 * Não pedem o que faltou. @param {Retorno | undefined} r */
export function cartaoRetorno(r) {
  if (!r?.tarefa) return "";
  const dados = `data-tarefa="${esc(r.tarefa)}"`;
  if (r.estado === "pergunta") {
    const opcao = (/** @type {string} */ valor, /** @type {string} */ nome, /** @type {string} */ rotulo) => `<button type="button" class="opcao-ret${valor === "sim" ? " sim-ret" : ""}" data-acao="ret-responder" data-resultado="${valor}" ${dados}>${icone(nome)}${rotulo}</button>`;
    return `<div class="retorno-nav" data-retorno="${esc(r.tarefa)}"><span class="pergunta-ret">Funcionou?</span>${opcao("sim", "check", "Sim")}${opcao("parte", "circle-dot", "Em parte")}${opcao("nao", "x", "Não")}</div>`;
  }
  if (r.estado === "campo") {
    const [titulo, dica, exemplo] = CAMPOS[/** @type {"parte" | "nao"} */ (r.resultado)] || CAMPOS.parte;
    const comResultado = `${dados} data-resultado="${esc(r.resultado)}"`;
    return `<div class="retorno-campo" data-retorno="${esc(r.tarefa)}"><div class="topo-ret">${icone("message-square")}<strong>${titulo}</strong><small>${dica}</small></div><input data-observacao maxlength="200" placeholder="${exemplo}" aria-label="${titulo}" autocomplete="off"><div class="acoes-ret">${botao("send", "Enviar", "ret-enviar", "principal", comResultado)}<button type="button" class="discreta-rot" data-acao="ret-pular" ${comResultado}>Pular</button></div></div>`;
  }
  const [nome, titulo] = FEITOS[/** @type {keyof typeof FEITOS} */ (r.estado)] || FEITOS.anotado;
  const link = r.nome && ["salvo", "atualizado", "pausado"].includes(r.estado) ? `<a href="#skills">Ver em Skills</a>` : "";
  return `<div class="retorno-feito${r.estado === "erro" ? " erro-ret" : ""}" data-retorno="${esc(r.tarefa)}">${icone(nome)}<div><strong>${titulo}</strong>${r.detalhe ? `<small>${esc(r.detalhe)}</small>` : ""}</div>${link}</div>`;
}

/** @param {string} tarefa @returns {HTMLElement | null} */
const retornoNaTela = (tarefa) => document.querySelector(`[data-retorno="${CSS.escape(tarefa)}"]`);

/** Manda a resposta e troca o cartão pelo estado novo. @param {Record<string, unknown>} corpo */
async function responder(corpo) {
  const tarefa = String(corpo.tarefa || "");
  const no = retornoNaTela(tarefa);
  no?.querySelectorAll("button").forEach((b) => { /** @type {HTMLButtonElement} */ (b).disabled = true; });
  // Salvar o roteiro leva alguns segundos (uma consulta ao modelo): o cartão diz enquanto isso.
  if (no && (corpo.resultado === "sim" || corpo.observacao)) no.outerHTML = cartaoRetorno({ tarefa, estado: "salvando", resultado: String(corpo.resultado || "") });
  try {
    const r = await api("navegador/retorno", corpo);
    const atual = retornoNaTela(tarefa);
    if (atual && r.retorno) atual.outerHTML = cartaoRetorno(r.retorno);
    if (r.retorno?.estado === "campo") /** @type {HTMLInputElement | null} */ (retornoNaTela(tarefa)?.querySelector("input[data-observacao]"))?.focus();
  } catch (erro) {
    toast(String(/** @type {Error} */ (erro).message || erro));
    retornoNaTela(tarefa)?.querySelectorAll("button").forEach((b) => { /** @type {HTMLButtonElement} */ (b).disabled = false; });
  }
}

Object.assign(ACOES, {
  /** @param {HTMLButtonElement} b */
  "ret-responder": (b) => responder({ tarefa: b.dataset.tarefa || "", resultado: b.dataset.resultado || "" }),
  /** @param {HTMLButtonElement} b */
  "ret-enviar": (b) => {
    const campo = /** @type {HTMLInputElement | null} */ (b.closest(".retorno-campo")?.querySelector("input[data-observacao]") || null);
    const observacao = (campo?.value || "").trim();
    if (!observacao) { campo?.focus(); toast("Escreva o que faltou, ou toque em Pular."); return; }
    return responder({ tarefa: b.dataset.tarefa || "", resultado: b.dataset.resultado || "", observacao });
  },
  /** @param {HTMLButtonElement} b */
  "ret-pular": (b) => responder({ tarefa: b.dataset.tarefa || "", resultado: b.dataset.resultado || "", pular: true }),
});

/** Um valor do roteiro, no lugar em que aparece nos passos. @param {string} texto @param {Proposta["valores"]} valores */
function comValores(texto, valores) {
  return esc(texto).replace(/(&quot;)?\{([a-z][a-z0-9_]*)\}(&quot;)?/g, (tudo, _a, chave) => {
    const v = valores.find((x) => x.chave === chave);
    return v ? `<span class="var-rot">${esc(v.rotulo)}</span>` : tudo;
  });
}

/** A correção de um roteiro que parou num passo (ADR 0145, ponto 6c): só os passos que mudaram,
 * o de antes riscado. Salvar reescreve o roteiro; "Manter como está" descarta a proposta.
 * @param {Proposta} r */
function cartaoCorrecao(r) {
  if (r.estado === "salva") return `<div class="cartao-roteiro curto" data-roteiro="${esc(r.id)}">${icone("route")}<div><strong>Roteiro corrigido</strong><small>${esc(r.titulo)}</small></div><a class="acao discreta" href="#skills">Ver em Skills</a></div>`;
  if (r.estado === "descartada") return `<div class="cartao-roteiro curto" data-roteiro="${esc(r.id)}">${icone("route")}<div><strong>Roteiro mantido</strong><small>${esc(r.titulo)}</small></div></div>`;
  const trocas = (r.trocas || []).map((x) => `<div class="troca-rot"><small>Passo ${x.n}</small>${x.antes ? `<span class="antes-rot">${esc(x.antes)}</span>` : ""}${x.depois ? `<span class="depois-rot">${esc(x.depois)}</span>` : ""}</div>`).join("");
  const mais = r.mais ? `<span class="suave">e mais ${r.mais} ${r.mais === 1 ? "passo" : "passos"}</span>` : "";
  const acoes = `${botao("check", "Salvar correção", "rot-salvar", "principal", `data-id="${esc(r.id)}"`)}<button type="button" class="discreta-rot" data-acao="rot-descartar" data-id="${esc(r.id)}">Manter como está</button>`;
  return `<div class="cartao-roteiro" data-roteiro="${esc(r.id)}"><div class="topo-rot">${icone("route")}<strong>Corrigir roteiro</strong><small>${esc(r.titulo)}</small></div>${trocas}${mais}<div class="acoes-rot">${acoes}</div></div>`;
}

/** O roteiro proposto de uma gravação, no chat (ADR 0145). @param {Proposta | undefined} r @param {boolean} [editando] */
export function cartaoRoteiro(r, editando = false) {
  if (!r?.id) return "";
  if (r.tipo === "correcao") return cartaoCorrecao(r);
  if (r.estado === "salva") return `<div class="cartao-roteiro curto" data-roteiro="${esc(r.id)}">${icone("route")}<div><strong>Roteiro salvo</strong><small>${esc(r.titulo)}</small></div><a class="acao discreta" href="#skills">Ver em Skills</a></div>`;
  if (r.estado === "descartada") return `<div class="cartao-roteiro curto" data-roteiro="${esc(r.id)}">${icone("route")}<div><strong>Roteiro descartado</strong><small>${esc(r.titulo)}</small></div></div>`;
  const valores = r.valores.length ? r.valores.map((v) => `<span class="valor-rot"><b>${esc(v.rotulo)}</b><span>${esc(v.exemplo)}</span></span>`).join("") : "<span class=\"suave\">Nenhum</span>";
  const passos = `<ol>${r.passos.map((p) => `<li>${comValores(p, r.valores)}</li>`).join("")}</ol>`;
  const campo = (/** @type {string} */ nome, /** @type {string} */ valor, /** @type {string} */ rotulo) => `<input data-campo="${nome}" value="${esc(valor)}" aria-label="${rotulo}" autocomplete="off">`;
  const linhas = editando
    ? `<dt>Nome</dt><dd>${campo("titulo", r.titulo, "Nome")}</dd><dt>Quando usar</dt><dd>${campo("quando", r.quando, "Quando usar")}</dd><dt>Valores</dt><dd class="valores-rot">${valores}</dd><dt>Passos</dt><dd>${passos}</dd><dt>Pronto quando</dt><dd>${campo("pronto", r.pronto, "Pronto quando")}</dd>`
    : `<dt>Nome</dt><dd>${esc(r.titulo)}</dd><dt>Quando usar</dt><dd>${esc(r.quando) || "<span class=\"suave\">—</span>"}</dd><dt>Valores</dt><dd class="valores-rot">${valores}</dd><dt>Passos</dt><dd>${passos}</dd><dt>Pronto quando</dt><dd>${esc(r.pronto) || "<span class=\"suave\">—</span>"}</dd>`;
  const acoes = editando
    ? `${botao("check", "Salvar roteiro", "rot-salvar", "principal", `data-id="${esc(r.id)}"`)}<button type="button" class="discreta-rot" data-acao="rot-cancelar" data-id="${esc(r.id)}">Cancelar</button>`
    : `${botao("check", "Salvar roteiro", "rot-salvar", "principal", `data-id="${esc(r.id)}"`)}<button type="button" class="discreta-rot" data-acao="rot-editar" data-id="${esc(r.id)}">Editar</button><button type="button" class="discreta-rot" data-acao="rot-descartar" data-id="${esc(r.id)}">Descartar</button>`;
  return `<div class="cartao-roteiro" data-roteiro="${esc(r.id)}"><div class="topo-rot">${icone("route")}<strong>Roteiro novo</strong><small>${nPassos(r.passos.length)}</small></div><dl>${linhas}</dl><div class="acoes-rot">${acoes}</div></div>`;
}

/** Os lotes abertos em "Ver todas" (ficam abertos quando o chat se redesenha). */
const lotesAbertos = new Set();

/** Uma linha do lote: o primeiro e o último valor ("Maria Souza · R$ 650,00"). @param {CartaoLote} l @param {LinhaLote} linha */
const quemLote = (l, linha) => {
  const valores = l.colunas.map((c) => linha.valores[c.chave] || "");
  return valores.length > 1 ? `${valores[0]} · ${valores[valores.length - 1]}` : valores[0] || "";
};

const ESTADO_LOTE = /** @type {Record<string, string>} */ ({ feita: "Feita", rodando: "Rodando", fila: "" });

/** @param {CartaoLote} l @param {LinhaLote} linha */
function linhaLote(l, linha) {
  const texto = linha.estado === "espera" ? `Esperando você${linha.detalhe ? `: ${linha.detalhe}` : ""}` : linha.estado === "erro" ? linha.detalhe || "Erro" : ESTADO_LOTE[linha.estado] ?? "";
  const sinal = linha.estado === "feita" ? icone("check") : linha.estado === "erro" ? icone("x") : linha.estado === "espera" ? icone("clock") : "";
  return `<li class="${esc(linha.estado)}-lote"><span class="num-lote">${linha.n}</span><span class="sinal-lote">${sinal}</span><span class="quem-lote">${esc(quemLote(l, linha))}</span><span class="estado-lote">${esc(texto)}</span></li>`;
}

/** As linhas que o cartão mostra: perto da de agora; no fim, as com erro primeiro. @param {CartaoLote} l */
function linhasVisiveis(l) {
  if (lotesAbertos.has(l.id)) return { lista: l.linhas, resto: 0 };
  if (l.estado === "concluido") {
    const erros = l.linhas.filter((x) => x.estado === "erro"), outras = l.linhas.filter((x) => x.estado !== "erro");
    const lista = [...erros, ...outras].slice(0, Math.max(4, erros.length));
    return { lista, resto: l.total - lista.length };
  }
  const agora = l.linhas.findIndex((x) => ["rodando", "espera"].includes(x.estado));
  const centro = agora >= 0 ? agora : l.linhas.findIndex((x) => x.estado === "fila");
  const inicio = Math.max(0, (centro >= 0 ? centro : 0) - 2);
  const lista = l.linhas.slice(inicio, inicio + 6);
  return { lista, resto: l.total - inicio - lista.length };
}

/** "Baixar as notas", "Baixar os boletos": o que as linhas geraram, num zip só. O artigo vem do
 * fim da palavra (as notas, as certidões, os clientes); sem o que cada linha é, "os arquivos".
 * @param {CartaoLote} l */
function baixarItens(l) {
  const itens = (l.itens || "").trim();
  if (!itens) return "Baixar os arquivos";
  return `Baixar ${/(as|ões|ães)$/i.test(itens) ? "as" : "os"} ${itens}`;
}

/** A lista no chat (ADR 0145): proposta, rodando, esperando, parada ou concluída. @param {CartaoLote | undefined} l */
export function cartaoLote(l) {
  if (!l?.id) return "";
  if (l.estado === "cancelado") return `<div class="cartao-lote curto">${icone("route")}<div><strong>Lote cancelado</strong><small>${esc(l.titulo)}</small></div></div>`;
  const dados = `data-id="${esc(l.id)}"`;
  const todas = `<button type="button" class="discreta-rot" data-acao="lote-todas" ${dados}>${lotesAbertos.has(l.id) ? "Ver menos" : "Ver todas"}</button>`;
  if (l.estado === "proposto") {
    const colunas = l.colunas.map((c) => `<th>${esc(c.rotulo)}</th>`).join("");
    const mostradas = lotesAbertos.has(l.id) ? l.linhas : l.linhas.slice(0, 5);
    const corpo = mostradas.map((x) => `<tr>${l.colunas.map((c) => `<td>${esc(x.valores[c.chave] || "")}</td>`).join("")}</tr>`).join("");
    const mais = l.total > mostradas.length ? `<tr class="mais-lote"><td colspan="${l.colunas.length}">e mais ${l.total - mostradas.length} linhas</td></tr>` : "";
    return `<div class="cartao-lote" data-lote="${esc(l.id)}"><div class="topo-rot">${icone("route")}<strong>Lote · ${esc(l.titulo)}</strong><small>${l.total} linhas</small></div>
      <table class="tabela-lote"><tr>${colunas}</tr>${corpo}${mais}</table>
      <div class="resumo-lote"><span>Tempo estimado <strong>uns ${l.minutos} ${l.minutos === 1 ? "minuto" : "minutos"}</strong></span></div>
      <div class="acoes-rot">${botao("check", l.botao, "lote-rodar", "principal", dados)}<button type="button" class="discreta-rot" data-acao="lote-todas" ${dados}>${lotesAbertos.has(l.id) ? "Ver menos" : "Revisar a lista"}</button><button type="button" class="discreta-rot" data-acao="lote-cancelar" ${dados}>Cancelar</button></div></div>`;
  }
  const { lista, resto } = linhasVisiveis(l);
  const itens = lista.map((x) => linhaLote(l, x)).join("") + (resto > 0 ? `<li class="fila-lote"><span></span><span></span><span class="quem-lote">e mais ${resto} ${l.estado === "concluido" ? "feitas" : "linhas"}</span><span></span></li>` : "");
  const pct = Math.round(l.feitas / Math.max(1, l.total) * 100);
  const titulo = l.estado === "concluido" ? "Lote concluído" : l.estado === "parado" ? "Lote parado" : `Lote · ${esc(l.titulo)}`;
  const conta = l.estado === "concluido" ? `${l.feitas} de ${l.total} feitas` : `${l.feitas} de ${l.total}`;
  const aviso = l.aviso === "limite" ? `<div class="resumo-lote"><span>Esperando o limite de vezes deste site.</span></div>` : "";
  const acoes = l.estado === "rodando"
    ? botao("pause", "Pausar lote", "nav-pausar", "") + botao("square", "Parar", "nav-parar", "parar")
    : l.estado === "espera"
    ? botao("hand", "Assumir", "nav-assumir", "principal") + botao("square", "Parar", "nav-parar", "parar")
    : l.estado === "parado"
    ? botao("play", "Continuar", "lote-rodar", "principal", dados) + todas
    : (l.arquivos ? botao("download", baixarItens(l), "lote-baixar", "principal", dados) : "")
      + (l.erros ? botao("repeat", l.erros === 1 ? "Refazer a com erro" : `Refazer as ${l.erros} com erro`, "lote-refazer", l.arquivos ? "" : "principal", dados) : "") + todas;
  const resumo = l.estado === "concluido" ? `<div class="resumo-lote"><span>Feitas <strong>${l.feitas}</strong></span><span>Com erro <strong>${l.erros}</strong></span></div>` : "";
  return `<div class="cartao-lote" data-lote="${esc(l.id)}"><div class="topo-rot">${icone("route")}<strong>${titulo}</strong><small>${conta}</small></div>
    <div class="barra-lote"><span style="width:${pct}%"></span></div><ul class="linhas-lote">${itens}</ul>${aviso}${resumo}<div class="acoes-rot">${acoes}</div></div>`;
}

/** Os lotes na tela, para redesenhar sem voltar ao servidor. @type {Map<string, CartaoLote>} */
const lotes = new Map();

/** @param {CartaoLote | undefined} l */
export function lembrarLote(l) { if (l?.id) lotes.set(l.id, l); }

/** @param {string} id @param {CartaoLote} l */
function redesenharLote(id, l) {
  lotes.set(id, l);
  const no = document.querySelector(`.cartao-lote[data-lote="${CSS.escape(id)}"]`);
  if (no) no.outerHTML = cartaoLote(l);
}

/** @param {string} rota @param {Record<string, unknown>} corpo */
async function pedirLote(rota, corpo) {
  try {
    const r = await api(rota, corpo);
    if (r.lote) redesenharLote(String(corpo.id), r.lote);
    if (r.aviso) toast(r.aviso);
  } catch (erro) { toast(String(/** @type {Error} */ (erro).message || erro)); }
}

Object.assign(ACOES, {
  /** @param {HTMLButtonElement} b */
  "lote-rodar": (b) => pedirLote("navegador/lote/rodar", { id: b.dataset.id || "" }),
  /** @param {HTMLButtonElement} b */
  "lote-cancelar": (b) => pedirLote("navegador/lote/cancelar", { id: b.dataset.id || "" }),
  /** O zip do que as linhas geraram: um link de download, com o cookie da sessão. @param {HTMLButtonElement} b */
  "lote-baixar": (b) => {
    const link = document.createElement("a");
    link.href = `/fluxo/navegador/lote?id=${encodeURIComponent(b.dataset.id || "")}`;
    link.download = "lote.zip";
    document.body.appendChild(link);
    link.click();
    link.remove();
  },
  /** @param {HTMLButtonElement} b */
  "lote-refazer": (b) => {
    const l = lotes.get(b.dataset.id || "");
    pedirLote("navegador/lote/refazer", { id: b.dataset.id || "", linhas: (l?.linhas || []).filter((x) => x.estado === "erro").map((x) => x.n) });
  },
  /** @param {HTMLButtonElement} b */
  "lote-todas": (b) => {
    const id = b.dataset.id || "", l = lotes.get(id);
    if (lotesAbertos.has(id)) lotesAbertos.delete(id); else lotesAbertos.add(id);
    if (l) redesenharLote(id, l);
  },
});

/** As propostas na tela, para editar e redesenhar sem voltar ao servidor. @type {Map<string, Proposta>} */
const propostas = new Map();

/** @param {string} id @returns {HTMLElement | null} */
const cartaoNaTela = (id) => document.querySelector(`.cartao-roteiro[data-roteiro="${CSS.escape(id)}"]`);

/** @param {Proposta | undefined} r */
export function lembrarProposta(r) { if (r?.id) propostas.set(r.id, r); }

/** @param {string} id @param {Proposta} r @param {boolean} [editando] */
function redesenharCartao(id, r, editando = false) {
  propostas.set(id, r);
  const no = cartaoNaTela(id);
  if (no) no.outerHTML = cartaoRoteiro(r, editando);
}

Object.assign(ACOES, {
  /** @param {HTMLButtonElement} b */
  "rot-editar": (b) => { const r = propostas.get(b.dataset.id || ""); if (r) redesenharCartao(r.id, r, true); },
  /** @param {HTMLButtonElement} b */
  "rot-cancelar": (b) => { const r = propostas.get(b.dataset.id || ""); if (r) redesenharCartao(r.id, r); },
  /** @param {HTMLButtonElement} b */
  "rot-salvar": async (b) => {
    const id = b.dataset.id || "", no = cartaoNaTela(id);
    /** @type {Record<string, string>} */
    const corpo = { id };
    no?.querySelectorAll("input[data-campo]").forEach((c) => { corpo[/** @type {HTMLInputElement} */ (c).dataset.campo || ""] = /** @type {HTMLInputElement} */ (c).value; });
    try {
      const r = await api("navegador/roteiro/salvar", corpo);
      if (r.roteiro) redesenharCartao(id, r.roteiro);
      toast(r.aviso || "Roteiro salvo.");
    } catch (erro) { toast(String(/** @type {Error} */ (erro).message || erro)); }
  },
  /** @param {HTMLButtonElement} b */
  "rot-descartar": async (b) => {
    const id = b.dataset.id || "";
    try {
      const r = await api("navegador/roteiro/descartar", { id });
      if (r.roteiro) redesenharCartao(id, r.roteiro);
      toast(r.aviso || "Roteiro descartado.");
    } catch (erro) { toast(String(/** @type {Error} */ (erro).message || erro)); }
  },
});

Object.assign(ACOES, {
  "nav-gravar": async () => { await pedir("navegador/gravar"); document.getElementById("navegador-ze")?.focus(); },
  "nav-concluir": () => pedir("navegador/concluir"),
  "nav-cancelar": () => pedir("navegador/cancelar"),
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
.com-gravacao .tela-nav { border: 2px solid var(--erro); box-shadow: 0 0 0 4px rgb(240 135 126 / .12); cursor: pointer; }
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
.botao-nav.gravar .i { color: var(--erro); }
.botao-nav.sem-icone .i { display: none; }
.onde-nav > div:has(.endereco-nav) { flex: 1; }
.endereco-nav { box-sizing: border-box; height: 26px; margin-top: 2px; padding: 0 8px; width: 100%; max-width: 440px; border-radius: 7px; border: 1px solid var(--borda-forte); background: var(--fundo); color: var(--texto); font: 12px var(--mono); }
.endereco-nav:focus { outline: none; border-color: var(--acento); }
.separa { width: 1px; height: 20px; background: var(--borda-forte); margin: 0 2px; }
.passo-nav { display: flex; align-items: center; gap: 10px; min-width: 0; }
.texto-passo { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.selo-nav { display: inline-flex; align-items: center; gap: 6px; height: 22px; padding: 0 9px; border-radius: 11px; font-size: 12px; font-weight: 600; white-space: nowrap; color: var(--acento); background: var(--acento-suave); flex: none; }
.selo-nav::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
.selo-nav.ze::before { box-shadow: 0 0 0 3px rgb(70 217 222 / .18); animation: pulso-nav 1.6s infinite; }
.selo-nav.voce, .selo-nav.pausado { color: var(--alerta); background: rgb(239 190 124 / .12); }
.selo-nav.parado { color: var(--erro); background: rgb(240 135 126 / .12); }
.selo-nav.pronto { color: var(--bom); background: rgb(95 214 160 / .12); }
.selo-nav.gravando { color: var(--erro); background: rgb(240 135 126 / .13); }
.selo-nav.gravando::before { box-shadow: 0 0 0 3px rgb(240 135 126 / .2); animation: pulso-nav 1.6s infinite; }
@keyframes pulso-nav { 50% { opacity: .45; } }
@media (prefers-reduced-motion: reduce) { .selo-nav.ze::before, .selo-nav.gravando::before { animation: none; } }
.passos-nav { color: var(--suave); }
.passos-nav summary { cursor: pointer; }
.passos-nav ol { margin: 8px 0 0; padding: 0; list-style: none; display: grid; gap: 6px; }
.passos-nav li { display: flex; gap: 10px; align-items: center; }
.passos-nav .n { width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; font-size: 11px; background: var(--realce); flex: none; }
.passos-nav .n .i { width: 12px; height: 12px; }
.passos-nav li.feito .n { background: var(--acento-suave); color: var(--acento); }
.passos-nav li.agora { color: var(--texto); }
.passos-nav li.falta { color: var(--apagado); }
.passos-nav li.falta .n { background: none; border: 1px solid var(--borda-forte); }
.etiqueta-rot { display: inline-flex; align-items: center; gap: 5px; height: 22px; padding: 0 8px; border-radius: 11px; font-size: 12px; font-weight: 600; color: var(--texto); background: var(--realce); flex: none; white-space: nowrap; }
.etiqueta-rot .i { width: 13px; height: 13px; color: var(--acento); }
/* Mini: flutua sobre o chat. */
.coluna-chat { position: relative; }
.navegador-ze.player-mini { position: absolute; right: 24px; bottom: 150px; width: min(380px, 100% - 48px); display: grid; gap: 10px; padding: 10px; border-radius: 14px; background: rgb(14 21 26 / .96); border: 1px solid var(--borda-forte); box-shadow: var(--sombra); z-index: 5; animation: entrar-nav .25s var(--saida); }
.navegador-ze.player-mini .onde-nav strong { font-size: 13px; }
.navegador-ze.player-mini .onde-nav .i { width: 15px; height: 15px; }
.navegador-ze.player-mini .onde-nav div { display: flex; gap: 8px; align-items: baseline; }
@keyframes entrar-nav { from { opacity: 0; transform: translateY(8px); } }
/* Lado a lado: no lugar do resumo do dia. */
.pagina-inicio.com-navegador { grid-template-columns: minmax(360px, .82fr) minmax(0, 1.3fr); }
.pagina-inicio.com-navegador .lado-inicio { display: none; }
.pagina-inicio.com-navegador .coluna-chat { grid-column: 1; grid-row: 1; }
.pagina-inicio.com-navegador .miolo-chat, .pagina-inicio.com-navegador .pe-chat { max-width: 560px; }
.navegador-ze.player-lado { grid-column: 2; grid-row: 1; min-height: 0; overflow-y: auto; display: grid; align-content: start; gap: 14px; padding: 18px 20px; border-left: 1px solid var(--borda); background: var(--fundo-2); }
.navegador-ze.player-lado .tela-nav { box-shadow: var(--sombra); }
/* Tela cheia: o navegador ocupa a página; a conversa fica no campo embaixo. */
.pagina-inicio.nav-cheia { display: block; position: relative; }
.pagina-inicio.nav-cheia .lado-inicio, .pagina-inicio.nav-cheia .rolagem-chat, .pagina-inicio.nav-cheia .pedidos { display: none; }
.pagina-inicio.nav-cheia .coluna-chat { position: absolute; left: 0; right: 0; bottom: 0; z-index: 6; display: block; pointer-events: none; }
.pagina-inicio.nav-cheia .pe-chat { pointer-events: auto; }
.navegador-ze.player-cheia { position: absolute; inset: 0; display: grid; grid-template-rows: auto minmax(0, 1fr); gap: 12px; padding: 16px 24px 150px; background: var(--fundo); }
.navegador-ze.player-cheia .cabeca-nav .passo-nav { flex: 0 1 auto; }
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
.cartao-nav li.mais-nav { list-style: none; margin-left: -18px; }
.cartao-nav .acao, .cartao-nav .acao.discreta { justify-self: start; padding: 2px 0; color: var(--acento); font-weight: 500; }
.cartao-nav .acoes-card { display: flex; flex-wrap: wrap; gap: 4px 16px; }
.cartao-nav .acoes-card .acao:disabled { color: var(--apagado); cursor: default; }
/* No chat: o "Funcionou?" embaixo da resposta e o que ficou depois (ADR 0147). */
.retorno-nav { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-top: 10px; font-size: 13px; max-width: 470px; }
.retorno-nav .pergunta-ret { color: var(--suave); margin-right: 6px; }
.opcao-ret { height: 28px; padding: 0 12px 0 10px; display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; border: 1px solid var(--borda-forte); background: transparent; color: var(--texto); font: 500 13px var(--sans); cursor: pointer; }
.opcao-ret .i { width: 14px; height: 14px; color: var(--suave); }
.opcao-ret:hover { background: var(--realce); }
.opcao-ret:disabled { opacity: .5; cursor: default; }
.opcao-ret.sim-ret .i { color: var(--acento); }
.retorno-feito { box-sizing: border-box; display: flex; align-items: center; gap: 8px; margin-top: 10px; padding: 10px 14px; max-width: 470px; border-radius: 12px; border: 1px solid var(--borda-forte); background: var(--vidro); font-size: 13px; }
.retorno-feito > .i { width: 16px; height: 16px; color: var(--acento); flex: none; }
.retorno-feito.erro-ret > .i { color: var(--erro, var(--suave)); }
.retorno-feito > div { display: grid; gap: 2px; min-width: 0; }
.retorno-feito small { color: var(--suave); overflow-wrap: anywhere; }
.retorno-feito a { margin-left: auto; color: var(--acento); font-weight: 500; text-decoration: none; white-space: nowrap; }
.retorno-campo { box-sizing: border-box; display: grid; gap: 10px; margin-top: 10px; padding: 12px 14px; max-width: 470px; border-radius: 12px; border: 1px solid var(--borda-forte); background: var(--vidro); font-size: 13px; }
.retorno-campo .topo-ret { display: flex; align-items: center; gap: 8px; }
.retorno-campo .topo-ret .i { width: 16px; height: 16px; color: var(--suave); flex: none; }
.retorno-campo .topo-ret small { margin-left: auto; color: var(--apagado); }
.retorno-campo input { box-sizing: border-box; width: 100%; height: 34px; padding: 0 10px; border-radius: 8px; border: 1px solid var(--borda-forte); background: var(--fundo); color: var(--texto); font: 13px var(--sans); }
.retorno-campo input::placeholder { color: var(--apagado); }
.retorno-campo .acoes-ret { display: flex; gap: 8px; align-items: center; }
/* No chat: o roteiro proposto de uma gravação (ADR 0145). */
.cartao-roteiro { box-sizing: border-box; width: 100%; max-width: 470px; min-width: 0; display: grid; gap: 12px; padding: 14px 16px; margin-top: 8px; border-radius: 12px; border: 1px solid var(--borda-forte); background: var(--vidro); font-size: 13px; }
.cartao-roteiro .topo-rot .i, .cartao-roteiro.curto > .i { width: 16px; height: 16px; color: var(--acento); flex: none; }
.cartao-roteiro .topo-rot { display: flex; align-items: center; gap: 8px; }
.cartao-roteiro .topo-rot strong { font-size: 14px; }
.cartao-roteiro .topo-rot small { color: var(--suave); margin-left: auto; }
.cartao-roteiro dl { margin: 0; display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 9px 12px; }
.cartao-roteiro dt { color: var(--suave); }
.cartao-roteiro dd { margin: 0; min-width: 0; }
.cartao-roteiro dd input { box-sizing: border-box; width: 100%; height: 30px; padding: 0 8px; border-radius: 7px; border: 1px solid var(--borda-forte); background: var(--fundo); color: var(--texto); font: 13px var(--sans); }
.cartao-roteiro ol { margin: 0; padding-left: 18px; display: grid; gap: 4px; }
.cartao-roteiro .suave { color: var(--apagado); }
.cartao-roteiro .acoes-rot { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.cartao-roteiro .troca-rot { display: grid; gap: 4px; padding: 8px 10px; border-radius: 8px; background: var(--fundo); border: 1px solid var(--borda); }
.cartao-roteiro .troca-rot small { color: var(--suave); }
.cartao-roteiro .troca-rot .antes-rot { color: var(--apagado); text-decoration: line-through; overflow-wrap: anywhere; }
.cartao-roteiro .troca-rot .depois-rot { color: var(--texto); overflow-wrap: anywhere; }
.cartao-lote { box-sizing: border-box; width: 100%; max-width: 520px; min-width: 0; display: grid; gap: 12px; padding: 14px 16px; margin-top: 8px; border-radius: 12px; border: 1px solid var(--borda-forte); background: var(--vidro); font-size: 13px; }
.cartao-lote .topo-rot .i, .cartao-lote.curto > .i { width: 16px; height: 16px; color: var(--acento); flex: none; }
.cartao-lote .topo-rot { display: flex; align-items: center; gap: 8px; }
.cartao-lote .topo-rot strong { font-size: 14px; }
.cartao-lote .topo-rot small { color: var(--suave); margin-left: auto; white-space: nowrap; }
.cartao-lote .acoes-rot { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.cartao-lote.curto { display: flex; align-items: center; gap: 10px; padding: 10px 14px; }
.cartao-lote.curto > div { display: grid; min-width: 0; flex: 1; }
.cartao-lote.curto small { color: var(--suave); }
.tabela-lote { width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 12.5px; }
.tabela-lote th { text-align: left; font-weight: 500; color: var(--suave); padding: 0 8px 6px 0; border-bottom: 1px solid var(--borda); }
.tabela-lote td { padding: 6px 8px 6px 0; border-bottom: 1px solid var(--borda); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.tabela-lote tr.mais-lote td { color: var(--suave); border-bottom: none; }
.resumo-lote { display: flex; flex-wrap: wrap; gap: 6px 18px; color: var(--suave); }
.resumo-lote strong { color: var(--texto); font-weight: 600; }
.barra-lote { height: 6px; border-radius: 3px; background: var(--realce); overflow: hidden; }
.barra-lote span { display: block; height: 100%; background: var(--acento); border-radius: inherit; transition: width .4s; }
.linhas-lote { list-style: none; margin: 0; padding: 0; display: grid; }
.linhas-lote li { display: grid; grid-template-columns: 22px 22px minmax(0, 1fr) auto; gap: 8px; align-items: center; padding: 5px 0; border-bottom: 1px solid var(--borda); }
.linhas-lote li:last-child { border-bottom: none; }
.num-lote { color: var(--apagado); font-size: 12px; text-align: right; font-variant-numeric: tabular-nums; }
.sinal-lote { width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; }
.sinal-lote .i { width: 12px; height: 12px; }
.feita-lote .sinal-lote { background: rgb(95 214 160 / .14); color: var(--bom); }
.rodando-lote .sinal-lote { background: var(--acento-suave); color: var(--acento); }
.rodando-lote .sinal-lote::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
.espera-lote .sinal-lote { background: rgb(239 190 124 / .14); color: var(--alerta); }
.erro-lote .sinal-lote { background: rgb(240 135 126 / .14); color: var(--erro); }
.fila-lote { color: var(--apagado); }
.fila-lote .sinal-lote { border: 1px solid var(--borda-forte); }
li.fila-lote:last-child .sinal-lote { border: none; }
.quem-lote { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.estado-lote { color: var(--suave); font-size: 12px; text-align: right; white-space: nowrap; max-width: 180px; overflow: hidden; text-overflow: ellipsis; }
.feita-lote .estado-lote { color: var(--bom); }
.erro-lote .estado-lote { color: var(--erro); }
.espera-lote .estado-lote { color: var(--alerta); }
.lote-nav { display: grid; gap: 6px; }
.conta-lote { display: flex; justify-content: space-between; color: var(--suave); font-size: 12.5px; }
.conta-lote strong { color: var(--texto); font-weight: 600; }
.selo-nav.precisa { color: var(--alerta); background: rgb(239 190 124 / .12); }
.discreta-rot { color: var(--suave); background: none; border: none; font: 500 13px var(--sans); padding: 0 6px; cursor: pointer; }
.discreta-rot:hover { color: var(--texto); }
.cartao-roteiro.curto { display: flex; align-items: center; gap: 10px; padding: 10px 14px; }
.cartao-roteiro.curto > div { display: grid; min-width: 0; flex: 1; }
.cartao-roteiro.curto small { color: var(--suave); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cartao-roteiro.curto .acao { color: var(--acento); font-weight: 500; }
/* Celular: a barra acima do campo; aberta, ocupa a tela como uma folha. */
.navegador-ze.barra-celular { display: flex; min-width: 0; align-items: center; gap: 10px; padding: 8px; margin-bottom: 4px; border-radius: 14px; background: var(--vidro-forte); border: 1px solid var(--borda-forte); box-shadow: var(--sombra); }
.navegador-ze.barra-celular .tela-nav { width: 104px; flex: none; border-radius: 8px; }
.navegador-ze.barra-celular .textos { display: grid; min-width: 0; flex: 1; gap: 2px; }
.navegador-ze.barra-celular small { color: var(--suave); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
@media (max-width: 720px) {
  .navegador-ze.player-cheia { position: fixed; inset: 64px 0 0; z-index: 30; grid-template-rows: auto auto auto auto 1fr; align-content: start; padding: 12px 14px 20px; border-radius: 18px 18px 0 0; border-top: 1px solid var(--borda-forte); background: var(--fundo-2); box-shadow: 0 -18px 40px rgb(0 0 0 / .5); overflow-y: auto; }
  .navegador-ze.player-cheia .palco-nav .tela-nav { width: 100%; height: auto; }
  .pagina-inicio.nav-cheia .coluna-chat { display: none; }
}
` }));
