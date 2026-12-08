import { MUDAR, recarregar } from "../modulos/acoes.js";
import { compartilhado } from "../modulos/estado.js";
import { PAGINAS, api, cabeca, cartao, esc, item, liga, sub, toast } from "../painel.js";

/** @type {Record<string, string>} */
const MODOS = { auto: "Automático", pc: "PC", servidor: "Servidor" };
/** @type {Record<string, string>} */
const MODULO_DA_SECAO = {
  imersao: "imersao", atendimento: "atendimento", empresas: "empresas",
  marketing: "marketing", prospeccao: "prospeccao", projetos3d: "projetos3d",
  dispositivos: "dispositivos",
};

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

PAGINAS.modulos = async () => {
  const d = await api("modulos");
  if (d.ativos) aplicarModulos(d.ativos);
  const ambiente = d.servidor ? "Servidor" : "Computador";
  const modo = MODOS[d.modo] || d.modo;
  /** @param {{id: string, nome: string, descricao: string, ativo: boolean, so_pc: boolean}} m */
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
  const itens = /** @type {{id: string, nome: string, descricao: string, ativo: boolean, so_pc: boolean}[]} */ (d.itens);
  const principais = d.servidor ? itens.filter((m) => !m.so_pc || m.ativo) : itens;
  const soPc = d.servidor ? itens.filter((m) => m.so_pc && !m.ativo) : [];
  const blocoPc = soPc.length
    ? `<details class="cartao"><summary style="cursor:pointer;font-weight:600">Somente no computador local (${soPc.length})</summary>${soPc.map(linha).join("")}</details>`
    : "";
  return `${cabeca("Módulos")}${sub("Recursos opcionais fora do núcleo.")}
    ${cartao("Ambiente", item(ambiente, `Modo de execução: ${esc(modo)}.`))}
    ${cartao("Recursos opcionais", principais.map(linha).join(""))}${blocoPc}`;
};

Object.assign(MUDAR, {
  /** @param {HTMLInputElement} el */
  "modulo-alterar": async (el) => {
    const r = await api("modulos/alterar", { modulo: el.dataset.modulo || "", ativo: el.checked });
    if (r.ativos) aplicarModulos(r.ativos);
    toast(r.aviso || "Módulo atualizado.");
    await recarregar();
  },
});
