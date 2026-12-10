import { ACOES } from "./acoes.js";
import { compartilhado, carregadas } from "./estado.js";
import { logoMarca } from "./logos.js";
import { $, api, botao, esc, estadoSessao, ocupado, toast, vazio } from "../painel.js";

// Grade de sessões paralelas ("Time de sessões"): visão lado a lado das sessões em andamento,
// com aprovação rápida de permissões e abertura direta no terminal. Carregado com Sessões.

const matiz = (t) => [...t].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 360, 7);
const inicial = (n) => esc((n.trim()[0] || "?").toUpperCase());
const ha = (iso) => {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  return s < 60 ? "agora" : s < 3600 ? Math.floor(s / 60) + " min" : s < 86400 ? Math.floor(s / 3600) + " h" : Math.floor(s / 86400) + " d";
};

const avatar = (s) => {
  const logo = logoMarca(s.motor, 20);
  const cls = `avatar${logo ? " avatar-marca" : ""}${s.estado === "trabalhando" ? " trabalhando" : ""}`;
  return logo
    ? `<span class="${cls}" data-motor="${esc(s.motor || "")}" title="${esc(s.agente || s.motor || "")}">${logo}</span>`
    : `<span class="${cls}" data-matiz="${matiz(s.nome)}">${inicial(s.nome)}</span>`;
};

const pintar = (raiz) => /** @type {NodeListOf<HTMLElement>} */ (raiz.querySelectorAll(".avatar[data-matiz]")).forEach((a) => a.style.setProperty("--matiz", a.dataset.matiz));

let gradeAtiva = false;
/** @type {string | null} */
let sessaoAntesDaGrade = null;
/** @type {any[]} */
let ultimasSessoes = [];
let versaoGrade = "";

/** @param {boolean} ativa */
export function marcarGrade(ativa) {
  gradeAtiva = ativa;
  if (!ativa) versaoGrade = "";
  const btn = $("btn-grade-sessoes");
  if (btn) btn.setAttribute("aria-pressed", String(ativa));
}

const prioridade = (s) => (s.permissoes?.length ? 2 : s.estado === "trabalhando" ? 1 : 0);

const cardSessao = (s) => {
  const trabalhando = s.estado === "trabalhando";
  const pend = s.permissoes?.[0];
  const clsEstado = pend || s.limite ? "alerta" : trabalhando ? "bom" : "";
  const textoEstado = pend ? "aguardando aprovação" : estadoSessao(s);
  const meta = [
    s.agente ? `${s.agente}${s.conta ? ` · ${s.conta}` : ""}` : "",
    s.modelo || "",
    s.branch ? "cópia isolada" : "",
    s.protegida ? "protegida" : "",
  ].filter(Boolean);
  let corpo = `<p class="card-resumo">${esc(s.interrompida ? `Interrompida: ${s.interrompida}` : s.resumo || "Pronta para receber comandos.")}</p>`;
  if (pend && pend.tipo === "pergunta") {
    const q = pend.perguntas?.find((x) => !(x.pergunta in (pend.respostas || {})));
    corpo = `<div class="card-permissao"><strong>A sessão pergunta</strong><span>${esc(q?.pergunta || "Responda no terminal.")}</span></div>`;
  } else if (pend) {
    corpo = `<div class="card-permissao"><strong>Quer ${esc(pend.frase)}</strong><span class="mono">${esc(pend.detalhe || "")}</span>
      <div class="botoes">${botao("Aprovar", "grade-permissao", `data-id="${esc(s.id)}" data-pedido="${esc(pend.id)}" data-aprovar="true"`, "principal")}${botao("Negar", "grade-permissao", `data-id="${esc(s.id)}" data-pedido="${esc(pend.id)}" data-aprovar="false"`, "discreta")}</div></div>`;
  }
  return `<article class="card-sessao${trabalhando ? " trabalhando" : ""}${pend || s.limite ? " alerta" : ""}">
    <header class="card-topo">${avatar(s)}<div class="card-titulo"><strong title="${esc(s.nome)}">${esc(s.nome)}</strong><small class="mono" title="${esc(s.pasta)}">${esc(s.pasta)}</small></div>
      <div class="card-estado"><span class="etiqueta ${clsEstado}">${esc(textoEstado)}</span><time>${ha(s.atualizada)}</time></div></header>
    ${meta.length ? `<div class="card-meta">${meta.map((m) => `<span class="pilula">${esc(m)}</span>`).join("")}</div>` : ""}
    ${corpo}
    <footer class="card-rodape">${botao(pend?.tipo === "pergunta" ? "Responder" : "Abrir terminal", "sessao-abrir", `data-id="${esc(s.id)}"`, pend ? "principal" : "discreta")}</footer>
  </article>`;
};

/** @param {any[]} sessoes @param {boolean} [forcar] */
export function atualizarGrade(sessoes, forcar = false) {
  ultimasSessoes = sessoes;
  const lado = $("lado-sessao");
  if (!gradeAtiva || !lado) return;
  const ordenadas = [...sessoes].sort((a, b) =>
    prioridade(b) - prioridade(a) || new Date(b.atualizada).getTime() - new Date(a.atualizada).getTime(),
  );
  const assinatura = JSON.stringify(ordenadas.map((s) => [
    s.id, s.nome, s.motor, s.conta, s.modelo, s.estado, s.limite, s.resumo, s.interrompida,
    (s.permissoes || []).map((p) => [p.id, Object.keys(p.respostas || {}).length]),
  ]));
  if (!forcar && assinatura === versaoGrade && $("grade-sessoes")) return;
  versaoGrade = assinatura;
  const trabalhando = ordenadas.filter((s) => s.estado === "trabalhando").length;
  const aprovacoes = ordenadas.filter((s) => s.permissoes?.length).length;
  const partes = [
    ordenadas.length === 1 ? "1 sessão" : `${ordenadas.length} sessões`,
    trabalhando ? `${trabalhando} trabalhando` : "",
    aprovacoes ? `${aprovacoes} ${aprovacoes === 1 ? "aguardando aprovação" : "aguardando aprovações"}` : "",
  ].filter(Boolean);
  lado.innerHTML = `<section class="grade-wrap" id="grade-sessoes">
    <header class="grade-topo"><div><h2>Time de sessões</h2><p class="nota">${esc(partes.join(" · "))}</p></div>
      <div class="botoes">${botao("Nova sessão", "sessao-nova", "", "principal")}</div></header>
    ${ordenadas.length ? `<div class="grade-sessoes">${ordenadas.map(cardSessao).join("")}</div>` : vazio("Nenhuma sessão ainda. Crie uma para trabalhar em paralelo.")}
  </section>`;
  pintar(lado);
}

export async function mostrarGrade() {
  if (gradeAtiva && sessaoAntesDaGrade && document.querySelector(`.item-sessao[data-id="${sessaoAntesDaGrade}"]`)) {
    const voltar = sessaoAntesDaGrade;
    sessaoAntesDaGrade = null;
    await carregadas.abrirSessao(voltar);
    return;
  }
  sessaoAntesDaGrade = compartilhado.sessaoAberta;
  compartilhado.sessaoAberta = null;
  compartilhado.sessaoAtual = null;
  /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll(".item-sessao")).forEach((b) => b.setAttribute("aria-current", "false"));
  marcarGrade(true);
  carregadas.mostrarLado(true);
  versaoGrade = "";
  const sessoes = ultimasSessoes.length ? ultimasSessoes : await api("sessoes");
  atualizarGrade(sessoes, true);
}

Object.assign(ACOES, {
  "sessoes-grade": () => mostrarGrade(),
  "grade-permissao": async (b) => {
    const id = b.dataset.id;
    const pedido = b.dataset.pedido;
    const aprovar = b.dataset.aprovar === "true";
    try {
      const r = await ocupado(b, () => api("sessao/permissao", { id, pedido, aprovar }));
      toast(r.aviso);
    } catch (erro) {
      toast(erro.message);
    }
    await carregadas.listaSessoes();
  },
});

Object.assign(carregadas, { mostrarGrade });
