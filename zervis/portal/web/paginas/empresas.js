import { ACOES } from "../modulos/acoes.js";
import { acoesRecursosEmpresa, blocoAprovacoes, garantirEstiloEmpresas, listaGrupos, opcoesGrupoWa, resumoCota, workspaceEmpresa } from "../modulos/empresas-grupos.js";
import { abaMemoria, acoesMemoriaEmpresa } from "../modulos/empresas-memoria.js";
import { acoesPainelEmpresa, painelEmpresa } from "../modulos/empresas-painel.js";
import { PAGINAS, $, api, botao, cabeca, cartao, confirmar, esc, item, mostrar, ocupado, sub, toast, vazio } from "../painel.js";

// As empresas geridas (ADR 0105, 0108 e Harness Corporativo): workspace unificado com abas
// (Grupos e acessos, MCP e Apps, Dados da empresa, Relatórios e histórico).

/** @type {{empresas: any[], pastas: string[], motores?: any[], aprovacoes?: any[]}} */
let ultimo = { empresas: [], pastas: [], motores: [], aprovacoes: [] };
/** @type {any} */
let estadoTg = { configurado: false, ativo: false, bot_username: "", bot_nome: "", chats_pessoais: [], grupos_vistos: [], pendentes: [] };
/** @type {any[] | null} */
let gruposWa = null;
/** Empresa aberta no workspace ("" = criando nova, null = nenhuma aberta). @type {string | null} */
let empresaAberta = null;
/** Aba ativa dentro do workspace: "grupos" | "recursos" | "dados" | "painel". */
let abaEmpresa = "grupos";
/** O grupo em edição dentro da aba Grupos ("" = novo, null = fechado). @type {string | null} */
let editandoGrupo = null;
/** @type {any | null} */
let historicoAtual = null;
let carregandoPainel = false;
/** @type {any | null} */
let memoriaAtual = null;
let carregandoMemoria = false;
/** @type {any[] | null} */
let catalogoApps = null;
let ouvinteAutoModo = false;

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
  const cotaSem = e.limite_tokens_semana ? resumoCota(c.tokens_efetivos_semana || 0, e.limite_tokens_semana, "sem.") : "";
  const cota = resumoCota(c.tokens_efetivos_mes || 0, e.limite_tokens_mes || 0, "mês");
  const custo = c.custo_usd_mes ? `US$ ${Number(c.custo_usd_mes).toFixed(2)}` : "";
  const motor = e.motor ? `Motor: ${esc(e.motor)}${e.modelo ? ` (${esc(e.modelo)})` : ""}` : "";
  const detalhes = [
    resumoGrupos,
    e.pasta ? `Projeto: ${esc(e.pasta)}` : "",
    motor,
    `Vitrine: ${e.publicados} ${e.publicados === 1 ? "arquivo" : "arquivos"}`,
    Number(e.memorias_total || 0) > 0 ? `Memória: ${Number(e.memorias_total)}` : "",
    cotaSem,
    cota,
    custo,
  ].filter(Boolean).join(" · ");
  const botoes =
    botao("Painel", "empresa-painel", `data-id="${esc(e.id)}"`, "discreta")
    + botao("Grupos", "empresa-grupos", `data-id="${esc(e.id)}"`, "discreta")
    + botao("Editar", "empresa-editar", `data-id="${esc(e.id)}"`, "discreta")
    + botao("Remover", "empresa-remover", `data-id="${esc(e.id)}"`, "discreta");
  return item(`${esc(e.nome)} <span class="etiqueta ${classe}">${rotulo}</span>`, detalhes, botoes);
}

/** @param {any | null} e */
function camposDadosEmpresa(e) {
  const dados = e || { nome: "", grupo: "", grupo_nome: "", pasta: "", ligada: false, sobre: "", limite_tokens_semana: 0, limite_tokens_mes: 0, motor: "", modelo: "", grupos: [] };
  const multi = listaGrupos(dados).length > 1;
  const pastas = [...new Set([dados.pasta, ...ultimo.pastas].filter(Boolean))];
  const campoGrupo = multi
    ? `<label>Grupos configurados<input value="${listaGrupos(dados).length} grupos (gerencie na aba Grupos e acessos)" disabled></label>`
    : `<label>Grupo do WhatsApp<select id="empresa-grupo">${opcoesGrupoWa(gruposWa, dados.grupo || "", dados.grupo_nome || "")}</select></label>`;
  return `<div class="emp-campos">
    <label>Nome<input id="empresa-nome" value="${esc(dados.nome)}" maxlength="60" autocomplete="off"></label>
    ${campoGrupo}
    <label>Projeto (opcional)<select id="empresa-pasta"><option value="">Automático (isolado na empresa)</option>${pastas.map((p) => `<option value="${esc(p)}" ${p === dados.pasta ? "selected" : ""}>${esc(p)}</option>`).join("")}</select></label>
    <label>Motor / modelo<select id="empresa-motor">${opcoesMotor(dados.motor || "", dados.modelo || "")}</select></label>
    <label>Limite semanal de tokens (0 = livre)<input id="empresa-limite-semana" type="number" min="0" step="1000" value="${Number(dados.limite_tokens_semana || 0)}"></label>
    <label>Limite mensal de tokens (0 = livre)<input id="empresa-limite-mes" type="number" min="0" step="1000" value="${Number(dados.limite_tokens_mes || 0)}"></label>
    <label class="interruptor"><input type="checkbox" id="empresa-ligada" ${dados.ligada ? "checked" : ""}> Empresa ligada</label>
    <label class="largo">O que os grupos podem saber (Vitrine)<textarea id="empresa-sobre" rows="6" maxlength="8000" placeholder="Serviços, horários, políticas e perguntas frequentes da empresa.">${esc(dados.sobre || "")}</textarea></label>
  </div>
  ${sub("Sem motor fixo, segue o Switch Auto de <a href=\"#modelos\">Modelos</a>. Para conectar MCP e Apps ou liberar leitura/execução, use as abas <b>MCP e Apps</b> e <b>Grupos e acessos</b> acima.")}
  <div class="linha">${botao("Salvar", "empresa-salvar", "", "principal")}${e ? "" : botao("Cancelar", "empresa-cancelar", "", "discreta")}</div>
  <p class="resultado" id="resultado-empresa"></p>`;
}

function rodapeCanais() {
  const statusTg = estadoTg.ativo
    ? `Bot do Telegram ativo (@${esc(estadoTg.bot_username || "bot")}).`
    : "Conecte WhatsApp ou o bot do Telegram em Canais para ligar novos grupos.";
  return `<p class="nota">${statusTg} <a href="#canais" data-abrir-canal="telegram">Abrir Canais →</a></p>`;
}

function desenhar() {
  const lugar = $("empresas");
  if (!lugar) return;
  const lista = ultimo.empresas.length ? ultimo.empresas.map(linhaEmpresa).join("") : vazio("Nenhuma empresa cadastrada. Clique em “Adicionar empresa” acima para configurar grupos, vitrine e memória isolada.");
  let topo = "";
  if (empresaAberta === "") {
    topo = cartao("Nova empresa", camposDadosEmpresa(null));
  } else if (empresaAberta) {
    const emp = ultimo.empresas.find((x) => x.id === empresaAberta);
    if (emp) {
      topo = workspaceEmpresa(emp, abaEmpresa, {
        editandoGrupo,
        gruposWa,
        catalogoApps,
        formDados: camposDadosEmpresa(emp),
        blocoPainel: painelEmpresa(emp, historicoAtual, carregandoPainel, true),
        blocoMemoria: abaMemoria(emp, memoriaAtual, carregandoMemoria),
      });
    }
  }
  lugar.innerHTML =
    blocoAprovacoes(ultimo.aprovacoes)
    + topo
    + cartao("", `<div class="lista">${lista}</div>`)
    + rodapeCanais();
}

/** Atualiza só o `<select>` de grupos do WhatsApp sem redesenhar nem perder o que já foi marcado. */
async function carregarGrupos(alvoResultado = "resultado-empresa") {
  try {
    gruposWa = (await api("empresas/grupos", {})).grupos;
    const selGrupo = /** @type {HTMLSelectElement | null} */ ($("grupo-chat"));
    const selEmp = /** @type {HTMLSelectElement | null} */ ($("empresa-grupo"));
    const alvo = selGrupo || selEmp;
    if (alvo) {
      const atual = alvo.value;
      const nomeAtual = alvo.selectedOptions[0]?.dataset.nome || alvo.selectedOptions[0]?.textContent || "";
      alvo.innerHTML = opcoesGrupoWa(gruposWa, atual, nomeAtual);
    }
  } catch (erro) {
    gruposWa = [];
    mostrar(alvoResultado, false, erro.message);
  }
}

/** @param {string} id */
async function carregarHistorico(id) {
  historicoAtual = null;
  carregandoPainel = true;
  desenhar();
  try {
    historicoAtual = await api("empresas/historico", { id });
  } catch (erro) {
    toast(erro.message);
  } finally {
    carregandoPainel = false;
    desenhar();
  }
}

/** @param {string} id */
async function carregarMemoria(id) {
  memoriaAtual = null;
  carregandoMemoria = true;
  desenhar();
  try {
    memoriaAtual = await api("empresas/memoria/listar", { id });
  } catch (erro) {
    toast(erro.message);
  } finally {
    carregandoMemoria = false;
    desenhar();
  }
}

/** @param {string} id @param {string} aba */
function abrirEmpresa(id, aba) {
  empresaAberta = id;
  abaEmpresa = aba;
  editandoGrupo = null;
  historicoAtual = null;
  carregandoPainel = false;
  memoriaAtual = null;
  carregandoMemoria = false;
  catalogoApps = null;
  desenhar();
  $("workspace-empresa")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function garantirOuvinteAutoModo() {
  if (ouvinteAutoModo) return;
  ouvinteAutoModo = true;
  document.addEventListener("click", (ev) => {
    const link = /** @type {HTMLElement | null} */ (/** @type {HTMLElement} */ (ev.target).closest?.("[data-abrir-canal]"));
    if (link?.dataset.abrirCanal) {
      try { localStorage.setItem("ze.canais-aba", link.dataset.abrirCanal); } catch { /* vale só agora */ }
    }
  });
  document.addEventListener("change", (ev) => {
    const alvo = /** @type {HTMLInputElement | null} */ (ev.target);
    if (!alvo || alvo.type !== "checkbox" || !alvo.checked) return;
    if (alvo.name !== "grupo-conector" && alvo.name !== "grupo-app") return;
    const vitrine = /** @type {HTMLInputElement | null} */ (document.querySelector('input[name="grupo-modo"][value="vitrine"]'));
    const leitura = /** @type {HTMLInputElement | null} */ (document.querySelector('input[name="grupo-modo"][value="leitura_conectores"]'));
    if (vitrine?.checked && leitura) {
      leitura.checked = true;
      toast("Modo ajustado para Leitura de MCP e Apps.");
    }
  });
}

PAGINAS.empresas = async () => {
  garantirEstiloEmpresas();
  garantirOuvinteAutoModo();
  [ultimo, estadoTg] = await Promise.all([api("empresas"), api("telegram")]);
  empresaAberta = null;
  abaEmpresa = "grupos";
  editandoGrupo = null;
  historicoAtual = null;
  carregandoPainel = false;
  memoriaAtual = null;
  carregandoMemoria = false;
  catalogoApps = null;
  return `${cabeca("Empresas", botao("Adicionar empresa", "empresa-nova", "", "principal"))}${sub("Gerencie cada empresa num só lugar: grupos de WhatsApp e Telegram, conectores MCP, Apps Composio, permissões e relatórios.")}<div id="empresas">${blocoAprovacoes(ultimo.aprovacoes)}${cartao("", `<div class="lista">${ultimo.empresas.length ? ultimo.empresas.map(linhaEmpresa).join("") : vazio("Nenhuma empresa cadastrada. Clique em “Adicionar empresa” acima para configurar grupos, vitrine e memória isolada.")}</div>`)}${rodapeCanais()}</div>`;
};

Object.assign(ACOES, acoesRecursosEmpresa({
  atualizar: (dados) => { ultimo = dados; desenhar(); },
  setCatalogo: (lista) => { catalogoApps = lista; desenhar(); },
  recarregar: async () => { ultimo = await api("empresas"); desenhar(); },
}), acoesPainelEmpresa({
  empresaId: () => empresaAberta || "",
  setHistorico: (h) => { historicoAtual = h; desenhar(); },
  aposApagar: async () => {
    ultimo = await api("empresas");
    historicoAtual = null;
    empresaAberta = null;
    editandoGrupo = null;
    desenhar();
  },
}), acoesMemoriaEmpresa({
  empresaId: () => empresaAberta || "",
  setMemoria: (m) => { memoriaAtual = m; desenhar(); },
  atualizarTotal: (id, total) => {
    const emp = ultimo.empresas.find((x) => x.id === id);
    if (emp) emp.memorias_total = total;
  },
}), {
  "empresa-fechar": () => { empresaAberta = null; editandoGrupo = null; memoriaAtual = null; desenhar(); },
  "empresa-cancelar": () => { empresaAberta = null; desenhar(); },
  "empresa-aba": (/** @type {HTMLButtonElement} */ b) => {
    const nova = b.dataset.aba || "grupos";
    abaEmpresa = nova;
    if (nova !== "grupos") editandoGrupo = null;
    if (nova === "painel" && empresaAberta && !historicoAtual) {
      carregarHistorico(empresaAberta);
      return;
    }
    if (nova === "memoria" && empresaAberta && !memoriaAtual) {
      carregarMemoria(empresaAberta);
      return;
    }
    desenhar();
    if (nova === "dados" && gruposWa === null) carregarGrupos("resultado-empresa");
  },
  "empresa-painel": (/** @type {HTMLButtonElement} */ b) => {
    const id = b.dataset.id || "";
    abrirEmpresa(id, "painel");
    carregarHistorico(id);
  },
  "empresa-painel-fechar": () => { empresaAberta = null; historicoAtual = null; desenhar(); },
  "empresa-grupos": (/** @type {HTMLButtonElement} */ b) => abrirEmpresa(b.dataset.id || "", "grupos"),
  "empresa-grupos-fechar": () => { empresaAberta = null; editandoGrupo = null; desenhar(); },
  "empresa-nova": () => {
    empresaAberta = "";
    abaEmpresa = "dados";
    editandoGrupo = null;
    gruposWa = null;
    desenhar();
    $("empresa-nome")?.focus();
    carregarGrupos("resultado-empresa");
  },
  "empresa-editar": (/** @type {HTMLButtonElement} */ b) => {
    abrirEmpresa(b.dataset.id || "", "dados");
    gruposWa = null;
    carregarGrupos("resultado-empresa");
  },
  "empresa-grupo-novo": (/** @type {HTMLButtonElement} */ b) => {
    empresaAberta = b.dataset.empresa || empresaAberta;
    abaEmpresa = "grupos";
    editandoGrupo = "";
    gruposWa = null;
    desenhar();
    $("form-grupo-empresa")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    carregarGrupos("resultado-grupo");
  },
  "empresa-grupo-editar": (/** @type {HTMLButtonElement} */ b) => {
    empresaAberta = b.dataset.empresa || empresaAberta;
    abaEmpresa = "grupos";
    editandoGrupo = b.dataset.grupo || "";
    gruposWa = null;
    desenhar();
    $("form-grupo-empresa")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    carregarGrupos("resultado-grupo");
  },
  "empresa-grupo-cancelar": () => { editandoGrupo = null; desenhar(); },
  "empresa-grupo-salvar": async (/** @type {HTMLButtonElement} */ b) => {
    const sel = /** @type {HTMLSelectElement} */ ($("grupo-chat"));
    const escolhido = sel?.selectedOptions[0];
    const modoEl = /** @type {HTMLInputElement | null} */ (document.querySelector('input[name="grupo-modo"]:checked'));
    const conectores = [...document.querySelectorAll('input[name="grupo-conector"]:checked')].map((el) => /** @type {HTMLInputElement} */ (el).value);
    const apps = [...document.querySelectorAll('input[name="grupo-app"]:checked')].map((el) => /** @type {HTMLInputElement} */ (el).value);
    const dados = {
      empresa_id: b.dataset.empresa || empresaAberta || "",
      grupo_id: editandoGrupo || "",
      chat: sel?.value || "",
      nome: escolhido?.dataset.nome || escolhido?.textContent || "",
      area: /** @type {HTMLInputElement} */ ($("grupo-area")).value,
      modo: modoEl?.value || "vitrine",
      conectores,
      apps,
      limite_tokens_dia: Number(/** @type {HTMLInputElement} */ ($("grupo-limite-dia")).value || 0),
      limite_tokens_semana: Number(/** @type {HTMLInputElement} */ ($("grupo-limite-semana")).value || 0),
      limite_tokens_mes: Number(/** @type {HTMLInputElement} */ ($("grupo-limite-mes")).value || 0),
      acao_limite: /** @type {HTMLSelectElement} */ ($("grupo-acao-limite")).value,
      limite_hora: Number(/** @type {HTMLInputElement} */ ($("grupo-limite-hora")).value || 20),
      autorizados: /** @type {HTMLInputElement} */ ($("grupo-autorizados")).value,
      ligado: /** @type {HTMLInputElement} */ ($("grupo-ligado")).checked,
      responder_sem_chamar: /** @type {HTMLInputElement} */ ($("grupo-sem-chamar")).checked,
      responder_audio: /** @type {HTMLSelectElement | null} */ ($("grupo-responder-audio"))?.value || "quando_audio",
      acoes_diretas: /** @type {HTMLTextAreaElement} */ ($("grupo-acoes-diretas")).value,
      acoes_bloqueadas: /** @type {HTMLTextAreaElement} */ ($("grupo-acoes-bloqueadas")).value,
      operadores_diretos: /** @type {HTMLInputElement} */ ($("grupo-operadores-diretos")).value,
      instrucoes: /** @type {HTMLTextAreaElement} */ ($("grupo-instrucoes")).value,
      pre_prompt: /** @type {HTMLTextAreaElement | null} */ ($("grupo-pre-prompt"))?.value || "",
    };
    try {
      ultimo = await ocupado(b, () => api("empresas/grupo/salvar", dados));
      editandoGrupo = null;
      toast("Grupo salvo.");
      desenhar();
    } catch (erro) { mostrar("resultado-grupo", false, erro.message); }
  },
  "empresa-grupo-remover": (/** @type {HTMLButtonElement} */ b) => confirmar(b, "Remover grupo da empresa?", async () => {
    ultimo = await api("empresas/grupo/remover", { empresa_id: b.dataset.empresa, grupo_id: b.dataset.grupo });
    if (editandoGrupo === b.dataset.grupo) editandoGrupo = null;
    desenhar();
  }),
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
  "empresa-salvar": async (/** @type {HTMLButtonElement} */ b) => {
    const sel = /** @type {HTMLSelectElement | null} */ ($("empresa-grupo"));
    const escolhido = sel?.selectedOptions[0];
    const motorSel = /** @type {HTMLSelectElement | null} */ ($("empresa-motor"));
    const [motor, modelo] = (motorSel?.value || "").split("|");
    /** @type {Record<string, unknown>} */
    const dados = {
      id: empresaAberta || "",
      nome: /** @type {HTMLInputElement} */ ($("empresa-nome")).value,
      pasta: /** @type {HTMLSelectElement} */ ($("empresa-pasta")).value,
      motor: motor || "",
      modelo: modelo || "",
      limite_tokens_semana: Number(/** @type {HTMLInputElement} */ ($("empresa-limite-semana")).value || 0),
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
      if (empresaAberta === "") empresaAberta = null;
      toast("Empresa salva.");
      desenhar();
    } catch (erro) { mostrar("resultado-empresa", false, erro.message); }
  },
  "empresa-remover": (/** @type {HTMLButtonElement} */ b) => confirmar(b, "Remover do cadastro?", async () => {
    ultimo = await api("empresas/remover", { id: b.dataset.id });
    if (empresaAberta === b.dataset.id) { empresaAberta = null; editandoGrupo = null; historicoAtual = null; }
    desenhar();
  }),
});
