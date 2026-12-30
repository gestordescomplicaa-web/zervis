import { ACOES } from "../modulos/acoes.js";
import { icone } from "../modulos/casca.js";
import { abrir } from "../modulos/navegacao.js";
import { PAGINAS, $, api, botao, cabeca, cartao, esc, item, mostrar, ocupado, sub } from "../painel.js";
import { abaAjustes } from "./marketing-ajustes.js";
import { cartaoComentarios } from "./marketing-direct.js";

// A página Marketing: carrosséis, comentários/direct do Instagram e marca/fotos.

/** @param {string} frase */
const pelaVoz = (frase) => `<p class="pela-voz">${icone("mic")}Pela voz: “${esc(frase)}”</p>`;

const ESTADOS_POST = { criando: "Criando", rascunho: "Para revisar", publicando: "Publicando", publicado: "Publicado", erro: "Erro" };
/** @type {any} */
let postAberto = null;

/** @param {any} p */
const previa = (p) => `<div class="previa-post">
  <div class="slides-post">${(p.imagens || []).map((/** @type {string} */ src, /** @type {number} */ i) => `<img src="${src}" alt="Slide ${i + 1} de ${p.imagens.length}">`).join("")}</div>
  <pre class="legenda-post">${esc(p.legenda)}</pre>
  ${p.estado === "rascunho" ? `<div class="campos"><label>Ajuste<input id="mk-post-ajuste" placeholder="Ex.: deixe o slide 2 mais curto" autocomplete="off"></label></div>
  <div class="linha">${botao("Publicar no Instagram", "mk-post-publicar", `data-id="${esc(p.id)}"`, "principal")}${botao("Refazer", "mk-post-refazer", `data-id="${esc(p.id)}"`)}${botao("Descartar", "mk-post-descartar", `data-id="${esc(p.id)}"`, "discreta")}</div>` : ""}
  <p class="resultado" id="mk-resultado-previa"></p></div>`;

/** @param {any} r */
const cartaoCarrosseis = (r) => {
  const aviso = !r.marca.instagram ? "Conecte o Instagram em Canais para publicar."
    : !r.marca.publicavel ? "Publicar exige o acesso de qualquer lugar com endereço fixo." : "";
  return cartao(`Carrosséis <span class="etiqueta ${r.marca.instagram ? "bom" : ""}">${r.marca.instagram ? "Conectado" : "Não conectado"}</span>`,
    `${sub("O Zé cria o carrossel e a legenda com a sua marca. Você vê a prévia e aprova; nada é publicado sozinho.")}
    ${aviso ? `<p class="nota">${aviso}</p>` : ""}
    <div class="campos">
      <label>Tema do carrossel<input id="mk-post-tema" placeholder="Ex.: atendimento fora do horário" autocomplete="off"></label>
    </div>
    ${pelaVoz("Zé, cria um post sobre atendimento fora do horário")}
    <div class="linha">${botao("Criar post", "mk-post-criar", "", "principal")}</div>
    <p class="resultado" id="mk-resultado-post"></p>
    ${r.posts.length ? `<div class="itens">${r.posts.map((/** @type {any} */ p) => item(esc(p.tema || p.artigo), `${ESTADOS_POST[p.estado] || esc(p.estado)}${p.erro ? ` · ${esc(p.erro)}` : ""}`,
      p.estado === "criando" ? "" : p.permalink ? `<a class="acao discreta" href="${esc(p.permalink)}" target="_blank" rel="noopener">Ver no Instagram</a>`
        : botao(postAberto?.id === p.id ? "Fechar" : "Ver", "mk-post-ver", `data-id="${esc(p.id)}"`, "discreta"))).join("")}</div>` : ""}
    ${postAberto ? previa(postAberto) : ""}`);
};

const ABAS = [["carrosseis", "Carrosséis"], ["direct", "Comentários e Direct"], ["ajustes", "Ajustes"]];
const LEMBRAR = "ze.marketing-aba";
let aba = "carrosseis";
try { aba = localStorage.getItem(LEMBRAR) || aba; } catch { /* sem armazenamento */ }
if (!ABAS.some(([id]) => id === aba)) aba = "carrosseis";

const abas = () => `<div class="abas" role="tablist" aria-label="Marketing">${ABAS.map(([id, nome]) =>
  `<button type="button" role="tab" class="aba" id="mk-tab-${id}" data-acao="mk-aba" data-aba="${id}" aria-selected="${id === aba}" aria-controls="mk-aba-${id}">${nome}</button>`).join("")}</div>`;
/** @param {string} id @param {string} corpo */
const painel = (id, corpo) => `<div class="painel-aba" role="tabpanel" id="mk-aba-${id}" aria-labelledby="mk-tab-${id}"${id === aba ? "" : " hidden"}>${corpo}</div>`;

PAGINAS.marketing = async () => {
  try { aba = localStorage.getItem(LEMBRAR) || aba; } catch { /* fica a de agora */ }
  if (!ABAS.some(([id]) => id === aba)) aba = "carrosseis";
  const [r, fotos] = await Promise.all([api("marketing"), api("marketing/fotos", {}).catch(() => [])]);
  return `${cabeca("Marketing")}${sub("Carrosséis, comentários e Direct do Instagram, com o seu sim antes de publicar.")}${abas()}
    ${painel("carrosseis", cartaoCarrosseis(r))}
    ${painel("direct", cartaoComentarios(r))}
    ${painel("ajustes", abaAjustes(r, fotos))}`;
};

Object.assign(ACOES, {
  "mk-aba": (/** @type {HTMLButtonElement} */ b) => {
    aba = b.dataset.aba || "carrosseis";
    try { localStorage.setItem(LEMBRAR, aba); } catch { /* vale só agora */ }
    for (const t of document.querySelectorAll(".abas [role=tab]")) t.setAttribute("aria-selected", String(/** @type {HTMLElement} */ (t).dataset.aba === aba));
    for (const x of document.querySelectorAll(".painel-aba")) /** @type {HTMLElement} */ (x).hidden = x.id !== `mk-aba-${aba}`;
    if (!b.closest(".abas")) $("conteudo").scrollTo({ top: 0, behavior: "smooth" });
    document.querySelector(`#mk-tab-${aba}`)?.scrollIntoView({ inline: "nearest", block: "nearest" });
  },
  "mk-post-criar": async (/** @type {HTMLButtonElement} */ b) => {
    const dados = { tema: /** @type {HTMLInputElement} */ ($("mk-post-tema")).value };
    try { const r = await ocupado(b, () => api("marketing/post/criar", dados)); await abrir(); mostrar("mk-resultado-post", true, r.aviso); } catch (erro) { mostrar("mk-resultado-post", false, erro.message); }
  },
  "mk-post-ver": async (/** @type {HTMLButtonElement} */ b) => {
    if (postAberto?.id === b.dataset.id) { postAberto = null; await abrir(); return; }
    try { postAberto = await ocupado(b, () => api("marketing/post", { id: b.dataset.id })); await abrir(); } catch (erro) { mostrar("mk-resultado-post", false, erro.message); }
  },
  "mk-post-publicar": async (/** @type {HTMLButtonElement} */ b) => {
    if (b.dataset.confirmar !== "1") { b.dataset.confirmar = "1"; b.textContent = "Confirmar publicação"; return; }
    try { const r = await ocupado(b, () => api("marketing/post/publicar", { id: b.dataset.id })); postAberto = null; await abrir(); mostrar("mk-resultado-post", true, r.aviso); } catch (erro) { mostrar("mk-resultado-previa", false, erro.message); }
  },
  "mk-post-refazer": async (/** @type {HTMLButtonElement} */ b) => {
    const instrucao = /** @type {HTMLInputElement} */ ($("mk-post-ajuste")).value;
    try { const r = await ocupado(b, () => api("marketing/post/refazer", { id: b.dataset.id, instrucao })); postAberto = null; await abrir(); mostrar("mk-resultado-post", true, r.aviso); } catch (erro) { mostrar("mk-resultado-previa", false, erro.message); }
  },
  "mk-post-descartar": async (/** @type {HTMLButtonElement} */ b) => {
    try { await ocupado(b, () => api("marketing/post/descartar", { id: b.dataset.id })); postAberto = null; await abrir(); } catch (erro) { mostrar("mk-resultado-previa", false, erro.message); }
  },
});
