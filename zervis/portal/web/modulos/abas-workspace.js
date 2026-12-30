import { esc } from "../painel.js";

/** @type {[string, string][]} */
export const ABAS_INTEGRACOES = [
  ["conectores", "Conectores MCP"],
  ["apps", "Apps Composio"],
  ["skills", "Skills e Navegador"],
];

/** @type {[string, string][]} */
export const ABAS_MEMORIA = [
  ["memoria", "Memória"],
  ["pesquisas", "Pesquisas"],
];

/** Barra de abas entre páginas irmãs de um mesmo workspace (Integrações, Memória).
 * @param {string} rotulo
 * @param {[string, string][]} abas
 * @param {string} ativa */
export function abasWorkspace(rotulo, abas, ativa) {
  return `<nav class="abas abas-workspace" aria-label="${esc(rotulo)}">${abas
    .map(([secao, nome]) => `<a class="aba" href="#${secao}"${secao === ativa ? ' aria-current="page"' : ""}>${esc(nome)}</a>`)
    .join("")}</nav>`;
}

if (!document.getElementById("estilo-abas-workspace")) {
  document.head.appendChild(Object.assign(document.createElement("style"), {
    id: "estilo-abas-workspace",
    textContent: `
.abas-workspace { margin: -2px 0 4px; }
.abas-workspace a.aba { text-decoration: none !important; color: var(--suave); }
.abas-workspace a.aba:hover, .abas-workspace a.aba[aria-current="page"] { color: var(--texto); }
.abas-workspace a.aba[aria-current="page"]::after { transform: scaleX(1); }
`,
  }));
}
