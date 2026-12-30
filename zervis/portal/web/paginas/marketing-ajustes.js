import { ACOES } from "../modulos/acoes.js";
import { abrir } from "../modulos/navegacao.js";
import { TOKEN, $, api, botao, cartao, esc, mostrar, ocupado, sub, xis } from "../painel.js";
import { ajustesInstagram, chaveAvisos } from "./marketing-direct.js";

// A aba Ajustes do Marketing: Instagram (comentários/direct), Marca (nome, @, cores e fotos) e chaves.

const CORES = [["fundo", "Fundo"], ["texto", "Texto"], ["destaque", "Destaque"], ["destaque2", "Destaque 2"]];
/** @param {any} m */
const cartaoMarca = (m) => cartao("Marca",
  `${sub("Nome, @ do Instagram e cores usadas nos carrosséis.")}
  <div class="campos">
    <label>Nome da marca<input id="mk-marca-nome" value="${esc(m.nome || "")}" placeholder="Ex.: Minha Empresa" autocomplete="off"></label>
    <label>@ do Instagram<input id="mk-marca-arroba" class="mono" value="${esc(m.arroba || "")}" placeholder="minhaempresa" autocomplete="off" spellcheck="false"></label>
  </div>
  <div class="campos cores-marca">${CORES.map(([chave, nome]) => `<label>${nome}<input type="color" data-cor="${chave}" value="${esc(m.atual[chave])}"></label>`).join("")}</div>
  <div class="linha">${botao("Salvar", "mk-paleta-salvar", "", "principal")}</div>
  <p class="resultado" id="mk-resultado-marca"></p>`);

/** @param {any[]} fotos */
const cartaoFotos = (fotos) => cartao(`Fotos da marca <span class="etiqueta">${fotos.length} ${fotos.length === 1 ? "foto" : "fotos"}</span>`,
  `${sub("Fotos suas e do seu trabalho. O nome do arquivo descreve a foto: é por ele que o Zé escolhe a capa do post.")}
  ${fotos.length ? `<div class="fotos-marca">${fotos.map((f) => `<figure><img src="${f.miniatura}" alt="${esc(f.nome)}"><figcaption>${esc(f.nome)}</figcaption>${xis("mk-foto-remover", `data-nome="${esc(f.nome)}"`, "Remover")}</figure>`).join("")}</div>` : ""}
  <input type="file" id="mk-fotos" accept="image/*" multiple hidden>
  <div class="linha">${botao("Enviar fotos", "mk-fotos-escolher", "", fotos.length ? "discreta" : "principal")}</div>
  <p class="resultado" id="mk-resultado-fotos"></p>`);

/** @param {File} arquivo */
async function subirFoto(arquivo) {
  const r = await fetch(`/api/marketing/foto?nome=${encodeURIComponent(arquivo.name)}`,
    { method: "POST", headers: { "X-Ze-Token": TOKEN, "Content-Type": "application/octet-stream" }, body: arquivo });
  const dados = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`${arquivo.name}: ${dados.erro || "falha"}`);
}

const SECOES = [["instagram", "Instagram"], ["marca", "Marca"], ["chaves", "Chaves e contas"]];

/** A aba Ajustes inteira. @param {any} r a leitura "marketing" @param {any[]} fotos */
export function abaAjustes(r, fotos) {
  return `<div class="linha indice" role="group" aria-label="Assuntos">${SECOES.map(([id, nome]) => botao(nome, "mk-ir", `data-alvo="mk-ajuste-${id}"`, "discreta")).join("")}</div>
    <div id="mk-ajuste-instagram">${ajustesInstagram(r)}</div>
    <div id="mk-ajuste-marca" class="grupo-ajuste">${cartaoMarca(r.marca)}${cartaoFotos(fotos)}</div>
    <div id="mk-ajuste-chaves">${cartao("Chaves e contas", `${sub("As chaves de outros serviços que o Marketing usa.")}${chaveAvisos(r)}`)}</div>`;
}

Object.assign(ACOES, {
  "mk-ir": (/** @type {HTMLButtonElement} */ b) => $(b.dataset.alvo || "")?.scrollIntoView({ behavior: "smooth", block: "start" }),
  "mk-paleta-salvar": async (/** @type {HTMLButtonElement} */ b) => {
    /** @type {Record<string, string>} */ const cores = {};
    document.querySelectorAll(".cores-marca input").forEach((x) => { const c = /** @type {HTMLInputElement} */ (x); cores[c.dataset.cor || ""] = c.value; });
    const nome = /** @type {HTMLInputElement} */ ($("mk-marca-nome")).value;
    const arroba = /** @type {HTMLInputElement} */ ($("mk-marca-arroba")).value;
    try { await ocupado(b, () => api("marketing/paleta", { cores, nome, arroba })); await abrir(); } catch (erro) { mostrar("mk-resultado-marca", false, erro.message); }
  },
  "mk-fotos-escolher": () => {
    const campo = /** @type {HTMLInputElement} */ ($("mk-fotos"));
    campo.onchange = async () => {
      const lista = Array.from(campo.files || []);
      for (const arquivo of lista) {
        if (arquivo.size > 20 * 1024 * 1024) { mostrar("mk-resultado-fotos", false, `${arquivo.name}: maior que 20 MB.`); continue; }
        try { await subirFoto(arquivo); } catch (erro) { mostrar("mk-resultado-fotos", false, erro.message); return; }
      }
      await abrir();
    };
    campo.click();
  },
  "mk-foto-remover": async (/** @type {HTMLButtonElement} */ b) => {
    try { await api("marketing/foto/remover", { nome: b.dataset.nome }); await abrir(); } catch (erro) { mostrar("mk-resultado-fotos", false, erro.message); }
  },
});
