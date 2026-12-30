import { ACOES, MUDAR, recarregar } from "../modulos/acoes.js";
import { compartilhado } from "../modulos/estado.js";
import { PAGINAS, api, cabeca, cartao, esc, item, liga, ocupado, sub, toast } from "../painel.js";

/** @type {Record<string, string>} */
const MODOS = { auto: "Automático", pc: "PC", servidor: "Servidor" };
/** @type {Record<string, string>} */
const MODULO_DA_SECAO = {
  imersao: "imersao", atendimento: "atendimento", empresas: "empresas",
  marketing: "marketing", prospeccao: "prospeccao", projetos3d: "projetos3d",
  dispositivos: "dispositivos",
};

/** @typedef {{id: string, nome: string, descricao: string, ativo: boolean, so_pc: boolean}} ItemModulo */
/** @typedef {{id: string, nome: string, descricao: string, modulos: string[], ativo: boolean}} PerfilModulo */

/** Mostra no menu apenas o núcleo e os módulos opcionais ativos, escondendo áreas vazias.
 * @param {Record<string, boolean>} ativos */
export function aplicarModulos(ativos) {
  compartilhado.modulos = ativos;
  const nav = document.querySelector(".lateral > nav");
  if (!nav) return;
  for (const a of /** @type {NodeListOf<HTMLElement>} */ (nav.querySelectorAll("a[data-secao]"))) {
    const mod = MODULO_DA_SECAO[a.dataset.secao || ""];
    if (mod) a.hidden = !ativos[mod];
  }
  for (const titulo of /** @type {NodeListOf<HTMLElement>} */ (nav.querySelectorAll(".area-menu"))) {
    let visivel = false;
    for (let el = titulo.nextElementSibling; el && !el.classList.contains("area-menu"); el = el.nextElementSibling) {
      if (el.matches("a[data-secao]") && !/** @type {HTMLElement} */ (el).hidden) { visivel = true; break; }
    }
    titulo.hidden = !visivel;
  }
}

/** Cartão reutilizável com os 4 perfis prontos de módulos (usado em Módulos e Configuração inicial).
 * @param {{ perfis?: PerfilModulo[], perfil_atual?: string, itens?: ItemModulo[] }} d
 * @param {{ titulo?: string, descricao?: string }} [opcoes] */
export function cartaoPerfisModulos(d, opcoes = {}) {
  const perfis = d?.perfis || [];
  if (!perfis.length) return "";
  /** @type {Record<string, string>} */
  const nomes = Object.fromEntries((d?.itens || []).map((m) => [m.id, m.nome]));
  const personalizado = !d?.perfil_atual;
  const titulo = opcoes.titulo || "Perfis rápidos";
  /** @param {string[]} mods */
  const resumo = (mods) => (mods.length ? mods.map((id) => nomes[id] || id).join(" · ") : "Só o núcleo");
  const botoes = perfis.map((p) => `<button type="button" class="perfil-modulo${p.ativo ? " ativo" : ""}" data-acao="modulo-perfil" data-perfil="${esc(p.id)}" aria-pressed="${p.ativo ? "true" : "false"}">
    <span class="perfil-modulo-topo"><strong>${esc(p.nome)}</strong><span class="etiqueta${p.ativo ? " bom" : ""}">${p.ativo ? "Ativo" : "Aplicar"}</span></span>
    <small>${esc(p.descricao)}</small>
    <span class="perfil-modulo-mods">${esc(resumo(p.modulos))}</span>
  </button>`).join("");
  const cab = `<div class="perfis-cabeca"><h2>${esc(titulo)}</h2>${personalizado ? '<span class="etiqueta" data-perfil-personalizado>Personalizado</span>' : ""}</div>`;
  const intro = opcoes.descricao ? `<p class="sub">${esc(opcoes.descricao)}</p>` : "";
  return `<section class="cartao" data-perfis-modulos>${cab}${intro}<div class="perfis-modulos">${botoes}</div></section>`;
}

PAGINAS.modulos = async () => {
  const d = await api("modulos");
  if (d.ativos) aplicarModulos(d.ativos);
  const ambiente = d.servidor ? "Servidor" : "Computador";
  const modo = MODOS[d.modo] || d.modo;
  /** @param {ItemModulo} m */
  const linha = (m) => {
    const detalhe = m.so_pc && d.servidor ? `${m.descricao} Requer computador local.` : m.descricao;
    const estado = `<span class="sinal">${m.ativo ? "Ativo" : m.so_pc && d.servidor ? "Somente no PC" : "Desativado"}</span>`;
    return item(
      esc(m.nome),
      esc(detalhe),
      `${estado}${liga(m.ativo, "modulo-alterar", `data-modulo="${esc(m.id)}"`, `Alternar ${m.nome}`)}`,
      !m.ativo,
    );
  };
  const itens = /** @type {ItemModulo[]} */ (d.itens);
  const principais = d.servidor ? itens.filter((m) => !m.so_pc || m.ativo) : itens;
  const soPc = d.servidor ? itens.filter((m) => m.so_pc && !m.ativo) : [];
  const blocoPc = soPc.length
    ? `<details class="cartao"><summary style="cursor:pointer;font-weight:600">Somente no computador local (${soPc.length})</summary>${soPc.map(linha).join("")}</details>`
    : "";
  return `${cabeca("Módulos")}${sub("Recursos opcionais fora do núcleo.")}
    ${cartaoPerfisModulos(d, { descricao: "Aplique um conjunto pronto em um clique ou ajuste cada módulo abaixo." })}
    ${cartao("Recursos opcionais", principais.map(linha).join(""))}${blocoPc}
    ${cartao("Ambiente", item(ambiente, `Modo de execução: ${esc(modo)}.`))}`;
};

Object.assign(ACOES, {
  /** @param {HTMLButtonElement} b */
  "modulo-perfil": async (b) => {
    const perfil = b.dataset.perfil || "";
    const r = await ocupado(b, () => api("modulos/perfil", { perfil }));
    if (r.ativos) aplicarModulos(r.ativos);
    toast(r.aviso || "Perfil aplicado.");
    if (location.hash === "#modulos") {
      await recarregar();
      return;
    }
    const secao = b.closest("[data-perfis-modulos]");
    if (secao && r.perfis) {
      secao.outerHTML = cartaoPerfisModulos(r, {
        titulo: secao.querySelector("h2")?.textContent || "Perfis rápidos",
        descricao: secao.querySelector(".sub")?.textContent || "",
      });
    }
  },
});

Object.assign(MUDAR, {
  /** @param {HTMLInputElement} el */
  "modulo-alterar": async (el) => {
    const r = await api("modulos/alterar", { modulo: el.dataset.modulo || "", ativo: el.checked });
    if (r.ativos) aplicarModulos(r.ativos);
    toast(r.aviso || "Módulo atualizado.");
    await recarregar();
  },
});

if (!document.getElementById("estilo-perfis-modulos")) {
  document.head.appendChild(Object.assign(document.createElement("style"), {
    id: "estilo-perfis-modulos",
    textContent: `
.perfis-cabeca { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.perfis-cabeca h2 { margin: 0; }
.perfis-modulos { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; }
.perfil-modulo { display: grid; gap: 6px; align-content: start; text-align: left; padding: 13px 14px; border-radius: 10px;
  border: 1px solid var(--borda-forte); background: rgb(255 255 255 / .02); color: var(--texto); cursor: pointer;
  font: inherit; transition: border-color .15s, background .15s, transform .12s; }
.perfil-modulo:hover { background: var(--realce); border-color: color-mix(in srgb, var(--acento) 40%, var(--borda-forte)); }
.perfil-modulo:active { transform: scale(.99); }
.perfil-modulo.ativo { border-color: color-mix(in srgb, var(--acento) 55%, transparent); background: var(--acento-suave); }
.perfil-modulo-topo { display: flex; align-items: start; justify-content: space-between; gap: 8px; }
.perfil-modulo-topo strong { font-size: 14px; font-weight: 600; }
.perfil-modulo small { color: var(--suave); font-size: 12.5px; line-height: 1.4; }
.perfil-modulo-mods { font-size: 11.5px; color: var(--apagado); }
`,
  }));
}
