import { $, api, botao, esc, liga, ocupado, toast } from "../painel.js";
import { ACOES, MUDAR } from "./acoes.js";
import { icone } from "./casca.js";
import { logoMarca } from "./logos.js";

// Central Unificada de Modelos (ADR 0161): "Quem faz o quê", Switch Auto (Fila ordenável) e APIs auxiliares.
// CSS carregado sob demanda (padrão ADR 0148) com classes prefixadas em "m-" para não vazar e manter a abertura < 130 KB.
if (!document.getElementById("estilo-central-modelos")) {
  document.head.appendChild(Object.assign(document.createElement("style"), {
    id: "estilo-central-modelos",
    textContent: `
.abas-modelos .aba { display: inline-flex; align-items: center; gap: 7px; }
.abas-modelos .aba svg { width: 15px; height: 15px; opacity: .78; transition: opacity .15s, color .15s; }
.abas-modelos .aba:hover svg, .abas-modelos .aba[aria-selected="true"] svg { opacity: 1; color: var(--acento); }
.m-stack { display: grid; gap: 22px; }

/* --- Cabeçalhos de seção (mesma gramática da página Apps) --- */
.m-sec { display: grid; gap: 10px; }
.m-sec-topo { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.m-sec-titulo { display: flex; align-items: baseline; gap: 8px; }
.m-sec-titulo h2 { margin: 0; font-size: 15px; font-weight: 600; letter-spacing: -.01em; }
.m-sec-n { color: var(--apagado); font-size: 13px; font-variant-numeric: tabular-nums; }
.m-sec-dica { margin: 0; color: var(--suave); font-size: 13px; }
.m-sec-acoes { display: flex; align-items: center; gap: 8px; margin-left: auto; }

/* --- Faixa do Switch Auto (status + cascata visual ao vivo) --- */
.m-faixa { background: color-mix(in srgb, var(--acento) 4%, var(--vidro)); border: 1px solid var(--borda);
  border-radius: var(--raio); padding: 16px 18px; display: grid; gap: 14px; }
.m-faixa-topo { display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap; }
.m-faixa-id { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; }
.m-ponto { width: 8px; height: 8px; border-radius: 50%; flex: none; background: var(--apagado); }
.m-ponto.bom { background: var(--bom); box-shadow: 0 0 0 3px rgb(95 214 160 / .16); }
.m-ponto.alerta { background: var(--alerta); box-shadow: 0 0 0 3px rgb(239 190 124 / .16); }
.m-faixa-id strong { font-size: 14.5px; font-weight: 600; }
.m-faixa-meta { color: var(--suave); font-size: 13px; font-variant-numeric: tabular-nums; }
.m-faixa-acoes { display: flex; align-items: center; gap: 8px; }
.m-faixa-acoes .acao { padding: 6px 12px; font-size: 13px; }
.m-cascata { display: flex; align-items: center; gap: 6px; flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; padding-top: 12px; border-top: 1px solid var(--borda); }
.m-cascata-rotulo { font-size: 11.5px; font-weight: 500; letter-spacing: .04em; text-transform: uppercase; color: var(--apagado); margin-right: 4px; }
.m-chip { display: inline-flex; align-items: center; gap: 7px; height: 28px; padding: 0 10px 0 8px; border-radius: 8px;
  background: var(--fundo-2); border: 1px solid var(--borda); font-size: 12.5px; color: var(--texto); white-space: nowrap; }
.m-chip.primeiro { border-color: color-mix(in srgb, var(--acento) 42%, var(--borda)); background: color-mix(in srgb, var(--acento) 8%, var(--fundo-2)); }
.m-chip.cooldown { opacity: .72; border-style: dashed; border-color: rgb(239 190 124 / .4); }
.m-chip .m-pos { font: 600 11px var(--mono); color: var(--apagado); font-variant-numeric: tabular-nums; }
.m-chip.primeiro .m-pos { color: var(--acento); }
.m-chip .m-mini-cd { font-size: 11px; color: var(--alerta); font-variant-numeric: tabular-nums; }
.m-seta-fluxo { width: 13px; height: 13px; color: var(--apagado); flex: none; }
.m-cascata-vazio { color: var(--suave); font-size: 13px; }

/* --- Superfície de lista unificada (zero cartões aninhados) --- */
.m-lista { border: 1px solid var(--borda); border-radius: var(--raio); background: var(--vidro); overflow: hidden; }
.m-cab { display: grid; align-items: center; gap: 14px; padding: 9px 16px; border-bottom: 1px solid var(--borda);
  background: rgb(255 255 255 / .015); font-size: 11px; font-weight: 500; letter-spacing: .06em; text-transform: uppercase; color: var(--apagado); }
.m-cab-papeis { grid-template-columns: minmax(250px, 1.65fr) minmax(165px, .9fr) 216px; }
.m-cab-fila { grid-template-columns: 74px minmax(190px, 1.3fr) minmax(130px, .85fr) minmax(160px, 1fr) 48px; }
.m-cab-dir { text-align: right; }

/* --- Linhas de Papéis ("Quem faz o quê") --- */
.m-papel { border-top: 1px solid var(--borda); transition: background .15s; }
.m-papel:first-child, .m-cab + .m-papel { border-top: 0; }
.m-papel:hover { background: rgb(255 255 255 / .018); }
.m-papel-principal { display: grid; grid-template-columns: minmax(250px, 1.65fr) minmax(165px, .9fr) 216px; align-items: center; gap: 14px; padding: 13px 16px; }
.m-papel-info { display: flex; align-items: center; gap: 12px; min-width: 0; }
.m-ic { width: 32px; height: 32px; border-radius: 9px; flex: none; display: grid; place-items: center;
  background: var(--fundo-2); border: 1px solid var(--borda); color: var(--suave); transition: color .15s, border-color .15s; }
.m-ic svg { width: 15px; height: 15px; }
.m-papel:hover .m-ic { color: var(--acento); border-color: var(--borda-forte); }
.m-papel-texto { min-width: 0; display: grid; gap: 1px; }
.m-papel-texto strong { font-size: 13.5px; font-weight: 500; color: var(--texto); }
.m-papel-texto small { color: var(--suave); font-size: 12.5px; line-height: 1.35; }
.m-ativo { display: flex; align-items: center; gap: 8px; min-width: 0; flex-wrap: wrap; font-size: 13px; }
.m-ativo strong { font-weight: 500; color: var(--texto); }
.m-ativo-vazio { color: var(--alerta); font-size: 12.5px; }
.m-papel-controle { display: flex; justify-content: flex-end; }
.m-select { width: 100%; height: 34px; padding: 0 30px 0 10px; font-size: 13px; border-radius: 8px; background-color: var(--fundo-2);
  border: 1px solid var(--borda-forte); color: var(--texto); cursor: pointer; appearance: none;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='14' height='14' viewBox='0 0 24 24' fill='none' stroke='%2393a5ab' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
  background-repeat: no-repeat; background-position: right 9px center; }
.m-select:hover { border-color: #364954; }
.m-select:focus { border-color: var(--acento); }
.m-papel-fixo { display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap;
  padding: 10px 16px 12px 60px; border-top: 1px dashed var(--borda); background: rgb(0 0 0 / .14); }
.m-papel-fixo-modelo { display: flex; align-items: center; gap: 8px; flex: 1 1 260px; max-width: 420px; }
.m-papel-fixo-modelo input { flex: 1; height: 32px; padding: 0 10px; font-size: 12.5px; border-radius: 8px; }
.m-papel-fixo-modelo .acao { padding: 6px 12px; font-size: 12.5px; height: 32px; }
.m-papel-fixo .interruptor { font-size: 12.5px; color: var(--suave); gap: 8px; }
.m-papel-fixo .interruptor input { width: 15px; height: 15px; }

/* --- Tag discreta de tipo (contida e sem carnaval de cores) --- */
.m-tag { display: inline-flex; align-items: center; gap: 4px; height: 20px; padding: 0 7px; border-radius: 6px;
  font-size: 11px; font-weight: 500; letter-spacing: .01em; white-space: nowrap;
  background: rgb(255 255 255 / .045); color: var(--suave); border: 1px solid var(--borda); }
.m-tag.tipo-auto { color: var(--acento); background: color-mix(in srgb, var(--acento) 10%, transparent); border-color: color-mix(in srgb, var(--acento) 26%, transparent); }
.m-tag.tipo-assinatura { color: var(--bom); background: rgb(95 214 160 / .08); border-color: rgb(95 214 160 / .22); }
.m-tag.tipo-hibrido { color: var(--alerta); background: rgb(239 190 124 / .08); border-color: rgb(239 190 124 / .22); }
.m-tag.tipo-api { color: #a5b4fc; background: rgb(129 140 248 / .09); border-color: rgb(129 140 248 / .24); }
.m-tag.tipo-gateway { color: #7dd3fc; background: rgb(56 189 248 / .09); border-color: rgb(56 189 248 / .24); }
.m-tag.tipo-local { color: var(--suave); background: rgb(148 163 184 / .09); border-color: rgb(148 163 184 / .22); }

/* --- Indicador de estado (mesmo padrão da página Apps) --- */
.m-estado { display: inline-flex; align-items: center; gap: 7px; font-size: 12.5px; color: var(--suave); white-space: nowrap; font-variant-numeric: tabular-nums; }
.m-estado::before { content: ""; width: 7px; height: 7px; border-radius: 50%; flex: none; background: var(--apagado); }
.m-estado.bom { color: var(--texto); }
.m-estado.bom::before { background: var(--bom); }
.m-estado.alerta { color: var(--alerta); }
.m-estado.alerta::before { background: var(--alerta); }
.m-estado.erro { color: var(--erro); }
.m-estado.erro::before { background: var(--erro); }

/* --- Controles da aba Switch Auto --- */
.m-ctrl { background: var(--vidro); border: 1px solid var(--borda); border-radius: var(--raio); overflow: hidden; }
.m-ctrl-topo { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 16px 18px; }
.m-ctrl-topo h2 { margin: 0 0 3px; font-size: 15px; font-weight: 600; }
.m-ctrl-topo p { margin: 0; color: var(--suave); font-size: 13px; max-width: 68ch; }
.m-ctrl-rodape { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  padding: 12px 18px; border-top: 1px solid var(--borda); background: rgb(255 255 255 / .012); }
.m-ctrl-rodape .interruptor { font-size: 13px; color: var(--suave); }
.m-ctrl-rodape .interruptor input { width: 16px; height: 16px; }
.m-ctrl-rodape .acao { padding: 6px 12px; font-size: 12.5px; }

/* --- Fila ordenável (Switch Auto) --- */
.m-fila-linha { display: grid; grid-template-columns: 74px minmax(190px, 1.3fr) minmax(130px, .85fr) minmax(160px, 1fr) 48px;
  align-items: center; gap: 14px; padding: 11px 16px; border-top: 1px solid var(--borda);
  transition: background .15s, opacity .15s, border-color .15s; cursor: grab; }
.m-cab + .m-fila-linha, .m-fila-linha:first-child { border-top: 0; }
.m-fila-linha:hover { background: rgb(255 255 255 / .02); }
.m-fila-linha:active { cursor: grabbing; }
.m-fila-linha.apagado { background: rgb(0 0 0 / .14); }
.m-fila-linha.apagado .m-marca-bloco, .m-fila-linha.apagado .m-ordem-num, .m-fila-linha.apagado .m-input-modelo { opacity: .52; }
.m-fila-linha.arrastando { opacity: .4; background: var(--realce); }
.m-fila-linha.alvo-soltar { box-shadow: inset 0 2px 0 0 var(--acento); }
.m-ordem { display: flex; align-items: center; gap: 6px; }
.m-ordem-num { min-width: 24px; font: 600 12.5px var(--mono); color: var(--acento); font-variant-numeric: tabular-nums; text-align: center; }
.m-fila-linha.apagado .m-ordem-num { color: var(--apagado); }
.m-setas { display: grid; gap: 1px; }
.m-seta { width: 24px; height: 19px; padding: 0; border: 1px solid transparent; border-radius: 5px;
  background: transparent; color: var(--suave); display: grid; place-items: center; cursor: pointer;
  transition: background .12s, color .12s, border-color .12s; }
.m-seta svg { width: 14px; height: 14px; opacity: .78; }
.m-seta:hover:not(:disabled) { background: var(--realce); color: var(--texto); border-color: var(--borda-forte); }
.m-seta:hover:not(:disabled) svg { opacity: 1; }
.m-seta:active:not(:disabled) { transform: scale(.92); }
.m-seta:disabled { opacity: .22; cursor: default; }
.m-marca-bloco { display: flex; align-items: center; gap: 11px; min-width: 0; }
.m-logo-tile { width: 34px; height: 34px; border-radius: 9px; flex: none; display: grid; place-items: center;
  background: var(--fundo-2); border: 1px solid var(--borda-forte); }
.m-marca-texto { min-width: 0; display: grid; gap: 3px; }
.m-marca-topo { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.m-marca-topo strong { font-size: 13.5px; font-weight: 500; }
.m-input-modelo { width: 100%; height: 32px; padding: 0 10px; font-size: 12.5px; border-radius: 8px;
  background: rgb(0 0 0 / .22); border: 1px solid var(--borda); color: var(--texto); }
.m-input-modelo:hover { border-color: var(--borda-forte); background: var(--fundo-2); }
.m-input-modelo:focus { border-color: var(--acento); background: var(--fundo-2); }
.m-fila-toggle { display: flex; justify-content: flex-end; }

/* --- Outras APIs auxiliares (lista unificada) --- */
.m-extra { display: flex; align-items: center; gap: 12px; padding: 12px 16px; border-top: 1px solid var(--borda); transition: background .15s; }
.m-extra:first-child { border-top: 0; }
.m-extra:hover { background: rgb(255 255 255 / .018); }
.m-extra-texto { flex: 1; min-width: 0; display: grid; gap: 2px; }
.m-extra-topo { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.m-extra-topo strong { font-size: 13.5px; font-weight: 500; }
.m-extra-texto small { color: var(--suave); font-size: 12.5px; }
.m-extra-dir { display: flex; align-items: center; gap: 14px; flex: none; }
.m-extra-dir .acao { padding: 5px 11px; font-size: 12.5px; }

/* --- Histórico de trocas --- */
.m-hist-linha { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  padding: 11px 16px; border-top: 1px solid var(--borda); font-size: 13px; }
.m-hist-linha:first-child { border-top: 0; }
.m-hist-par { display: flex; align-items: center; gap: 8px; font-weight: 500; }
.m-hist-meta { color: var(--suave); font-size: 12.5px; font-variant-numeric: tabular-nums; }
.m-vazio { padding: 18px 16px; color: var(--suave); font-size: 13px; }

@media (max-width: 900px) {
  .m-cab { display: none; }
  .m-papel-principal { grid-template-columns: minmax(0, 1fr); gap: 10px; }
  .m-papel-controle { justify-content: stretch; }
  .m-papel-fixo { padding-left: 16px; }
  .m-fila-linha { grid-template-columns: 70px minmax(0, 1fr) auto; gap: 8px 12px; }
  .m-fila-toggle { grid-column: 3; grid-row: 1; }
  .m-fila-estado { grid-column: 2 / -1; }
  .m-fila-modelo-wrap { grid-column: 1 / -1; }
  .m-extra { flex-wrap: wrap; }
  .m-extra-dir { width: 100%; justify-content: space-between; padding-left: 44px; }
}
`,
  }));
}

/** @type {any} */
let estadoRoteamento = null;
let dragId = "";

/** @type {Record<string, [string, string]>} tipo -> [rótulo, classe] */
const SELO_TIPO = {
  auto: ["Switch Auto", "tipo-auto"],
  assinatura: ["Assinatura", "tipo-assinatura"],
  hibrido: ["Assinatura · API", "tipo-hibrido"],
  api: ["Chave de API", "tipo-api"],
  gateway: ["Gateway", "tipo-gateway"],
  local: ["Local", "tipo-local"],
};

/** @param {string} tipo */
export function seloTipo(tipo) {
  const [rotulo, cls] = SELO_TIPO[tipo] || ["API", "tipo-api"];
  return `<span class="m-tag ${cls}">${esc(rotulo)}</span>`;
}

/** @param {any} r */
export function guardarRoteamento(r) {
  estadoRoteamento = r;
}

/** @param {any} item */
function seloEstadoFila(item) {
  if (item.cooldown) {
    const mins = Math.max(1, Math.ceil((item.cooldown.restante_s || 60) / 60));
    return `<span class="m-estado alerta">Cooldown · ${mins} min</span>`;
  }
  if (item.pronto) return '<span class="m-estado bom">Pronto</span>';
  if ((item.motivo || "").includes("Teto")) return `<span class="m-estado erro">${esc(item.motivo)}</span>`;
  return `<span class="m-estado">${esc(item.motivo || "Indisponível")}</span>`;
}

/** @param {any} r */
export function renderQuemFazOQue(r) {
  if (!r) return '<div class="m-lista"><div class="m-vazio">Carregando roteamento…</div></div>';
  const fila = r.fila || [];
  const ativos = fila.filter((/** @type {any} */ f) => f.ativo);
  const prontos = ativos.filter((/** @type {any} */ f) => f.pronto && !f.cooldown);
  const emCooldown = ativos.filter((/** @type {any} */ f) => !!f.cooldown);
  const cascataItens = ativos.filter((/** @type {any} */ f) => f.pronto || f.cooldown).slice(0, 5);

  const metaPartes = [`${prontos.length} ${prontos.length === 1 ? "pronto" : "prontos"}`];
  if (emCooldown.length) metaPartes.push(`${emCooldown.length} em cooldown`);

  const cascataHtml = cascataItens.length
    ? `<div class="m-cascata">
        <span class="m-cascata-rotulo">Cascata</span>
        ${cascataItens.map((/** @type {any} */ f, /** @type {number} */ idx) => {
          const cd = f.cooldown ? `<span class="m-mini-cd">${Math.max(1, Math.ceil((f.cooldown.restante_s || 60) / 60))}m</span>` : "";
          const sep = idx > 0 ? `<span class="m-seta-fluxo" aria-hidden="true">${icone("chevron-right")}</span>` : "";
          const cls = f.cooldown ? "cooldown" : idx === 0 ? "primeiro" : "";
          return `${sep}<span class="m-chip ${cls}"><span class="m-pos">${String(idx + 1).padStart(2, "0")}</span>${logoMarca(f.id, 14)}<span>${esc(f.nome)}</span>${cd}</span>`;
        }).join("")}
      </div>`
    : '<div class="m-cascata"><span class="m-cascata-vazio">Conecte ao menos uma assinatura ou chave de API em Contas, Chaves &amp; APIs.</span></div>';

  const faixaTopo = `<section class="m-faixa">
    <div class="m-faixa-topo">
      <div class="m-faixa-id">
        <span class="m-ponto ${r.switch_auto && prontos.length ? "bom" : "alerta"}"></span>
        <strong>Switch Auto ${r.switch_auto ? "ligado" : "desligado"}</strong>
        <span class="m-faixa-meta">${esc(metaPartes.join(" · "))}</span>
      </div>
      <div class="m-faixa-acoes">
        ${botao("Ordenar fila", "modelos-aba", 'data-aba="fila"')}
        ${botao("Contas e APIs", "modelos-aba", 'data-aba="contas"', "discreta")}
      </div>
    </div>
    ${cascataHtml}
  </section>`;

  const papeis = r.papeis || [];
  const linhasPapeis = papeis.map((/** @type {any} */ p) => {
    const ativo = p.ativo_agora;
    const disponiveis = fila.filter((/** @type {any} */ f) => !p.apenas_clis || ["antigravity", "codex", "claude", "opencode"].includes(f.id));
    const valorSelect = p.modo === "fixo" && p.provedor ? p.provedor : "auto";
    const opcoes = [
      `<option value="auto" ${valorSelect === "auto" ? "selected" : ""}>Switch Auto (seguir fila)</option>`,
      ...disponiveis.map((/** @type {any} */ f) => {
        const tag = (SELO_TIPO[f.tipo] || ["API"])[0];
        return `<option value="${esc(f.id)}" ${valorSelect === f.id ? "selected" : ""}>${esc(f.nome)} · ${esc(tag)}${f.pronto ? "" : " (sem acesso)"}</option>`;
      }),
    ].join("");

    const ativoHtml = ativo
      ? `<div class="m-ativo">${logoMarca(ativo.id, 16)}<strong>${esc(ativo.nome)}</strong>${seloTipo(p.modo === "auto" ? "auto" : ativo.tipo)}</div>`
      : '<div class="m-ativo"><span class="m-ativo-vazio">Nenhum pronto</span></div>';

    const fixoHtml = p.modo === "fixo"
      ? `<div class="m-papel-fixo">
          <div class="m-papel-fixo-modelo">
            <input class="mono" data-papel-modelo="${esc(p.id)}" value="${esc(p.modelo || "")}" placeholder="Modelo (opcional · padrão da fila)" aria-label="Modelo para ${esc(p.titulo)}" autocomplete="off" spellcheck="false">
            ${botao("Aplicar", "rot-papel-salvar", `data-papel="${esc(p.id)}"`)}
          </div>
          <label class="interruptor"><input type="checkbox" data-mudar="rot-papel-fb" data-papel="${esc(p.id)}" ${p.fallback ? "checked" : ""}> Voltar ao Switch Auto se falhar</label>
        </div>`
      : "";

    return `<div class="m-papel" data-papel="${esc(p.id)}">
      <div class="m-papel-principal">
        <div class="m-papel-info">
          <span class="m-ic">${icone(p.icone || "cpu")}</span>
          <div class="m-papel-texto">
            <strong>${esc(p.titulo)}</strong>
            <small>${esc(p.descricao)}</small>
          </div>
        </div>
        ${ativoHtml}
        <div class="m-papel-controle">
          <select class="m-select" data-mudar="rot-papel" data-papel="${esc(p.id)}" aria-label="Provedor de ${esc(p.titulo)}">${opcoes}</select>
        </div>
      </div>
      ${fixoHtml}
    </div>`;
  }).join("");

  const blocoPapeis = `<section class="m-sec">
    <div class="m-sec-topo">
      <div class="m-sec-titulo"><h2>Papéis do Zérvis</h2><span class="m-sec-n">${papeis.length}</span></div>
      <p class="m-sec-dica">Deixe no Switch Auto ou fixe um provedor específico por área.</p>
    </div>
    <div class="m-lista">
      <div class="m-cab m-cab-papeis" aria-hidden="true"><span>Função</span><span>Em uso agora</span><span>Roteamento</span></div>
      ${linhasPapeis}
    </div>
  </section>`;

  return `${faixaTopo}${blocoPapeis}${renderExtrasApi(r.extras_api || [])}`;
}

/** @param {any[]} extras */
export function renderExtrasApi(extras) {
  if (!extras?.length) return "";
  const ativas = extras.filter((e) => e.pronto).length;
  const itens = extras.map((/** @type {any} */ x) => `<div class="m-extra">
    <span class="m-ic">${icone(x.icone || "key-round")}</span>
    <div class="m-extra-texto">
      <div class="m-extra-topo"><strong>${esc(x.nome)}</strong>${seloTipo(x.tipo || "api")}</div>
      <small>${esc(x.detalhe)}</small>
    </div>
    <div class="m-extra-dir">
      <span class="m-estado ${x.pronto ? "bom" : ""}">${x.pronto ? "Ativo" : "Opcional"}</span>
      ${x.alvo?.startsWith("#cartao-")
        ? botao(x.acao_texto || "Abrir", "modelos-ir-cartao", `data-alvo="${esc(x.alvo)}"`, "discreta")
        : `<a class="acao discreta" href="${esc(x.alvo || "#ajustes")}">${esc(x.acao_texto || "Configurar")}</a>`}
    </div>
  </div>`).join("");

  return `<section class="m-sec">
    <div class="m-sec-topo">
      <div class="m-sec-titulo"><h2>Outras APIs e assinaturas</h2><span class="m-sec-n">${ativas}/${extras.length} ativas</span></div>
      <p class="m-sec-dica">Voz, reconhecimento de fala, mídia e apps conectados.</p>
    </div>
    <div class="m-lista">${itens}</div>
  </section>`;
}

/** @param {any} r */
export function renderFilaSwitch(r) {
  if (!r) return '<div class="m-lista"><div class="m-vazio">Carregando fila…</div></div>';
  const fila = r.fila || [];
  const ativos = fila.filter((/** @type {any} */ f) => f.ativo).length;
  const prontos = fila.filter((/** @type {any} */ f) => f.ativo && f.pronto && !f.cooldown).length;
  const temCooldown = fila.some((/** @type {any} */ f) => !!f.cooldown);

  const ctrl = `<section class="m-ctrl">
    <div class="m-ctrl-topo">
      <div>
        <h2>Switch Auto</h2>
        <p>Quando um provedor bate limite, erro de acesso ou timeout, entra em cooldown e o Zérvis passa automaticamente para o próximo da fila.</p>
      </div>
      ${liga(r.switch_auto, "rot-switch-auto", "", "Ligar ou desligar Switch Auto")}
    </div>
    <div class="m-ctrl-rodape">
      <label class="interruptor"><input type="checkbox" data-mudar="rot-empresas-isolam" ${r.empresas_isolam_api ? "checked" : ""}> Em Empresas com API própria, não cair para assinatura pessoal</label>
      ${botao("Limpar cooldowns", "rot-limpar-cooldown", "", temCooldown ? "" : "discreta")}
    </div>
  </section>`;

  const linhas = fila.map((/** @type {any} */ f, /** @type {number} */ i) => `<div class="m-fila-linha ${f.ativo ? "" : "apagado"}" draggable="true" data-fila-id="${esc(f.id)}">
    <div class="m-ordem">
      <span class="m-ordem-num">${String(i + 1).padStart(2, "0")}</span>
      <div class="m-setas">
        <button type="button" class="m-seta" data-acao="rot-fila-mover" data-idx="${i}" data-dir="-1" aria-label="Subir ${esc(f.nome)}" ${i === 0 ? "disabled" : ""}>${icone("chevron-up")}</button>
        <button type="button" class="m-seta" data-acao="rot-fila-mover" data-idx="${i}" data-dir="1" aria-label="Descer ${esc(f.nome)}" ${i === fila.length - 1 ? "disabled" : ""}>${icone("chevron-down")}</button>
      </div>
    </div>
    <div class="m-marca-bloco">
      <span class="m-logo-tile">${logoMarca(f.id, 18)}</span>
      <div class="m-marca-texto">
        <div class="m-marca-topo"><strong>${esc(f.nome)}</strong>${seloTipo(f.tipo)}</div>
      </div>
    </div>
    <div class="m-fila-estado">${seloEstadoFila(f)}</div>
    <div class="m-fila-modelo-wrap">
      <input class="mono m-input-modelo" data-fila-modelo="${esc(f.id)}" value="${esc(f.modelo || "")}" placeholder="Padrão da conta" aria-label="Modelo padrão de ${esc(f.nome)}" autocomplete="off" spellcheck="false">
    </div>
    <div class="m-fila-toggle">${liga(f.ativo, "rot-fila-ativo", `data-id="${esc(f.id)}"`, `Usar ${f.nome} na fila`)}</div>
  </div>`).join("");

  const blocoFila = `<section class="m-sec">
    <div class="m-sec-topo">
      <div>
        <div class="m-sec-titulo"><h2>Fila de prioridade</h2><span class="m-sec-n">${ativos} ativos · ${prontos} prontos</span></div>
        <p class="m-sec-dica">Arraste uma linha ou use as setas para definir a ordem de troca automática. APIs pagas ficam desligadas até você ativar.</p>
      </div>
      <div class="m-sec-acoes">${botao("Salvar fila", "rot-fila-salvar", "", "principal")}</div>
    </div>
    <div class="m-lista" id="lista-fila-switch">
      <div class="m-cab m-cab-fila" aria-hidden="true"><span>Ordem</span><span>Provedor</span><span>Estado</span><span>Modelo padrão</span><span class="m-cab-dir">Ativo</span></div>
      ${linhas}
    </div>
  </section>`;

  const hist = r.historico || [];
  const corpoHist = hist.length
    ? hist.map((/** @type {any} */ h) => {
        const hora = h.ts ? new Date(h.ts * 1000).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" }) : "";
        return `<div class="m-hist-linha">
          <div class="m-hist-par">${logoMarca(h.de, 15)}<span>${esc(h.de)}</span><span class="m-seta-fluxo">${icone("chevron-right")}</span>${logoMarca(h.para, 15)}<span>${esc(h.para)}</span></div>
          <span class="m-hist-meta">${esc(hora)} · ${esc(h.papel)} · ${esc(h.motivo)}</span>
        </div>`;
      }).join("")
    : '<div class="m-vazio">Nenhuma troca automática registrada desde o último início.</div>';

  const blocoHist = `<section class="m-sec">
    <div class="m-sec-topo"><div class="m-sec-titulo"><h2>Histórico de trocas automáticas</h2>${hist.length ? `<span class="m-sec-n">${hist.length}</span>` : ""}</div></div>
    <div class="m-lista">${corpoHist}</div>
  </section>`;

  return `${ctrl}${blocoFila}${blocoHist}`;
}

function redesenharRoteamento() {
  const p1 = $("modelos-painel-papeis");
  const p2 = $("modelos-painel-fila");
  const p3 = $("modelos-extras-contas");
  if (p1 && estadoRoteamento) p1.innerHTML = renderQuemFazOQue(estadoRoteamento);
  if (p2 && estadoRoteamento) p2.innerHTML = renderFilaSwitch(estadoRoteamento);
  if (p3 && estadoRoteamento) p3.innerHTML = renderExtrasApi(estadoRoteamento.extras_api || []);
}

function lerFilaDaTela() {
  const base = estadoRoteamento?.fila || [];
  return base.map((/** @type {any} */ f) => {
    const inp = /** @type {HTMLInputElement | null} */ (document.querySelector(`[data-fila-modelo="${f.id}"]`));
    const chk = /** @type {HTMLInputElement | null} */ (document.querySelector(`[data-mudar="rot-fila-ativo"][data-id="${f.id}"]`));
    return {
      id: f.id,
      ativo: chk ? chk.checked : Boolean(f.ativo),
      modelo: inp ? inp.value.trim() : String(f.modelo || ""),
    };
  });
}

/** @param {string} papel @param {string} [valorSelect] @param {boolean} [fallbackOverride] */
async function salvarPapel(papel, valorSelect, fallbackOverride) {
  const atual = (estadoRoteamento?.papeis || []).find((/** @type {any} */ p) => p.id === papel);
  const sel = /** @type {HTMLSelectElement | null} */ (document.querySelector(`select[data-papel="${papel}"]`));
  const escolhido = valorSelect ?? sel?.value ?? "auto";
  const inp = /** @type {HTMLInputElement | null} */ (document.querySelector(`[data-papel-modelo="${papel}"]`));
  const chk = /** @type {HTMLInputElement | null} */ (document.querySelector(`[data-mudar="rot-papel-fb"][data-papel="${papel}"]`));
  const modo = escolhido === "auto" ? "auto" : "fixo";
  const r = await api("roteamento/papel", {
    papel,
    modo,
    provedor: modo === "fixo" ? escolhido : "",
    modelo: modo === "fixo" ? (inp ? inp.value.trim() : String(atual?.modelo || "")) : "",
    fallback: fallbackOverride ?? (chk ? chk.checked : Boolean(atual?.fallback ?? true)),
  });
  estadoRoteamento = r;
  redesenharRoteamento();
  toast(r.aviso || "Papel atualizado.");
}

// Reordenação por arrastar e soltar na fila de prioridade (mantendo as setas para teclado/clique).
document.addEventListener("dragstart", (ev) => {
  const linha = /** @type {HTMLElement | null} */ (/** @type {HTMLElement} */ (ev.target)?.closest?.(".m-fila-linha"));
  if (!linha) return;
  dragId = linha.dataset.filaId || "";
  linha.classList.add("arrastando");
  if (ev.dataTransfer) ev.dataTransfer.effectAllowed = "move";
});
document.addEventListener("dragover", (ev) => {
  const linha = /** @type {HTMLElement | null} */ (/** @type {HTMLElement} */ (ev.target)?.closest?.(".m-fila-linha"));
  if (!linha || !dragId || linha.dataset.filaId === dragId) return;
  ev.preventDefault();
  document.querySelectorAll(".m-fila-linha.alvo-soltar").forEach((x) => { if (x !== linha) x.classList.remove("alvo-soltar"); });
  linha.classList.add("alvo-soltar");
});
document.addEventListener("dragleave", (ev) => {
  const linha = /** @type {HTMLElement | null} */ (/** @type {HTMLElement} */ (ev.target)?.closest?.(".m-fila-linha"));
  if (linha && !linha.contains(/** @type {Node | null} */ (ev.relatedTarget))) linha.classList.remove("alvo-soltar");
});
document.addEventListener("dragend", () => {
  dragId = "";
  document.querySelectorAll(".m-fila-linha.arrastando, .m-fila-linha.alvo-soltar").forEach((x) => x.classList.remove("arrastando", "alvo-soltar"));
});
document.addEventListener("drop", async (ev) => {
  const destino = /** @type {HTMLElement | null} */ (/** @type {HTMLElement} */ (ev.target)?.closest?.(".m-fila-linha"));
  if (!destino || !dragId) return;
  ev.preventDefault();
  const alvoId = destino.dataset.filaId || "";
  const origemId = dragId;
  dragId = "";
  document.querySelectorAll(".m-fila-linha.arrastando, .m-fila-linha.alvo-soltar").forEach((x) => x.classList.remove("arrastando", "alvo-soltar"));
  if (!alvoId || alvoId === origemId) return;
  const lista = lerFilaDaTela();
  const de = lista.findIndex((/** @type {any} */ x) => x.id === origemId);
  const para = lista.findIndex((/** @type {any} */ x) => x.id === alvoId);
  if (de < 0 || para < 0) return;
  const [movido] = lista.splice(de, 1);
  lista.splice(para, 0, movido);
  try {
    const r = await api("roteamento/fila", { fila: lista });
    estadoRoteamento = r;
    redesenharRoteamento();
    toast("Ordem da fila salva.");
  } catch (erro) {
    toast(/** @type {Error} */ (erro).message);
  }
});

Object.assign(ACOES, {
  "rot-fila-mover": async (/** @type {HTMLButtonElement} */ b) => {
    const idx = Number(b.dataset.idx);
    const dir = Number(b.dataset.dir);
    const lista = lerFilaDaTela();
    const novoIdx = idx + dir;
    if (novoIdx < 0 || novoIdx >= lista.length) return;
    [lista[idx], lista[novoIdx]] = [lista[novoIdx], lista[idx]];
    const r = await ocupado(b, () => api("roteamento/fila", { fila: lista }));
    estadoRoteamento = r;
    redesenharRoteamento();
    toast("Ordem da fila salva.");
  },
  "rot-fila-salvar": async (/** @type {HTMLButtonElement} */ b) => {
    const r = await ocupado(b, () => api("roteamento/fila", { fila: lerFilaDaTela() }));
    estadoRoteamento = r;
    redesenharRoteamento();
    toast(r.aviso || "Fila salva.");
  },
  "rot-limpar-cooldown": async (/** @type {HTMLButtonElement} */ b) => {
    const r = await ocupado(b, () => api("roteamento/limpar-cooldown", {}));
    estadoRoteamento = r;
    redesenharRoteamento();
    toast(r.aviso || "Cooldowns limpos.");
  },
  "rot-papel-salvar": async (/** @type {HTMLButtonElement} */ b) => {
    const papel = b.dataset.papel || "";
    if (!papel) return;
    await ocupado(b, () => salvarPapel(papel));
  },
});

Object.assign(MUDAR, {
  "rot-switch-auto": async (/** @type {HTMLInputElement} */ el) => {
    const r = await api("roteamento/switch", { switch_auto: el.checked });
    estadoRoteamento = r;
    redesenharRoteamento();
    toast(el.checked ? "Switch Auto ligado." : "Switch Auto desligado.");
  },
  "rot-empresas-isolam": async (/** @type {HTMLInputElement} */ el) => {
    const r = await api("roteamento/switch", { empresas_isolam_api: el.checked });
    estadoRoteamento = r;
    redesenharRoteamento();
    toast("Regra de Empresas atualizada.");
  },
  "rot-fila-ativo": async () => {
    const r = await api("roteamento/fila", { fila: lerFilaDaTela() });
    estadoRoteamento = r;
    redesenharRoteamento();
    toast("Fila atualizada.");
  },
  "rot-papel": async (/** @type {HTMLInputElement} */ el) => {
    const papel = el.dataset.papel || "";
    if (papel) await salvarPapel(papel, el.value);
  },
  "rot-papel-fb": async (/** @type {HTMLInputElement} */ el) => {
    const papel = el.dataset.papel || "";
    if (papel) await salvarPapel(papel, undefined, el.checked);
  },
});
