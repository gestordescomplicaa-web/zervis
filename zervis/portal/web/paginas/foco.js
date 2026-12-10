import { ACOES, recarregar } from "../modulos/acoes.js";
import { $, PAGINAS, api, botao, cabeca, cartao, esc, item, ocupado, sub, toast, vazio, valorCampo, xis } from "../painel.js";

// Página foco, carregada sob demanda: frentes e espaços interativos (checklists, valores e micro-ferramentas).

/** @type {Record<string, { titulo: string, passo: string, itens: { texto: string, valor?: number }[] }>} */
const MODELOS_ESPACO = {
  despesas: {
    titulo: "Despesas do mês",
    passo: "Registrar gastos fixos e variáveis",
    itens: [
      { texto: "Moradia / aluguel", valor: 0 },
      { texto: "Mercado e alimentação", valor: 0 },
      { texto: "Ferramentas e assinaturas", valor: 0 },
    ],
  },
  viagem: {
    titulo: "Planejar viagem",
    passo: "Definir datas e reservar transporte",
    itens: [
      { texto: "Passagens", valor: 0 },
      { texto: "Hospedagem", valor: 0 },
      { texto: "Documentos e checklist de mala" },
    ],
  },
  projeto: {
    titulo: "Lançamento de projeto",
    passo: "Fechar escopo e checklist de entrega",
    itens: [
      { texto: "Definir objetivo e prazo" },
      { texto: "Testes e revisão final" },
      { texto: "Publicar e avisar clientes" },
    ],
  },
};

const moeda = (/** @type {number} */ v) =>
  v.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });

const resumoItens = (/** @type {any} */ f) => {
  const partes = [];
  if (f.bloqueio) partes.push("Travada: " + f.bloqueio);
  else if (f.proximo_passo) partes.push(f.proximo_passo);
  if (f.progresso?.total) partes.push(`${f.progresso.feitos}/${f.progresso.total} itens`);
  if (f.soma) partes.push(`${moeda(f.soma.feito)} / ${moeda(f.soma.total)}`);
  return partes.join(" · ");
};

const blocoEspaco = (/** @type {any} */ f, /** @type {string} */ dados) => {
  const itens = f.itens || [];
  const total = f.progresso?.total || itens.length;
  const feitos = f.progresso?.feitos || itens.filter((/** @type {any} */ i) => i.feito).length;
  const pct = total ? Math.round((feitos / total) * 100) : 0;
  const resumo = total
    ? `<div class="foco-metricas">
        <div class="foco-barra" aria-label="${pct}% concluído"><span style="width:${pct}%"></span></div>
        <div class="foco-legenda"><span>${feitos} de ${total} feitos (${pct}%)</span>${f.soma ? `<strong>${moeda(f.soma.feito)} / ${moeda(f.soma.total)}</strong>` : ""}</div>
      </div>`
    : "";
  const lista = itens.length
    ? `<ul class="foco-itens">${itens.map((/** @type {any} */ i) => `<li class="${i.feito ? "feito" : ""}">
        <button type="button" class="foco-check" data-acao="foco-item-toggle" ${dados} data-item="${esc(i.id)}" aria-pressed="${Boolean(i.feito)}" aria-label="${i.feito ? "Desmarcar" : "Marcar"} ${esc(i.texto)}">${i.feito ? "☑" : "☐"}</button>
        <span class="foco-item-texto">${esc(i.texto)}</span>
        ${typeof i.valor === "number" ? `<span class="foco-item-valor">${moeda(i.valor)}</span>` : ""}
        <button type="button" class="foco-item-del" data-acao="foco-item-del" ${dados} data-item="${esc(i.id)}" aria-label="Remover ${esc(i.texto)}">×</button>
      </li>`).join("")}</ul>`
    : "";
  const visual = f.visual_id
    ? `<div class="foco-visual">
        <div class="foco-visual-topo"><span class="rotulo">Micro-ferramenta fixada</span>${botao("Desfixar", "foco-visual-tirar", dados, "discreta")}</div>
        <iframe sandbox="allow-scripts" src="/fluxo/visual?id=${encodeURIComponent(f.visual_id)}" title="Micro-ferramenta de ${esc(f.titulo)}" loading="lazy" referrerpolicy="no-referrer"></iframe>
      </div>`
    : "";
  return `<div class="foco-espaco">
    ${resumo}${lista}
    <div class="add foco-add-item">
      <input id="item-novo" placeholder="Adicionar item ao checklist ou despesa…" autocomplete="off">
      <input id="item-valor" class="foco-input-valor" inputmode="decimal" placeholder="R$ (opcional)" autocomplete="off">
      ${botao("Adicionar", "foco-item-add", dados)}
    </div>
    ${visual}
  </div>`;
};

PAGINAS.foco = async function() {
  const q = await api("foco");
  const dados = (/** @type {any} */ f) => `data-id="${esc(f.id)}"`;
  let agora;
  if (q.atual) {
    const f = q.atual;
    const passo = f.proximo_passo
      ? `<div class="linha-item"><div class="texto"><small>Próximo passo</small><strong>${esc(f.proximo_passo)}</strong></div><div class="botoes">${botao("✓ Feito", "foco", `${dados(f)} data-foco="passo"`, "principal")}</div></div>`
      : `<div class="add"><input id="passo-novo" placeholder="Qual é o próximo passo?" autocomplete="off">${botao("Salvar", "foco-passo", dados(f))}</div>`;
    agora = cartao("", `<p class="rotulo">Agora</p><p class="numero">${esc(f.titulo)}</p>${f.bloqueio ? `<p class="aviso">Travada: ${esc(f.bloqueio)}</p>` : ""}${passo}${blocoEspaco(f, dados(f))}
      <div class="botoes">${botao("Concluir", "foco", `${dados(f)} data-foco="concluir"`)}${botao("Pausar", "foco", `${dados(f)} data-foco="pausar"`, "discreta")}</div>`);
  } else {
    agora = cartao("", `${vazio("Nenhuma frente em andamento. Comece com um espaço pronto ou diga ao Zé: “acompanha…”.")}
      <div class="foco-modelos">
        ${botao("Despesas do mês", "foco-modelo", 'data-modelo="despesas"')}${botao("Planejar viagem", "foco-modelo", 'data-modelo="viagem"')}${botao("Lançamento de projeto", "foco-modelo", 'data-modelo="projeto"')}
      </div>`);
  }
  const novoEspaco = `<details class="novo-espaco cartao"><summary>+ Novo espaço ou frente</summary>
    <div class="novo-espaco-form">
      <label>Nome<input id="foco-novo-titulo" placeholder="Ex.: Viagem SP, Despesas de abril, Reforma…" autocomplete="off"></label>
      <label>Próximo passo (opcional)<input id="foco-novo-passo" placeholder="Qual a primeira ação?" autocomplete="off"></label>
      <label>Modelo inicial<select id="foco-novo-modelo">
        <option value="">Em branco</option>
        <option value="despesas">Despesas do mês (com soma R$)</option>
        <option value="viagem">Planejar viagem (checklist + orçamento)</option>
        <option value="projeto">Lançamento de projeto (checklist)</option>
      </select></label>
      <div class="botoes">${botao("Criar espaço", "foco-criar", "", "principal")}</div>
    </div>
  </details>`;
  const lista = (/** @type {string} */ titulo, /** @type {any[]} */ frentes, /** @type {(f: any) => string} */ acoes) =>
    (frentes.length ? cartao(titulo, `<div class="itens">${frentes.map((f) => item(esc(f.titulo), esc(resumoItens(f)), acoes(f))).join("")}</div>`) : "");
  return `${cabeca("Foco")}${sub(`Até ${q.limite} frentes ativas — com checklists, valores e micro-ferramentas fixadas.`)}${novoEspaco}${agora}
    ${lista("Outras ativas", q.ativas, (f) => botao("Focar", "foco", `${dados(f)} data-foco="focar"`) + botao("Concluir", "foco", `${dados(f)} data-foco="concluir"`, "discreta"))}
    ${lista("Paradas", [...q.travadas, ...q.pausadas], (f) => botao("Retomar", "foco", `${dados(f)} data-foco="focar"`) + xis("foco-descartar", dados(f), "Descartar"))}
    ${lista("Ideias", q.ideias, (f) => botao("Virar frente", "foco", `${dados(f)} data-foco="focar"`) + xis("foco-descartar", dados(f), "Descartar"))}`;
};

Object.assign(ACOES, {
  "foco-criar": async (b) => {
    const campoTitulo = valorCampo("foco-novo-titulo");
    const campoPasso = valorCampo("foco-novo-passo");
    const modeloKey = valorCampo("foco-novo-modelo")?.value || "";
    const modelo = MODELOS_ESPACO[modeloKey];
    const titulo = (campoTitulo?.value || "").trim() || modelo?.titulo || "";
    if (!titulo) {
      toast("Dê um nome ao espaço ou escolha um modelo.");
      campoTitulo?.focus();
      return;
    }
    const proximo_passo = (campoPasso?.value || "").trim() || modelo?.passo || "";
    const itens = modelo?.itens || [];
    await ocupado(b, () => api("foco/acao", { acao: "criar", titulo, proximo_passo, itens }));
    await recarregar();
  },
  "foco-modelo": async (b) => {
    const modelo = MODELOS_ESPACO[b.dataset.modelo || ""];
    if (!modelo) return;
    await ocupado(b, () => api("foco/acao", { acao: "criar", titulo: modelo.titulo, proximo_passo: modelo.passo, itens: modelo.itens }));
    await recarregar();
  },
  "foco-item-add": async (b) => {
    const campoTexto = valorCampo("item-novo");
    const campoValor = valorCampo("item-valor");
    const texto = (campoTexto?.value || "").trim();
    if (!texto) {
      toast("Escreva o item que quer acompanhar.");
      campoTexto?.focus();
      return;
    }
    const valor = (campoValor?.value || "").trim();
    const dados = valor ? { id: b.dataset.id, acao: "item_adicionar", texto, valor } : { id: b.dataset.id, acao: "item_adicionar", texto };
    await ocupado(b, () => api("foco/acao", dados));
    await recarregar();
  },
  "foco-item-toggle": async (b) => {
    await ocupado(b, () => api("foco/acao", { id: b.dataset.id, acao: "item_alternar", item_id: b.dataset.item }));
    await recarregar();
  },
  "foco-item-del": async (b) => {
    await ocupado(b, () => api("foco/acao", { id: b.dataset.id, acao: "item_remover", item_id: b.dataset.item }));
    await recarregar();
  },
  "foco-visual-tirar": async (b) => {
    await ocupado(b, () => api("foco/acao", { id: b.dataset.id, acao: "visual_fixar", visual_id: "" }));
    await recarregar();
  },
});

if (!$("estilo-foco-espacos")) {
  document.head.appendChild(Object.assign(document.createElement("style"), {
    id: "estilo-foco-espacos",
    textContent: `
.novo-espaco { padding: 12px 16px; }
.novo-espaco summary { cursor: pointer; font-weight: 600; color: var(--acento); list-style: none; }
.novo-espaco summary::-webkit-details-marker { display: none; }
.novo-espaco-form { display: grid; gap: 10px; margin-top: 12px; }
.foco-modelos { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; margin-top: 8px; }
.foco-espaco { display: grid; gap: 10px; margin: 12px 0; padding-top: 12px; border-top: 1px solid var(--borda); }
.foco-metricas { display: grid; gap: 6px; }
.foco-barra { height: 6px; border-radius: 999px; background: var(--vidro-forte); overflow: hidden; }
.foco-barra span { display: block; height: 100%; background: var(--acento); transition: width .2s; }
.foco-legenda { display: flex; justify-content: space-between; gap: 8px; font-size: 12.5px; color: var(--suave); }
.foco-legenda strong { color: var(--texto); font-variant-numeric: tabular-nums; }
.foco-itens { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
.foco-itens li { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 8px; background: var(--vidro); border: 1px solid var(--borda); }
.foco-itens li.feito .foco-item-texto { text-decoration: line-through; color: var(--suave); }
.foco-check { border: 0; background: none; color: var(--acento); font-size: 16px; line-height: 1; cursor: pointer; padding: 2px; }
.foco-item-texto { flex: 1; min-width: 0; overflow-wrap: anywhere; font-size: 13.5px; }
.foco-item-valor { font-size: 12px; font-variant-numeric: tabular-nums; padding: 2px 8px; border-radius: 999px; background: var(--vidro-forte); color: var(--texto); white-space: nowrap; }
.foco-item-del { border: 0; background: none; color: var(--suave); font-size: 16px; line-height: 1; cursor: pointer; padding: 2px 6px; border-radius: 6px; }
.foco-item-del:hover { background: var(--realce); color: var(--texto); }
.foco-add-item { display: flex; flex-wrap: wrap; gap: 8px; }
.foco-add-item input:first-child { flex: 1 1 200px; }
.foco-input-valor { width: 120px; flex: 0 1 120px; }
.foco-visual { display: grid; gap: 8px; margin-top: 4px; }
.foco-visual-topo { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.foco-visual iframe { width: 100%; height: 340px; border: 1px solid var(--borda-forte); border-radius: 10px; background: var(--fundo); }
`,
  }));
}
