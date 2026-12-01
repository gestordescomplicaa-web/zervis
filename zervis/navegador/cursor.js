// O cursor do Zé dentro da página que ele usa (ADR 0143): quem assiste vê onde ele aponta, o
// clique e o campo que está preenchendo. Roda num mundo isolado do CDP (o JavaScript da página
// não o vê nem o altera), fora da árvore de acessibilidade (aria-hidden: o Zé não lê o próprio
// cursor) e sem receber cliques (pointer-events: none: não atrapalha o Playwright). Aparece na
// transmissão porque está na página; não deixa nada mais lento.
(() => {
  if (document.querySelector("[data-ze-cursor]")) return;
  const host = document.createElement("div");
  host.setAttribute("data-ze-cursor", "");
  host.setAttribute("aria-hidden", "true");
  host.dataset.quem = "ze";
  host.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:2147483647;";
  const sombra = host.attachShadow({ mode: "closed" });
  sombra.innerHTML = `<style>
    :host, * { pointer-events: none; }
    .cursor { position: fixed; left: 0; top: 0; display: none; align-items: flex-start; gap: 2px;
      transform: translate(-3px, -2px); transition: left .28s cubic-bezier(.2,.8,.2,1), top .28s cubic-bezier(.2,.8,.2,1); }
    .cursor svg { width: 22px; height: 22px; fill: #46d9de; stroke: #04252a; stroke-width: 1.4;
      filter: drop-shadow(0 2px 3px rgb(0 0 0 / .35)); }
    .nome { margin-top: 16px; padding: 2px 8px; border-radius: 9px; font: 600 11px system-ui, sans-serif;
      color: #04252a; background: #46d9de; white-space: nowrap; }
    .voce svg { fill: #efbe7c; } .voce .nome { background: #efbe7c; }
    .clique { position: fixed; width: 30px; height: 30px; margin: -15px 0 0 -15px; border-radius: 50%;
      border: 2px solid #46d9de; background: rgb(70 217 222 / .2); animation: clique .5s ease-out forwards; }
    @keyframes clique { from { transform: scale(.4); opacity: 1; } to { transform: scale(1.6); opacity: 0; } }
    .foco { position: fixed; display: none; border: 2px solid #46d9de; border-radius: 6px;
      box-shadow: 0 0 0 4px rgb(70 217 222 / .25); transition: all .2s; }
  </style><div class="foco"></div><div class="cursor"><svg viewBox="0 0 24 24"><path d="M4.04 4.69a.5.5 0 0 1 .65-.65l16 6.5a.5.5 0 0 1-.06.95l-6.13 1.58a2 2 0 0 0-1.43 1.43l-1.58 6.13a.5.5 0 0 1-.95.06z"/></svg><span class="nome">Zé</span></div>`;
  const cursor = /** @type {HTMLElement} */ (sombra.querySelector(".cursor"));
  const nome = /** @type {HTMLElement} */ (sombra.querySelector(".nome"));
  const foco = /** @type {HTMLElement} */ (sombra.querySelector(".foco"));
  /** @type {Element | null} */
  let campo = null;

  const quem = () => {
    const voce = host.dataset.quem === "voce";
    cursor.classList.toggle("voce", voce);
    nome.textContent = voce ? "Você" : "Zé";
  };
  const mover = (/** @type {MouseEvent} */ e) => {
    quem();
    cursor.style.display = "flex";
    cursor.style.left = `${e.clientX}px`;
    cursor.style.top = `${e.clientY}px`;
  };
  const marcarCampo = () => {
    if (!campo || !campo.isConnected) { foco.style.display = "none"; return; }
    const r = campo.getBoundingClientRect();
    Object.assign(foco.style, { display: "block", left: `${r.left - 3}px`, top: `${r.top - 3}px`, width: `${r.width + 6}px`, height: `${r.height + 6}px` });
  };
  document.addEventListener("mousemove", mover, true);
  document.addEventListener("mousedown", (e) => {
    mover(e);
    const onda = document.createElement("span");
    onda.className = "clique";
    onda.style.left = `${e.clientX}px`;
    onda.style.top = `${e.clientY}px`;
    sombra.append(onda);
    setTimeout(() => onda.remove(), 600);
  }, true);
  document.addEventListener("focusin", (e) => {
    const alvo = /** @type {HTMLElement} */ (e.target);
    campo = alvo.matches?.("input, textarea, select, [contenteditable=''], [contenteditable=true]") ? alvo : null;
    marcarCampo();
  }, true);
  document.addEventListener("focusout", () => { campo = null; marcarCampo(); }, true);
  addEventListener("scroll", marcarCampo, true);
  addEventListener("resize", marcarCampo);
  const por = () => document.documentElement && !host.isConnected && document.documentElement.append(host);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", por);
  por();
})();
