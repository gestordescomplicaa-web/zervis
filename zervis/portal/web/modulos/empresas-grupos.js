import { $, api, botao, cartao, confirmar, esc, item, mostrar, ocupado, sub, toast, vazio } from "../painel.js";

// Submódulo da página Empresas: gestão de grupos por setor, conectores MCP / Apps Composio
// e cartão de aprovações corporativas pendentes (mantém paginas/empresas.js abaixo de 20 KB).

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
export function resumoCota(usado, limite, periodo) {
  if (!limite) return usado ? `${tokens(usado)} tokens (${periodo})` : "";
  const pct = Math.min(999, Math.round((100 * usado) / limite));
  return `${tokens(usado)} / ${tokens(limite)} tokens ${periodo} (${pct}%)`;
}

/** @param {any} e */
export const listaGrupos = (e) => (
  Array.isArray(e.grupos)
    ? e.grupos
    : e.grupo
      ? [{ id: "geral", chat: e.grupo, nome: e.grupo_nome || "", area: "Geral", modo: "vitrine", ligado: true }]
      : []
);

/** @param {any[] | null} gruposWa @param {string} chatAtual @param {string} nomeAtual */
export function opcoesGrupoWa(gruposWa, chatAtual, nomeAtual) {
  if (gruposWa === null) {
    return `<option value="${esc(chatAtual)}">${esc(nomeAtual || (chatAtual ? chatAtual : "Carregando grupos…"))}</option>`;
  }
  return `<option value="">Nenhum</option>${gruposWa.map((g) => {
    const usado = g.empresa && g.chat !== chatAtual;
    const dono = g.area ? `${g.empresa} · ${g.area}` : g.empresa;
    return `<option value="${esc(g.chat)}" data-nome="${esc(g.nome)}" ${g.chat === chatAtual ? "selected" : ""} ${usado ? "disabled" : ""}>${esc(g.nome || g.chat)} (${g.participantes})${usado ? ` · ${esc(dono)}` : ""}</option>`;
  }).join("")}`;
}

/** @param {any} e @param {any} g */
function blocoRecursos(e, g) {
  const rec = e.recursos || { conectores: [], apps: [] };
  const mcpsSel = new Set(Array.isArray(g.conectores) ? g.conectores : []);
  const appsSel = new Set(Array.isArray(g.apps) ? g.apps : []);
  const mcps = Array.isArray(rec.conectores) ? rec.conectores : [];
  const apps = Array.isArray(rec.apps) ? rec.apps : [];
  const listaMcp = mcps.length
    ? mcps.map((c) => `<label class="interruptor"><input type="checkbox" name="grupo-conector" value="${esc(c.id)}" ${mcpsSel.has(c.id) ? "checked" : ""}> ${esc(c.id)} (${Number(c.livres || 0)} leituras)</label>`).join("")
    : `<span class="sub">Nenhum conector MCP liberado nesta empresa (vincule no bloco Recursos da empresa acima).</span>`;
  const projeto = String(rec.projeto || "");
  const listaApps = apps.length
    ? apps.map((a) => `<span class="linha" style="gap:6px;align-items:center"><label class="interruptor"><input type="checkbox" name="grupo-app" value="${esc(a.id)}" ${appsSel.has(a.id) ? "checked" : ""}> ${esc(a.nome || a.id)}</label>${botao("Ver ações", "empresa-app-acoes", `data-app="${esc(a.id)}" data-projeto="${esc(projeto)}"`, "discreta")}</span>`).join("")
    : `<span class="sub">Nenhum app Composio conectado nesta empresa (conecte no bloco Recursos da empresa acima).</span>`;
  return `<div class="largo"><strong style="display:block;margin-bottom:6px">Conectores MCP liberados neste setor</strong><div class="linha" style="flex-wrap:wrap;gap:12px">${listaMcp}</div></div>
  <div class="largo"><strong style="display:block;margin-bottom:6px">Apps Composio liberados neste setor</strong><div class="linha" style="flex-wrap:wrap;gap:12px">${listaApps}</div><div id="acoes-app-lista" style="margin-top:8px"></div></div>`;
}

/** @param {any} e @param {any[] | null} catalogoApps */
function blocoRecursosEmpresa(e, catalogoApps) {
  const rec = e.recursos || { conectores_todos: [], contas_apps: [], apps_configurado: false, projeto: "" };
  const todos = Array.isArray(rec.conectores_todos) ? rec.conectores_todos : [];
  const contas = Array.isArray(rec.contas_apps) ? rec.contas_apps : [];
  const mcpsHtml = todos.length
    ? `<div class="linha" style="flex-wrap:wrap;gap:12px;margin:6px 0">${todos.map((c) => {
      const nota = c.no_projeto ? " (projeto)" : c.ligado === false ? " (desligado)" : "";
      return `<label class="interruptor"><input type="checkbox" name="empresa-conector" value="${esc(c.id)}" ${c.vinculado ? "checked" : ""}> ${esc(c.id)}${nota}</label>`;
    }).join("")}</div>
    <div class="linha" style="margin-bottom:8px">${botao("Salvar conectores MCP", "empresa-conectores-salvar", `data-empresa="${esc(e.id)}"`, "discreta")}</div>`
    : `<span class="sub">Nenhum conector MCP cadastrado ainda. Importe um abaixo.</span>`;
  const importarMcp = `<details style="margin:6px 0 10px"><summary style="cursor:pointer">Importar novo conector MCP (JSON ou curl)</summary>
    <div class="campos" style="margin-top:8px">
      <label class="largo">Configuração JSON do MCP ou comando curl<textarea id="empresa-mcp-texto" rows="3" placeholder='{"mcpServers":{"n8n":{"url":"https://..."}}}'></textarea></label>
      <label>Nome (opcional)<input id="empresa-mcp-nome" placeholder="n8n"></label>
    </div>
    <div class="linha">${botao("Importar e vincular", "empresa-mcp-importar", `data-empresa="${esc(e.id)}"`, "discreta")}</div>
  </details>`;
  const listaContas = contas.length
    ? `<div class="lista" style="margin:6px 0">${contas.map((c) => {
      const est = c.estado === "aguardando" ? `<span class="etiqueta">Aguardando login</span>` : `<span class="etiqueta bom">Conectado</span>`;
      const btn = botao("Desconectar", "empresa-app-desconectar", `data-empresa="${esc(e.id)}" data-projeto="${esc(rec.projeto || "")}" data-conta="${esc(c.id)}"`, "discreta");
      return item(`${esc(c.nome || c.app)} ${est}`, esc(c.app), btn);
    }).join("")}</div>`
    : `<span class="sub">Nenhum app Composio conectado nesta empresa ainda.</span>`;
  let blocoConectarApp = "";
  if (rec.apps_configurado) {
    if (Array.isArray(catalogoApps) && catalogoApps.length) {
      const opts = catalogoApps.slice(0, 120).map((a) => {
        const slug = String(Array.isArray(a) ? a[0] : (a.slug || ""));
        const nome = String(Array.isArray(a) ? a[1] : (a.nome || slug));
        return `<option value="${esc(slug)}">${esc(nome)} (${esc(slug)})</option>`;
      }).join("");
      blocoConectarApp = `<div class="campos" style="margin-top:8px">
        <label>App Composio<select id="empresa-app-novo">${opts}</select></label>
        <label>Nome da conta (opcional)<input id="empresa-app-conta" placeholder="Ex.: Financeiro"></label>
      </div>
      <div class="linha">${botao("Autorizar App", "empresa-app-conectar", `data-empresa="${esc(e.id)}"`, "principal")}${botao("Atualizar apps", "empresa-recarregar", "", "discreta")}</div>`;
    } else {
      blocoConectarApp = `<div class="linha" style="margin-top:8px">${botao("Conectar App Composio", "empresa-app-catalogo", `data-empresa="${esc(e.id)}"`, "discreta")}${botao("Atualizar apps", "empresa-recarregar", "", "discreta")}</div>`;
    }
  } else {
    blocoConectarApp = `<span class="sub">Configure a chave do Composio na aba Apps para conectar apps externos aqui.</span>`;
  }
  return `<div class="cartao" style="margin:12px 0">
    <strong>Recursos da empresa (MCP e Apps)</strong>
    ${sub("Libere conectores MCP e Apps Composio diretamente nesta empresa (mesmo sem vincular pasta de código) e depois escolha quais grupos podem usar cada um.")}
    <div style="margin-top:8px"><strong>Conectores MCP</strong>${mcpsHtml}${importarMcp}</div>
    <div style="margin-top:8px"><strong>Apps Composio</strong>${listaContas}${blocoConectarApp}</div>
    <p class="resultado" id="resultado-recursos"></p>
  </div>`;
}

/** @param {string} app @param {any[]} lista */
export function listaAcoesApp(app, lista) {
  if (!lista.length) return sub(`Nenhuma ação encontrada para ${esc(app)}.`);
  const itens = lista.slice(0, 30).map((it) => {
    const slug = String(it.ferramenta || it.slug || it.nome || "").trim();
    const rotulo = String(it.nome || slug);
    const tipo = it.tipo === "ler" ? "leitura" : "ação";
    const botoes =
      (it.tipo !== "ler" ? botao("+ Direta", "empresa-acao-incluir", `data-destino="grupo-acoes-diretas" data-acao-slug="${esc(slug)}"`, "discreta") : "")
      + botao("+ Bloquear", "empresa-acao-incluir", `data-destino="grupo-acoes-bloqueadas" data-acao-slug="${esc(slug)}"`, "discreta");
    return item(`<code>${esc(slug)}</code> <span class="etiqueta">${tipo}</span>`, esc(rotulo), botoes);
  }).join("");
  return `<div class="cartao" style="margin-top:6px"><strong>Ações de ${esc(app)}</strong>${sub("Clique em + Direta (execução sem aprovação) ou + Bloquear para incluir nas permissões deste setor.")}<div class="lista">${itens}</div></div>`;
}

/** @param {any} e @param {string} editandoGrupo @param {any[] | null} gruposWa */
function formularioGrupo(e, editandoGrupo, gruposWa) {
  const g = listaGrupos(e).find((x) => x.id === editandoGrupo) || {
    id: "", chat: "", nome: "", area: "", instrucoes: "", modo: "vitrine",
    conectores: [], apps: [],
    limite_tokens_dia: 0, limite_tokens_mes: 0, limite_hora: 20, acao_limite: "bloquear",
    autorizados: [], ligado: true, responder_sem_chamar: false,
    acoes_diretas: [], acoes_bloqueadas: [], operadores_diretos: [],
  };
  const aut = Array.isArray(g.autorizados) ? g.autorizados.join(", ") : "";
  const diretas = Array.isArray(g.acoes_diretas) ? g.acoes_diretas.join("\n") : "";
  const bloqueadas = Array.isArray(g.acoes_bloqueadas) ? g.acoes_bloqueadas.join("\n") : "";
  const opDiretos = Array.isArray(g.operadores_diretos) ? g.operadores_diretos.join(", ") : "";
  return `<div class="cartao" style="margin:12px 0">
    <strong>${editandoGrupo ? "Editar grupo" : "Novo grupo"}</strong>
    <div class="campos" style="margin-top:10px">
      <label>Grupo do WhatsApp<select id="grupo-chat">${opcoesGrupoWa(gruposWa, g.chat || "", g.nome || "")}</select></label>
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
      <label class="interruptor"><input type="checkbox" id="grupo-sem-chamar" ${g.responder_sem_chamar ? "checked" : ""}> Responder sem precisar chamar @Zé</label>
      ${blocoRecursos(e, g)}
      <label class="largo">Ações liberadas direto (sem aprovação no painel)<textarea id="grupo-acoes-diretas" rows="3" placeholder="n8n:executar_fluxo&#10;GOOGLECALENDAR_CREATE_EVENT">${esc(diretas)}</textarea></label>
      <label class="largo">Ações bloqueadas neste setor<textarea id="grupo-acoes-bloqueadas" rows="2" placeholder="github:delete_repository&#10;GMAIL_DELETE_MESSAGE">${esc(bloqueadas)}</textarea></label>
      <label class="largo">Operadores com execução direta (opcional)<input id="grupo-operadores-diretos" value="${esc(opDiretos)}" placeholder="5511999990000 (vazio = todos os autorizados do grupo)"></label>
      <label class="largo">Instruções da área<textarea id="grupo-instrucoes" rows="4" maxlength="2000" placeholder="Foco e regras específicas para este grupo (ex.: conciliação bancária, formato de resposta).">${esc(g.instrucoes || "")}</textarea></label>
    </div>
    ${sub("Execução com aprovação: leituras e ações liberadas direto rodam na hora (com registro na Atividade); o resto das escritas pede aprovação no painel. Curingas (*) não são aceitos.")}
    <div class="linha">${botao("Salvar grupo", "empresa-grupo-salvar", `data-empresa="${esc(e.id)}"`, "principal")}${botao("Cancelar", "empresa-grupo-cancelar", "", "discreta")}</div>
    <p class="resultado" id="resultado-grupo"></p>
  </div>`;
}

/** @param {any} e @param {string | null} editandoGrupo @param {any[] | null} gruposWa @param {any[] | null} [catalogoApps] */
export function painelGrupos(e, editandoGrupo, gruposWa, catalogoApps = null) {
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
      const nDir = Array.isArray(g.acoes_diretas) ? g.acoes_diretas.length : 0;
      const nBloq = Array.isArray(g.acoes_bloqueadas) ? g.acoes_bloqueadas.length : 0;
      const perm = [
        nDir ? `${nDir} ${nDir === 1 ? "ação direta" : "ações diretas"}` : "",
        nBloq ? `${nBloq} ${nBloq === 1 ? "bloqueada" : "bloqueadas"}` : "",
      ].filter(Boolean).join(" · ");
      const detalhes = [
        g.nome ? `WhatsApp: ${esc(g.nome)}` : esc(g.chat),
        ROTULO_MODO[g.modo] || esc(g.modo || "vitrine"),
        g.responder_sem_chamar ? "Responde sempre" : "",
        mcps,
        apps,
        perm,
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

  const formGrupo = editandoGrupo === null ? "" : formularioGrupo(e, editandoGrupo, gruposWa);
  return cartao(
    `Grupos e recursos de ${esc(e.nome)}`,
    `${sub("Gerencie os conectores MCP, Apps Composio e os grupos de WhatsApp por setor — quem responde, o quê pode operar e com qual limite de tokens.")}
    ${blocoRecursosEmpresa(e, catalogoApps)}
    <div class="linha" style="margin-bottom:12px">${botao("Adicionar grupo", "empresa-grupo-novo", `data-empresa="${esc(e.id)}"`, "principal")}${botao("Fechar", "empresa-grupos-fechar", "", "discreta")}</div>
    ${formGrupo}
    <div class="lista">${linhas}</div>`,
  );
}

/** Ações de gerenciamento de MCP e Apps Composio diretamente na aba Empresas.
 * @param {{atualizar: (dados: any) => void, setCatalogo: (lista: any[]) => void, recarregar: () => Promise<void>}} ctx */
export function acoesRecursosEmpresa(ctx) {
  return {
    "empresa-conectores-salvar": async (/** @type {HTMLButtonElement} */ b) => {
      const id = b.dataset.empresa || "";
      const conectores = [...document.querySelectorAll('input[name="empresa-conector"]:checked')]
        .map((el) => /** @type {HTMLInputElement} */ (el).value);
      try {
        const res = await ocupado(b, () => api("empresas/salvar", { id, acao_recursos: "conectores", conectores }));
        toast(res.aviso || "Conectores salvos.");
        ctx.atualizar(res);
      } catch (erro) { mostrar("resultado-recursos", false, erro.message); }
    },
    "empresa-mcp-importar": async (/** @type {HTMLButtonElement} */ b) => {
      const id = b.dataset.empresa || "";
      const texto = (/** @type {HTMLTextAreaElement | null} */ ($("empresa-mcp-texto"))?.value || "").trim();
      const nome = (/** @type {HTMLInputElement | null} */ ($("empresa-mcp-nome"))?.value || "").trim();
      if (!texto) { mostrar("resultado-recursos", false, "Cole o JSON ou comando curl do MCP."); return; }
      try {
        const imp = await ocupado(b, () => api("conectores/importar", { texto, nome, novo: true }));
        const novos = Array.isArray(imp.testes) ? imp.testes.map((t) => String(t.nome || "")).filter(Boolean) : [];
        const atuais = [...document.querySelectorAll('input[name="empresa-conector"]:checked')]
          .map((el) => /** @type {HTMLInputElement} */ (el).value);
        const combinados = [...new Set([...atuais, ...novos])];
        const res = await api("empresas/salvar", { id, acao_recursos: "conectores", conectores: combinados });
        toast(novos.length ? `MCP ${novos.join(", ")} importado e vinculado.` : "MCP importado.");
        ctx.atualizar(res);
      } catch (erro) { mostrar("resultado-recursos", false, erro.message); }
    },
    "empresa-app-catalogo": async (/** @type {HTMLButtonElement} */ b) => {
      try {
        const res = await ocupado(b, () => api("apps/catalogo"));
        ctx.setCatalogo(Array.isArray(res.apps) ? res.apps : []);
      } catch (erro) { mostrar("resultado-recursos", false, erro.message); }
    },
    "empresa-app-conectar": async (/** @type {HTMLButtonElement} */ b) => {
      const id = b.dataset.empresa || "";
      const app = /** @type {HTMLSelectElement | null} */ ($("empresa-app-novo"))?.value || "";
      const nome = (/** @type {HTMLInputElement | null} */ ($("empresa-app-conta"))?.value || "").trim();
      if (!app) return;
      try {
        const escopoRes = await ocupado(b, () => api("empresas/salvar", { id, acao_recursos: "garantir_escopo" }));
        ctx.atualizar(escopoRes);
        const con = await api("apps/conectar", { app, nome, projeto: escopoRes.projeto || "", ler: "livre", agir: "pergunta" });
        if (con.url) window.open(con.url, "_blank", "noopener");
        toast("Autorize o app na aba aberta e clique em Atualizar apps.");
        await ctx.recarregar();
      } catch (erro) { mostrar("resultado-recursos", false, erro.message); }
    },
    "empresa-app-desconectar": (/** @type {HTMLButtonElement} */ b) => confirmar(b, "Desconectar este app da empresa?", async () => {
      await api("apps/desconectar", { conta: b.dataset.conta || "", projeto: b.dataset.projeto || "" });
      toast("App desconectado.");
      await ctx.recarregar();
    }),
    "empresa-recarregar": async (/** @type {HTMLButtonElement} */ b) => {
      await ocupado(b, () => ctx.recarregar());
    },
  };
}

/** @param {any[] | undefined} lista */
export function blocoAprovacoes(lista) {
  const itens = Array.isArray(lista) ? lista : [];
  if (!itens.length) return "";
  const linhas = itens.map((a) => {
    const botoes =
      botao("Aprovar", "empresa-aprovacao", `data-id="${esc(a.id)}" data-aprovar="1"`, "principal")
      + botao("Negar", "empresa-aprovacao", `data-id="${esc(a.id)}" data-aprovar="0"`, "discreta");
    return item(`${esc(a.origem || "Empresa")} <span class="etiqueta">Aguardando</span>`, esc(a.descricao || ""), botoes);
  }).join("");
  return cartao("Aprovações pendentes", `${sub("Ações de escrita solicitadas por grupos no modo Execução com aprovação.")}<div class="lista">${linhas}</div>`);
}
