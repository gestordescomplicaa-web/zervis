import { $, api, botao, cartao, confirmar, esc, item, mostrar, ocupado, sub, toast, vazio } from "../painel.js";

// Submódulo da página Empresas: workspace unificado por empresa (abas Grupos e acessos,
// MCP e Apps, Dados e Relatórios), formulário limpo por setor e cartão de aprovações.

const ESTILO_EMPRESAS = `
.emp-bloco{border-top:1px solid var(--borda);padding-top:14px;display:grid;gap:10px}
.emp-bloco:first-child{border-top:0;padding-top:0}
.emp-campos{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.emp-campos>:is(.largo,.interruptor){grid-column:1/-1}
.emp-modos{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px}
.emp-modo{display:grid;gap:4px;padding:11px 13px;border-radius:10px;border:1px solid var(--borda-forte);background:var(--fundo-2);cursor:pointer;transition:border-color .15s,background .15s}
.emp-modo:hover{border-color:#3a4f5b}
.emp-modo:has(input:checked){border-color:var(--acento);background:var(--acento-suave)}
.emp-modo-topo{display:flex;align-items:center;gap:8px;color:var(--texto);font-weight:600;font-size:13.5px}
.emp-modo input{margin:0;accent-color:var(--acento)}
.emp-modo small{color:var(--suave);font-size:12px;line-height:1.35}
.emp-checks{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center}
.emp-app-par{display:inline-flex;align-items:center;gap:6px}
.emp-chip{display:inline-flex;align-items:center;gap:7px;padding:7px 11px;border-radius:9px;border:1px solid var(--borda-forte);background:var(--fundo-2);color:var(--texto);font-size:13px;cursor:pointer;transition:border-color .15s,background .15s}
.emp-chip:hover{border-color:#3a4f5b}
.emp-chip:has(input:checked){border-color:var(--acento);background:var(--acento-suave)}
.emp-chip input{margin:0;accent-color:var(--acento)}
.emp-detalhes{border:1px solid var(--borda);border-radius:10px;padding:10px 14px;background:rgb(255 255 255/.015)}
.emp-detalhes>summary{cursor:pointer;font-weight:500;font-size:13.5px;color:var(--texto);list-style-position:inside}
.emp-detalhes[open]>summary{margin-bottom:12px}
.emp-alerta{padding:10px 12px;border-radius:9px;background:rgb(239 190 124/.09);border:1px solid rgb(239 190 124/.28);font-size:13px;color:var(--texto);display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px}
.emp-form-grupo{border-top:1px solid var(--borda-forte);padding-top:14px;display:grid;gap:14px}
@media(max-width:640px){.emp-campos{grid-template-columns:1fr}}
`;

export function garantirEstiloEmpresas() {
  if ($("emp-estilo")) return;
  const st = document.createElement("style");
  st.id = "emp-estilo";
  st.textContent = ESTILO_EMPRESAS;
  document.head.appendChild(st);
}

/** @type {Record<string, [string, string]>} */
const MODO_INFO = {
  vitrine: ["Vitrine", ""],
  leitura_conectores: ["Leitura MCP/Apps", "bom"],
  execucao_com_aprovacao: ["Execução", ""],
};

const MODOS_OPCOES = [
  ["vitrine", "Vitrine", "Só lê o texto publicado da empresa (menor consumo de tokens)."],
  ["leitura_conectores", "Leitura de MCP e Apps", "Consulta os conectores e apps marcados abaixo sem alterar nada."],
  ["execucao_com_aprovacao", "Execução com aprovação", "Consulta direto; alterações pedem aprovação no painel ou rodam nas ações liberadas."],
];

const ABAS_EMPRESA = [
  ["grupos", "Grupos e acessos"],
  ["recursos", "MCP e Apps"],
  ["memoria", "Memória"],
  ["dados", "Dados da empresa"],
  ["painel", "Relatórios e histórico"],
];

/** @type {Record<string, string>} */
const AUDIO_INFO = {
  nunca: "Só texto",
  quando_audio: "Áudio quando pedido",
  sempre: "Sempre em áudio",
};

const MODELO_PRE_PROMPT_EXECUTIVO = [
  "Ao responder neste grupo, fale como um analista executivo para gestores e equipe operacional:",
  "- Foque em métricas reais, status, volumes, prazos, conversões e próximos passos claros.",
  "- NUNCA exiba dados técnicos brutos: não mostre IDs internos (códigos de workflow, execuções, UUIDs, chaves), nomes técnicos de fluxos/tabelas/ferramentas nem termos como MCP, n8n, API, JSON, SQL ou limite de consultas.",
  "- Formate para leitura rápida no WhatsApp: título em *negrito*, tópicos com • e números destacados.",
  "- Se algum número não estiver disponível no momento, diga de forma natural o que já foi confirmado e o que depende do gestor liberar.",
].join("\n");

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
  return `<div class="emp-bloco"><h3 class="subtitulo">Ações de ${esc(app)}</h3>${sub("Clique em + Direta (execução sem aprovação) ou + Bloquear para incluir nas permissões deste setor.")}<div class="lista">${itens}</div></div>`;
}

/** @param {any} e @param {any} g */
function blocoRecursosGrupo(e, g) {
  const rec = e.recursos || { conectores: [], apps: [], projeto: "" };
  const mcpsSel = new Set(Array.isArray(g.conectores) ? g.conectores : []);
  const appsSel = new Set(Array.isArray(g.apps) ? g.apps : []);
  const mcps = Array.isArray(rec.conectores) ? rec.conectores : [];
  const apps = Array.isArray(rec.apps) ? rec.apps : [];
  const projeto = String(rec.projeto || "");
  if (!mcps.length && !apps.length) {
    return `<div class="emp-alerta">
      <span>Nenhum conector MCP ou App Composio conectado nesta empresa ainda.</span>
      ${botao("Conectar MCP e Apps", "empresa-aba", 'data-aba="recursos"', "discreta")}
    </div>`;
  }
  const listaMcp = mcps.length
    ? mcps.map((c) => `<label class="emp-chip"><input type="checkbox" name="grupo-conector" value="${esc(c.id)}" ${mcpsSel.has(c.id) ? "checked" : ""}><span>${esc(c.id)} <small>(${Number(c.livres || 0)} leituras)</small></span></label>`).join("")
    : `<span class="sub">Nenhum conector MCP vinculado.</span>`;
  const listaApps = apps.length
    ? apps.map((a) => `<span class="emp-app-par"><label class="emp-chip"><input type="checkbox" name="grupo-app" value="${esc(a.id)}" ${appsSel.has(a.id) ? "checked" : ""}><span>${esc(a.nome || a.id)}</span></label>${botao("Ver ações", "empresa-app-acoes", `data-app="${esc(a.id)}" data-projeto="${esc(projeto)}"`, "discreta")}</span>`).join("")
    : `<span class="sub">Nenhum app Composio conectado.</span>`;
  return `<div class="emp-bloco">
    <h3 class="subtitulo">MCPs e Apps liberados neste grupo</h3>
    ${sub("Marque o que este grupo pode consultar ou operar. Ao marcar um recurso, o modo muda automaticamente de Vitrine para Leitura.")}
    <div><small class="sub" style="display:block;margin-bottom:6px">Conectores MCP</small><div class="emp-checks">${listaMcp}</div></div>
    <div><small class="sub" style="display:block;margin-bottom:6px">Apps Composio</small><div class="emp-checks">${listaApps}</div><div id="acoes-app-lista" style="margin-top:8px"></div></div>
  </div>`;
}

/** @param {any} e @param {string} editandoGrupo @param {any[] | null} gruposWa */
function formularioGrupo(e, editandoGrupo, gruposWa) {
  const g = listaGrupos(e).find((x) => x.id === editandoGrupo) || {
    id: "", chat: "", nome: "", area: "", instrucoes: "", pre_prompt: "", modo: "vitrine",
    conectores: [], apps: [],
    limite_tokens_dia: 0, limite_tokens_semana: 0, limite_tokens_mes: 0, limite_hora: 20, acao_limite: "bloquear",
    autorizados: [], ligado: true, responder_sem_chamar: false, responder_audio: "quando_audio",
    acoes_diretas: [], acoes_bloqueadas: [], operadores_diretos: [],
  };
  const aut = Array.isArray(g.autorizados) ? g.autorizados.join(", ") : "";
  const diretas = Array.isArray(g.acoes_diretas) ? g.acoes_diretas.join("\n") : "";
  const bloqueadas = Array.isArray(g.acoes_bloqueadas) ? g.acoes_bloqueadas.join("\n") : "";
  const opDiretos = Array.isArray(g.operadores_diretos) ? g.operadores_diretos.join(", ") : "";
  const modoAtual = g.modo || "vitrine";
  const temAvancado = modoAtual === "execucao_com_aprovacao" || Boolean(diretas || bloqueadas || opDiretos || aut || g.limite_tokens_dia || g.limite_tokens_semana || g.limite_tokens_mes);
  const resumoAv = [
    Array.isArray(g.acoes_diretas) && g.acoes_diretas.length ? `${g.acoes_diretas.length} direta(s)` : "",
    Array.isArray(g.acoes_bloqueadas) && g.acoes_bloqueadas.length ? `${g.acoes_bloqueadas.length} bloqueada(s)` : "",
    Array.isArray(g.autorizados) && g.autorizados.length ? `${g.autorizados.length} autorizados` : "",
    `${Number(g.limite_hora || 20)}/h`,
  ].filter(Boolean).join(" · ");

  const modosHtml = MODOS_OPCOES.map(([val, tit, desc]) => `<label class="emp-modo">
    <span class="emp-modo-topo"><input type="radio" name="grupo-modo" value="${val}" ${modoAtual === val ? "checked" : ""}>${tit}</span>
    <small>${desc}</small>
  </label>`).join("");

  return `<div class="emp-form-grupo" id="form-grupo-empresa">
    <div class="cabeca-cartao">
      <h3>${editandoGrupo ? `Configurar grupo · ${esc(g.area || g.nome || g.id)}` : "Novo grupo"}</h3>
      ${botao("Cancelar", "empresa-grupo-cancelar", "", "discreta")}
    </div>
    <div class="emp-campos">
      <label>Grupo do WhatsApp<select id="grupo-chat">${opcoesGrupoWa(gruposWa, g.chat || "", g.nome || "")}</select></label>
      <label>Área / setor<input id="grupo-area" value="${esc(g.area || "")}" maxlength="40" placeholder="Geral, Financeiro, Comercial"></label>
      <label>Resposta em áudio (WhatsApp)<select id="grupo-responder-audio">
        <option value="quando_audio" ${(g.responder_audio || "quando_audio") === "quando_audio" ? "selected" : ""}>Quando mandarem áudio ou pedirem</option>
        <option value="sempre" ${g.responder_audio === "sempre" ? "selected" : ""}>Sempre responder por nota de voz</option>
        <option value="nunca" ${g.responder_audio === "nunca" ? "selected" : ""}>Nunca (apenas texto)</option>
      </select></label>
      <div class="emp-checks largo">
        <label class="interruptor"><input type="checkbox" id="grupo-ligado" ${g.ligado !== false ? "checked" : ""}> Grupo ativo</label>
        <label class="interruptor"><input type="checkbox" id="grupo-sem-chamar" ${g.responder_sem_chamar ? "checked" : ""}> Responder sem precisar chamar @Zé</label>
      </div>
    </div>
    <div class="emp-bloco">
      <h3 class="subtitulo">O que o Zé pode fazer neste grupo</h3>
      <div class="emp-modos" role="radiogroup" aria-label="Modo do grupo">${modosHtml}</div>
    </div>
    ${blocoRecursosGrupo(e, g)}
    <div class="emp-bloco">
      <label>Instruções da área (onde consultar os dados e regras deste setor)
        <textarea id="grupo-instrucoes" rows="3" maxlength="2000" placeholder="Ex.: Quando perguntarem sobre a campanha de dezembro, consultar o fluxo de disparos e a planilha de acompanhamento comercial.">${esc(g.instrucoes || "")}</textarea>
      </label>
    </div>
    <div class="emp-bloco">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
        <h3 class="subtitulo" style="margin:0">Pré-prompt de resposta deste grupo</h3>
        ${botao("Usar modelo executivo", "empresa-pre-prompt-modelo", "", "discreta")}
      </div>
      <textarea id="grupo-pre-prompt" rows="4" maxlength="2000" placeholder="Individual para este grupo: define como filtrar dados brutos técnicos e em qual formato/tom responder no WhatsApp. Se ficar vazio, usa o filtro executivo padrão (sem IDs internos nem jargão técnico).">${esc(g.pre_prompt || "")}</textarea>
      <small class="sub">Cada empresa/grupo tem seu próprio pré-prompt. Use para personalizar o filtro de dados técnicos e o estilo de resposta para este público (diretoria, comercial, financeiro, suporte...).</small>
    </div>
    <details class="emp-detalhes" ${temAvancado ? "open" : ""}>
      <summary>Permissões de escrita, operadores e limites (${esc(resumoAv)})</summary>
      <div class="emp-campos">
        <label class="largo">Ações liberadas direto (sem aprovação no painel)<textarea id="grupo-acoes-diretas" rows="3" placeholder="n8n:executar_fluxo&#10;GOOGLECALENDAR_CREATE_EVENT">${esc(diretas)}</textarea></label>
        <label class="largo">Ações bloqueadas neste setor<textarea id="grupo-acoes-bloqueadas" rows="2" placeholder="github:delete_repository&#10;GMAIL_DELETE_MESSAGE">${esc(bloqueadas)}</textarea></label>
        <label class="largo">Operadores com execução direta (opcional)<input id="grupo-operadores-diretos" value="${esc(opDiretos)}" placeholder="5511999990000 (vazio = todos os autorizados do grupo)"></label>
        <label>Números autorizados no grupo (opcional)<input id="grupo-autorizados" value="${esc(aut)}" placeholder="5511999990000, 5511988887777"></label>
        <label>Respostas por hora<input id="grupo-limite-hora" type="number" min="1" max="200" value="${Number(g.limite_hora || 20)}"></label>
        <label>Limite diário de tokens (0 = livre)<input id="grupo-limite-dia" type="number" min="0" step="1000" value="${Number(g.limite_tokens_dia || 0)}"></label>
        <label>Limite semanal de tokens (0 = livre)<input id="grupo-limite-semana" type="number" min="0" step="1000" value="${Number(g.limite_tokens_semana || 0)}"></label>
        <label>Limite mensal de tokens (0 = livre)<input id="grupo-limite-mes" type="number" min="0" step="1000" value="${Number(g.limite_tokens_mes || 0)}"></label>
        <label>Ao atingir o limite<select id="grupo-acao-limite">
          <option value="bloquear" ${g.acao_limite !== "avisar" ? "selected" : ""}>Bloquear novas respostas</option>
          <option value="avisar" ${g.acao_limite === "avisar" ? "selected" : ""}>Apenas avisar o gestor</option>
        </select></label>
      </div>
      ${sub("No modo Execução com aprovação, ações listadas acima rodam na hora (com auditoria em Atividade); demais escritas pedem aprovação no painel. Curingas (*) não são aceitos.")}
    </details>
    <div class="linha">${botao("Salvar grupo", "empresa-grupo-salvar", `data-empresa="${esc(e.id)}"`, "principal")}${botao("Cancelar", "empresa-grupo-cancelar", "", "discreta")}</div>
    <p class="resultado" id="resultado-grupo"></p>
  </div>`;
}

/** @param {any} e @param {string | null} editandoGrupo @param {any[] | null} gruposWa */
function abaGrupos(e, editandoGrupo, gruposWa) {
  const gs = listaGrupos(e);
  const rec = e.recursos || { conectores: [], apps: [] };
  const temRecEmpresa = (Array.isArray(rec.conectores) && rec.conectores.length > 0)
    || (Array.isArray(rec.apps) && rec.apps.length > 0);

  const avisoPendente = temRecEmpresa && gs.length > 0 && gs.every((g) => g.modo === "vitrine" && !(g.conectores?.length || g.apps?.length)) && editandoGrupo === null
    ? `<div class="emp-alerta">
        <span>Esta empresa já tem MCP/Apps conectados, mas nenhum grupo está usando ainda (modo Vitrine).</span>
        ${botao(`Ativar no grupo ${gs[0].area || gs[0].nome || "Geral"}`, "empresa-grupo-editar", `data-empresa="${esc(e.id)}" data-grupo="${esc(gs[0].id)}"`, "principal")}
      </div>`
    : "";

  const linhas = gs.length
    ? gs.map((g) => {
      const c = g.consumo || {};
      const cDia = resumoCota(c.tokens_efetivos_dia || 0, g.limite_tokens_dia || 0, "hoje");
      const cSem = g.limite_tokens_semana ? resumoCota(c.tokens_efetivos_semana || 0, g.limite_tokens_semana, "sem.") : "";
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
      const [rotModo, clsModo] = MODO_INFO[g.modo] || [esc(g.modo || "Vitrine"), ""];
      const audioModo = g.canal === "telegram" ? "" : (AUDIO_INFO[g.responder_audio || "quando_audio"] || "");
      const detalhes = [
        g.nome ? `WhatsApp: ${esc(g.nome)}` : esc(g.chat),
        g.responder_sem_chamar ? "Sem @Zé" : "",
        audioModo,
        mcps,
        apps,
        perm,
        restrito,
        cDia,
        cSem,
        cMes,
        custo,
      ].filter(Boolean).join(" · ");
      const etEstado = g.ligado ? `<span class="etiqueta bom">Ativo</span>` : `<span class="etiqueta">Pausado</span>`;
      const etModo = `<span class="etiqueta ${clsModo}">${rotModo}</span>`;
      const botoes =
        botao("Configurar", "empresa-grupo-editar", `data-empresa="${esc(e.id)}" data-grupo="${esc(g.id)}"`, "discreta")
        + botao("Remover", "empresa-grupo-remover", `data-empresa="${esc(e.id)}" data-grupo="${esc(g.id)}"`, "discreta");
      return item(`${esc(g.area || g.nome || g.id)} ${etEstado} ${etModo}`, detalhes, botoes);
    }).join("")
    : vazio("Nenhum grupo vinculado. Clique em “Adicionar grupo” para ligar um grupo de WhatsApp ou Telegram.");

  const formGrupo = editandoGrupo === null ? "" : formularioGrupo(e, editandoGrupo, gruposWa);
  return `${avisoPendente}
    <div class="linha">${botao("Adicionar grupo", "empresa-grupo-novo", `data-empresa="${esc(e.id)}"`, "principal")}${botao("Gerenciar MCP e Apps", "empresa-aba", 'data-aba="recursos"', "discreta")}</div>
    ${formGrupo}
    <div class="lista">${linhas}</div>`;
}

/** @param {any} e @param {any[] | null} catalogoApps */
function abaRecursos(e, catalogoApps) {
  const rec = e.recursos || { conectores_todos: [], contas_apps: [], apps_configurado: false, projeto: "" };
  const todos = Array.isArray(rec.conectores_todos) ? rec.conectores_todos : [];
  const contas = Array.isArray(rec.contas_apps) ? rec.contas_apps : [];
  const mcpsHtml = todos.length
    ? `<div class="emp-checks">${todos.map((c) => {
      const nota = c.no_projeto ? " (projeto)" : c.ligado === false ? " (desligado)" : "";
      return `<label class="emp-chip"><input type="checkbox" name="empresa-conector" value="${esc(c.id)}" ${c.vinculado ? "checked" : ""}><span>${esc(c.id)}${nota}</span></label>`;
    }).join("")}</div>
    <div class="linha">${botao("Salvar conectores MCP", "empresa-conectores-salvar", `data-empresa="${esc(e.id)}"`, "principal")}</div>`
    : `<span class="sub">Nenhum conector MCP cadastrado ainda. Importe um abaixo.</span>`;
  const importarMcp = `<details class="emp-detalhes"><summary>Importar novo conector MCP (JSON ou curl)</summary>
    <div class="emp-campos">
      <label class="largo">Configuração JSON do MCP ou comando curl<textarea id="empresa-mcp-texto" rows="3" placeholder='{"mcpServers":{"n8n":{"url":"https://..."}}}'></textarea></label>
      <label>Nome (opcional)<input id="empresa-mcp-nome" placeholder="n8n"></label>
    </div>
    <div class="linha" style="margin-top:10px">${botao("Importar e vincular", "empresa-mcp-importar", `data-empresa="${esc(e.id)}"`, "discreta")}<span class="resultado" id="resultado-mcp-importar"></span></div>
  </details>`;
  const listaContas = contas.length
    ? `<div class="lista">${contas.map((c) => {
      const est = c.estado === "aguardando" ? `<span class="etiqueta alerta">Aguardando login</span>` : `<span class="etiqueta bom">Conectado</span>`;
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
      blocoConectarApp = `<div class="emp-campos">
        <label>App Composio<select id="empresa-app-novo">${opts}</select></label>
        <label>Nome da conta (opcional)<input id="empresa-app-conta" placeholder="Ex.: Financeiro"></label>
      </div>
      <div class="linha">${botao("Autorizar App", "empresa-app-conectar", `data-empresa="${esc(e.id)}"`, "principal")}${botao("Atualizar apps", "empresa-recarregar", "", "discreta")}</div>`;
    } else {
      blocoConectarApp = `<div class="linha">${botao("Conectar App Composio", "empresa-app-catalogo", `data-empresa="${esc(e.id)}"`, "principal")}${botao("Atualizar apps", "empresa-recarregar", "", "discreta")}</div>`;
    }
  } else {
    blocoConectarApp = `<span class="sub">Configure a chave do Composio na aba Apps para conectar apps externos aqui.</span>`;
  }
  return `<div class="emp-bloco">
      <h3 class="subtitulo">Conectores MCP desta empresa</h3>
      ${sub("Os conectores marcados ficam disponíveis apenas para esta empresa (isolados das demais).")}
      ${mcpsHtml}
      ${importarMcp}
    </div>
    <div class="emp-bloco">
      <h3 class="subtitulo">Apps Composio desta empresa</h3>
      ${sub("Contas conectadas ficam isoladas nesta empresa, mesmo sem pasta de projeto vinculada.")}
      ${listaContas}
      ${blocoConectarApp}
    </div>
    <div class="emp-bloco">
      <div class="linha">${botao("Configurar acesso nos grupos", "empresa-aba", 'data-aba="grupos"', "discreta")}</div>
      <p class="resultado" id="resultado-recursos"></p>
    </div>`;
}

/** Workspace unificado da empresa com abas nativas.
 * @param {any} e
 * @param {string} aba
 * @param {{editandoGrupo: string | null, gruposWa: any[] | null, catalogoApps: any[] | null, formDados: string, blocoPainel: string, blocoMemoria?: string}} opts */
export function workspaceEmpresa(e, aba, opts) {
  const rotulo = !listaGrupos(e).length ? ["Sem grupo", ""] : e.ligada ? ["Ligada", "bom"] : ["Desligada", ""];
  const abasHtml = `<div class="abas" role="tablist" aria-label="Empresa">${ABAS_EMPRESA.map(([id, nome]) => `<button type="button" role="tab" class="aba" data-acao="empresa-aba" data-aba="${id}" aria-selected="${id === aba}">${nome}</button>`).join("")}</div>`;
  let corpo = "";
  if (aba === "recursos") corpo = abaRecursos(e, opts.catalogoApps);
  else if (aba === "memoria") corpo = opts.blocoMemoria || "";
  else if (aba === "dados") corpo = opts.formDados;
  else if (aba === "painel") corpo = opts.blocoPainel;
  else corpo = abaGrupos(e, opts.editandoGrupo, opts.gruposWa);

  return `<section class="cartao" id="workspace-empresa">
    <div class="cabeca-cartao">
      <h2>${esc(e.nome)} <span class="etiqueta ${rotulo[1]}">${rotulo[0]}</span></h2>
      ${botao("Fechar", "empresa-fechar", "", "discreta")}
    </div>
    ${abasHtml}
    <div class="painel-aba">${corpo}</div>
  </section>`;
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
      if (!texto) { mostrar("resultado-mcp-importar", false, "Cole o JSON ou comando curl do MCP."); return; }
      mostrar("resultado-mcp-importar", null, "Importando e testando conexão…");
      try {
        const imp = await ocupado(b, () => api("conector/importar", { texto, nome, novo: true }));
        const novos = Array.isArray(imp.testes) ? imp.testes.map((t) => String(t.nome || "")).filter(Boolean) : [];
        const atuais = [...document.querySelectorAll('input[name="empresa-conector"]:checked')]
          .map((el) => /** @type {HTMLInputElement} */ (el).value);
        const combinados = [...new Set([...atuais, ...novos])];
        const res = await api("empresas/salvar", { id, acao_recursos: "conectores", conectores: combinados });
        const falhas = Array.isArray(imp.testes) ? imp.testes.filter((t) => !t.ok).map((t) => `${t.nome}: ${t.erro}`) : [];
        toast(
          falhas.length
            ? `MCP importado, mas falhou no teste (${falhas[0]}).`
            : novos.length
              ? `MCP ${novos.join(", ")} importado e vinculado. Libere as ferramentas de leitura em Conectores.`
              : "MCP importado.",
        );
        ctx.atualizar(res);
      } catch (erro) {
        mostrar("resultado-mcp-importar", false, erro.message);
        mostrar("resultado-recursos", false, erro.message);
      }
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
    "empresa-pre-prompt-modelo": () => {
      const campo = /** @type {HTMLTextAreaElement | null} */ ($("grupo-pre-prompt"));
      if (!campo) return;
      campo.value = campo.value.trim()
        ? `${campo.value.trim()}\n\n${MODELO_PRE_PROMPT_EXECUTIVO}`
        : MODELO_PRE_PROMPT_EXECUTIVO;
      campo.focus();
      toast("Modelo de pré-prompt executivo inserido para este grupo.");
    },
  };
}
