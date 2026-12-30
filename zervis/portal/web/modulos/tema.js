// Alternância de tema do painel (Escuro padrão / Claro opcional), carregada sob demanda.
// Sem imports estáticos para funcionar também na tela de login (entrar.html) sem puxar o painel.
const CHAVE = "ze.tema";
const LINK_ID = "tema-claro-css";
const SPRITE = "/icones/lucide.svg";

/** @returns {"claro" | "escuro"} */
export function temaAtual() {
  if (document.documentElement.dataset.tema === "claro") return "claro";
  try {
    return localStorage.getItem(CHAVE) === "claro" ? "claro" : "escuro";
  } catch {
    return "escuro";
  }
}

/** Garante a folha /tema-claro.css quando o tema claro está ativo. @param {boolean} claro */
function sincronizarFolha(claro) {
  let link = /** @type {HTMLLinkElement | null} */ (document.getElementById(LINK_ID));
  if (claro) {
    if (!link) {
      link = document.createElement("link");
      link.id = LINK_ID;
      link.rel = "stylesheet";
      link.href = "/tema-claro.css";
      document.head.appendChild(link);
    }
    link.disabled = false;
  } else if (link) {
    link.disabled = true;
  }
}

/** Atualiza o botão do rodapé do menu lateral. @param {boolean} claro */
function atualizarBotao(claro) {
  const botao = /** @type {HTMLButtonElement | null} */ (document.getElementById("botao-tema"));
  if (!botao) return;
  const texto = claro ? "Tema escuro" : "Tema claro";
  botao.setAttribute("aria-pressed", String(claro));
  botao.setAttribute("aria-label", claro ? "Mudar para tema escuro" : "Mudar para tema claro");
  botao.title = texto;
  const rotulo = botao.querySelector(".rotulo");
  if (rotulo) rotulo.textContent = texto;
  botao.querySelector("use")?.setAttribute("href", `${SPRITE}#${claro ? "moon" : "sun"}`);
}

/** Aplica o tema escolhido no documento, na meta theme-color e no botão. @param {"claro" | "escuro"} tema */
export function aplicarTema(tema) {
  const claro = tema === "claro";
  if (claro) document.documentElement.dataset.tema = "claro";
  else delete document.documentElement.dataset.tema;
  sincronizarFolha(claro);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", claro ? "#f4f7f9" : "#070b0f");
  atualizarBotao(claro);
}

/** Alterna entre tema escuro (padrão) e tema claro, persistindo em localStorage. */
export function alternarTema() {
  const proximo = temaAtual() === "claro" ? "escuro" : "claro";
  aplicarTema(proximo);
  try {
    if (proximo === "claro") localStorage.setItem(CHAVE, "claro");
    else localStorage.removeItem(CHAVE);
  } catch { /* sem armazenamento: vale só agora */ }
  return proximo;
}

function montarBotaoTema() {
  if (document.getElementById("botao-tema")) return;
  const rodape = document.querySelector(".rodape-menu");
  if (!rodape) return;
  const recolher = rodape.querySelector(".recolher");
  const botao = document.createElement("button");
  botao.type = "button";
  botao.className = "recolher botao-tema";
  botao.id = "botao-tema";
  botao.dataset.acao = "alternar-tema";
  botao.innerHTML = `<svg class="i" aria-hidden="true"><use href="${SPRITE}#sun"/></svg><span class="rotulo">Tema claro</span>`;
  if (recolher) rodape.insertBefore(botao, recolher);
  else rodape.appendChild(botao);
}

montarBotaoTema();
aplicarTema(temaAtual());
