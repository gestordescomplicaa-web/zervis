import { $, api, botao, cartao, esc, liga, ocupado, sub, toast, vazio } from "../painel.js";
import { ACOES, MUDAR } from "./acoes.js";
import { icone } from "./casca.js";
import { logoMarca } from "./logos.js";

// Central Unificada de Modelos: "Quem faz o quê", Switch Auto (Fila ordenável) e APIs auxiliares.
// CSS carregado sob demanda (ADR 0148/0161) para manter a abertura do painel leve (< 130 KB).
if (!document.getElementById("estilo-central-modelos")) {
  document.head.appendChild(Object.assign(document.createElement("style"), {
    id: "estilo-central-modelos",
    textContent: `
.abas-modelos button { display: inline-flex; align-items: center; gap: 8px; }
.abas-modelos button svg { width: 15px; height: 15px; }
.banner-switch { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap;
  background: linear-gradient(135deg, rgb(70 217 222 / .08), var(--vidro) 55%); border-color: rgb(70 217 222 / .28); }
.banner-switch-esq { display: flex; align-items: center; gap: 14px; min-width: 0; flex: 1; }
.icone-banner { width: 42px; height: 42px; border-radius: 12px; display: grid; place-items: center; flex: none;
  background: var(--realce); color: var(--suave); border: 1px solid var(--borda-forte); }
.icone-banner.ativo { background: var(--acento-suave); color: var(--acento); border-color: rgb(70 217 222 / .4); }
.banner-switch-titulo { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.banner-switch-titulo strong { font-size: 15.5px; }
.banner-switch .nota { margin: 4px 0 0; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.selo-tipo { display: inline-flex; align-items: center; gap: 5px; height: 22px; padding: 0 8px; border-radius: 99px;
  font-size: 11.5px; font-weight: 500; letter-spacing: .01em; border: 1px solid transparent; white-space: nowrap; }
.selo-tipo svg { width: 12px; height: 12px; }
.selo-tipo.tipo-auto { background: rgb(70 217 222 / .14); color: var(--acento); border-color: rgb(70 217 222 / .35); }
.selo-tipo.tipo-assinatura { background: rgb(95 214 160 / .13); color: var(--bom); border-color: rgb(95 214 160 / .32); }
.selo-tipo.tipo-hibrido { background: rgb(245 158 11 / .14); color: #fbbf24; border-color: rgb(245 158 11 / .35); }
.selo-tipo.tipo-api { background: rgb(129 140 248 / .14); color: #a5b4fc; border-color: rgb(129 140 248 / .34); }
.selo-tipo.tipo-gateway { background: rgb(56 189 248 / .13); color: #7dd3fc; border-color: rgb(56 189 248 / .32); }
.selo-tipo.tipo-local { background: rgb(148 163 184 / .14); color: #cbd5e1; border-color: rgb(148 163 184 / .3); }
.grid-papeis { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 14px; margin-bottom: 16px; }
.papel-card { margin: 0; display: flex; flex-direction: column; gap: 12px; transition: border-color .15s; }
.papel-card:hover { border-color: var(--borda-forte); }
.papel-topo { display: flex; align-items: flex-start; gap: 12px; }
.icone-papel { width: 34px; height: 34px; border-radius: 10px; display: grid; place-items: center; flex: none;
  background: var(--acento-suave); color: var(--acento); }
.icone-papel svg { width: 17px; height: 17px; }
.papel-titulo { display: grid; gap: 2px; min-width: 0; }
.papel-titulo h3 { margin: 0; font-size: 14.5px; font-weight: 600; }
.papel-titulo small { color: var(--suave); font-size: 12.5px; line-height: 1.35; }
.em-uso-agora { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 10px; border-radius: 10px;
  background: var(--fundo); border: 1px solid var(--borda); font-size: 13px; }
.papel-controles { display: grid; gap: 10px; margin-top: auto; }
.papel-controles label { display: grid; gap: 4px; font-size: 12.5px; color: var(--suave); }
.papel-extra { align-items: flex-end; }
.lista-fila { display: grid; gap: 8px; }
.item-fila { display: grid; grid-template-columns: auto minmax(200px, 1.4fr) minmax(160px, 1fr) auto; align-items: center; gap: 14px;
  padding: 12px 14px; border-radius: 12px; background: var(--fundo); border: 1px solid var(--borda); transition: border-color .15s, opacity .15s; }
.item-fila:hover { border-color: var(--borda-forte); }
.item-fila.apagado { opacity: .55; }
.fila-ordem { display: flex; align-items: center; gap: 8px; }
.num-ordem { min-width: 28px; font: 600 13px var(--mono); color: var(--acento); text-align: center; }
.fila-setas { display: grid; gap: 2px; }
.fila-setas .icone { width: 24px; height: 22px; padding: 0; display: grid; place-items: center; }
.fila-setas .icone svg { width: 14px; height: 14px; }
.fila-marca { display: flex; align-items: center; gap: 12px; min-width: 0; }
.logo-box { width: 34px; height: 34px; border-radius: 10px; display: grid; place-items: center; flex: none;
  background: var(--vidro-forte); border: 1px solid var(--borda-forte); }
.linha-titulo { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.fila-status { margin-top: 4px; display: flex; align-items: center; gap: 6px; }
.fila-status .etiqueta { display: inline-flex; align-items: center; gap: 4px; }
.fila-status .etiqueta svg { width: 12px; height: 12px; }
.fila-modelo { display: grid; gap: 4px; font-size: 11.5px; color: var(--suave); }
.fila-modelo input { height: 34px; font-size: 12.5px; }
.lista-extras-api { display: grid; gap: 8px; }
.extra-api-item { display: flex; align-items: center; gap: 12px; padding: 10px 12px; border-radius: 11px;
  background: var(--fundo); border: 1px solid var(--borda); flex-wrap: wrap; }
.extra-api-item .texto { flex: 1; min-width: 200px; display: grid; gap: 2px; }
.extra-api-item .texto small { color: var(--suave); font-size: 12.5px; }
@media (max-width: 820px) {
  .item-fila { grid-template-columns: auto minmax(0, 1fr) auto; }
  .fila-modelo { grid-column: 1 / -1; }
}
`,
  }));
}

/** @type {any} */
let estadoRoteamento = null;

/** @type {Record<string, [string, string, string]>} tipo -> [rótulo, ícone lucide, classe] */
const SELO_TIPO = {
  auto: ["Switch Auto", "route", "tipo-auto"],
  assinatura: ["Assinatura", "shield", "tipo-assinatura"],
  hibrido: ["Assinatura · API", "terminal", "tipo-hibrido"],
  api: ["Chave de API", "key-round", "tipo-api"],
  gateway: ["Gateway", "globe", "tipo-gateway"],
  local: ["Local · Grátis", "cpu", "tipo-local"],
};

/** @param {string} tipo */
export function seloTipo(tipo) {
  const [rotulo, ic, cls] = SELO_TIPO[tipo] || ["API", "key-round", "tipo-api"];
  return `<span class="selo-tipo ${cls}">${icone(ic)}<span>${esc(rotulo)}</span></span>`;
}

/** @param {any} r */
export function guardarRoteamento(r) {
  estadoRoteamento = r;
}

/** @param {any} item */
function seloEstadoFila(item) {
  if (item.cooldown) {
    const mins = Math.max(1, Math.ceil((item.cooldown.restante_s || 60) / 60));
    return `<span class="etiqueta alerta">${icone("clock")} Cooldown · ${mins} min</span>`;
  }
  if (item.pronto) return `<span class="etiqueta bom">${icone("circle-check")} Pronto</span>`;
  if ((item.motivo || "").includes("Teto")) return `<span class="etiqueta erro">${esc(item.motivo)}</span>`;
  return `<span class="etiqueta">${esc(item.motivo || "Indisponível")}</span>`;
}

/** @param {any} r */
export function renderQuemFazOQue(r) {
  if (!r) return vazio("Carregando roteamento…");
  const prontos = (r.fila || []).filter((/** @type {any} */ f) => f.ativo && f.pronto);
  const primeiro = prontos[0] || (r.fila || []).find((/** @type {any} */ f) => f.ativo);
  const resumoTopo = `<section class="cartao banner-switch">
    <div class="banner-switch-esq">
      <div class="icone-banner ${r.switch_auto ? "ativo" : ""}">${icone("route")}</div>
      <div>
        <div class="banner-switch-titulo">
          <strong>Switch Auto ${r.switch_auto ? "ligado" : "desligado"}</strong>
          <span class="etiqueta ${r.switch_auto ? "bom" : ""}">${prontos.length} de ${(r.fila || []).length} prontos</span>
        </div>
        <p class="nota">${primeiro
          ? `1º da fila agora: ${logoMarca(primeiro.id, 14)} <strong>${esc(primeiro.nome)}</strong> ${seloTipo(primeiro.tipo)} — se atingir limite ou falhar, troca automaticamente para o próximo.`
          : "Conecte pelo menos uma conta ou chave de API em Contas & Chaves."}</p>
      </div>
    </div>
    <div class="botoes">${botao("Ordenar fila", "modelos-aba", 'data-aba="fila"', "principal")}${botao("Contas e APIs", "modelos-aba", 'data-aba="contas"', "discreta")}</div>
  </section>`;

  const cards = (r.papeis || []).map((/** @type {any} */ p) => {
    const ativo = p.ativo_agora;
    const disponiveis = (r.fila || []).filter((/** @type {any} */ f) => !p.apenas_clis || ["antigravity", "codex", "claude", "opencode"].includes(f.id));
    const valorSelect = p.modo === "fixo" && p.provedor ? p.provedor : "auto";
    const opcoes = [
      `<option value="auto" ${valorSelect === "auto" ? "selected" : ""}>↻ Switch Auto (seguir fila)</option>`,
      ...disponiveis.map((/** @type {any} */ f) => {
        const tag = (SELO_TIPO[f.tipo] || ["API"])[0];
        return `<option value="${esc(f.id)}" ${valorSelect === f.id ? "selected" : ""}>${esc(f.nome)} · ${esc(tag)}${f.pronto ? "" : " (sem acesso)"}</option>`;
      }),
    ].join("");
    const badgeAtivo = ativo
      ? `<div class="em-uso-agora">${logoMarca(ativo.id, 16)}<strong>${esc(ativo.nome)}</strong>${seloTipo(p.modo === "auto" ? "auto" : ativo.tipo)}</div>`
      : `<div class="em-uso-agora"><span class="etiqueta alerta">Nenhum provedor pronto</span></div>`;
    return `<article class="cartao papel-card" data-papel="${esc(p.id)}">
      <div class="papel-topo">
        <span class="icone-papel">${icone(p.icone || "cpu")}</span>
        <div class="papel-titulo">
          <h3>${esc(p.titulo)}</h3>
          <small>${esc(p.descricao)}</small>
        </div>
      </div>
      ${badgeAtivo}
      <div class="papel-controles">
        <label>Provedor
          <select data-mudar="rot-papel" data-papel="${esc(p.id)}">${opcoes}</select>
        </label>
        ${p.modo === "fixo" ? `<div class="linha papel-extra">
          <label>Modelo (opcional)<input class="mono" data-papel-modelo="${esc(p.id)}" value="${esc(p.modelo || "")}" placeholder="Padrão da fila" autocomplete="off" spellcheck="false"></label>
          ${botao("Aplicar", "rot-papel-salvar", `data-papel="${esc(p.id)}"`, "discreta")}
        </div>
        <label class="interruptor"><input type="checkbox" data-mudar="rot-papel-fb" data-papel="${esc(p.id)}" ${p.fallback ? "checked" : ""}> Usar Switch Auto se falhar</label>` : ""}
      </div>
    </article>`;
  }).join("");

  return `${resumoTopo}
    <div class="grid-papeis">${cards}</div>
    ${renderExtrasApi(r.extras_api || [])}`;
}

/** @param {any[]} extras */
export function renderExtrasApi(extras) {
  if (!extras?.length) return "";
  const itens = extras.map((/** @type {any} */ x) => `<div class="extra-api-item">
    <span class="icone-papel">${icone(x.icone || "key-round")}</span>
    <div class="texto">
      <div class="linha-titulo"><strong>${esc(x.nome)}</strong> ${seloTipo(x.tipo || "api")}</div>
      <small>${esc(x.detalhe)}</small>
    </div>
    <div class="botoes">
      <span class="etiqueta ${x.pronto ? "bom" : ""}">${x.pronto ? "Pronto" : "Opcional"}</span>
      ${x.alvo?.startsWith("#cartao-")
        ? botao(x.acao_texto || "Abrir", "modelos-ir-cartao", `data-alvo="${esc(x.alvo)}"`, "discreta")
        : `<a class="acao discreta" href="${esc(x.alvo || "#ajustes")}">${esc(x.acao_texto || "Configurar")}</a>`}
    </div>
  </div>`).join("");
  return cartao("", `<div class="cabeca"><h2>Outras APIs e assinaturas do Zérvis</h2><span class="etiqueta">${extras.filter((e) => e.pronto).length}/${extras.length} ativas</span></div>
    ${sub("Voz, reconhecimento de fala, mídia e apps reunidos no mesmo lugar.")}
    <div class="lista-extras-api">${itens}</div>`);
}

/** @param {any} r */
export function renderFilaSwitch(r) {
  if (!r) return vazio("Carregando fila…");
  const fila = r.fila || [];
  const temCooldown = fila.some((/** @type {any} */ f) => !!f.cooldown);
  const linhas = fila.map((/** @type {any} */ f, /** @type {number} */ i) => `<div class="item-fila ${f.ativo ? "" : "apagado"}" data-fila-id="${esc(f.id)}">
    <div class="fila-ordem">
      <span class="num-ordem">#${i + 1}</span>
      <div class="fila-setas">
        <button type="button" class="icone" data-acao="rot-fila-mover" data-idx="${i}" data-dir="-1" aria-label="Subir ${esc(f.nome)}" ${i === 0 ? "disabled" : ""}>${icone("chevron-up")}</button>
        <button type="button" class="icone" data-acao="rot-fila-mover" data-idx="${i}" data-dir="1" aria-label="Descer ${esc(f.nome)}" ${i === fila.length - 1 ? "disabled" : ""}>${icone("chevron-down")}</button>
      </div>
    </div>
    <div class="fila-marca">
      <span class="logo-box">${logoMarca(f.id, 20)}</span>
      <div>
        <div class="linha-titulo"><strong>${esc(f.nome)}</strong> ${seloTipo(f.tipo)}</div>
        <div class="fila-status">${seloEstadoFila(f)}</div>
      </div>
    </div>
    <label class="fila-modelo"><span>Modelo padrão</span><input class="mono" data-fila-modelo="${esc(f.id)}" value="${esc(f.modelo || "")}" placeholder="Padrão da conta" autocomplete="off" spellcheck="false"></label>
    <div class="fila-ativo">${liga(f.ativo, "rot-fila-ativo", `data-id="${esc(f.id)}"`, `Usar ${f.nome} na fila`)}</div>
  </div>`).join("");

  const hist = r.historico || [];
  const corpoHist = hist.length
    ? `<div class="itens">${hist.map((/** @type {any} */ h) => {
        const hora = h.ts ? new Date(h.ts * 1000).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" }) : "";
        return `<div class="linha-item"><div class="texto"><strong>${esc(h.de)} → ${esc(h.para)}</strong><small>${esc(hora)} · papel ${esc(h.papel)} · motivo: ${esc(h.motivo)}</small></div></div>`;
      }).join("")}</div>`
    : vazio("Nenhuma troca automática registrada desde o último início.");

  return `${cartao("", `<div class="cabeca"><h2>Switch Auto</h2>${liga(r.switch_auto, "rot-switch-auto", "", "Ligar ou desligar Switch Auto")}</div>
      ${sub("Quando um provedor bate limite de uso, bloqueio de acesso ou timeout, entra em cooldown e o Zérvis segue automaticamente para o próximo da fila.")}
      <div class="linha">
        <label class="interruptor"><input type="checkbox" data-mudar="rot-empresas-isolam" ${r.empresas_isolam_api ? "checked" : ""}> Em Empresas com API própria, não cair para assinatura pessoal</label>
        ${botao("Limpar cooldowns", "rot-limpar-cooldown", temCooldown ? "" : "", "discreta")}
      </div>`)}
    ${cartao("", `<div class="cabeca"><h2>Fila de prioridade</h2>${botao("Salvar fila", "rot-fila-salvar", "", "principal")}</div>
      ${sub("Ordem usada em todo o Zérvis (Cérebro, Respostas rápidas, Atendimento, Empresas, Marketing, Tarefas de fundo, Automações e Sessões). APIs pagas começam desligadas até você ativar.")}
      <div class="lista-fila" id="lista-fila-switch">${linhas}</div>`)}
    ${cartao("Histórico de trocas automáticas", corpoHist)}`;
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
