import { ACOES } from "../modulos/acoes.js";
import { PAGINAS, $, api, botao, cabeca, cartao, confirmar, esc, item, mostrar, ocupado, sub, toast, vazio } from "../painel.js";

// As empresas geridas (ADR 0105, 0108 e Harness Corporativo): múltiplos grupos de WhatsApp por
// área (ex.: Financeiro, Design, Estratégia), motor por empresa, conectores MCP / Apps Composio
// escopados por setor, vitrine e limites de tokens por grupo e por empresa.

/** @type {{empresas: any[], pastas: string[], motores?: any[], aprovacoes?: any[]}} */
let ultimo = { empresas: [], pastas: [], motores: [], aprovacoes: [] };
/** @type {any[] | null} */
let gruposWa = null;
/** A empresa em edição ("" = nova), ou null com o formulário fechado. @type {string | null} */
let editando = null;
/** A empresa cuja lista de grupos está aberta, ou null. @type {string | null} */
let gerindoGrupos = null;
/** O grupo em edição dentro de `gerindoGrupos` ("" = novo), ou null. @type {string | null} */
let editandoGrupo = null;

/** @type {Record<string, string>} */
const ROTULO_MODO = {
  vitrine: "Vitrine",
  leitura_conectores: "Leitura de conectores",
  execucao_com_aprovacao: "Execução com aprovação",
};

/** @param {number} n */
function tokens(n) {
  const v = Number(n || 0);
  if (v >= 1_000_000) return `${(v / 1_000_000).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} M`;
  if (v >= 1000) return `${(v / 1000).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} mil`;
  return String(v);
}

/** @param {number} usado @param {number} limite @param {string} periodo */
function resumoCota(usado, limite, periodo) {
  if (!limite) return usado ? `${tokens(usado)} tokens (${periodo})` : "";
  const pct = Math.min(999, Math.round((100 * usado) / limite));
  return `${tokens(usado)} / ${tokens(limite)} tokens ${periodo} (${pct}%)`;
}

/** @param {any} e */
const listaGrupos = (e) => (Array.isArray(e.grupos) ? e.grupos : e.grupo ? [{ id: "geral", chat: e.grupo, nome: e.grupo_nome || "", area: "Geral", modo: "vitrine", ligado: true }] : []);

/** @param {any} e */
const estado = (e) => !listaGrupos(e).length ? ["Sem grupo", ""] : e.ligada ? ["Ligada", "bom"] : ["Desligada", ""];

/** @param {string} motor @param {string} modelo */
function opcoesMotor(motor, modelo) {
  const atual = motor ? `${motor}|${modelo || ""}` : "";
  const grupos = Array.isArray(ultimo.motores) ? ultimo.motores : [];
  let achou = !atual;
  const blocos = grupos.map((gr) => {
    const itens = (gr.itens || []).map((it) => {
      if (it.valor === atual) achou = true;
      return `<option value="${esc(it.valor)}" ${it.valor === atual ? "selected" : ""}>${esc(it.nome)}</option>`;
    }).join("");
    return `<optgroup label="${esc(gr.titulo)}">${itens}</optgroup>`;
  }).join("");
  const extra = atual && !achou ? `<option value="${esc(atual)}" selected>${esc(motor)}${modelo ? ` · ${esc(modelo)}` : ""}</option>` : "";
  return `<option value="" ${!atual ? "selected" : ""}>Padrão do atendimento</option>${extra}${blocos}`;
}

/** @param {any} e */
function linhaEmpresa(e) {
  const [rotulo, classe] = estado(e);
  const gs = listaGrupos(e);
  const resumoGrupos = !gs.length
    ? "Nenhum grupo ligado"
    : gs.length === 1
      ? `Grupo: ${esc(gs[0].area || gs[0].nome || gs[0].chat)}`
      : `${gs.length} grupos: ${gs.map((g) => esc(g.area || g.nome || g.id)).join(", ")}`;
  const c = e.consumo || {};
  const cota = resumoCota(c.tokens_efetivos_mes || 0, e.limite_tokens_mes || 0, "mês");
  const custo = c.custo_usd_mes ? `US$ ${Number(c.custo_usd_mes).toFixed(2)}` : "";
  const motor = e.motor ? `Motor: ${esc(e.motor)}${e.modelo ? ` (${esc(e.modelo)})` : ""}` : "";
  const detalhes = [
    resumoGrupos,
    e.pasta ? `Projeto: ${esc(e.pasta)}` : "",
    motor,
    `Vitrine: ${e.publicados} ${e.publicados === 1 ? "arquivo" : "arquivos"}`,
    cota,
    custo,
  ].filter(Boolean).join(" · ");
  const botoes =
    botao("Grupos", "empresa-grupos", `data-id="${esc(e.id)}"`, "discreta")
    + botao("Editar", "empresa-editar", `data-id="${esc(e.id)}"`, "discreta")
    + botao("Remover", "empresa-remover", `data-id="${esc(e.id)}"`, "discreta");
  return item(`${esc(e.nome)} <span class="etiqueta ${classe}">${rotulo}</span>`, detalhes, botoes);
}

/** @param {string} chatAtual @param {string} nomeAtual */
function opcoesGrupoWa(chatAtual, nomeAtual) {
  if (gruposWa === null) {
    return `<option value="${esc(chatAtual)}">${esc(nomeAtual || (chatAtual ? chatAtual : "Carregando grupos…"))}</option>`;
  }
  return `<option value="">Nenhum</option>${gruposWa.map((g) => {
    const usado = g.empresa && g.chat !== chatAtual;
    const dono = g.area ? `${g.empresa} · ${g.area}` : g.empresa;
    return `<option value="${esc(g.chat)}" data-nome="${esc(g.nome)}" ${g.chat === chatAtual ? "selected" : ""} ${usado ? "disabled" : ""}>${esc(g.nome || g.chat)} (${g.participantes})${usado ? ` · ${esc(dono)}` : ""}</option>`;
  }).join("")}`;
}

function formulario() {
  const e = ultimo.empresas.find((x) => x.id === editando) || { nome: "", grupo: "", grupo_nome: "", pasta: "", ligada: false, sobre: "", limite_tokens_mes: 0, motor: "", modelo: "", grupos: [] };
  const multi = listaGrupos(e).length > 1;
  const pastas = [...new Set([e.pasta, ...ultimo.pastas].filter(Boolean))];
  const campoGrupo = multi
    ? `<label>Grupos configurados<input value="${listaGrupos(e).length} grupos (gerencie no botão Grupos)" disabled></label>`
    : `<label>Grupo do WhatsApp<select id="empresa-grupo">${opcoesGrupoWa(e.grupo || "", e.grupo_nome || "")}</select></label>`;
  return cartao(editando ? "Editar empresa" : "Nova empresa", `
  <div class="campos">
    <label>Nome<input id="empresa-nome" value="${esc(e.nome)}" maxlength="60" autocomplete="off"></label>
    ${campoGrupo}
    <label>Projeto<select id="empresa-pasta"><option value="">Nenhum</option>${pastas.map((p) => `<option value="${esc(p)}" ${p === e.pasta ? "selected" : ""}>${esc(p)}</option>`).join("")}</select></label>
    <label>Motor / modelo<select id="empresa-motor">${opcoesMotor(e.motor || "", e.modelo || "")}</select></label>
    <label>Limite mensal de tokens (0 = livre)<input id="empresa-limite-mes" type="number" min="0" step="1000" value="${Number(e.limite_tokens_mes || 0)}"></label>
    <label class="interruptor"><input type="checkbox" id="empresa-ligada" ${e.ligada ? "checked" : ""}> Ligada</label>
    <label class="largo">O que os grupos podem saber<textarea id="empresa-sobre" rows="6" maxlength="8000" placeholder="Serviços, horários, políticas e perguntas frequentes da empresa.">${esc(e.sobre || "")}</textarea></label>
  </div>
  ${sub("Ligada: responde nos grupos ativos quando mencionada (@Zé ou resposta). Sem motor fixo, segue o Switch Auto configurado em <a href=\"#modelos\">Modelos</a>.")}
  <div class="linha">${botao("Salvar", "empresa-salvar", "", "principal")}${botao("Cancelar", "empresa-cancelar", "", "discreta")}</div>
  <p class="resultado" id="resultado-empresa"></p>`);
}

/** @param {any} e */
function painelGrupos(e) {
  const gs = listaGrupos(e);
  const linhas = gs.length
    ? gs.map((g) => {
      const c = g.consumo || {};
      const cDia = resumoCota(c.tokens_efetivos_dia || 0, g.limite_tokens_dia || 0, "hoje");
      const cMes = resumoCota(c.tokens_efetivos_mes || 0, g.limite_tokens_mes || 0, "mês");
      const custo = c.custo_usd_mes ? `US$ ${Number(c.custo_usd_mes).toFixed(2)}` : "";
      const restrito = Array.isArray(g.autorizados) && g.autorizados.length ? `${g.autorizados.length} autorizados` : "Todos os membros";
      const mcps = Array.isArray(g.conectores) && g.conectores.length ? `MCP: ${g.conectores.map(esc).join(", ")}` : "";
      const apps = Array.isArray(g.apps) && g.apps.length ? `Apps: ${g.apps.map(esc).join(", ")}` : "";
      const detalhes = [
        g.nome ? `WhatsApp: ${esc(g.nome)}` : esc(g.chat),
        ROTULO_MODO[g.modo] || esc(g.modo || "vitrine"),
        mcps,
        apps,
        restrito,
        cDia,
        cMes,
        custo,
      ].filter(Boolean).join(" · ");
      const etiqueta = g.ligado ? `<span class="etiqueta bom">Ativo</span>` : `<span class="etiqueta">Pausado</span>`;
      const botoes =
        botao("Editar", "empresa-grupo-editar", `data-empresa="${esc(e.id)}" data-grupo="${esc(g.id)}"`, "discreta")
        + botao("Remover", "empresa-grupo-remover", `data-empresa="${esc(e.id)}" data-grupo="${esc(g.id)}"`, "discreta");
      return item(`${esc(g.area || g.nome || g.id)} ${etiqueta}`, detalhes, botoes);
    }).join("")
    : vazio("Nenhum grupo configurado nesta empresa.");

  const formGrupo = editandoGrupo === null ? "" : formularioGrupo(e);
  return cartao(
    `Grupos de ${esc(e.nome)}`,
    `${sub("Separe a empresa por áreas (ex.: Financeiro, Design, Estratégia), com conectores e cota de tokens independentes por grupo.")}
    <div class="linha" style="margin-bottom:12px">${botao("Adicionar grupo", "empresa-grupo-novo", `data-empresa="${esc(e.id)}"`, "principal")}${botao("Fechar", "empresa-grupos-fechar", "", "discreta")}</div>
    ${formGrupo}
    <div class="lista">${linhas}</div>`,
  );
}

/** @param {any} e @param {any} g */
function blocoRecursos(e, g) {
  const rec = e.recursos || { conectores: [], apps: [] };
  const mcpsSel = new Set(Array.isArray(g.conectores) ? g.conectores : []);
  const appsSel = new Set(Array.isArray(g.apps) ? g.apps : []);
  const mcps = Array.isArray(rec.conectores) ? rec.conectores : [];
  const apps = Array.isArray(rec.apps) ? rec.apps : [];
  if (!e.pasta) {
    return `<div class="largo">${sub("Vincule um projeto à empresa para liberar Conectores MCP e Apps Composio por grupo.")}</div>`;
  }
  const listaMcp = mcps.length
    ? mcps.map((c) => `<label class="interruptor"><input type="checkbox" name="grupo-conector" value="${esc(c.id)}" ${mcpsSel.has(c.id) ? "checked" : ""}> ${esc(c.id)} (${Number(c.livres || 0)} leituras)</label>`).join("")
    : `<span class="sub">Nenhum conector MCP vinculado ao projeto.</span>`;
  const listaApps = apps.length
    ? apps.map((a) => `<label class="interruptor"><input type="checkbox" name="grupo-app" value="${esc(a.id)}" ${appsSel.has(a.id) ? "checked" : ""}> ${esc(a.nome || a.id)}</label>`).join("")
    : `<span class="sub">Nenhum app Composio conectado ao projeto.</span>`;
  return `<div class="largo"><strong style="display:block;margin-bottom:6px">Conectores MCP liberados neste setor</strong><div class="linha" style="flex-wrap:wrap;gap:12px">${listaMcp}</div></div>
  <div class="largo"><strong style="display:block;margin-bottom:6px">Apps Composio liberados neste setor</strong><div class="linha" style="flex-wrap:wrap;gap:12px">${listaApps}</div></div>`;
}

/** @param {any} e */
function formularioGrupo(e) {
  const g = listaGrupos(e).find((x) => x.id === editandoGrupo) || {
    id: "", chat: "", nome: "", area: "", instrucoes: "", modo: "vitrine",
    conectores: [], apps: [],
    limite_tokens_dia: 0, limite_tokens_mes: 0, limite_hora: 20, acao_limite: "bloquear",
    autorizados: [], ligado: true,
  };
  const aut = Array.isArray(g.autorizados) ? g.autorizados.join(", ") : "";
  return `<div class="cartao" style="margin:12px 0">
    <strong>${editandoGrupo ? "Editar grupo" : "Novo grupo"}</strong>
    <div class="campos" style="margin-top:10px">
      <label>Grupo do WhatsApp<select id="grupo-chat">${opcoesGrupoWa(g.chat || "", g.nome || "")}</select></label>
      <label>Área / setor<input id="grupo-area" value="${esc(g.area || "")}" maxlength="40" placeholder="Financeiro, Design, Estratégia"></label>
      <label>Modo<select id="grupo-modo">
        <option value="vitrine" ${g.modo === "vitrine" ? "selected" : ""}>Vitrine (somente leitura)</option>
        <option value="leitura_conectores" ${g.modo === "leitura_conectores" ? "selected" : ""}>Leitura de conectores (MCP e Apps)</option>
        <option value="execucao_com_aprovacao" ${g.modo === "execucao_com_aprovacao" ? "selected" : ""}>Execução com aprovação</option>
      </select></label>
      <label>Limite diário de tokens (0 = livre)<input id="grupo-limite-dia" type="number" min="0" step="1000" value="${Number(g.limite_tokens_dia || 0)}"></label>
      <label>Limite mensal de tokens (0 = livre)<input id="grupo-limite-mes" type="number" min="0" step="1000" value="${Number(g.limite_tokens_mes || 0)}"></label>
      <label>Ao atingir o limite<select id="grupo-acao-limite">
        <option value="bloquear" ${g.acao_limite !== "avisar" ? "selected" : ""}>Bloquear novas respostas</option>
        <option value="avisar" ${g.acao_limite === "avisar" ? "selected" : ""}>Apenas avisar o gestor</option>
      </select></label>
      <label>Respostas por hora<input id="grupo-limite-hora" type="number" min="1" max="200" value="${Number(g.limite_hora || 20)}"></label>
      <label>Números autorizados (opcional)<input id="grupo-autorizados" value="${esc(aut)}" placeholder="5511999990000, 5511988887777"></label>
      <label class="interruptor"><input type="checkbox" id="grupo-ligado" ${g.ligado !== false ? "checked" : ""}> Ativo</label>
      ${blocoRecursos(e, g)}
      <label class="largo">Instruções da área<textarea id="grupo-instrucoes" rows="4" maxlength="2000" placeholder="Foco e regras específicas para este grupo (ex.: conciliação bancária, formato de resposta).">${esc(g.instrucoes || "")}</textarea></label>
    </div>
    ${sub("Execução com aprovação: leituras rodam direto nos conectores e apps do setor; toda escrita exige aprovação no painel.")}
    <div class="linha">${botao("Salvar grupo", "empresa-grupo-salvar", `data-empresa="${esc(e.id)}"`, "principal")}${botao("Cancelar", "empresa-grupo-cancelar", "", "discreta")}</div>
    <p class="resultado" id="resultado-grupo"></p>
  </div>`;
}

function blocoAprovacoes() {
  const lista = Array.isArray(ultimo.aprovacoes) ? ultimo.aprovacoes : [];
  if (!lista.length) return "";
  const linhas = lista.map((a) => {
    const botoes =
      botao("Aprovar", "empresa-aprovacao", `data-id="${esc(a.id)}" data-aprovar="1"`, "principal")
      + botao("Negar", "empresa-aprovacao", `data-id="${esc(a.id)}" data-aprovar="0"`, "discreta");
    return item(`${esc(a.origem || "Empresa")} <span class="etiqueta">Aguardando</span>`, esc(a.descricao || ""), botoes);
  }).join("");
  return cartao("Aprovações pendentes", `${sub("Ações de escrita solicitadas por grupos no modo Execução com aprovação.")}<div class="lista">${linhas}</div>`);
}

function desenhar() {
  const lugar = $("empresas");
  if (!lugar) return;
  const lista = ultimo.empresas.length ? ultimo.empresas.map(linhaEmpresa).join("") : vazio("Nenhuma empresa cadastrada.");
  const empGrupos = gerindoGrupos ? ultimo.empresas.find((x) => x.id === gerindoGrupos) : null;
  lugar.innerHTML =
    blocoAprovacoes()
    + (editando === null ? "" : formulario())
    + (empGrupos ? painelGrupos(empGrupos) : "")
    + cartao("", `<div class="lista">${lista}</div>`);
}

/** Os grupos do número do Zé, uma vez por abertura do formulário. */
async function carregarGrupos(alvoResultado = "resultado-empresa") {
  try {
    gruposWa = (await api("empresas/grupos", {})).grupos;
    desenhar();
  } catch (erro) {
    gruposWa = [];
    desenhar();
    mostrar(alvoResultado, false, erro.message);
  }
}

/** @param {string} id */
function abrir(id) {
  editando = id;
  gerindoGrupos = null;
  editandoGrupo = null;
  gruposWa = null;
  desenhar();
  $("empresa-nome")?.focus();
  carregarGrupos("resultado-empresa");
}

PAGINAS.empresas = async () => {
  ultimo = await api("empresas");
  editando = null;
  gerindoGrupos = null;
  editandoGrupo = null;
  return `${cabeca("Empresas", botao("Adicionar empresa", "empresa-nova", "", "principal"))}${sub("Empresas geridas, grupos de WhatsApp por área, conectores e cotas de tokens.")}<div id="empresas">${blocoAprovacoes()}${cartao("", `<div class="lista">${ultimo.empresas.length ? ultimo.empresas.map(linhaEmpresa).join("") : vazio("Nenhuma empresa cadastrada.")}</div>`)}</div>`;
};

Object.assign(ACOES, {
  "empresa-aprovacao": async (/** @type {HTMLButtonElement} */ b) => {
    const id = b.dataset.id || "";
    const aprovar = b.dataset.aprovar === "1";
    try {
      const res = await ocupado(b, () => api("conversa/aprovacao", { id, aprovar }));
      toast(res.aviso);
      ultimo = await api("empresas");
      desenhar();
    } catch (erro) { toast(erro.message); }
  },
  "empresa-nova": () => abrir(""),
  "empresa-editar": (/** @type {HTMLButtonElement} */ b) => abrir(b.dataset.id || ""),
  "empresa-cancelar": () => { editando = null; desenhar(); },
  "empresa-grupos": (/** @type {HTMLButtonElement} */ b) => {
    editando = null;
    gerindoGrupos = b.dataset.id || null;
    editandoGrupo = null;
    desenhar();
  },
  "empresa-grupos-fechar": () => { gerindoGrupos = null; editandoGrupo = null; desenhar(); },
  "empresa-grupo-novo": (/** @type {HTMLButtonElement} */ b) => {
    gerindoGrupos = b.dataset.empresa || gerindoGrupos;
    editandoGrupo = "";
    gruposWa = null;
    desenhar();
    carregarGrupos("resultado-grupo");
  },
  "empresa-grupo-editar": (/** @type {HTMLButtonElement} */ b) => {
    gerindoGrupos = b.dataset.empresa || gerindoGrupos;
    editandoGrupo = b.dataset.grupo || "";
    gruposWa = null;
    desenhar();
    carregarGrupos("resultado-grupo");
  },
  "empresa-grupo-cancelar": () => { editandoGrupo = null; desenhar(); },
  "empresa-grupo-salvar": async (/** @type {HTMLButtonElement} */ b) => {
    const sel = /** @type {HTMLSelectElement} */ ($("grupo-chat"));
    const escolhido = sel?.selectedOptions[0];
    const conectores = [...document.querySelectorAll('input[name="grupo-conector"]:checked')].map((el) => /** @type {HTMLInputElement} */ (el).value);
    const apps = [...document.querySelectorAll('input[name="grupo-app"]:checked')].map((el) => /** @type {HTMLInputElement} */ (el).value);
    const dados = {
      empresa_id: b.dataset.empresa || gerindoGrupos || "",
      grupo_id: editandoGrupo || "",
      chat: sel?.value || "",
      nome: escolhido?.dataset.nome || escolhido?.textContent || "",
      area: /** @type {HTMLInputElement} */ ($("grupo-area")).value,
      modo: /** @type {HTMLSelectElement} */ ($("grupo-modo")).value,
      conectores,
      apps,
      limite_tokens_dia: Number(/** @type {HTMLInputElement} */ ($("grupo-limite-dia")).value || 0),
      limite_tokens_mes: Number(/** @type {HTMLInputElement} */ ($("grupo-limite-mes")).value || 0),
      acao_limite: /** @type {HTMLSelectElement} */ ($("grupo-acao-limite")).value,
      limite_hora: Number(/** @type {HTMLInputElement} */ ($("grupo-limite-hora")).value || 20),
      autorizados: /** @type {HTMLInputElement} */ ($("grupo-autorizados")).value,
      ligado: /** @type {HTMLInputElement} */ ($("grupo-ligado")).checked,
      instrucoes: /** @type {HTMLTextAreaElement} */ ($("grupo-instrucoes")).value,
    };
    try {
      ultimo = await ocupado(b, () => api("empresas/grupo/salvar", dados));
      editandoGrupo = null;
      desenhar();
    } catch (erro) { mostrar("resultado-grupo", false, erro.message); }
  },
  "empresa-grupo-remover": (/** @type {HTMLButtonElement} */ b) => confirmar(b, "Remover grupo da empresa?", async () => {
    ultimo = await api("empresas/grupo/remover", { empresa_id: b.dataset.empresa, grupo_id: b.dataset.grupo });
    if (editandoGrupo === b.dataset.grupo) editandoGrupo = null;
    desenhar();
  }),
  "empresa-salvar": async (/** @type {HTMLButtonElement} */ b) => {
    const sel = /** @type {HTMLSelectElement | null} */ ($("empresa-grupo"));
    const escolhido = sel?.selectedOptions[0];
    const motorSel = /** @type {HTMLSelectElement | null} */ ($("empresa-motor"));
    const [motor, modelo] = (motorSel?.value || "").split("|");
    /** @type {Record<string, unknown>} */
    const dados = {
      id: editando || "",
      nome: /** @type {HTMLInputElement} */ ($("empresa-nome")).value,
      pasta: /** @type {HTMLSelectElement} */ ($("empresa-pasta")).value,
      motor: motor || "",
      modelo: modelo || "",
      limite_tokens_mes: Number(/** @type {HTMLInputElement} */ ($("empresa-limite-mes")).value || 0),
      ligada: /** @type {HTMLInputElement} */ ($("empresa-ligada")).checked,
      sobre: /** @type {HTMLTextAreaElement} */ ($("empresa-sobre")).value,
    };
    if (sel) {
      dados.grupo = sel.value;
      dados.grupo_nome = escolhido?.dataset.nome || escolhido?.textContent || "";
    }
    try {
      ultimo = await ocupado(b, () => api("empresas/salvar", dados));
      editando = null;
      desenhar();
    } catch (erro) { mostrar("resultado-empresa", false, erro.message); }
  },
  "empresa-remover": (/** @type {HTMLButtonElement} */ b) => confirmar(b, "Remover do cadastro?", async () => {
    ultimo = await api("empresas/remover", { id: b.dataset.id });
    if (editando === b.dataset.id) editando = null;
    if (gerindoGrupos === b.dataset.id) { gerindoGrupos = null; editandoGrupo = null; }
    desenhar();
  }),
});
