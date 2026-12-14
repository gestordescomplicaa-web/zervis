import { ACOES } from "../modulos/acoes.js";
import { acoesRecursosEmpresa, blocoAprovacoes, listaAcoesApp, listaGrupos, opcoesGrupoWa, painelGrupos, resumoCota } from "../modulos/empresas-grupos.js";
import { painelEmpresa } from "../modulos/empresas-painel.js";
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
/** A empresa cujo painel consolidado (relatórios/histórico/LGPD) está aberto. @type {string | null} */
let vendoPainel = null;
/** @type {any | null} */
let historicoAtual = null;
let carregandoPainel = false;
/** @type {any[] | null} */
let catalogoApps = null;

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
    botao("Painel", "empresa-painel", `data-id="${esc(e.id)}"`, "discreta")
    + botao("Grupos", "empresa-grupos", `data-id="${esc(e.id)}"`, "discreta")
    + botao("Editar", "empresa-editar", `data-id="${esc(e.id)}"`, "discreta")
    + botao("Remover", "empresa-remover", `data-id="${esc(e.id)}"`, "discreta");
  return item(`${esc(e.nome)} <span class="etiqueta ${classe}">${rotulo}</span>`, detalhes, botoes);
}

function formulario() {
  const e = ultimo.empresas.find((x) => x.id === editando) || { nome: "", grupo: "", grupo_nome: "", pasta: "", ligada: false, sobre: "", limite_tokens_mes: 0, motor: "", modelo: "", grupos: [] };
  const multi = listaGrupos(e).length > 1;
  const pastas = [...new Set([e.pasta, ...ultimo.pastas].filter(Boolean))];
  const campoGrupo = multi
    ? `<label>Grupos configurados<input value="${listaGrupos(e).length} grupos (gerencie no botão Grupos)" disabled></label>`
    : `<label>Grupo do WhatsApp<select id="empresa-grupo">${opcoesGrupoWa(gruposWa, e.grupo || "", e.grupo_nome || "")}</select></label>`;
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

function desenhar() {
  const lugar = $("empresas");
  if (!lugar) return;
  const lista = ultimo.empresas.length ? ultimo.empresas.map(linhaEmpresa).join("") : vazio("Nenhuma empresa cadastrada.");
  const empGrupos = gerindoGrupos ? ultimo.empresas.find((x) => x.id === gerindoGrupos) : null;
  const empPainel = vendoPainel ? ultimo.empresas.find((x) => x.id === vendoPainel) : null;
  lugar.innerHTML =
    blocoAprovacoes(ultimo.aprovacoes)
    + (editando === null ? "" : formulario())
    + (empPainel ? painelEmpresa(empPainel, historicoAtual, carregandoPainel) : "")
    + (empGrupos ? painelGrupos(empGrupos, editandoGrupo, gruposWa, catalogoApps) : "")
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
  vendoPainel = null;
  historicoAtual = null;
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
  vendoPainel = null;
  historicoAtual = null;
  carregandoPainel = false;
  catalogoApps = null;
  return `${cabeca("Empresas", botao("Adicionar empresa", "empresa-nova", "", "principal"))}${sub("Empresas geridas, grupos de WhatsApp por área, conectores e cotas de tokens.")}<div id="empresas">${blocoAprovacoes(ultimo.aprovacoes)}${cartao("", `<div class="lista">${ultimo.empresas.length ? ultimo.empresas.map(linhaEmpresa).join("") : vazio("Nenhuma empresa cadastrada.")}</div>`)}</div>`;
};

Object.assign(ACOES, acoesRecursosEmpresa({
  atualizar: (dados) => { ultimo = dados; desenhar(); },
  setCatalogo: (lista) => { catalogoApps = lista; desenhar(); },
  recarregar: async () => { ultimo = await api("empresas"); desenhar(); },
}), {
  "empresa-painel": async (/** @type {HTMLButtonElement} */ b) => {
    const id = b.dataset.id || "";
    editando = null;
    gerindoGrupos = null;
    editandoGrupo = null;
    vendoPainel = id;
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
  },
  "empresa-painel-fechar": () => { vendoPainel = null; historicoAtual = null; desenhar(); },
  "empresa-relatorio-agendar": async (/** @type {HTMLButtonElement} */ b) => {
    const empresa_id = b.dataset.empresa || vendoPainel || "";
    const dados = {
      empresa_id,
      grupo_id: /** @type {HTMLSelectElement} */ ($("relatorio-grupo"))?.value || "",
      arquivo: /** @type {HTMLInputElement | HTMLSelectElement} */ ($("relatorio-arquivo"))?.value || "",
      agenda: /** @type {HTMLInputElement} */ ($("relatorio-agenda"))?.value || "",
      cabecalho: /** @type {HTMLInputElement} */ ($("relatorio-cabecalho"))?.value || "",
    };
    try {
      historicoAtual = await ocupado(b, () => api("empresas/relatorio/agendar", dados));
      toast(historicoAtual.aviso || "Relatório agendado.");
      desenhar();
    } catch (erro) { mostrar("resultado-relatorio", false, erro.message); }
  },
  "empresa-relatorio-enviar": async (/** @type {HTMLButtonElement} */ b) => {
    const empresa_id = b.dataset.empresa || vendoPainel || "";
    const dados = {
      empresa_id,
      grupo_id: /** @type {HTMLSelectElement} */ ($("relatorio-grupo"))?.value || "",
      arquivo: /** @type {HTMLInputElement | HTMLSelectElement} */ ($("relatorio-arquivo"))?.value || "",
      cabecalho: /** @type {HTMLInputElement} */ ($("relatorio-cabecalho"))?.value || "",
    };
    try {
      historicoAtual = await ocupado(b, () => api("empresas/relatorio/enviar", dados));
      toast(historicoAtual.aviso || "Relatório enviado.");
      desenhar();
    } catch (erro) { mostrar("resultado-relatorio", false, erro.message); }
  },
  "empresa-relatorio-remover": (/** @type {HTMLButtonElement} */ b) => confirmar(b, "Remover agendamento?", async () => {
    const empresa_id = b.dataset.empresa || vendoPainel || "";
    historicoAtual = await api("empresas/relatorio/remover", { empresa_id, job_id: b.dataset.job || "" });
    toast(historicoAtual.aviso || "Agendamento removido.");
    desenhar();
  }),
  "empresa-exportar": async (/** @type {HTMLButtonElement} */ b) => {
    try {
      const res = await ocupado(b, () => api("empresas/exportar", { id: b.dataset.id || "" }));
      const blob = new Blob([JSON.stringify(res.dados, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.arquivo || "empresa-dados.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast("Exportação gerada.");
    } catch (erro) { toast(erro.message); }
  },
  "empresa-apagar-dados": (/** @type {HTMLButtonElement} */ b) => confirmar(b, "Apagar histórico, vitrine, consumo, agendamentos e cadastro desta empresa?", async () => {
    ultimo = await api("empresas/apagar_dados", { id: b.dataset.id || "" });
    vendoPainel = null;
    historicoAtual = null;
    gerindoGrupos = null;
    editandoGrupo = null;
    toast("Dados apagados.");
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
  "empresa-nova": () => abrir(""),
  "empresa-editar": (/** @type {HTMLButtonElement} */ b) => abrir(b.dataset.id || ""),
  "empresa-cancelar": () => { editando = null; desenhar(); },
  "empresa-grupos": (/** @type {HTMLButtonElement} */ b) => {
    editando = null;
    vendoPainel = null;
    historicoAtual = null;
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
      responder_sem_chamar: /** @type {HTMLInputElement} */ ($("grupo-sem-chamar")).checked,
      acoes_diretas: /** @type {HTMLTextAreaElement} */ ($("grupo-acoes-diretas")).value,
      acoes_bloqueadas: /** @type {HTMLTextAreaElement} */ ($("grupo-acoes-bloqueadas")).value,
      operadores_diretos: /** @type {HTMLInputElement} */ ($("grupo-operadores-diretos")).value,
      instrucoes: /** @type {HTMLTextAreaElement} */ ($("grupo-instrucoes")).value,
    };
    try {
      ultimo = await ocupado(b, () => api("empresas/grupo/salvar", dados));
      editandoGrupo = null;
      desenhar();
    } catch (erro) { mostrar("resultado-grupo", false, erro.message); }
  },
  "empresa-app-acoes": async (/** @type {HTMLButtonElement} */ b) => {
    const app = b.dataset.app || "";
    const projeto = b.dataset.projeto || "";
    const alvo = $("acoes-app-lista");
    if (!app || !alvo) return;
    try {
      const res = await ocupado(b, () => api("apps/ferramentas", { app, projeto }));
      alvo.innerHTML = listaAcoesApp(app, Array.isArray(res.ferramentas) ? res.ferramentas : []);
    } catch (erro) { alvo.innerHTML = `<p class="resultado erro">${esc(erro.message)}</p>`; }
  },
  "empresa-acao-incluir": (/** @type {HTMLButtonElement} */ b) => {
    const campo = /** @type {HTMLTextAreaElement | null} */ ($(b.dataset.destino || ""));
    const slug = (b.dataset.acaoSlug || "").trim();
    if (!campo || !slug) return;
    const linhas = campo.value.split(/[\n,;]+/).map((s) => s.trim()).filter(Boolean);
    if (!linhas.includes(slug)) {
      campo.value = [...linhas, slug].join("\n");
      toast(`${slug} adicionada.`);
    }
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
    if (vendoPainel === b.dataset.id) { vendoPainel = null; historicoAtual = null; }
    desenhar();
  }),
});
