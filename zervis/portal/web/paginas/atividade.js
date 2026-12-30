import { ACOES, recarregar } from "../modulos/acoes.js";
import { $, PAGINAS, api, botao, cabeca, cartao, esc, sub, toast, vazio } from "../painel.js";

// A página Atividade (ADR 0025 e ADR 0164), carregada sob demanda pelo painel.

const TIPOS_ATIVIDADE = { execucao: "Execução", negada: "Negada", falha: "Falha", nao_entendi: "Não entendeu", correcao: "Correção", pedido: "Pedido" };
const FILTROS_ATIVIDADE = { tudo: null, execucoes: ["execucao", "negada"], problemas: ["falha", "nao_entendi", "correcao", "negada"], pedidos: ["pedido"] };
const STATUS_MISSAO = { ok: "Concluída", parcial: "Parcial", negada: "Com recusa", interrompida: "Interrompida", falha: "Falhou" };
const COBRANCA_ROTULO = { api: "API", assinatura: "assinatura", local: "local" };

let abaAtividade = "missoes", filtroAtividade = "problemas", filtroMissao = "todas", nivelRegistro = "avisos";

/** @param {number} t */
const horaEvento = (t) => new Date(t * 1000).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
/** @param {number | null | undefined} ms */
const fmtDuracao = (ms) => (ms == null ? "" : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1).replace(".", ",")} s`);
/** @param {number} n */
const fmtTokens = (n) => (!n ? "" : `${n < 1000 ? n : (n / 1000).toFixed(1).replace(".", ",") + " mil"} tokens`);
/** @param {number} usd @param {string} cobranca */
const fmtCusto = (usd, cobranca) => (usd > 0 ? `US$ ${usd.toFixed(usd < 0.01 ? 4 : 3).replace(".", ",")}` : COBRANCA_ROTULO[cobranca] || "");

/** @param {any} p */
const renderPasso = (p) => {
  const meta = [TIPOS_ATIVIDADE[p.tipo] || p.tipo, p.ferramenta, p.autorizacao, fmtDuracao(p.duracao_ms)].filter(Boolean).map(esc).join(" · ");
  const detalhe = p.erro || p.motivo || "";
  const extra = { entrada: p.entrada, resultado: p.resultado };
  const temExtra = Boolean(p.entrada || p.resultado);
  return `<li class="passo-missao" data-tipo="${esc(p.tipo)}">
    <span class="passo-ponto"></span>
    <div class="passo-corpo">
      <div class="passo-topo"><span class="passo-delta">+${esc(fmtDuracao(p.delta_ms) || "0 ms")}</span><strong>${esc(p.titulo || p.ferramenta || "Passo")}</strong></div>
      <small>${meta}</small>
      ${detalhe ? `<p class="passo-erro">${esc(detalhe)}</p>` : ""}
      ${temExtra ? `<details class="passo-detalhe"><summary>Detalhes</summary><pre>${esc(JSON.stringify(extra, null, 2))}</pre></details>` : ""}
    </div>
  </li>`;
};

/** @param {any} m */
const renderMissao = (m) => {
  const nPassos = Array.isArray(m.passos) ? m.passos.length : 0;
  const passosTxt = nPassos ? `${nPassos} ${nPassos === 1 ? "passo" : "passos"}` : "resposta direta";
  const modelo = [m.provedor, m.modelo].filter(Boolean).join(" / ");
  const meta = [
    STATUS_MISSAO[m.status] || m.status,
    m.origem,
    fmtDuracao(m.duracao_ms),
    passosTxt,
    modelo,
    fmtTokens(m.consumo),
    fmtCusto(m.custo_usd || 0, m.cobranca || ""),
  ].filter(Boolean).map(esc).join(" · ");
  const acoes = m.pode_repetir
    ? `<div class="missao-acoes">${botao("Repetir missão", "missao-repetir", `data-pedido="${esc(m.pedido)}"`)}</div>`
    : "";
  const timeline = nPassos
    ? `<ol class="linha-missao">${m.passos.map(renderPasso).join("")}</ol>`
    : `<p class="nota">Sem chamadas de ferramenta registradas nesta missão.</p>`;
  const resposta = m.resposta ? `<div class="missao-resposta"><small>Resposta do Zé</small><p>${esc(m.resposta)}</p></div>` : "";
  return `<details class="evento missao" data-status="${esc(m.status)}">
    <summary>
      <time>${horaEvento(m.quando)}</time>
      <span class="marcador"></span>
      <span class="titulo-evento">${esc(m.pedido || "(sem título)")}</span>
      <small>${meta}</small>
      ${m.erro ? `<small class="missao-erro-resumo">${esc(m.erro)}</small>` : ""}
    </summary>
    <div class="missao-conteudo">${timeline}${resposta}${acoes}</div>
  </details>`;
};

PAGINAS.atividade = async () => {
  const abas = `<div class="segmentos" role="group" aria-label="Atividade">${botao("Missões", "atividade-aba", `data-aba="missoes" aria-pressed="${abaAtividade === "missoes"}"`)}${botao("Execuções e sinais", "atividade-aba", `data-aba="sinais" aria-pressed="${abaAtividade === "sinais"}"`)}${botao("Registro técnico", "atividade-aba", `data-aba="registro" aria-pressed="${abaAtividade === "registro"}"`)}</div>`;
  const topo = `${cabeca("Atividade")}${sub("Linha do tempo das missões, ferramentas executadas, tempo, custo e falhas — tudo local.")}${abas}`;
  if (abaAtividade === "registro") {
    const r = await api("atividade/registro", { nivel: nivelRegistro });
    const niveis = [["erros", "Erros"], ["avisos", "Avisos"], ["tudo", "Tudo"]].map(([v, n]) => botao(n, "registro-nivel", `data-nivel="${v}" aria-pressed="${v === nivelRegistro}"`)).join("");
    return `${topo}${cartao("", `<div class="linha"><div class="segmentos">${niveis}</div><span class="espaco"></span>${botao("Copiar diagnóstico", "registro-copiar")}</div>
      ${r.aviso ? `<p class="aviso">${esc(r.aviso)}</p>` : `<pre class="registro" id="registro">${esc(r.linhas.join("\n")) || "Nada registrado."}</pre>`}`)}`;
  }
  if (abaAtividade === "missoes") {
    const { missoes = [], resumo = {} } = await api("atividade/missoes");
    const falhas = (resumo.falha || 0) + (resumo.parcial || 0) + (resumo.negada || 0) + (resumo.interrompida || 0);
    const filtradas = missoes.filter((m) =>
      filtroMissao === "todas" ? true : filtroMissao === "ok" ? m.status === "ok" : m.status !== "ok"
    );
    const resumoCards = [
      `<span class="contagem"><strong>${resumo.total || 0}</strong> Missões</span>`,
      `<span class="contagem" data-status="ok"><strong>${resumo.ok || 0}</strong> Concluídas</span>`,
      `<span class="contagem" data-status="falha"><strong>${falhas}</strong> Com falha/recusa</span>`,
      resumo.tokens_total ? `<span class="contagem"><strong>${esc(fmtTokens(resumo.tokens_total))}</strong></span>` : "",
      resumo.custo_usd_total > 0 ? `<span class="contagem"><strong>US$ ${Number(resumo.custo_usd_total).toFixed(3).replace(".", ",")}</strong> API</span>` : "",
    ].filter(Boolean).join("");
    const filtros = [["todas", "Todas"], ["problemas", "Com falha/recusa"], ["ok", "Concluídas"]].map(([v, n]) => botao(n, "missao-filtro", `data-filtro="${v}" aria-pressed="${v === filtroMissao}"`)).join("");
    return `${topo}<div class="contagens">${resumoCards}</div>
      <div class="segmentos">${filtros}</div>
      ${cartao("", filtradas.length ? filtradas.map(renderMissao).join("") : vazio(filtroMissao === "problemas" ? "Nenhuma missão com falha ou recusa." : "Nenhuma missão registrada. As execuções iniciadas no Início, sessões ou canais aparecerão aqui."))}`;
  }
  const { itens, resumo } = await api("atividade");
  const tipos = FILTROS_ATIVIDADE[filtroAtividade];
  const lista = itens.filter((i) => !tipos || tipos.includes(i.tipo));
  const contagem = Object.entries(TIPOS_ATIVIDADE).map(([t, n]) => `<span class="contagem" data-tipo="${t}"><strong>${resumo[t] || 0}</strong> ${n}</span>`).join("");
  const filtros = [["problemas", "Problemas"], ["execucoes", "Execuções"], ["pedidos", "Pedidos"], ["tudo", "Tudo"]].map(([v, n]) => botao(n, "atividade-filtro", `data-filtro="${v}" aria-pressed="${v === filtroAtividade}"`)).join("");
  const linha = (i) => {
    const custo = fmtTokens(i.consumo || 0);
    const meta = [TIPOS_ATIVIDADE[i.tipo], i.origem, i.autorizacao, i.motivo, i.erro, custo].filter(Boolean).map(esc).join(" · ");
    const extra = { entrada: i.entrada, resultado: i.resultado, resposta: i.resposta, fala: i.fala, duracao_ms: i.duracao_ms, consumo: i.consumo_partes };
    const tem = Object.values(extra).some((v) => v !== undefined && v !== "");
    return `<details class="evento" data-tipo="${i.tipo}"><summary><time>${horaEvento(i.quando)}</time><span class="marcador"></span><span class="titulo-evento">${esc(i.titulo)}</span><small>${meta}</small></summary>${tem ? `<pre>${esc(JSON.stringify(extra, null, 2))}</pre>` : ""}</details>`;
  };
  return `${topo}<p class="nota">Últimos 7 dias</p><div class="contagens">${contagem}</div>
    <div class="segmentos">${filtros}</div>
    ${cartao("", lista.length ? lista.map(linha).join("") : vazio(filtroAtividade === "problemas" ? "Nenhum problema registrado." : "Nenhum evento registrado. Ações, aprovações e falhas do Zérvis aparecem aqui em ordem cronológica."))}`;
};

Object.assign(ACOES, {
  "atividade-aba": async (b) => { abaAtividade = b.dataset.aba; await recarregar(); },
  "atividade-filtro": async (b) => { filtroAtividade = b.dataset.filtro; await recarregar(); },
  "missao-filtro": async (b) => { filtroMissao = b.dataset.filtro; await recarregar(); },
  "missao-repetir": async (b) => {
    const pedido = b.dataset.pedido || "";
    if (!pedido) return;
    const r = await api("atividade/repetir", { pedido });
    toast(r.aviso || "Missão reenviada ao Zé.");
  },
  "registro-nivel": async (b) => { nivelRegistro = b.dataset.nivel; await recarregar(); },
  "registro-copiar": async () => {
    const texto = `Zérvis · ${navigator.userAgent}\n\n${$("registro")?.textContent || ""}`;
    await navigator.clipboard.writeText(texto); toast("Diagnóstico copiado.");
  },
});

document.head.appendChild(Object.assign(document.createElement("style"), { textContent: `
/* --- Atividade e Missões --- */
.contagens { display: flex; flex-wrap: wrap; gap: 8px; }
.contagem { padding: 6px 12px; border-radius: 10px; border: 1px solid var(--borda); color: var(--suave); font-size: 13px; }
.contagem strong { color: var(--texto); font-variant-numeric: tabular-nums; }
.evento { border-top: 1px solid var(--borda); }
.evento:first-child { border-top: 0; }
.evento summary { display: grid; grid-template-columns: auto 10px minmax(0, 1fr); align-items: center; gap: 2px 10px;
  padding: 10px 2px; cursor: pointer; list-style: none; }
.evento summary::-webkit-details-marker { display: none; }
.evento time { color: var(--suave); font: 12px var(--mono); }
.evento .marcador { width: 8px; height: 8px; border-radius: 50%; background: var(--acento); }
.evento[data-tipo="falha"] .marcador, .evento[data-tipo="negada"] .marcador, .missao[data-status="falha"] .marcador { background: var(--erro); }
.evento[data-tipo="nao_entendi"] .marcador, .evento[data-tipo="correcao"] .marcador,
  .missao[data-status="parcial"] .marcador, .missao[data-status="negada"] .marcador,
  .missao[data-status="interrompida"] .marcador { background: var(--alerta); }
.evento[data-tipo="pedido"] .marcador { background: var(--suave); }
.titulo-evento { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.evento small { grid-column: 3; color: var(--suave); font-size: 12.5px; overflow-wrap: anywhere; }
.missao-erro-resumo { color: var(--erro) !important; }
.evento pre, .registro { margin: 0 0 12px; padding: 12px; border-radius: 10px; background: var(--fundo-2); overflow: auto;
  font: 12px/1.5 var(--mono); color: var(--texto); white-space: pre-wrap; overflow-wrap: anywhere; }
.registro { max-height: 60vh; }
.missao-conteudo { padding: 4px 0 14px 18px; display: flex; flex-direction: column; gap: 10px; }
.linha-missao { list-style: none; margin: 0; padding: 0 0 0 12px; border-left: 2px solid var(--borda); display: flex; flex-direction: column; gap: 10px; }
.passo-missao { position: relative; padding-left: 12px; }
.passo-ponto { position: absolute; left: -18px; top: 5px; width: 10px; height: 10px; border-radius: 50%; background: var(--acento); border: 2px solid var(--fundo); }
.passo-missao[data-tipo="falha"] .passo-ponto, .passo-missao[data-tipo="negada"] .passo-ponto { background: var(--erro); }
.passo-missao[data-tipo="correcao"] .passo-ponto { background: var(--alerta); }
.passo-topo { display: flex; gap: 8px; align-items: baseline; flex-wrap: wrap; font-size: 13.5px; }
.passo-delta { color: var(--suave); font: 11.5px var(--mono); }
.passo-corpo small { color: var(--suave); font-size: 12px; display: block; margin-top: 2px; }
.passo-erro { margin: 4px 0 0; color: var(--erro); font-size: 12.5px; }
.passo-detalhe summary { cursor: pointer; font-size: 12px; color: var(--suave); padding: 4px 0; display: inline-block; }
.missao-resposta { padding: 10px 12px; border-radius: 10px; background: var(--fundo-2); }
.missao-resposta small { color: var(--suave); font-size: 11.5px; display: block; margin-bottom: 4px; }
.missao-resposta p { margin: 0; font-size: 13.5px; white-space: pre-wrap; }
.missao-acoes { display: flex; gap: 8px; }
` }));
