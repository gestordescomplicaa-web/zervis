import { ACOES } from "./acoes.js";
import { $, api, botao, esc, item, ocupado, sub, toast } from "../painel.js";
import { compartilhado, carregadas } from "./estado.js";
import "./apps-estilo.js";
import { logo } from "./apps-pecas.js";

// Os conectores (MCP) de cada projeto, escolhidos dentro da sessão: na criação e no topo da
// sessão aberta. Carregado com a página de sessões.

/** Os conectores (MCP) para ligar no projeto da sessão, com onde mais cada um já está. */
function listaConectores(lista, marca) {
  if (!lista.length) return `<div class="conectores-sessao"><p class="rotulo">Conectores MCP</p>${sub('Nenhum conector. Adicione em <a href="#conectores">Conectores</a>.')}</div>`;
  const detalhe = (k) => k.todos ? "Todos os projetos" : k.outros.length ? `Também em: ${esc(k.outros.join(", "))}` : "";
  return `<div class="conectores-sessao"><p class="rotulo">Conectores MCP</p><div class="itens">${lista.map((k) => item(
    `<span class="mono">${esc(k.nome)}</span> <span class="etiqueta">MCP</span>`, detalhe(k),
    `<label class="liga" title="Usar neste projeto"><input type="checkbox" data-${marca}="${esc(k.nome)}" ${k.marcado ? "checked" : ""} ${k.editavel ? "" : "disabled"} aria-label="Usar ${esc(k.nome)} neste projeto"><span></span></label>`)).join("")}</div></div>`;
}

const REGRA = { livre: "livre", pergunta: "pede aprovação", bloqueada: "bloqueada" };

/** Os apps do projeto (ADR 0149): só para ver; quem gerencia é a página Apps, no projeto. */
function appsDoProjeto(lista) {
  if (!lista?.length) return "";
  const linha = (a) => `<div class="ap-linha">${logo(a.app, "p")}<div class="ap-texto"><strong>${esc(a.nome)}</strong><small><b>${esc(a.conta)}</b> · Ler ${REGRA[a.ler] || a.ler} · Agir ${REGRA[a.agir] || a.agir}</small></div>
    <span class="ap-estado ${a.estado === "expirado" ? "expirado" : ""}">${a.estado === "expirado" ? "Expirado" : "Conectado"}</span></div>`;
  return `<div class="ap-sessao-apps"><p class="rotulo">Apps do projeto</p><div class="ap-lista">${lista.map(linha).join("")}</div>${sub('Conectados em <a href="#apps">Apps</a>, neste projeto.')}</div>`;
}

/** Na sessão nova, a pasta pode nem existir: a lista sai da página Conectores. */
export async function conectoresDaNovaSessao() {
  const { conectores } = await api("conectores").catch(() => ({ conectores: [] }));
  const lugar = document.getElementById("ns-campo-isolada");
  if (!lugar) return;
  lugar.insertAdjacentHTML("afterend", listaConectores(conectores.map((k) => {
    const todos = k.projetos.includes("*");
    return { nome: k.nome, tipo: k.tipo, marcado: todos, todos, editavel: k.origem === "painel" && !todos, outros: todos ? [] : k.projetos.map((p) => p.split("/").pop()) };
  }), "ns-conector"));
}

/** Os conectores marcados na lista (os travados contam: continuam como estão). */
export const conectoresMarcados = (marca) => [.../** @type {NodeListOf<HTMLInputElement>} */ (document.querySelectorAll(`[data-${marca}]:checked`))].map((c) => c.getAttribute(`data-${marca}`));

Object.assign(ACOES, {
  "sessao-conectores": async (b) => {
    // A caixa entra logo abaixo da faixa da cópia isolada, no topo da conversa.
    if (!document.getElementById("conectores-da-sessao")) $("copia-sessao").insertAdjacentHTML("afterend", '<section id="conectores-da-sessao" class="cartao" hidden></section>');
    const area = $("conectores-da-sessao");
    if (!area.hidden) { area.hidden = true; b.setAttribute("aria-expanded", "false"); return; }
    const { conectores = [], apps } = await ocupado(b, () => api("sessao/conectores", { id: compartilhado.sessaoAberta }));
    area.innerHTML = `${appsDoProjeto(apps)}${listaConectores(conectores, "conector-sessao")}
      ${conectores.length ? sub("Valem em todas as sessões deste projeto. Ao salvar, o agente reabre e a conversa continua.") : ""}
      <div class="linha">${conectores.length ? botao("Salvar", "sessao-conectores-salvar", "", "principal") : ""}${botao("Fechar", "sessao-conectores", "", "discreta")}</div>`;
    area.hidden = false; b.setAttribute("aria-expanded", "true");
  },
  "sessao-conectores-salvar": async (b) => {
    const id = compartilhado.sessaoAberta;
    const r = await ocupado(b, () => api("sessao/conectores/salvar", { id, nomes: conectoresMarcados("conector-sessao") }));
    toast(r.aviso); await carregadas.abrirSessao(id);
  },
});

// Para o núcleo do painel (as ações, a navegação), que chama este módulo depois que ele carrega.
Object.assign(carregadas, { conectoresMarcados });
