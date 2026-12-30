import { ACOES, ESCOLHAS, recarregar } from "../modulos/acoes.js";
import { ABAS_INTEGRACOES, abasWorkspace } from "../modulos/abas-workspace.js";
import "../modulos/apps-estilo.js";
import { PERMISSOES, ajustesHtml, desde, esperaHtml, inicio, logo, quantas, segmento, semApps } from "../modulos/apps-pecas.js";
import { icone } from "../modulos/casca.js";
import { NO_PC, PAGINAS, api, botao, cabeca, confirmar, esc, escolha, ocupado, sub, toast } from "../painel.js";

// A página Apps (ADR 0148): as contas de outros serviços pelo Composio, com a chave de quem usa.
// Conectar e gerenciar abrem uma folha ao lado, sem sair do catálogo. O seletor escolhe de quem
// são as contas (ADR 0149): as suas (Pessoal) ou as do cliente, num projeto.

const ESPERA_MS = 2000;
const LIMITE_MS = 10 * 60 * 1000;
const POR_VEZ = 24;
const LEMBRAR = "ze.apps-aba", LEMBRAR_ESCOPO = "ze.apps-escopo";

/** @type {any} */ let estado = null;
/** @type {any} */ let catalogo = null;
/** @type {any} */ let folha = null; // { modo, app, ... } da folha aberta
let aba = "apps", escopo = "", busca = "", filtro = -1, quantos = POR_VEZ, espera = 0;
try { aba = localStorage.getItem(LEMBRAR) || aba; escopo = localStorage.getItem(LEMBRAR_ESCOPO) || ""; } catch { /* sem armazenamento: Apps, Pessoal */ }
const lembrar = (chave, valor) => { try { localStorage.setItem(chave, valor); } catch { /* vale só agora */ } };
/** O pedido com o escopo (vazio é o Pessoal), e o estado do escopo. */
const doEscopo = (dados) => ({ ...dados, projeto: escopo });
const lerEstado = () => (escopo ? api("apps/projeto", { projeto: escopo }) : api("apps"));
const projeto = () => (estado?.projetos || []).find((x) => x.pasta === escopo);

const nomeDe = (app) => estado?.nomes?.[app] || catalogo?.apps.find((a) => a[0] === app)?.[1] || app;
const categoriaDe = (app) => catalogo?.categorias?.[app] || "Outros";
const contasDe = (app) => (estado?.contas || []).filter((c) => c.app === app && c.estado !== "aguardando");
const permissoesDe = (app) => estado?.apps?.[app] || { ler: "livre", agir: "pergunta", ferramentas: {} };

const abas = () => `<div class="abas" role="tablist" aria-label="Apps">${[["apps", "Apps"], ["ajustes", "Ajustes"]].map(([id, nome]) =>
  `<button type="button" role="tab" class="aba" data-acao="ap-aba" data-aba="${id}" aria-selected="${id === aba}">${nome}</button>`).join("")}</div>`;

function linhaConta(c) {
  const vencida = c.estado === "expirado";
  const acao = vencida ? botao("Reconectar", "ap-reconectar", `data-app="${esc(c.app)}" data-nome="${esc(c.nome)}"`, "principal") : botao("Gerenciar", "ap-gerenciar", `data-app="${esc(c.app)}"`);
  return `<div class="ap-linha">${logo(c.app, "p")}<div class="ap-texto"><strong>${esc(nomeDe(c.app))}</strong><small><b>${esc(c.nome)}</b> · ${vencida ? "Login vencido" : desde(c.desde)}</small></div>
    <span class="ap-estado ${vencida ? "expirado" : ""}">${vencida ? "Expirado" : "Conectado"}</span><div class="botoes">${acao}</div></div>`;
}

function seletor() {
  const p = projeto();
  const grupos = [{ titulo: "Você", itens: [{ valor: "pessoal", nome: "Pessoal", detalhe: quantas(estado.pessoais || 0, "conta", "contas") }] }];
  if (estado.projetos?.length) grupos.push({ titulo: "Projetos", itens: estado.projetos.map((x) => ({ valor: x.pasta, nome: x.nome,
    detalhe: `${x.contas ? quantas(x.contas, "conta", "contas") : "Nenhum app"}${x.empresa ? ` · Empresa ${x.empresa}` : ""}` })) });
  const menu = escolha("apps-escopo", p ? p.nome : "Pessoal", grupos, p ? p.pasta : "pessoal", "De quem são as contas")
    .replace('<span class="valor-escolha">', `${icone(p ? "folder" : "user")}<span class="valor-escolha">`);
  const frase = p ? `Contas do projeto, usadas nas sessões dele.<span class="mono">${esc(p.mostrar)}</span>` : "Contas suas, usadas na conversa com o Zé.";
  return `<div class="ap-escopo">${menu}<p>${frase}</p></div>`;
}

function conectados() {
  const contas = (estado.contas || []).filter((c) => c.estado !== "aguardando");
  if (!contas.length) return projeto() ? semApps(projeto().nome) : "";
  return `<div class="ap-titulo"><h2>Conectados</h2><span class="ap-n">${contas.length}</span></div><div class="ap-lista">${contas.map(linhaConta).join("")}</div>`;
}

function filtrados() {
  const termo = busca.trim().toLocaleLowerCase("pt-BR");
  return (catalogo?.apps || []).filter(([slug, nome, filtros]) =>
    (filtro < 0 || filtros.includes(filtro)) && (!termo || nome.toLocaleLowerCase("pt-BR").includes(termo) || slug.includes(termo)));
}

function ladrilho([slug, nome]) {
  const contas = contasDe(slug), ativas = contas.filter((c) => c.estado === "conectado").length;
  const [texto, classe] = ativas > 1 ? [`${ativas} contas`, "ligado"] : ativas ? ["Conectado", "ligado"] : contas.length ? ["Expirado", "expirado"] : [categoriaDe(slug), ""];
  return `<button type="button" class="ap-app" data-acao="ap-abrir" data-app="${esc(slug)}" aria-label="${esc(nome)}">${logo(slug)}<span class="ap-texto"><strong>${esc(nome)}</strong><small class="${classe}">${esc(texto)}</small></span><span class="ap-mais">${icone(contas.length ? "chevron-right" : "plus")}</span></button>`;
}

function grade() {
  const lista = filtrados();
  if (!lista.length) return `<p class="vazio">${catalogo ? "Nenhum app encontrado." : "Catálogo indisponível."}</p>`;
  const mais = lista.length > quantos ? `<div class="ap-rodape">${botao("Mostrar mais", "ap-mais")}</div>` : "";
  return `<div class="ap-grade">${lista.slice(0, quantos).map(ladrilho).join("")}</div>${mais}`;
}

const doCatalogo = () => `<div class="ap-titulo"><h2>Catálogo</h2><span class="ap-direita">${catalogo ? quantas(catalogo.apps.length, "app", "apps") : ""}</span></div>
  <label class="ap-busca">${icone("search")}<input id="ap-busca" type="search" placeholder="Buscar app" aria-label="Buscar app" autocomplete="off" value="${esc(busca)}"><kbd>/</kbd></label>
  <div class="ap-filtros" role="group" aria-label="Categorias">${["Todos", ...(catalogo?.filtros || [])].map((f, i) =>
    `<button type="button" class="ap-filtro" data-acao="ap-filtro" data-filtro="${i - 1}" aria-pressed="${i - 1 === filtro}">${esc(f)}</button>`).join("")}</div>
  <div id="ap-catalogo">${grade()}</div>`;

const ajustes = () => (estado.configurado ? ajustesHtml(estado.chave) : inicio());

PAGINAS.apps = async () => {
  // O projeto lembrado que sumiu (a pasta saiu) volta ao Pessoal; estado e catálogo sobem juntos.
  const pedirEstado = lerEstado().catch((erro) => { if (!escopo) throw erro; escopo = ""; lembrar(LEMBRAR_ESCOPO, ""); return api("apps"); });
  const pedirCatalogo = catalogo ? Promise.resolve(catalogo) : api("apps/catalogo").catch(() => null);
  const [novoEstado, novoCatalogo] = await Promise.all([pedirEstado, pedirCatalogo]);
  estado = novoEstado;
  if (estado.configurado && novoCatalogo) catalogo = novoCatalogo;
  const faixa = estado.erro ? `<div class="faixa"><span>${esc(estado.erro)}</span></div>` : "";
  const corpo = aba === "ajustes" ? ajustes() : estado.configurado ? `${seletor()}${conectados()}${doCatalogo()}` : inicio();
  return `${cabeca("Apps")}${sub("Contas de outros serviços que o Zé usa nas tarefas.")}${abasWorkspace("Integrações", ABAS_INTEGRACOES, "apps")}${abas()}${faixa}${corpo}`;
};

// --- a folha ao lado: conectar, aguardando o login e gerenciar ---

function regras(app, contagem = {}) {
  const p = permissoesDe(app);
  const n = (g) => contagem[g] === undefined ? (g === "ler" ? "Buscar, listar e abrir" : "Criar, enviar e apagar") : quantas(contagem[g], "ferramenta", "ferramentas");
  return `<div class="ap-bloco"><h3>Permissões</h3><div class="ap-lista">
    <div class="ap-regra"><div class="ap-texto"><strong>Ler</strong><small data-contagem="ler">${n("ler")}</small></div>${segmento("ler", p.ler)}</div>
    <div class="ap-regra"><div class="ap-texto"><strong>Agir</strong><small data-contagem="agir">${n("agir")}</small></div>${segmento("agir", p.agir)}</div>
  </div></div>`;
}

const cabecaFolha = (app, detalhe) => `<header>${logo(app, "g")}<div><h2 id="ap-folha-titulo">${esc(nomeDe(app))}</h2><small>${esc(detalhe)}${projeto() ? ` · ${icone("folder")}${esc(projeto().nome)}` : ""}</small></div><button type="button" class="x" data-acao="ap-fechar" aria-label="Fechar">${icone("x")}</button></header>`;

const MODOS = {
  conectar: (f) => `${cabecaFolha(f.app, categoriaDe(f.app))}
    <div class="ap-corpo">
      <div class="ap-bloco"><label>Nome da conta<input id="ap-nome" value="${esc(f.nome)}" maxlength="40" autocomplete="off" placeholder="pessoal"></label>
        <p class="ap-dica">Diferencia contas do mesmo app, como pessoal e trabalho.</p></div>
      ${regras(f.app)}
    </div>
    <footer>${botao("Cancelar", "ap-fechar")}${botao(`Continuar no ${esc(nomeDe(f.app))} ${icone("arrow-up-right")}`, "ap-continuar", "", "principal")}</footer>`,
  aguardando: (f) => `${cabecaFolha(f.app, `Conta: ${f.nome}`)}${esperaHtml(f, nomeDe(f.app))}`,
  gerenciar: (f) => {
    const contas = contasDe(f.app);
    const linhas = contas.map((c) => `<div class="ap-linha"><div class="ap-texto"><strong>${esc(c.nome)}</strong><small>${c.estado === "expirado" ? "Login vencido" : desde(c.desde)}</small></div>
      <span class="ap-estado ${c.estado === "expirado" ? "expirado" : ""}">${c.estado === "expirado" ? "Expirado" : "Conectado"}</span>
      <div class="botoes">${c.estado === "expirado" ? botao("Reconectar", "ap-reconectar", `data-app="${esc(c.app)}" data-nome="${esc(c.nome)}"`) : ""}${botao("Desconectar", "ap-desconectar", `data-conta="${esc(c.id)}"`)}</div></div>`).join("");
    const lista = f.ferramentas ? `<div class="ap-bloco"><h3>Por ferramenta</h3><div class="ap-lista" id="ap-ferramentas">${f.ferramentas.map((t) => `<div class="ap-ferramenta"><div class="ap-texto"><strong>${esc(t.nome)}</strong><small>${t.tipo === "ler" ? "Ler" : "Agir"}</small></div>
      <select data-ferramenta="${esc(t.ferramenta)}" aria-label="${esc(t.nome)}"><option value="">Padrão</option>${PERMISSOES.map(([v, r]) => `<option value="${v}" ${permissoesDe(f.app).ferramentas?.[t.ferramenta] === v ? "selected" : ""}>${r}</option>`).join("")}</select></div>`).join("")}</div></div>` : "";
    return `${cabecaFolha(f.app, `${categoriaDe(f.app)} · ${quantas(contas.length, "conta", "contas")}`)}
    <div class="ap-corpo">
      <div class="ap-bloco"><h3>Contas</h3><div class="ap-lista">${linhas}<button type="button" class="ap-adicionar" data-acao="ap-adicionar">${icone("plus")}Adicionar conta</button></div></div>
      ${regras(f.app, f.contagem)}
      ${f.ferramentas ? lista : `<button type="button" class="ap-link" data-acao="ap-por-ferramenta">Ajustar por ferramenta</button>`}
    </div>
    <footer><span class="botoes">${botao("Remover app", "ap-remover", "", "perigo")}</span>${botao("Salvar", "ap-salvar", "", "principal")}</footer>`;
  },
};

function desenharFolha() {
  document.querySelectorAll(".ap-veu, .ap-folha").forEach((e) => e.remove());
  if (!folha) return;
  const foco = /** @type {HTMLElement | null} */ (document.activeElement);
  document.body.insertAdjacentHTML("beforeend", `<div class="ap-veu" data-acao="ap-fechar"></div><aside class="ap-folha" role="dialog" aria-modal="true" aria-labelledby="ap-folha-titulo">${MODOS[folha.modo](folha)}</aside>`);
  folha.volta = folha.volta || foco;
  /** @type {HTMLElement} */ (document.querySelector("#ap-nome, .ap-folha .x"))?.focus();
}

function abrirFolha(f) { clearInterval(espera); folha = f; desenharFolha(); }
function fecharFolha() {
  clearInterval(espera);
  const volta = folha?.volta;
  folha = null; desenharFolha();
  if (volta?.isConnected) volta.focus();
}

const escolhido = (grupo) => /** @type {HTMLElement | null} */ (document.querySelector(`.ap-folha [data-grupo="${grupo}"] [aria-pressed="true"]`))?.dataset.valor;

/** Acompanha a conta nova até ficar conectada (ou falhar), consultando o Zé. */
function aguardar() {
  clearInterval(espera);
  const ate = Date.now() + LIMITE_MS;
  espera = setInterval(async () => {
    if (!folha || folha.modo !== "aguardando" || Date.now() > ate) { clearInterval(espera); return; }
    try {
      const r = await lerEstado();
      const conta = (r.contas || []).find((c) => c.id === folha?.conta);
      if (!conta || conta.estado === "aguardando") return;
      clearInterval(espera);
      if (conta.estado === "conectado") {
        toast(`${nomeDe(folha.app)} conectado.`);
        fecharFolha(); await recarregar();
      } else { folha.falhou = true; desenharFolha(); }
    } catch { /* o próximo ciclo tenta de novo */ }
  }, ESPERA_MS);
}

/** Pede o login e abre a aba do serviço (no PC, no navegador de quem usa, pelo Zé). */
async function conectar(b, app, nome, ler, agir) {
  const guia = NO_PC ? null : window.open("about:blank", "_blank");
  if (guia) guia.opener = null;
  let r;
  try { r = await ocupado(b, () => api("apps/conectar", doEscopo({ app, nome, ler, agir }))); }
  catch (erro) { guia?.close(); throw erro; }
  if (guia) guia.location.href = r.url;
  else if (NO_PC) api("link/abrir", { url: r.url }).catch(() => window.open(r.url, "_blank", "noopener"));
  abrirFolha({ modo: "aguardando", app, nome, url: r.url, conta: r.conta, volta: folha?.volta });
  aguardar();
}

async function carregarFerramentas() {
  const f = folha;
  const { ferramentas } = await api("apps/ferramentas", doEscopo({ app: f.app }));
  if (folha !== f) return;
  f.lista = ferramentas;
  f.contagem = { ler: ferramentas.filter((t) => t.tipo === "ler").length, agir: ferramentas.filter((t) => t.tipo === "agir").length };
  for (const g of ["ler", "agir"]) { const el = document.querySelector(`.ap-folha [data-contagem="${g}"]`); if (el) el.textContent = quantas(f.contagem[g], "ferramenta", "ferramentas"); }
}

function atualizarGrade() {
  const lugar = document.getElementById("ap-catalogo");
  if (lugar) lugar.innerHTML = grade();
}

Object.assign(ACOES, {
  "ap-aba": (b) => {
    aba = b.dataset.aba; lembrar(LEMBRAR, aba);
    return recarregar();
  },
  "ap-chave": async (b) => {
    const campo = /** @type {HTMLInputElement} */ (document.getElementById("ap-chave"));
    const r = await ocupado(b, () => api("apps/chave", { chave: campo.value }));
    toast(r.aviso); catalogo = null; aba = "apps"; await recarregar();
  },
  "ap-trocar": () => {
    const lugar = document.getElementById("ap-chave-atual");
    lugar.innerHTML = `<label class="ap-nova-chave">Nova chave de projeto<div class="linha"><input id="ap-chave" class="mono" placeholder="ak_…" autocomplete="off" spellcheck="false">${botao("Salvar", "ap-chave", "", "principal")}${botao("Cancelar", "ap-aba", 'data-aba="ajustes"', "discreta")}</div></label>`;
    document.getElementById("ap-chave").focus();
  },
  "ap-chave-remover": (b) => confirmar(b, "Remover a chave?", async () => { await api("apps/chave/remover", {}); catalogo = null; await recarregar(); }),
  "ap-filtro": (b) => {
    filtro = Number(b.dataset.filtro); quantos = POR_VEZ;
    document.querySelectorAll(".ap-filtro").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    atualizarGrade();
  },
  "ap-mais": () => { quantos += POR_VEZ * 2; atualizarGrade(); },
  "ap-abrir": (b) => {
    const app = b.dataset.app;
    if (contasDe(app).length) ACOES["ap-gerenciar"](b);
    else abrirFolha({ modo: "conectar", app, nome: "principal" });
  },
  "ap-gerenciar": (b) => { abrirFolha({ modo: "gerenciar", app: b.dataset.app }); carregarFerramentas().catch(() => {}); },
  "ap-adicionar": () => abrirFolha({ modo: "conectar", app: folha.app, nome: "", volta: folha.volta }),
  "ap-fechar": () => fecharFolha(),
  "ap-segmento": (b) => b.parentElement.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b))),
  "ap-continuar": (b) => {
    const nome = /** @type {HTMLInputElement} */ (document.getElementById("ap-nome")).value.trim();
    if (!nome) throw new Error("Dê um nome à conta.");
    return conectar(b, folha.app, nome, escolhido("ler"), escolhido("agir"));
  },
  "ap-reconectar": (b) => {
    const p = permissoesDe(b.dataset.app);
    folha = folha || { modo: "conectar", app: b.dataset.app };
    return conectar(b, b.dataset.app, b.dataset.nome, p.ler, p.agir);
  },
  "ap-tentar": () => abrirFolha({ modo: "conectar", app: folha.app, nome: folha.nome, volta: folha.volta }),
  "ap-cancelar": async () => {
    const conta = folha?.conta;
    fecharFolha();
    if (conta) await api("apps/desconectar", doEscopo({ conta })).catch(() => {}); // o login não terminado sai
  },
  "ap-desconectar": (b) => confirmar(b, "Desconectar?", async () => {
    estado = { ...estado, ...(await api("apps/desconectar", doEscopo({ conta: b.dataset.conta }))) };
    if (contasDe(folha.app).length) desenharFolha(); else fecharFolha();
    toast("Conta desconectada."); await recarregar();
  }),
  "ap-por-ferramenta": async (b) => {
    if (!folha.lista) await ocupado(b, carregarFerramentas);
    folha.ferramentas = folha.lista; desenharFolha();
  },
  "ap-salvar": async (b) => {
    const ferramentas = folha.ferramentas ? Object.fromEntries([...document.querySelectorAll(".ap-folha [data-ferramenta]")]
      .map((s) => [/** @type {HTMLElement} */ (s).dataset.ferramenta, /** @type {HTMLSelectElement} */ (s).value]).filter(([, v]) => v)) : undefined;
    estado = await ocupado(b, () => api("apps/permissoes", doEscopo({ app: folha.app, ler: escolhido("ler"), agir: escolhido("agir"), ferramentas })));
    toast("Permissões salvas."); fecharFolha(); await recarregar();
  },
  "ap-remover": (b) => confirmar(b, "Remover o app?", async () => {
    await api("apps/remover", doEscopo({ app: folha.app }));
    toast(`${nomeDe(folha.app)} removido.`); fecharFolha(); await recarregar();
  }),
});

// O seletor Pessoal / projeto (o componente de escolha do painel).
ESCOLHAS["apps-escopo"] = async (valor) => {
  escopo = valor === "pessoal" ? "" : valor; lembrar(LEMBRAR_ESCOPO, escopo); quantos = POR_VEZ;
  await recarregar();
};

document.addEventListener("input", (ev) => {
  if (/** @type {HTMLElement} */ (ev.target).id !== "ap-busca") return;
  busca = /** @type {HTMLInputElement} */ (ev.target).value; quantos = POR_VEZ; atualizarGrade();
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && folha) { ev.preventDefault(); fecharFolha(); return; }
  const alvo = /** @type {HTMLElement} */ (ev.target);
  if (ev.key === "Enter" && alvo.id === "ap-chave") { ev.preventDefault(); /** @type {HTMLElement} */ (alvo.closest(".linha")?.querySelector('[data-acao="ap-chave"]'))?.click(); }
  if (ev.key === "/" && location.hash === "#apps" && !folha && !alvo.closest("input, textarea, select, [contenteditable]")) { ev.preventDefault(); document.getElementById("ap-busca")?.focus(); }
});
window.addEventListener("hashchange", () => { if (folha) fecharFolha(); });
