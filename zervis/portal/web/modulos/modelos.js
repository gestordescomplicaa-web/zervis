import { $, api, botao, confirmar, esc, item, mostrar, ocupado, sub, toast, valorCampo, xis } from "../painel.js";
import { ACOES, recarregar } from "./acoes.js";
import { compartilhado, carregadas } from "./estado.js";
import { GRUPOS_CEREBRO, TIPO_CONTA, agruparProvedores, logoMarca } from "./logos.js";

// --- Modelos: provedor, modelo e chave ---

export function desenharChave() {
  const area = $("area-chave");
  if (!area) return;
  const ponte = compartilhado.modelo.motor === "ponte";
  $("campo-endereco").hidden = !ponte;
  const campoEnd = /** @type {HTMLInputElement | null} */ ($("endereco"));
  if (campoEnd) { campoEnd.disabled = !ponte; if (!ponte) campoEnd.value = ""; }
  const k = compartilhado.modelo.chaves[compartilhado.modelo.motor] || { usa: false };
  if (!k.usa) {
    area.innerHTML = compartilhado.modelo.motor === "contas" ? '<p class="nota">Usa as contas configuradas em Contas.</p>'
      : compartilhado.modelo.motor === "omniroute" ? '<p class="nota">Usa a conexão do OmniRoute configurada no Cérebro.</p>'
      : compartilhado.modelo.motor === "local" ? '<p class="nota">Usa o Ollama local desta máquina (sem chave).</p>'
      : contaEmUso(["codex", "antigravity", "opencode"].includes(compartilhado.modelo.motor) ? compartilhado.modelo.motor : "claude");
    return;
  }
  const estado = k.tem ? `<span class="etiqueta bom">chave guardada · …${esc(k.fim)}</span>` : '<span class="etiqueta alerta">sem chave</span>';
  area.innerHTML = `<div class="linha">${estado}<input id="chave" type="password" class="mono" placeholder="colar chave" autocomplete="new-password" spellcheck="false">
    ${botao("Guardar chave", "chave-guardar")}${k.tem && k.origem === "painel" ? xis("chave-apagar", "", "Apagar chave") : ""}</div>`;
}

// --- Perfil e acesso ao Claude (também na configuração inicial) ---

const seletorAgente = (atual, lista = compartilhado.agentes) => agruparProvedores(lista, GRUPOS_CEREBRO, (a) => a.disponivel
  ? `<button type="button" data-acao="cerebro-escolher" data-agente="${esc(a.id)}" aria-pressed="${a.id === atual}">${logoMarca(a.id)}${esc(a.nome)}</button>`
  : `<button type="button" disabled>${logoMarca(a.id)}${esc(a.nome)} <small>Em breve</small></button>`);

export function camposPerfil(cfg) {
  const p = cfg.perfil;
  const opcoes = cfg.fusos.map((f) => `<option value="${esc(f)}" ${f === p.fuso ? "selected" : ""}>${esc(f.replaceAll("_", " "))}</option>`).join("");
  return `<div class="campos">
    <label>Nome<input id="perfil-nome" value="${esc(p.nome)}" maxlength="60" placeholder="Como o Zé deve chamar você" autocomplete="given-name"></label>
    <label>Sobre você<textarea id="perfil-sobre" rows="4" maxlength="2000" placeholder="Profissão, projetos e preferências de trabalho.">${esc(p.sobre)}</textarea></label>
    <label>Fuso horário<select id="perfil-fuso"><option value="" ${p.fuso ? "" : "selected"}>Do sistema (${esc(cfg.fuso_sistema.replaceAll("_", " "))})</option>${opcoes}</select></label>
  </div>`;
}

export function prepararAcesso(cfg) {
  compartilhado.acessoTela = { ...cfg.acesso, agentes: cfg.agentes, link: cfg.chave_anthropic, linkOpenai: cfg.chave_openai, openaiSalva: cfg.openai_salva, modelo: compartilhado.acessoTela.modelo };
}

// Outra conta, outro plano: as listas de modelos do Cérebro e das Respostas rápidas mudam.
export async function modelosDaConta() {
  const c = await api("cerebro");
  Object.assign(compartilhado.acessoTela, completo(c)); compartilhado.modelo.listas = c.listas; desenharAcesso();
  if ($("campo-modelo")) $("campo-modelo").innerHTML = "Modelo" + campoModelo(compartilhado.modelo.motor, valorCampo("modelo")?.value);
}

export const completo = (c) => ({ cerebro: c.completo.provedor, modelo: c.completo.modelo, modelos: c.completo.modelos, omniroute: c.completo.omniroute, local: c.completo.local, api: c.completo.api, apiProvedores: c.api_provedores });

// O modelo das Respostas rápidas: lista com a versão para Claude, Codex e Anthropic; campo livre
// para os motores com modelos demais (OpenAI, OpenRouter, Ponte).
export function campoModelo(motor, atual) {
  const lista = compartilhado.modelo.listas?.[motor];
  if (!lista?.length) return `<input id="modelo" class="mono" value="${esc(atual || "")}" placeholder="Padrão da conta" autocomplete="off" spellcheck="false">`;
  const escolhido = lista.find((m) => m.id === atual || m.id.includes(`-${atual}-`))?.id || atual || "";
  const opcoes = [...(lista.some((m) => m.id === escolhido) || !escolhido ? [] : [{ id: escolhido, nome: escolhido }]), ...lista];
  return `<select id="modelo">${["codex", "antigravity", "opencode"].includes(motor) ? `<option value="" ${escolhido ? "" : "selected"}>Padrão da conta</option>` : ""}${opcoes.map((m) => `<option value="${esc(m.id)}" ${m.id === escolhido ? "selected" : ""}>${esc(m.nome)}</option>`).join("")}</select>`;
}

// O modelo do cérebro, da mesma lista das sessões; o atual entra mesmo se não estiver nela.
function seletorModelo(a) {
  const lista = a.modelos || [];
  const atual = lista.find((m) => m.id === a.modelo || m.id.includes(`-${a.modelo}-`))?.id || a.modelo || "";
  const opcoes = [...(lista.some((m) => m.id === atual) || !atual ? [] : [{ id: atual, nome: atual }]), ...lista];
  if (!opcoes.length) return `<p class="nota">Modelo: padrão da conta</p>`;
  const padrao = ["codex", "antigravity", "opencode"].includes(a.cerebro) ? `<option value="" ${atual ? "" : "selected"}>Padrão da conta</option>` : "";
  return `<label>Modelo<select data-mudar="cerebro-modelo">${padrao}${opcoes.map((m) => `<option value="${esc(m.id)}" ${m.id === atual ? "selected" : ""}>${esc(m.nome)}</option>`).join("")}</select></label>`;
}

// O cérebro pelo OmniRoute de quem usa: endereço e chave; os modelos vêm do próprio OmniRoute.
function cartaoOmni(a) {
  const o = a.omniroute || {}, pronto = o.tem_chave && o.endereco && !a.omniPendente;
  return `<div class="cabeca"><h2>Cérebro</h2><span class="etiqueta ${pronto ? "bom" : "alerta"}">${pronto ? "Configurado" : "Não configurado"}</span></div>
    ${sub("Entende os pedidos com ação e usa as ferramentas do Zé.")}${seletorAgente("omniroute")}
    <div class="linha"><label>Endereço<input id="omni-endereco" class="mono" value="${esc(o.endereco || "")}" placeholder="http://127.0.0.1:20128" autocomplete="off" spellcheck="false"></label>
      <label>Chave de API<input id="omni-chave" type="password" class="mono" placeholder="${o.tem_chave ? "Salva" : "Chave do OmniRoute"}" autocomplete="off" spellcheck="false"></label></div>
    <div class="linha">${botao("Salvar", "omni-salvar", "", "principal")}${a.omniPendente ? "" : botao("Testar conexão", "acesso-testar")}</div>
    ${!a.omniPendente && a.modelos?.length ? seletorModelo(a) : ""}
    <p class="resultado" id="resultado-acesso"></p>`;
}

// O cérebro local (ADR 0063): um modelo do Ollama desta máquina, sem gastar os planos.
function cartaoLocal(a) {
  const l = a.local || {}, pronto = l.no_ar && (a.modelos || []).some((m) => m.id === a.modelo);
  const estado = !l.no_ar ? "Ollama fora do ar" : !pronto ? "Modelo não instalado" : l.preparando ? "Preparando…" : "Pronto";
  return `<div class="cabeca"><h2>Cérebro</h2><span class="etiqueta ${pronto && !l.preparando ? "bom" : "alerta"}">${estado}</span></div>
    ${sub("Um modelo deste computador, pelo Ollama: conversa e usa as ferramentas do Zé sem gastar os planos. Código e sessões continuam nos agentes.")}${seletorAgente("local")}
    ${l.no_ar && a.modelos?.length ? seletorModelo(a) : ""}
    <p class="nota">${!l.no_ar ? `Inicie o Ollama em ${esc(l.endereco || "http://127.0.0.1:11434")}.`
      : l.preparando ? "Lendo a persona e as ferramentas: uns 2 a 3 minutos, com a placa de vídeo no máximo. Depois, cada resposta sai em segundos. Para parar, volte para o Claude."
      : a.modelos?.length ? "Só aparecem os modelos que passaram no teste com as ferramentas do Zé nesta máquina."
      : "Nenhum modelo instalado funciona como cérebro. Instale o recomendado: <span class=\"mono\">ollama pull gemma4:e4b</span>."}</p>
    <div class="linha">${botao("Testar conexão", "acesso-testar")}</div>
    <p class="resultado" id="resultado-acesso"></p>`;
}

// O cérebro por chave de API (Gemini API, OpenRouter, OpenAI): mesma chave das Respostas rápidas.
function cartaoApi(a) {
  const info = a.api || a.apiProvedores?.[a.cerebro] || {}, k = info.chave || {};
  const pronto = Boolean(k.tem) && !a.apiPendente;
  const remover = k.tem && k.origem === "painel" ? botao("Remover", "api-chave-apagar", `data-motor="${esc(info.motor || "")}"`, "discreta") : "";
  return `<div class="cabeca"><h2>Cérebro</h2><span class="etiqueta ${pronto ? "bom" : "alerta"}">${pronto ? "Configurado" : "Não configurado"}</span></div>
    ${sub("Entende os pedidos com ação e usa as ferramentas do Zé pela API do provedor. Pago por uso; respeita o teto mensal de API.")}${seletorAgente(a.cerebro)}
    <div class="linha"><input id="api-chave" type="password" class="mono" placeholder="${k.tem ? "•••• " + esc(k.fim) : "Chave de API"}" autocomplete="off" spellcheck="false" aria-label="Chave de API de ${esc(info.nome || a.cerebro)}">
      ${botao("Salvar", "api-chave-salvar", `data-agente="${esc(a.cerebro)}" data-motor="${esc(info.motor || "")}"`, "principal")}${remover}${pronto ? botao("Testar conexão", "acesso-testar") : ""}</div>
    <p class="nota">${info.link ? `<a href="${esc(info.link)}" target="_blank" rel="noopener">Obter chave de API ↗</a> ` : ""}A mesma chave vale também nas Respostas rápidas.</p>
    ${pronto && a.modelos?.length ? seletorModelo(a) : ""}
    <p class="resultado" id="resultado-acesso"></p>`;
}

export function desenharAcesso() {
  const area = $("cartao-acesso");
  if (!area) return;
  const a = compartilhado.acessoTela, cerebro = area.dataset.contexto === "cerebro";
  if (cerebro && a.cerebro === "omniroute") { area.innerHTML = cartaoOmni(a); return; }
  if (cerebro && a.cerebro === "local") { area.innerHTML = cartaoLocal(a); return; }
  if (cerebro && (a.api || a.apiProvedores?.[a.cerebro])) { area.innerHTML = cartaoApi(a); return; }
  // O Codex, o Antigravity e o OpenCode usam a conta em uso; o Claude também aceita a chave de API.
  const agente = cerebro && ["codex", "antigravity", "opencode"].includes(a.cerebro) ? a.cerebro : "claude";
  const cs = compartilhado.contasTela.agentes.find((x) => x.id === agente);
  const pronto = agente === "claude" ? Boolean(a.metodo) : Boolean(cs?.contas.find((x) => x.id === cs.em_uso)?.logado);
  const estado = pronto ? '<span class="etiqueta bom">Configurado</span>' : '<span class="etiqueta alerta">Não configurado</span>';
  const temChave = a.metodo === "chave" && a.origem === "painel";
  const topo = cerebro
    ? `<div class="cabeca"><h2>Cérebro</h2>${estado}</div>
      ${sub("Entende os pedidos com ação e usa as ferramentas do Zé.")}
      ${seletorAgente(agente)}
      ${seletorModelo(a)}`
    : `<div class="cabeca"><h2>Agente</h2>${estado}</div>
      ${sub("O Zé usa o agente instalado nesta máquina, com o login feito nele.")}`;
  area.innerHTML = `${topo}
    ${contaEmUso(agente)}
    ${agente === "claude" ? `<details class="alternativa" ${temChave ? "open" : ""}><summary>Usar chave de API da Anthropic</summary>
      <div class="linha"><input id="segredo-acesso" type="password" class="mono" placeholder="${temChave ? "•••• " + esc(a.fim) : "Chave de API"}" autocomplete="off" spellcheck="false" aria-label="Chave de API da Anthropic">
        ${botao("Salvar", "acesso-salvar", "", "principal")}${temChave ? botao("Remover", "acesso-remover", "", "discreta") : ""}</div>
      <p class="nota"><a href="${esc(a.link)}" target="_blank" rel="noopener">Obter chave de API ↗</a> Pago por uso; vence o login quando preenchida.</p>
    </details>` : ["antigravity", "opencode"].includes(agente) ? "" : `<details class="alternativa"><summary>Usar chave de API da OpenAI</summary>
      <div class="linha"><input id="segredo-codex" type="password" class="mono" placeholder="Chave de API" autocomplete="off" spellcheck="false" aria-label="Chave de API da OpenAI">
        ${botao("Salvar", "codex-chave-salvar", "", "principal")}${a.openaiSalva ? botao("Usar a das Respostas rápidas", "codex-chave-reusar") : ""}</div>
      <p class="nota"><a href="${esc(a.linkOpenai || "")}" target="_blank" rel="noopener">Obter chave de API ↗</a> Pago por uso; substitui o login da conta no Codex.</p>
    </details>`}
    <div class="linha">${botao("Testar conexão", "acesso-testar")}</div>
    <p class="resultado" id="resultado-acesso"></p>`;
}

export const lerPerfil = () => ({ nome: valorCampo("perfil-nome").value, sobre: valorCampo("perfil-sobre").value, fuso: valorCampo("perfil-fuso").value });

// --- Contas dos agentes (ADR 0016): cada conta é uma pasta de login do próprio agente ---

let vigiaContas = null;

function contaEmUso(agente) {
  const ag = compartilhado.contasTela.agentes.find((x) => x.id === agente);
  const c = ag?.contas.find((x) => x.id === ag.em_uso);
  if (!c) return "";
  return `<p class="nota">${logoMarca(agente, 14)} Conta: <strong>${esc(c.nome)}</strong>${c.email ? ` · ${esc(c.email)}` : ""}${c.logado ? "" : " · sem login"}</p>`;
}

function linhaConta(ag, c) {
  if (c.provedor) return linhaProvedor(c);
  if (ag.id === "opencode") {
    const estado = c.logado ? '<span class="etiqueta bom">Em uso</span>' : '<span class="etiqueta alerta">Sem chave</span>';
    const detalhe = c.logado
      ? `${esc(c.plano || "Pronto")} · ou rode <code>${esc(c.comando)}</code> no terminal`
      : `Salve uma chave de API acima (Gemini, OpenRouter, OpenAI ou Anthropic) ou rode <code>${esc(c.comando)}</code> no terminal.`;
    return item(esc(c.nome), detalhe, estado);
  }
  const emUso = ag.em_uso === c.id;
  const estado = emUso && c.logado ? '<span class="etiqueta bom">Em uso</span>'
    : c.logado ? '<span class="etiqueta">Conectada</span>' : '<span class="etiqueta alerta">Sem login</span>';
  const detalhe = c.logado ? [c.email, c.plano && c.plano[0].toUpperCase() + c.plano.slice(1)].filter(Boolean).map(esc).join(" · ")
    : `Entre pelo ${esc(ag.nome)}: <code>${esc(c.comando)}</code>`;
  const dados = `data-id="${esc(c.id)}"`;
  const acoes = (c.logado && !emUso ? botao("Usar", "conta-usar", dados) : "")
    // Uma conta só (o Antigravity): trocar a conta Google é dentro do próprio agente.
    + (c.logado && ag.varias === false ? "" : botao(c.logado ? "Trocar login" : "Entrar", "conta-entrar", dados, c.logado ? "discreta" : "principal"))
    + (c.padrao ? "" : xis("conta-remover", dados, "Remover conta"));
  return item(esc(c.nome), detalhe, estado + acoes);
}

// A conta de outro provedor no Claude Code: só a chave, sem login; vale nas sessões.
function linhaProvedor(c) {
  const estado = c.logado ? '<span class="etiqueta">Conectada</span>' : '<span class="etiqueta alerta">Sem chave</span>';
  const detalhe = `${esc(c.plano)} · pago por uso · escolha no agente e conta da sessão`;
  return item(esc(c.nome), detalhe, estado + xis("conta-remover", `data-id="${esc(c.id)}"`, "Remover conta"));
}

function adicionarProvedor(p) {
  return `<div class="add"><input type="password" data-chave-provedor="${esc(p.id)}" placeholder="Chave de API da ${esc(p.nome)} (para usar no Claude Code)" autocomplete="off" spellcheck="false" aria-label="Chave de API da ${esc(p.nome)}">${botao(`Adicionar ${esc(p.nome)}`, "conta-provedor", `data-provedor="${esc(p.id)}"`)}</div>
    <p class="nota"><a href="${esc(p.criar_chave)}" target="_blank" rel="noopener">Criar chave na ${esc(p.nome)} ↗</a> O Zé testa a chave e lista os modelos dela; o modelo do Claude Code passa a ser o da ${esc(p.nome)}, pago por uso.</p>`;
}

// --- Entrar na conta pelo painel (ADR 0035): o login do agente roda no Zé, a tela mostra o link
// e recebe o código. Funciona num servidor sem tela e no celular.

function caixaLogin(c) {
  if (!compartilhado.loginTela || compartilhado.loginTela.id !== c.id) return "";
  return `<div class="login-agente" id="login-agente">
    <p class="nota">Abra o link, autorize com a conta e, se for pedido, cole o código aqui.</p>
    <pre class="mono login-texto" id="login-texto"></pre>
    <div class="linha" id="login-links"></div>
    <div class="linha"><input id="login-codigo" class="mono" placeholder="Código" autocomplete="off" spellcheck="false" aria-label="Código do login">
      ${botao("Enviar código", "login-codigo-enviar", `data-id="${esc(c.id)}"`, "principal")}${botao("Cancelar", "login-cancelar", `data-id="${esc(c.id)}"`, "discreta")}</div>
    <p class="resultado" id="resultado-login"></p>
  </div>`;
}

export function mostrarLogin(r) {
  const texto = $("login-texto"), lista = $("login-links");
  if (!texto || !lista) return;
  const conteudo = r.texto || "Iniciando o login…";
  if (texto.textContent !== conteudo) {
    texto.textContent = conteudo;
    texto.scrollTop = texto.scrollHeight;
  }
  const html = (r.links || []).map((l) => `<a class="externo" href="${esc(l)}" target="_blank" rel="noopener">Abrir link ↗</a>`).join("");
  if (lista.innerHTML !== html) lista.innerHTML = html;
}

export async function acompanharLogin(id) {
  while (compartilhado.loginTela && compartilhado.loginTela.id === id) {
    let r;
    try { r = await api("conta/login/ler", { id, espera: 2 }); } catch { await new Promise((ok) => setTimeout(ok, 1500)); continue; }
    if (!compartilhado.loginTela || compartilhado.loginTela.id !== id) return;
    mostrarLogin(r);
    if (r.codigo === 0) {
      compartilhado.loginTela = null; compartilhado.contasTela = r.contas; desenharContas(); desenharAcesso();
      mostrar("resultado-contas", true, r.aviso); await modelosDaConta(); return;
    }
    if (!r.ativo) { mostrar("resultado-login", false, "O login não terminou."); compartilhado.loginTela = null; return; }
  }
}

function caixaInstalarCli(ag) {
  const inst = ag.instalar || {};
  const cmd = inst.comando ? `<div class="linha"><code>${esc(inst.comando)}</code>${botao("Copiar comando", "conta-copiar-comando", `data-comando="${esc(inst.comando)}"`)}</div>` : "";
  const link = inst.url ? `<a class="externo" href="${esc(inst.url)}" target="_blank" rel="noopener">Instalar ${esc(ag.nome)} ↗</a>` : "";
  return `<div class="item"><div><strong>CLI do ${esc(ag.nome)} não encontrado nesta máquina</strong><p class="nota">Instale o programa oficial no terminal/SSH e clique em conferir.</p>${cmd}</div><div class="linha">${link}${botao("Conferir de novo", "contas-conferir")}</div></div>`;
}

export function desenharContas() {
  const area = $("cartao-contas");
  if (!area) return;
  area.innerHTML = `<div class="cabeca"><h2>Contas</h2></div>
    ${sub("Contas dos agentes nesta máquina. O login é feito no próprio agente; o Zé só usa.")}
    ${compartilhado.contasTela.agentes.map((ag) => `<h3 class="subtitulo">${logoMarca(ag.id)} ${esc(ag.nome)}${TIPO_CONTA[ag.id] ? ` <span class="etiqueta">${esc(TIPO_CONTA[ag.id])}</span>` : ""}${ag.instalado ? "" : ' <span class="etiqueta">Não instalado</span>'}</h3>
      <div class="itens">${ag.instalado ? ag.contas.map((c) => linhaConta(ag, c) + caixaLogin(c)).join("") : caixaInstalarCli(ag)}</div>
      ${!ag.instalado || ag.varias === false ? "" : `<div class="add"><input data-nova-conta="${esc(ag.id)}" placeholder="Nome de outra conta do ${esc(ag.nome)}" maxlength="40" autocomplete="off">${botao("Adicionar", "conta-adicionar", `data-agente="${esc(ag.id)}"`)}</div>`}
      ${(ag.provedores || []).map(adicionarProvedor).join("")}`).join("")}
    <p class="resultado" id="resultado-contas"></p>`;
}

export async function recarregarContas() {
  compartilhado.contasTela = await api("contas");
  desenharContas(); desenharAcesso();
}

// Depois de "Entrar", a tela confere sozinha por alguns minutos até o login aparecer.
function vigiarContas() {
  clearInterval(vigiaContas);
  let voltas = 0;
  vigiaContas = setInterval(async () => {
    if (++voltas > 60 || !$("cartao-contas")) { clearInterval(vigiaContas); return; }
    try { await recarregarContas(); } catch { /* o batimento mostra se o Zé caiu */ }
  }, 3000);
}

// --- Escuta: a chave do Deepgram ---

export function desenharEscuta() {
  const area = $("cartao-escuta");
  if (!area) return;
  const k = compartilhado.escuta.deepgram;
  const estado = k.tem ? '<span class="etiqueta bom">Configurado</span>' : '<span class="etiqueta alerta">Não configurado</span>';
  area.innerHTML = `<div class="cabeca"><h2>Reconhecimento de fala</h2>${estado}<a class="externo" href="${esc(compartilhado.escuta.cadastro)}" target="_blank" rel="noopener">Obter chave de API ↗</a></div>
    ${sub("Deepgram. Converte a fala em texto nos comandos de voz.")}
    <div class="linha"><input id="chave-escuta" type="password" class="mono" placeholder="${k.tem ? "•••• " + esc(k.fim) : "Chave de API"}" autocomplete="off" spellcheck="false" aria-label="Chave de API do Deepgram">
      ${botao("Salvar", "escuta-guardar", "", "principal")}${botao("Testar conexão", "escuta-testar")}${k.tem ? botao("Remover", "escuta-apagar", "", "discreta") : ""}</div>
    <p class="resultado" id="resultado-escuta"></p>`;
}

/** O que "Só no Live" e "Sempre" querem dizer, e se as respostas rápidas estão em uso agora. */
export const notaDoQuando = (quando, ativa) => ((quando || "live") === "live" ? "Responde na conversa em tempo real (o Live); no Normal e no teclado, vai tudo ao modelo principal." : "Responde a conversa simples em qualquer modo.") + (ativa ? " Em uso agora." : "");

export const lerModelo = () => ({ ligada: /** @type {HTMLInputElement} */ (document.querySelector('[data-mudar="via-ligada"]')).checked, quando: compartilhado.modelo.quando || "live", motor: compartilhado.modelo.motor, modelo: valorCampo("modelo").value.trim(), endereco: compartilhado.modelo.motor === "ponte" ? valorCampo("endereco").value.trim() : "" });

Object.assign(ACOES, {
  "cerebro-escolher": async (b) => {
    const pedido = b.dataset.agente;
    const c = await ocupado(b, () => api("cerebro/escolher", { agente: pedido }));
    Object.assign(compartilhado.acessoTela, completo(c));
    if (pedido === "omniroute" && c.completo.provedor !== "omniroute") Object.assign(compartilhado.acessoTela, { cerebro: "omniroute", omniPendente: true, apiPendente: false });
    else if (c.api_provedores?.[pedido] && c.completo.provedor !== pedido) Object.assign(compartilhado.acessoTela, { cerebro: pedido, apiPendente: true, omniPendente: false, api: c.api_provedores[pedido], modelos: c.api_provedores[pedido].modelos });
    else Object.assign(compartilhado.acessoTela, { omniPendente: false, apiPendente: false });
    desenharAcesso(); toast(c.aviso || "Agente atualizado.");
  },
  "conta-copiar-comando": async (b) => {
    await navigator.clipboard.writeText(b.dataset.comando || ""); toast("Comando copiado.");
  },
  "contas-conferir": async (b) => {
    await ocupado(b, () => carregadas.recarregarContas()); toast("CLIs conferidos.");
  },
  "api-chave-salvar": async (b) => {
    const agente = b.dataset.agente || compartilhado.acessoTela.cerebro;
    const motor = b.dataset.motor || "";
    let c = await ocupado(b, () => api("chave", { motor, chave: valorCampo("api-chave").value }));
    if (compartilhado.acessoTela.apiPendente || c.completo.provedor !== agente) {
      c = await api("cerebro/escolher", { agente });
    }
    const trocou = c.completo.provedor === agente;
    compartilhado.modelo.chaves = c.chaves;
    Object.assign(compartilhado.acessoTela, completo(c), trocou ? { apiPendente: false } : { cerebro: agente, apiPendente: true, api: c.api_provedores?.[agente] });
    desenharAcesso(); desenharChave();
    recarregarContas().catch(() => {});
    mostrar("resultado-acesso", trocou, c.aviso || "Chave salva.");
  },
  "api-chave-apagar": (b) => confirmar(b, "Remover a chave?", async () => {
    const c = await api("chave/apagar", { motor: b.dataset.motor || "" });
    compartilhado.modelo.chaves = c.chaves;
    Object.assign(compartilhado.acessoTela, completo(c), { apiPendente: false });
    desenharAcesso(); desenharChave(); recarregarContas().catch(() => {}); toast(c.aviso || "Chave removida.");
  }),
  "orcamento-salvar": async (b) => {
    const teto = Number(valorCampo("orc-teto").value || 0);
    const r = await ocupado(b, () => api("orcamento/salvar", { teto_mensal_usd: teto }));
    toast(r.aviso || "Teto salvo.");
    await recarregar();
  },
});

// Para o núcleo do painel (as ações, a navegação), que chama este módulo depois que ele carrega.
Object.assign(carregadas, { acompanharLogin, campoModelo, completo, desenharAcesso, desenharChave, desenharContas, desenharEscuta, lerModelo, lerPerfil, modelosDaConta, mostrarLogin, notaDoQuando, recarregarContas });
