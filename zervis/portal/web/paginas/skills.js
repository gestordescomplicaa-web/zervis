import { ACOES, MUDAR, recarregar } from "../modulos/acoes.js";
import { ABAS_INTEGRACOES, abasWorkspace } from "../modulos/abas-workspace.js";
import { $, PAGINAS, api, botao, cabeca, cartao, confirmar, entradaCampo, esc, item, liga, mostrar, ocupado, sub, toast, valorCampo, vazio, xis } from "../painel.js";

// A página Skills, carregada sob demanda pelo painel: as skills do Zé (criar, editar, ligar,
// excluir) e, só para leitura, as já instaladas no Claude Code e no Codex. O editor é um
// formulário; o SKILL.md (o formato aberto dos agentes) é montado por trás.

/** @typedef {{ chave: string, rotulo: string, exemplo: string }} Valor */
/** @typedef {{ nome: string, titulo: string, quando: string, valores: Valor[], passos: string[], pronto: string, ligada: boolean, usos: number, tokens_gravar: number, tokens_por_uso?: number, origem?: string, tokens_primeira?: number, funcionou?: number, respostas?: number, pausado?: boolean, observacoes?: string[] }} Roteiro */

/** Os roteiros abertos em "Ver" (ficam abertos quando a página se redesenha). */
const abertos = new Set();

const mil = (/** @type {number} */ n) => n >= 1000 ? `${(n / 1000).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} mil` : String(n);

/** Um passo com o valor no lugar do {chave}. @param {string} passo @param {Valor[]} valores */
const comValores = (passo, valores) => esc(passo).replace(/(&quot;)?\{([a-z][a-z0-9_]*)\}(&quot;)?/g, (tudo, _a, chave) => {
  const v = valores.find((x) => x.chave === chave);
  return v ? `<span class="var-rot">${esc(v.rotulo)}</span>` : tudo;
});

/** O placar do "Funcionou?" (ADR 0147): "Funcionou 6 de 7", ou por que está pausado. @param {Roteiro} r */
const placar = (r) => r.pausado
  ? `<span class="placar-rot ruim">Pausado: falhou 2 vezes seguidas</span>`
  : r.respostas ? `<span class="placar-rot">Funcionou ${r.funcionou || 0} de ${r.respostas}</span>` : "";

/** Os roteiros do navegador (ADR 0145 e 0147): aprendidos quando dão certo ou gravados por quem
 * usa; o Zé repete com outros valores. @param {Roteiro[]} lista */
function cartaoRoteiros(lista) {
  const linhas = lista.map((r) => {
    const meta = [`<span>${r.passos.length} ${r.passos.length === 1 ? "passo" : "passos"}</span>`, r.valores.length ? `<span>${esc(r.valores.map((v) => v.rotulo).join(", "))}</span>` : "", `<span>${r.usos} ${r.usos === 1 ? "uso" : "usos"}</span>`, placar(r)].join("");
    const aberto = abertos.has(r.nome);
    const primeira = r.tokens_primeira ? `<div class="antes"><strong>${mil(r.tokens_primeira)}</strong><small>tokens na 1ª vez</small></div>` : r.tokens_gravar ? `<div><strong>${mil(r.tokens_gravar)}</strong><small>tokens ao gravar</small></div>` : "";
    const funcionou = r.respostas ? `<div><strong>${r.funcionou || 0} de ${r.respostas}</strong><small>funcionou</small></div>` : `<div><strong>${r.usos}</strong><small>${r.usos === 1 ? "uso" : "usos"}</small></div>`;
    const consumo = `${primeira}${r.tokens_por_uso ? `<div class="bom"><strong>${mil(r.tokens_por_uso)}</strong><small>tokens por uso, em média</small></div>` : ""}${funcionou}`;
    const observacoes = r.observacoes?.length ? `<dt>Observações</dt><dd><ul class="obs-rot">${r.observacoes.map((o) => `<li>${esc(o)}</li>`).join("")}</ul></dd>` : "";
    const detalhe = `<div class="detalhe-rot" data-detalhe="${esc(r.nome)}" ${aberto ? "" : "hidden"}><dl>
      <dt>Quando usar</dt><dd>${esc(r.quando) || "—"}</dd>
      <dt>Valores</dt><dd class="valores-rot">${r.valores.map((v) => `<span class="valor-rot"><b>${esc(v.rotulo)}</b><span>${esc(v.exemplo)}</span></span>`).join("") || "Nenhum"}</dd>
      <dt>Passos</dt><dd><ol>${r.passos.map((p) => `<li>${comValores(p, r.valores)}</li>`).join("")}</ol></dd>
      <dt>Pronto quando</dt><dd>${esc(r.pronto) || "—"}</dd>
      ${observacoes}
      <dt>Consumo</dt><dd class="consumo-rot">${consumo}</dd></dl></div>`;
    const origem = `<span class="etiqueta origem-rot">${r.origem === "aprendido" ? "Aprendido" : "Gravado"}</span>`;
    return `<div class="linha-item ${r.ligada ? "" : "apagado"}"><div class="texto"><strong>${esc(r.titulo)}${origem}</strong><small>${esc(r.quando)}</small><div class="meta-rot">${meta}</div></div><div class="botoes">${liga(r.ligada, "skill", `data-nome="${esc(r.nome)}"`, "Ligado")}${botao(aberto ? "Fechar" : "Ver", "rot-detalhe", `data-nome="${esc(r.nome)}"`, "discreta")}${xis("skill-excluir", `data-nome="${esc(r.nome)}"`, "Excluir")}</div></div>${detalhe}`;
  });
  return `<section class="cartao" id="roteiros"><div class="cabeca-cartao"><h2>Roteiros do navegador</h2>${botao("Gravar roteiro", "rot-gravar", "", "principal")}</div>
    ${sub("Tarefas que o Zé repete no navegador: aprendidas quando dão certo ou gravadas por você.")}
    ${lista.length ? `<div class="itens">${linhas.join("")}</div>` : vazio("Nenhum roteiro gravado. Clique em “Gravar roteiro” para ensinar uma tarefa no navegador.")}</section>`;
}

/** @typedef {{ chave: string, rotulo: string, dominios: string[], campos: string[] }} EntradaCofre */

/** Cofre do navegador: credenciais preenchidas pelo servidor sem passar pelo modelo.
 * @param {EntradaCofre[]} lista */
function cartaoCofre(lista) {
  const linhas = lista.map((c) => item(
    `${esc(c.rotulo)} <span class="etiqueta">${esc(c.chave)}</span>`,
    `${esc(c.dominios.join(", "))} · campos: ${esc(c.campos.join(", "))}`,
    xis("cofre-remover", `data-chave="${esc(c.chave)}"`, "Remover"),
  ));
  return `<section class="cartao" id="cofre-navegador"><div class="cabeca-cartao"><h2>Cofre do navegador</h2>${botao("Adicionar acesso", "cofre-novo", "", "discreta")}</div>
    ${sub("Senhas e códigos 2FA preenchidos direto no navegador pelo servidor — o modelo nunca vê o valor.")}
    <div id="cofre-form" hidden>
      <label>Nome<input id="cf-rotulo" placeholder="Netflix" autocomplete="off"></label>
      <label>Domínios autorizados<input id="cf-dominios" placeholder="netflix.com" autocomplete="off"></label>
      <label>Usuário ou e-mail<input id="cf-usuario" placeholder="voce@exemplo.com" autocomplete="off"></label>
      <label>Senha<input id="cf-senha" type="password" placeholder="••••••••" autocomplete="new-password"></label>
      <label>Chave 2FA (TOTP Base32, opcional)<input id="cf-totp" type="password" placeholder="JBSWY3DPEHPK3PXP" autocomplete="off"></label>
      <div class="linha">${botao("Salvar no cofre", "cofre-salvar", "", "principal")}${botao("Fechar", "cofre-fechar", "", "discreta")}<span class="resultado" id="cf-resultado"></span></div>
    </div>
    ${lista.length ? `<div class="itens">${linhas.join("")}</div>` : vazio("Nenhum acesso salvo. Clique em “Adicionar” para guardar credenciais preenchidas sem passar pelo modelo.")}</section>`;
}

PAGINAS.skills = async () => {
  const [s, dosAgentes, sugeridas, roteiros, cofre] = await Promise.all([
    api("skills"), api("skills/agentes"), api("skills/sugeridas"), api("roteiros"), api("cofre").catch(() => []),
  ]);
  const linhas = s.map((k) => item(`${esc(k.nome)}${k.sessoes ? ' <span class="etiqueta">Sessões</span>' : ""}`, esc(k.descricao),
    liga(k.ligada, "skill", `data-nome="${esc(k.nome)}"`, "Ligada") + botao("Editar", "skill-editar", `data-nome="${esc(k.nome)}"`, "discreta") + xis("skill-excluir", `data-nome="${esc(k.nome)}"`, "Excluir"), !k.ligada));
  return `${cabeca("Skills", botao("Nova skill", "skill-nova", "", "principal"))}${sub("Procedimentos do seu jeito: o Zé e as sessões seguem antes de agir.")}
    ${abasWorkspace("Integrações", ABAS_INTEGRACOES, "skills")}
    <section class="cartao" id="editor-skill" hidden></section>
    ${s.length ? `<div class="itens">${linhas.join("")}</div>` : vazio("Nenhuma skill criada. Clique em “Nova skill” acima para registrar um procedimento reutilizável.")}
    ${cartaoRoteiros(roteiros)}
    ${cartaoCofre(cofre)}
    ${sugeridas.length ? cartao("Comece com uma skill", `${sub("Sugestões para sessões de código. Ao instalar, ficam disponíveis para o Codex e o Claude.")}
      <div class="itens">${sugeridas.map((k) => item(esc(k.nome), esc(k.descricao), botao("Instalar", "skill-instalar-sugerida", `data-nome="${esc(k.nome)}"`, "discreta"))).join("")}</div>`) : ""}
    ${dosAgentes.length ? cartao("Skills dos agentes", `${sub("Instaladas no Claude Code e no Codex. Valem nas sessões de código daquele agente; gerenciadas no próprio agente.")}
      <div class="itens">${dosAgentes.map((k) => item(`${esc(k.nome)} <span class="etiqueta">${k.agente === "codex" ? "Codex" : "Claude"}</span>`, esc(k.descricao))).join("")}</div>`) : ""}`;
};

const SECOES_SKILL = { jeito: "Do meu jeito", passos: "Passos", pronto: "Pronto quando" };

// "Resumo do dia" -> "resumo-do-dia": o nome da pasta da skill (letras, números e hífen).
const nomeDaSkill = (t) => t.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 48);

// O SKILL.md no modelo do Zé vira campos; fora do modelo (seções a mais), null: abre como texto.
function lerSkill(texto) {
  const m = texto.match(/^---\n([\s\S]*?)\n---\n?([\s\S]*)$/);
  if (!m) return null;
  const campo = (k) => (m[1].match(new RegExp(`^${k}:\\s*(.*)$`, "m")) || [, ""])[1].trim();
  const titulo = (m[2].match(/^#\s+(.*)$/m) || [, ""])[1].trim();
  const corpo = m[2].replace(/^#\s+.*\n+/, "");
  const campos = { nome: campo("name"), titulo, quando: campo("description"), sessoes: /^(sim|true|yes)$/i.test(campo("sessoes")), jeito: "", passos: "", pronto: "" };
  const partes = corpo.split(/^## /m).filter((p) => p.trim());
  for (const parte of partes) {
    const [titulo, ...resto] = parte.split("\n");
    const chave = Object.keys(SECOES_SKILL).find((k) => SECOES_SKILL[k] === titulo.trim());
    if (!chave) return null;
    campos[chave] = resto.map((l) => l.replace(/^\s*(?:[-*]|\d+\.)\s?/, "").trim()).filter(Boolean).join("\n");
  }
  return campos;
}

function montarSkill(c) {
  const lista = (t, numerada) => t.split("\n").map((l) => l.trim()).filter(Boolean).map((l, i) => `${numerada ? `${i + 1}.` : "-"} ${l}`).join("\n");
  return `---\nname: ${c.nome}\ndescription: ${c.quando.replace(/\s+/g, " ").trim()}\n${c.sessoes ? "sessoes: sim\n" : ""}---\n# ${c.titulo || c.nome}\n\n`
    + `## ${SECOES_SKILL.jeito}\n${lista(c.jeito)}\n\n## ${SECOES_SKILL.passos}\n${lista(c.passos, true)}\n\n## ${SECOES_SKILL.pronto}\n${lista(c.pronto)}\n`;
}

let skillEditada = { nome: "", nova: true, texto: false };

function editorSkill(nome, conteudo, nova) {
  const campos = nova ? { nome: "", quando: "", jeito: "", passos: "", pronto: "" } : lerSkill(conteudo);
  skillEditada = { nome, nova, texto: !campos, titulo: campos?.titulo || "" };
  const ed = $("editor-skill");
  ed.hidden = false;
  const corpo = campos
    ? `${nova ? '<label>Nome<input id="sk-titulo" placeholder="Resumo do dia" autocomplete="off"></label>' : ""}
      <label>Quando usar<input id="sk-quando" value="${esc(campos.quando)}" placeholder="Quando eu pedir o resumo do dia" autocomplete="off"></label>
      <label>Do meu jeito<textarea id="sk-jeito" rows="3" placeholder="Uma preferência por linha">${esc(campos.jeito)}</textarea></label>
      <label>Passos<textarea id="sk-passos" rows="4" placeholder="Um passo por linha">${esc(campos.passos)}</textarea></label>
      <label>Pronto quando<textarea id="sk-pronto" rows="2" placeholder="Como saber que terminou">${esc(campos.pronto)}</textarea></label>
      <label class="interruptor"><input type="checkbox" id="sk-sessoes" ${campos.sessoes ? "checked" : ""}> Também nas sessões de código</label>`
    : `${nova ? '<label>Nome<input id="sk-titulo" autocomplete="off"></label>' : ""}<textarea id="sk-texto" class="mono editor-texto" rows="16" spellcheck="false">${esc(conteudo)}</textarea>`;
  ed.innerHTML = `<h2>${nova ? "Nova skill" : esc(nome)}</h2>${corpo}
    <div class="linha">${botao("Salvar", "skill-salvar", "", "principal")}${botao("Fechar", "skill-fechar", "", "discreta")}
      ${campos ? botao("Editar como texto", "skill-texto", "", "discreta") : ""}<span class="resultado" id="sk-resultado"></span></div>`;
  ed.scrollIntoView({ block: "nearest" });
}

function conteudoDoEditor(nome) {
  if (skillEditada.texto) return valorCampo("sk-texto").value.replace(/^name: .*$/m, `name: ${nome}`);
  return montarSkill({ nome, titulo: valorCampo("sk-titulo")?.value.trim() || skillEditada.titulo, quando: valorCampo("sk-quando").value, sessoes: entradaCampo("sk-sessoes")?.checked, jeito: valorCampo("sk-jeito").value, passos: valorCampo("sk-passos").value, pronto: valorCampo("sk-pronto").value });
}

Object.assign(ACOES, {
  /** @param {HTMLButtonElement} b */
  "rot-detalhe": (b) => {
    const nome = b.dataset.nome || "";
    const detalhe = /** @type {HTMLElement | null} */ (document.querySelector(`[data-detalhe="${CSS.escape(nome)}"]`));
    if (!detalhe) return;
    detalhe.hidden = !detalhe.hidden;
    if (detalhe.hidden) abertos.delete(nome); else abertos.add(nome);
    b.textContent = detalhe.hidden ? "Ver" : "Fechar";
  },
  // Gravar começa pela conversa: o Zé abre o navegador dele e passa o controle a quem usa.
  "rot-gravar": async () => {
    location.hash = "#inicio";
    const r = await api("conversa/escrever", { texto: "Zé, presta atenção: vou gravar um roteiro." });
    if (r.aviso !== "Enviado.") toast(r.aviso);
  },
  "skill-nova": () => editorSkill("", "", true),
  "skill-editar": async (b) => { const k = await api("skill/ver", { nome: b.dataset.nome }); editorSkill(k.nome, k.conteudo, false); },
  "skill-fechar": () => { $("editor-skill").hidden = true; },
  "skill-texto": () => {
    const nome = skillEditada.nome || nomeDaSkill(valorCampo("sk-titulo")?.value || "") || "nova-skill";
    const texto = conteudoDoEditor(nome), titulo = valorCampo("sk-titulo")?.value || "";
    skillEditada.texto = true;
    $("editor-skill").innerHTML = `<h2>${skillEditada.nova ? "Nova skill" : esc(skillEditada.nome)}</h2>
      ${skillEditada.nova ? `<label>Nome<input id="sk-titulo" value="${esc(titulo)}" autocomplete="off"></label>` : ""}
      <textarea id="sk-texto" class="mono editor-texto" rows="16" spellcheck="false">${esc(texto)}</textarea>
      <div class="linha">${botao("Salvar", "skill-salvar", "", "principal")}${botao("Fechar", "skill-fechar", "", "discreta")}<span class="resultado" id="sk-resultado"></span></div>`;
  },
  "skill-salvar": async (b) => {
    const nome = skillEditada.nome || nomeDaSkill(valorCampo("sk-titulo")?.value || "");
    if (!nome) return mostrar("sk-resultado", false, "Dê um nome à skill.");
    if (!skillEditada.texto && !valorCampo("sk-quando").value.trim()) return mostrar("sk-resultado", false, "Diga quando usar.");
    await ocupado(b, () => api("skill/salvar", { nome, conteudo: conteudoDoEditor(nome) }));
    toast("Skill salva."); await recarregar();
  },
  "skill-instalar-sugerida": async (b) => {
    await ocupado(b, () => api("skill/instalar-sugerida", { nome: b.dataset.nome }));
    toast("Skill instalada."); await recarregar();
  },
  "skill-excluir": (b) => confirmar(b, "Excluir?", async () => { await api("skill/excluir", { nome: b.dataset.nome }); toast("Excluída."); await recarregar(); }),
  "cofre-novo": () => { $("cofre-form").hidden = false; $("cf-rotulo").focus(); },
  "cofre-fechar": () => { $("cofre-form").hidden = true; },
  "cofre-salvar": async (b) => {
    const rotulo = valorCampo("cf-rotulo").value.trim(), dominios = valorCampo("cf-dominios").value.trim();
    const campos = { usuario: valorCampo("cf-usuario").value.trim(), senha: valorCampo("cf-senha").value, totp: valorCampo("cf-totp").value.trim() };
    if (!rotulo || !dominios) return mostrar("cf-resultado", false, "Informe nome e domínios.");
    await ocupado(b, () => api("cofre/salvar", { rotulo, dominios, campos }));
    toast("Salvo no cofre."); await recarregar();
  },
  "cofre-remover": (b) => confirmar(b, "Remover?", async () => { await api("cofre/remover", { chave: b.dataset.chave }); toast("Removido."); await recarregar(); }),
});

Object.assign(MUDAR, {
  skill: async (el) => { await api("skill/ligar", { nome: el.dataset.nome, ligada: el.checked }); toast(el.checked ? "Ligada." : "Desligada."); await recarregar(); },
});
