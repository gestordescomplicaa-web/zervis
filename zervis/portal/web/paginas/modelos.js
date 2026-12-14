import { ACOES } from "../modulos/acoes.js";
import { icone } from "../modulos/casca.js";
import { compartilhado } from "../modulos/estado.js";
import { GRUPOS_RAPIDAS, GRUPOS_SESSOES, agruparProvedores, logoMarca } from "../modulos/logos.js";
import { campoModelo, completo, notaDoQuando, prepararAcesso } from "../modulos/modelos.js";
import { guardarRoteamento, renderExtrasApi, renderFilaSwitch, renderQuemFazOQue } from "../modulos/roteamento.js";
import { $, NOME_MOTOR, PAGINAS, api, botao, cabeca, cartao, esc, liga, sub } from "../painel.js";

const LEMBRAR_ABA = "ze.modelos-aba";
const ABAS = [
  ["papeis", "Quem faz o quê", "brain"],
  ["fila", "Switch Auto (Fila)", "route"],
  ["contas", "Contas, Chaves & APIs", "key-round"],
];
let abaAtiva = "papeis";

/** @param {string} ativa */
const barraAbas = (ativa) => `<div class="abas abas-modelos" role="tablist" aria-label="Central de Modelos">
  ${ABAS.map(([id, titulo, ic]) => `<button type="button" class="aba" role="tab" id="mod-tab-${id}" data-acao="modelos-aba" data-aba="${id}" aria-selected="${id === ativa}" aria-controls="mod-aba-${id}">${icone(ic)}<span>${esc(titulo)}</span></button>`).join("")}
</div>`;

/** @param {string} id @param {string} corpo @param {string} ativa */
const painelAba = (id, corpo, ativa) => `<div class="painel-aba" role="tabpanel" id="mod-aba-${id}" aria-labelledby="mod-tab-${id}" ${id === ativa ? "" : "hidden"}>${corpo}</div>`;

/** @param {{ mes?: string, custo_api_usd?: number, custo_usd?: number, teto_mensal_usd?: number, aviso_pct?: number, atingido?: boolean }} o */
function cartaoOrcamento(o) {
  const gasto = Number(o?.custo_api_usd || 0);
  const teto = Number(o?.teto_mensal_usd || 0);
  const pct = teto > 0 ? Math.min(100, Math.round(100 * gasto / teto)) : 0;
  const selo = o?.atingido
    ? '<span class="etiqueta erro">Teto atingido</span>'
    : teto > 0
      ? `<span class="etiqueta">${pct}% do teto</span>`
      : '<span class="etiqueta">Sem limite</span>';
  return `<section class="cartao" id="cartao-orcamento">
    <div class="cabeca"><h2>Orçamento mensal de API</h2>${selo}</div>
    ${sub("Vale apenas para chaves de API — contas de assinatura nunca são bloqueadas. Quando o teto é atingido, o Switch Auto pula APIs pagas automaticamente. Use 0 para deixar sem limite.")}
    <p class="nota">Mês ${esc(o?.mes || "atual")}: <strong>US$ ${gasto.toFixed(2)}</strong> em API (total estimado: US$ ${Number(o?.custo_usd || 0).toFixed(2)}).</p>
    <div class="linha">
      <label>Teto mensal (USD)<input id="orc-teto" type="number" min="0" max="100000" step="1" value="${teto || 0}"></label>
      ${botao("Salvar teto", "orcamento-salvar", "", "principal")}
      <span class="resultado" id="orc-resultado"></span>
    </div>
  </section>`;
}

/** @param {string} id */
function trocarAba(id) {
  abaAtiva = ABAS.some(([k]) => k === id) ? id : "papeis";
  try { localStorage.setItem(LEMBRAR_ABA, abaAtiva); } catch { /* segue na aba atual */ }
  for (const t of document.querySelectorAll(".abas-modelos [role=tab]")) {
    t.setAttribute("aria-selected", String(/** @type {HTMLElement} */ (t).dataset.aba === abaAtiva));
  }
  for (const p of document.querySelectorAll('#conteudo [role="tabpanel"]')) {
    /** @type {HTMLElement} */ (p).hidden = p.id !== `mod-aba-${abaAtiva}`;
  }
}

Object.assign(ACOES, {
  "modelos-aba": (/** @type {HTMLButtonElement} */ b) => {
    trocarAba(b.dataset.aba || "papeis");
  },
  "modelos-ir-cartao": (/** @type {HTMLButtonElement} */ b) => {
    trocarAba("contas");
    const alvo = b.dataset.alvo ? document.querySelector(`#conteudo ${b.dataset.alvo}`) : null;
    if (alvo instanceof HTMLElement) {
      alvo.scrollIntoView({ behavior: "smooth", block: "start" });
      alvo.classList.add("destacado");
      setTimeout(() => alvo.classList.remove("destacado"), 1600);
    }
  },
});

// Página modelos, carregada sob demanda.
PAGINAS.modelos = async function() {
  try {
    const salva = localStorage.getItem(LEMBRAR_ABA);
    if (salva && ABAS.some(([k]) => k === salva)) abaAtiva = salva;
  } catch { /* sem armazenamento */ }
  const [c, esc_, cfg, ct, orc, rot] = await Promise.all([
    api("cerebro"),
    api("escuta"),
    api("configuracao"),
    api("contas"),
    api("orcamento").catch(() => ({})),
    api("roteamento").catch(() => null),
  ]);
  compartilhado.contasTela = ct;
  compartilhado.modelo = { ...c.via, chaves: c.chaves, listas: c.listas };
  compartilhado.escuta = esc_;
  prepararAcesso(cfg);
  Object.assign(compartilhado.acessoTela, completo(c));
  compartilhado.agentes = c.agentes;
  guardarRoteamento(rot);
  const sessoes = c.sessoes.total;

  const abaContas = `<section class="cartao" id="cartao-acesso" data-contexto="cerebro"></section>
    ${cartao("", `<div class="cabeca"><h2>Respostas rápidas</h2>${liga(c.via.ligada, "via-ligada", "", "Ligada")}</div>
      ${sub("Parte do cérebro: conversa simples com um modelo leve. Pedidos com ação vão ao modelo principal.")}
      <div class="segmentos" role="group" aria-label="Quando">${[["live", "Só no Live"], ["sempre", "Sempre"]].map(([v, n]) => `<button type="button" data-acao="via-quando" data-quando="${v}" aria-pressed="${v === (c.via.quando || "live")}">${n}</button>`).join("")}</div>
      <p class="nota" id="nota-quando">${notaDoQuando(c.via.quando, c.ativa)}</p>
      ${agruparProvedores(c.motores, GRUPOS_RAPIDAS, (m) => `<button type="button" data-acao="motor" data-motor="${m.id}" data-modelo="${esc(m.modelo)}" aria-pressed="${m.id === c.via.motor}">${logoMarca(m.id)}${esc(NOME_MOTOR[m.id] || m.nome)}</button>`)}
      <div class="linha"><label id="campo-modelo">Modelo${campoModelo(c.via.motor, c.via.modelo)}</label>
        <label id="campo-endereco">Endereço<input id="endereco" class="mono" value="${esc(c.via.endereco)}" placeholder="http://127.0.0.1:20128/v1" autocomplete="off" spellcheck="false"></label></div>
      <div id="area-chave"></div>
      <div class="linha">${botao("Salvar", "modelo-salvar", "", "principal")}${botao("Testar", "modelo-testar")}<span class="resultado" id="resultado"></span></div>`)}
    <section class="cartao" id="cartao-contas"></section>
    ${cartaoOrcamento(orc)}
    ${cartao("", `<div class="cabeca"><h2>Sessões de código</h2><span class="etiqueta">${sessoes} ${sessoes === 1 ? "sessão" : "sessões"}</span><a class="externo" href="#sessoes">Abrir sessões</a></div>
      ${sub("Agentes que trabalham nos seus projetos e continuam de onde pararam.")}
      ${agruparProvedores([{ id: "", nome: "Automático" }, ...c.sessoes.agentes.filter((a) => a.disponivel)], GRUPOS_SESSOES, (a) => `<button type="button" data-acao="sessoes-agente" data-agente="${esc(a.id)}" aria-pressed="${a.id === (ct.sessoes || "")}">${logoMarca(a.id)}${esc(a.nome)}</button>`)}
      <p class="nota">Agente das sessões novas, também as abertas pela voz. Automático: segue a fila do Switch Auto (CLIs conectados).</p>`)}
    <section class="cartao" id="cartao-escuta"></section>
    <div class="m-stack" id="modelos-extras-contas">${renderExtrasApi(rot?.extras_api || [])}</div>`;

  return `${cabeca("Modelos")}${sub("Assinaturas, chaves de API, papéis e Switch Auto em um só lugar.")}${barraAbas(abaAtiva)}
    ${painelAba("papeis", `<div class="m-stack" id="modelos-painel-papeis">${renderQuemFazOQue(rot)}</div>`, abaAtiva)}
    ${painelAba("fila", `<div class="m-stack" id="modelos-painel-fila">${renderFilaSwitch(rot)}</div>`, abaAtiva)}
    ${painelAba("contas", abaContas, abaAtiva)}`;
};
