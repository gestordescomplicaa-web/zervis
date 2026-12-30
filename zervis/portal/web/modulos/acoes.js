import { alternarRecolhido } from "./casca.js";
import { desligarImersao, ligarImersao, moldura } from "./imersao.js";
import { abrir, atualizacao, desenharAtualizacao } from "./navegacao.js";
import { MODOS_FALA, alternarGrupo, ligarVoz, modoFala, mudarModoFala } from "./voz.js";
import { $, api, botao, confirmar, conteudo, entradaCampo, esc, fecharEscolhas, fecharTerminalTela, mostrar, ocupado, pendentes, seg, toast, valorCampo } from "../painel.js";
import { compartilhado, carregadas } from "./estado.js";

// --- o despachante: cada data-acao faz uma coisa ----------------------------------------------------

export const recarregar = () => abrir();

/** @type {Record<string, (botao: HTMLButtonElement, evento?: Event) => unknown>} */
export const ACOES = {
  "cerebro-escolher": async (b) => {
    const pedido = b.dataset.agente;
    const c = await ocupado(b, () => api("cerebro/escolher", { agente: pedido }));
    Object.assign(compartilhado.acessoTela, carregadas.completo(c));
    if (pedido === "omniroute" && c.completo.provedor !== "omniroute") Object.assign(compartilhado.acessoTela, { cerebro: "omniroute", omniPendente: true });
    carregadas.desenharAcesso(); toast(c.aviso || "Agente atualizado.");
  },
  "omni-salvar": async (b) => {
    let c = await ocupado(b, () => api("omniroute/salvar", { endereco: valorCampo("omni-endereco").value, chave: valorCampo("omni-chave").value }));
    if (compartilhado.acessoTela.omniPendente) c = await api("cerebro/escolher", { agente: "omniroute" });
    const trocou = c.completo.provedor === "omniroute";
    Object.assign(compartilhado.acessoTela, carregadas.completo(c), trocou ? { omniPendente: false } : { cerebro: "omniroute" });
    carregadas.desenharAcesso(); mostrar("resultado-acesso", trocou, c.aviso);
  },
  // O "Sim" e o "Não" travam enquanto a ação roda: sem isso, parecia que nada acontecia.
  "confirmar-sim": async (b) => {
    const f = pendentes.get(b.dataset.id); pendentes.delete(b.dataset.id);
    if (!f) return;
    const lugar = /** @type {HTMLElement | null} */ (b.closest("[data-antes]"));
    lugar?.querySelectorAll("button").forEach((x) => { x.disabled = true; });
    try { await f(); } catch (erro) {
      // Falhou: volta o botão de antes, para tentar de novo. Deu certo: a página já se redesenhou.
      if (lugar?.isConnected && lugar.dataset.antes !== undefined) { lugar.innerHTML = lugar.dataset.antes; delete lugar.dataset.antes; }
      throw erro;
    }
  },
  "confirmar-nao": (b) => { const l = /** @type {HTMLElement} */ (b.closest("[data-antes]")); l.innerHTML = l.dataset.antes; delete l.dataset.antes; pendentes.delete(b.dataset.id); },
  // imersão
  "imersao-cheia": () => (/** @type {HTMLIFrameElement} */ (moldura.querySelector("iframe")) || moldura).requestFullscreen?.().catch(() => {}),
  "imersao-desligar": desligarImersao,
  "imersao-ligar": ligarImersao,
  // foco
  foco: async (b) => { await ocupado(b, () => api("foco/acao", { id: b.dataset.id, acao: b.dataset.foco })); await recarregar(); },
  "foco-passo": async (b) => { await ocupado(b, () => api("foco/acao", { id: b.dataset.id, acao: "passo_novo", texto: valorCampo("passo-novo").value })); await recarregar(); },
  "foco-descartar": (b) => confirmar(b, "Descartar?", async () => { await api("foco/acao", { id: b.dataset.id, acao: "descartar" }); await recarregar(); }),
  // automações
  "automacao-remover": (b) => confirmar(b, "Remover?", async () => { await api("automacao/remover", { id: b.dataset.id }); await recarregar(); }),
  // memória
  // modelos
  motor: (b) => {
    compartilhado.modelo.motor = b.dataset.motor;
    /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll('[data-acao="motor"]')).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    $("campo-modelo").innerHTML = "Modelo" + carregadas.campoModelo(compartilhado.modelo.motor, b.dataset.modelo);
    carregadas.desenharChave();
  },
  // "Só no Live" ou "Sempre": vale na hora, sem o Salvar. Ficava no MUDAR, que só ouve campos
  // que mudam: o clique no botão não fazia nada (28/10/2026).
  "via-quando": async (b) => {
    const antes = compartilhado.modelo.quando || "live";
    const marcar = (quando) => document.querySelectorAll('[data-acao="via-quando"]').forEach((x) => x.setAttribute("aria-pressed", String(/** @type {HTMLElement} */ (x).dataset.quando === quando)));
    compartilhado.modelo.quando = b.dataset.quando;
    marcar(compartilhado.modelo.quando);
    try {
      const c = await ocupado(b, () => api("cerebro", carregadas.lerModelo()));
      compartilhado.modelo.chaves = c.chaves;
      $("nota-quando").textContent = carregadas.notaDoQuando(c.via.quando, c.ativa);
      toast(c.aviso || "Salvo.");
    } catch (erro) {
      compartilhado.modelo.quando = antes; marcar(antes);
      throw erro;
    }
  },
  "modelo-salvar": async (b) => {
    const c = await ocupado(b, () => api("cerebro", carregadas.lerModelo()));
    compartilhado.modelo.chaves = c.chaves;
    const r = $("resultado");
    r.className = "resultado " + (c.ativa || !c.via.ligada ? "ok" : "erro");
    r.textContent = c.aviso || (c.via.ligada ? "Em uso." : "Desligadas.");
  },
  "modelo-testar": async (b) => {
    const r = $("resultado");
    r.className = "resultado"; r.textContent = "Testando…";
    const { ligada, ...dados } = carregadas.lerModelo();
    const t = await ocupado(b, () => api("testar", dados));
    r.className = "resultado " + (t.ok ? "ok" : "erro");
    r.textContent = t.ok ? `Primeira palavra em ${seg(t.primeira_palavra_ms)}.` : t.erro;
  },
  "chave-guardar": async (b) => {
    const c = await ocupado(b, () => api("chave", { motor: compartilhado.modelo.motor, chave: valorCampo("chave").value }));
    compartilhado.modelo.chaves = c.chaves; carregadas.desenharChave(); toast(c.aviso || "Chave guardada.");
  },
  "perfil-salvar": async (b) => {
    const r = await ocupado(b, () => api("perfil", carregadas.lerPerfil()));
    if (b.dataset.seguir) { compartilhado.passo = Number(b.dataset.seguir); await abrir(); toast(r.aviso); return; }
    mostrar("resultado-perfil", true, r.aviso);
  },
  passo: async (b) => { compartilhado.passo = Number(b.dataset.passo); await abrir(); },
  "configuracao-concluir": () => { compartilhado.passo = 1; location.hash = "#inicio"; toast("Configuração concluída."); },
  "conta-adicionar": async (b) => {
    const campo = /** @type {HTMLInputElement} */ (document.querySelector(`[data-nova-conta="${b.dataset.agente}"]`));
    const r = await ocupado(b, () => api("conta/adicionar", { agente: b.dataset.agente, nome: campo.value }));
    compartilhado.contasTela = r; carregadas.desenharContas(); carregadas.desenharAcesso(); mostrar("resultado-contas", true, r.aviso);
  },
  "conta-provedor": async (b) => {
    const campo = /** @type {HTMLInputElement} */ (document.querySelector(`[data-chave-provedor="${b.dataset.provedor}"]`));
    const r = await ocupado(b, () => api("conta/adicionar", { agente: "claude", provedor: b.dataset.provedor, chave: campo.value }));
    campo.value = "";
    compartilhado.contasTela = r; carregadas.desenharContas(); carregadas.desenharAcesso(); mostrar("resultado-contas", true, r.aviso);
  },
  "sessoes-agente": async (b) => {
    const r = await ocupado(b, () => api("sessoes/agente", { agente: b.dataset.agente }));
    compartilhado.contasTela = r;
    b.closest(".cartao")?.querySelectorAll('[data-acao="sessoes-agente"]').forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    toast(r.aviso);
  },
  "conta-usar": async (b) => {
    const r = await ocupado(b, () => api("conta/usar", { id: b.dataset.id }));
    compartilhado.contasTela = r; carregadas.desenharContas(); toast(r.aviso);
    await carregadas.modelosDaConta();
  },
  "conta-entrar": async (b) => {
    const r = await ocupado(b, () => api("conta/entrar", { id: b.dataset.id }));
    compartilhado.loginTela = { id: r.login }; carregadas.desenharContas(); carregadas.mostrarLogin(r);
    carregadas.acompanharLogin(r.login);
  },
  "login-codigo-enviar": async (b) => {
    await ocupado(b, () => api("conta/login/codigo", { id: b.dataset.id, codigo: valorCampo("login-codigo").value }));
    valorCampo("login-codigo").value = ""; mostrar("resultado-login", null, "Código enviado. Aguardando o agente…");
  },
  "login-cancelar": async (b) => {
    compartilhado.loginTela = null; await api("conta/login/fechar", { id: b.dataset.id }); carregadas.desenharContas();
  },
  "conta-remover": (b) => confirmar(b, "Remover a conta e o login dela?", async () => {
    const r = await api("conta/remover", { id: b.dataset.id });
    compartilhado.contasTela = r; carregadas.desenharContas(); toast(r.aviso); await carregadas.modelosDaConta();
  }),
  "acesso-salvar": async (b) => {
    const r = await ocupado(b, () => api("acesso/chave", { chave: valorCampo("segredo-acesso").value }));
    compartilhado.acessoTela = { ...compartilhado.acessoTela, ...r.acesso, agentes: r.agentes }; carregadas.desenharAcesso();
    mostrar("resultado-acesso", true, r.aviso);
  },
  "codex-chave-salvar": async (b) => {
    const r = await ocupado(b, () => api("acesso/chave-codex", { chave: valorCampo("segredo-codex").value }));
    await carregadas.recarregarContas(); mostrar("resultado-acesso", true, r.aviso);
  },
  "codex-chave-reusar": async (b) => {
    const r = await ocupado(b, () => api("acesso/chave-codex", { reusar: true }));
    await carregadas.recarregarContas(); mostrar("resultado-acesso", true, r.aviso);
  },
  "acesso-testar": async (b) => {
    mostrar("resultado-acesso", null, "Testando…");
    const t = await ocupado(b, () => api("acesso/testar", {}));
    mostrar("resultado-acesso", t.ok, t.mensagem);
  },
  "acesso-remover": (b) => confirmar(b, "Remover a chave?", async () => {
    const r = await api("acesso/remover", {});
    compartilhado.acessoTela = { ...compartilhado.acessoTela, ...r.acesso, agentes: r.agentes }; carregadas.desenharAcesso(); toast(r.aviso);
  }),
  "escuta-guardar": async (b) => {
    const r = await ocupado(b, () => api("escuta/chave", { chave: valorCampo("chave-escuta").value }));
    compartilhado.escuta = r; carregadas.desenharEscuta();
    const res = $("resultado-escuta");
    res.className = "resultado " + (r.valida ? "ok" : "erro"); res.textContent = r.aviso;
  },
  "escuta-testar": async (b) => {
    const res = $("resultado-escuta");
    res.className = "resultado"; res.textContent = "Testando…";
    const t = await ocupado(b, () => api("escuta/testar", { chave: valorCampo("chave-escuta").value }));
    res.className = "resultado " + (t.ok ? "ok" : "erro"); res.textContent = t.mensagem;
  },
  "escuta-apagar": (b) => confirmar(b, "Remover a chave?", async () => { compartilhado.escuta = await api("escuta/apagar", {}); carregadas.desenharEscuta(); toast(compartilhado.escuta.aviso); }),
  "chave-apagar": (b) => confirmar(b, "Apagar a chave?", async () => { const c = await api("chave/apagar", { motor: compartilhado.modelo.motor }); compartilhado.modelo.chaves = c.chaves; carregadas.desenharChave(); }),
  // sessões
  "sessoes-voltar": () => {
    fecharTerminalTela(); compartilhado.sessaoAberta = null; carregadas.mostrarLado(false);
    /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll(".item-sessao")).forEach((x) => x.setAttribute("aria-current", "false"));
  },
  "sessao-nova": async () => { compartilhado.sessaoAberta = null; /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll(".item-sessao")).forEach((x) => x.setAttribute("aria-current", "false")); await carregadas.formSessao(); },
  "sessao-abrir": (b) => carregadas.abrirSessao(b.dataset.id),
  "ns-onde": (b) => {
    /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll('[data-acao="ns-onde"]')).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    const novo = b.dataset.onde === "novo";
    $("ns-campo-pasta").hidden = novo; $("ns-campo-projeto").hidden = !novo; $("ns-campo-isolada").hidden = novo;
  },
  "ns-motor": (b) => {
    /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll('[data-acao="ns-motor"]')).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    // O Antigravity guarda o login no chaveiro do sistema, que a sessão protegida não alcança (ADR 0151).
    const campo = document.getElementById("ns-campo-protegida"), caixa = entradaCampo("ns-protegida"), nota = document.getElementById("ns-protegida-nota");
    const disponivel = campo?.dataset.disponivel === "true", agy = b.dataset.motor === "antigravity";
    caixa.disabled = agy || !disponivel;
    caixa.checked = !agy && disponivel;
    if (nota) nota.textContent = agy ? " · Indisponível no Antigravity" : disponivel ? "" : " · Indisponível";
  },
  "ns-criar": async (b) => {
    const novo = !$("ns-campo-projeto").hidden;
    const motor = /** @type {HTMLElement} */ (document.querySelector('[data-acao="ns-motor"][aria-pressed="true"]')).dataset.motor;
    const s = await ocupado(b, () => api("sessao/criar", { nome: valorCampo("ns-nome").value, pasta: valorCampo("ns-pasta").value, motor, novo, projeto: valorCampo("ns-projeto").value, isolada: !novo && entradaCampo("ns-isolada").checked, protegida: entradaCampo("ns-protegida").checked, conectores: carregadas.conectoresMarcados("ns-conector") }));
    await carregadas.listaSessoes(); await carregadas.abrirSessao(s.id);
  },
  "copia-atualizar": () => carregadas.carregarCopia(compartilhado.sessaoAberta),
  "copia-aplicar": (b) => confirmar(b, "Aplicar os commits ao projeto?", () => carregadas.mudarCopia("aplicar")),
  "copia-descartar": (b) => confirmar(b, "Descartar commits e alterações da cópia? Arquivos ignorados ficam.", () => carregadas.mudarCopia("descartar")),
  // A confirmação numa faixa larga, abaixo do cabeçalho: no cabeçalho o texto não cabia.
  "sessao-excluir": () => {
    $("excluir-sessao").innerHTML = `<div class="faixa limite" role="alert"><div><strong>Excluir a sessão ${esc(compartilhado.sessaoAtual?.nome || "")}?</strong>
      <span>O agente é encerrado e a conversa da sessão sai do Zé. A pasta do projeto fica.</span></div>
      <div class="botoes">${botao("Excluir", "sessao-excluir-sim", "", "perigo")}${botao("Cancelar", "sessao-excluir-nao", "", "discreta")}</div></div>`;
  },
  // Renomear no próprio cabeçalho: o nome vira um campo; a voz passa a achar a sessão pelo novo.
  "sessao-renomear": (b) => {
    const titulo = /** @type {HTMLElement | null} */ (document.querySelector(".nome-sessao h2"));
    if (!titulo || $("sessao-nome-novo")) return;
    titulo.hidden = true; b.hidden = true;
    titulo.insertAdjacentHTML("afterend", `<span class="renomear" id="renomear-sessao"><input id="sessao-nome-novo" value="${esc(compartilhado.sessaoAtual?.nome || "")}" maxlength="80" aria-label="Nome da sessão" autocomplete="off">${botao("Salvar", "sessao-renomear-salvar", "", "principal")}${botao("Cancelar", "sessao-renomear-cancelar", "", "discreta")}</span>`);
    const campo = /** @type {HTMLInputElement} */ ($("sessao-nome-novo"));
    campo.focus(); campo.select();
    campo.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") /** @type {HTMLButtonElement} */ (document.querySelector('[data-acao="sessao-renomear-salvar"]')).click();
      if (ev.key === "Escape") /** @type {HTMLButtonElement} */ (document.querySelector('[data-acao="sessao-renomear-cancelar"]')).click();
    });
  },
  "sessao-renomear-salvar": async (b) => {
    try {
      const r = await ocupado(b, () => api("sessao/renomear", { id: compartilhado.sessaoAberta, nome: valorCampo("sessao-nome-novo").value }));
      if (compartilhado.sessaoAtual) compartilhado.sessaoAtual.nome = r.nome;
      const titulo = /** @type {HTMLElement} */ (document.querySelector(".nome-sessao h2"));
      titulo.textContent = r.nome; titulo.title = r.nome;
      ACOES["sessao-renomear-cancelar"](b);
      toast(r.aviso); await carregadas.listaSessoes();
    } catch (erro) { toast(erro.message); }
  },
  "sessao-renomear-cancelar": () => {
    $("renomear-sessao")?.remove();
    /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll('.nome-sessao h2, [data-acao="sessao-renomear"]')).forEach((el) => { el.hidden = false; });
  },
  "interrompida-continuar": async (b) => { const r = await ocupado(b, () => api("sessao/interrompida", { id: compartilhado.sessaoAberta, continuar: true })); toast(r.aviso); await carregadas.abrirSessao(compartilhado.sessaoAberta); },
  "permissao-aprovar": (b) => carregadas.decidirPermissao(b, true),
  "permissao-negar": (b) => carregadas.decidirPermissao(b, false),
  // O formulário de perguntas de uma sessão: a opção, as marcadas ou a resposta escrita.
  "pergunta-opcao": (b) => carregadas.responderPergunta(b, b.dataset.valor || ""),
  "pergunta-enviar-marcadas": (b) => carregadas.responderPergunta(b, [...(b.closest(".pergunta-sessao")?.querySelectorAll("input[type=checkbox]:checked") || [])]
    .map((c) => /** @type {HTMLInputElement} */ (c).value).join(", ")),
  "pergunta-outra": (b) => carregadas.responderPergunta(b, /** @type {HTMLInputElement | null} */ (b.closest(".outra-resposta")?.querySelector("input"))?.value || ""),
  "interrompida-dispensar": async () => { const r = await api("sessao/interrompida", { id: compartilhado.sessaoAberta }); toast(r.aviso); $("interrompida-sessao")?.remove(); },
  "sessao-excluir-nao": () => { $("excluir-sessao").innerHTML = ""; },
  "sessao-interromper": () => {
    $("interromper-sessao").innerHTML = `<div class="faixa limite" role="alert"><div><strong>Interromper o trabalho?</strong>
      <span>O agente será encerrado. A conversa e os arquivos serão preservados.</span></div><div class="botoes">
      ${botao("Interromper", "sessao-interromper-sim", "", "perigo")}${botao("Cancelar", "sessao-interromper-nao", "", "discreta")}</div></div>`;
  },
  "sessao-interromper-nao": () => { $("interromper-sessao").innerHTML = ""; },
  "sessao-interromper-sim": async (b) => {
    const id = compartilhado.sessaoAberta;
    const r = await ocupado(b, () => api("terminal/fechar", { id }));
    toast(r.aviso);
    if (id !== compartilhado.sessaoAberta || !$("terminal")) return;
    fecharTerminalTela();
    $("terminal-fechado").hidden = false;
    $("interromper-sessao").innerHTML = "";
    await carregadas.acompanharSessao();
    if (compartilhado.sessaoAtual?.melhorias) await carregadas.desenharMelhorias();
  },
  "sessao-excluir-sim": async (b) => {
    const r = await ocupado(b, () => api("sessao/excluir", { id: compartilhado.sessaoAberta }));
    compartilhado.sessaoAberta = null; toast(r.aviso || "Sessão excluída."); await recarregar();
  },
  "escolha-abrir": (b) => {
    const menu = /** @type {HTMLElement} */ (b.nextElementSibling), abrir = menu.hidden;
    fecharEscolhas(menu);
    menu.hidden = !abrir;
    b.setAttribute("aria-expanded", String(abrir));
    if (abrir) (/** @type {HTMLElement} */ (menu.querySelector('[aria-selected="true"]')) || /** @type {HTMLElement} */ (menu.querySelector(".escolha-item")))?.focus();
  },
  "escolha-item": async (b) => {
    const caixa = /** @type {HTMLElement} */ (b.closest(".escolha")), valor = b.dataset.valor;
    fecharEscolhas();
    if (b.getAttribute("aria-selected") === "true") return;
    await ESCOLHAS[caixa.dataset.escolha]?.(valor);
  },
  "limite-continuar": async (b) => { await ocupado(b, () => carregadas.trocarSessao(b.dataset.motor, b.dataset.conta, true)); },
  "md-abrir": () => { $("editor-md").hidden = false; $("md-nome").focus(); },
  "md-fechar": () => { $("editor-md").hidden = true; },
  "md-salvar": async (b) => {
    const r = await ocupado(b, () => api("sessao/arquivo", { id: compartilhado.sessaoAberta, nome: valorCampo("md-nome").value, conteudo: valorCampo("md-texto").value, sobrescrever: entradaCampo("md-substituir").checked }));
    $("editor-md").hidden = true; valorCampo("md-nome").value = valorCampo("md-texto").value = "";
    toast("Salvo: " + r.arquivo); await carregadas.acompanharSessao(); await carregadas.atualizarArvore();
  },
  anexar: () => $("arquivos").click(),
  "atualizacao-fechar": () => {
    try { sessionStorage.setItem("atualizacao-fechada", String(atualizacao?.fim || "")); } catch { /* sem armazenamento */ }
    desenharAtualizacao();
  },
  explorador: () => carregadas.mostrarExplorador(!compartilhado.explorador),
  no: async (b) => {
    const no = /** @type {HTMLElement} */ (b.closest(".no"));
    if (!no.classList.contains("pasta")) return carregadas.verArquivo(b.dataset.caminho);
    if (no.getAttribute("aria-expanded") === "true") {
      no.setAttribute("aria-expanded", "false"); /** @type {HTMLElement} */ (no.querySelector(".filhos")).innerHTML = "";
      for (const c of [...compartilhado.abertas]) if (c === no.dataset.caminho || c.startsWith(no.dataset.caminho + "/")) compartilhado.abertas.delete(c);
    } else await carregadas.abrirPastaNo(no);
  },
  "ver-arquivo": (b) => carregadas.verArquivo(b.dataset.caminho),
  "arvore-atualizar": () => carregadas.atualizarArvore(),
  "arvore-recolher": async () => { compartilhado.abertas = new Set(); await carregadas.carregarPasta("", $("arvore")); },
  "busca-modo": async (b) => { compartilhado.modoBusca = b.dataset.modo; /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll('[data-acao="busca-modo"]')).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); await carregadas.buscarArquivos(); },
  "previa-fechar": () => carregadas.fecharPrevia(),
  mencionar: (b) => { carregadas.fecharPrevia(); carregadas.escreverNoTerminal("@" + b.dataset.caminho + " "); },
  "terminal-reabrir": () => carregadas.abrirTerminal(compartilhado.sessaoAberta),
  "modo-fala": (b) => mudarModoFala(b.dataset.modo),
  "voz-remota": ligarVoz,
  "remoto-ativar": async (b) => { const r = await ocupado(b, () => api("remoto/ativar", {})); toast(r.aviso); await recarregar(); },
  "remoto-desativar": async (b) => { const r = await ocupado(b, () => api("remoto/desativar", {})); toast(r.aviso); await recarregar(); },
  "senha-salvar": async (b) => { const r = await ocupado(b, () => api("acesso/senha", { senha: valorCampo("senha-acesso").value })); toast(r.aviso); await recarregar(); },
  "codigo-preparar": async (b) => { compartilhado.codigoPreparado = await ocupado(b, () => api("acesso/codigo/preparar", {})); await recarregar(); },
  "codigo-confirmar": async (b) => { const r = await ocupado(b, () => api("acesso/codigo/confirmar", { codigo: valorCampo("codigo-confirmar").value })); compartilhado.codigoPreparado = null; toast(r.aviso); await recarregar(); },
  "codigo-desligar": (b) => confirmar(b, "Desligar o código? O acesso de fora também será desativado.", async () => { const r = await api("acesso/codigo/desligar", {}); toast(r.aviso); await recarregar(); }),
  "aparelho-desconectar": async (b) => { const r = await ocupado(b, () => api("acesso/desconectar", { id: b.dataset.id })); toast(r.aviso); await recarregar(); },
  "tunel-ativar": async (b) => { const r = await ocupado(b, () => api("tunel/ativar", {})); toast(r.aviso); await recarregar(); },
  whatsapp: async (b) => { const r = await ocupado(b, () => api("mensagens/whatsapp", { ligar: !!b.dataset.ligar })); toast(r.aviso); await recarregar(); },
  "tunel-desativar": async (b) => { const r = await ocupado(b, () => api("tunel/desativar", {})); toast(r.aviso); await recarregar(); },
  "tunel-fixar": async (b) => {
    try {
      const r = await ocupado(b, () => api("tunel/fixar", { colado: valorCampo("fixo-colado").value, endereco: valorCampo("fixo-endereco").value }));
      toast(r.aviso, 8000); await recarregar();
    } catch (erro) { mostrar("resultado-fixo", false, erro.message); }
  },
  "tunel-rapido": (b) => confirmar(b, "Voltar ao endereço automático?", async () => { const r = await api("tunel/rapido", {}); toast(r.aviso); await recarregar(); }),
  "remoto-copiar": async (b) => { await navigator.clipboard.writeText(b.dataset.endereco); toast("Endereço copiado."); },
  grupo: alternarGrupo,
  "recolher-menu": alternarRecolhido,
  "alternar-tema": () => import("./tema.js").then((m) => m.alternarTema()),
  avisos: () => import("./avisos.js").then((m) => m.alternarAvisos()),
  "avisos-fechar": () => import("./avisos.js").then((m) => m.fecharAvisos()),
  "avisos-todas-lidas": () => import("./avisos.js").then((m) => m.marcarTodasLidas()),
  "aviso-fechar": () => import("./avisos.js").then((m) => m.fecharAviso()),
  "aprovacao-decidir": (b) => import("./avisos.js").then((m) => m.decidirAprovacao(b)),
  "aviso-dispensar": (b) => import("./avisos.js").then((m) => m.dispensarAviso(b)),
  menu: () => {
    const aberto = document.body.classList.toggle("menu-aberto");
    /** @type {HTMLElement} */ (document.querySelector(".botao-menu")).setAttribute("aria-expanded", String(aberto));
  },
  "espera-modo": async (b) => { const r = await api("voz/espera", { modo: b.dataset.modo }); toast(r.aviso); await recarregar(); },
  "chamado-modo": async (b) => { const r = await api("voz/chamado", { modo: b.dataset.modo }); toast(r.aviso); await recarregar(); },
  "escuta-modo": async (b) => { const r = await api("escuta/modo", { modo: b.dataset.modo }); toast(r.aviso); await recarregar(); },
};

// O que cada menu de escolha faz com o valor escolhido.
/** @type {Record<string, (valor: string) => unknown>} */
export const ESCOLHAS = {
  "modo-fala": mudarModoFala,
  "modelo-sessao": async (valor) => {
    const r = await api("sessao/modelo", { id: compartilhado.sessaoAberta, modelo: valor });
    toast(r.aviso); await carregadas.abrirSessao(compartilhado.sessaoAberta);
  },
  "conta-sessao": async (valor) => {
    const [motor, conta] = valor.split("|");
    await carregadas.trocarSessao(motor, conta, false);
  },
};

/** @type {Record<string, (campo: HTMLInputElement) => unknown>} */
export const MUDAR = {
  automacao: async (el) => { await api("automacao/ativar", { id: el.dataset.id, ativo: el.checked }); await recarregar(); },
  "via-ligada": () => {},
  "cerebro-modelo": async (el) => {
    el.disabled = true; toast("Testando o modelo…");
    try {
      const c = await api("cerebro/modelo", { agente: compartilhado.acessoTela.cerebro, modelo: el.value });
      Object.assign(compartilhado.acessoTela, carregadas.completo(c)); toast(c.aviso);
    } finally { carregadas.desenharAcesso(); } // recusado: volta a mostrar o modelo em uso
  },

};

document.addEventListener("click", (ev) => { if (!/** @type {HTMLElement} */ (/** @type {HTMLElement} */ (ev.target).closest(".escolha"))) fecharEscolhas(); }, true);
document.addEventListener("keydown", (ev) => {
  if (!ev.altKey || ev.ctrlKey || ev.metaKey || ev.code !== "KeyM" || !modoFala) return;
  ev.preventDefault(); ev.stopPropagation();
  const i = MODOS_FALA.findIndex((m) => m.valor === modoFala);
  mudarModoFala(MODOS_FALA[(i + 1) % MODOS_FALA.length].valor).catch((erro) => toast(erro.message));
}, true);
document.addEventListener("keydown", (ev) => {
  const menu = /** @type {HTMLElement} */ (/** @type {HTMLElement} */ (ev.target).closest?.(".escolha-menu"));
  if (ev.key === "Escape" && /** @type {HTMLElement} */ (document.querySelector(".escolha-menu:not([hidden])"))) { fecharEscolhas(); return; }
  if (!menu || !["ArrowDown", "ArrowUp"].includes(ev.key)) return;
  ev.preventDefault();
  const itens = [.../** @type {NodeListOf<HTMLElement>} */ (menu.querySelectorAll(".escolha-item"))], i = itens.indexOf(/** @type {HTMLElement} */ (ev.target));
  itens[(i + (ev.key === "ArrowDown" ? 1 : itens.length - 1)) % itens.length]?.focus();
});

document.addEventListener("click", async (ev) => {
  const b = /** @type {HTMLButtonElement} */ (/** @type {HTMLElement} */ (ev.target).closest("[data-acao]"));
  if (!b || !ACOES[b.dataset.acao]) return;
  try { await ACOES[b.dataset.acao](b, ev); }
  catch (erro) {
    const r = /** @type {HTMLElement} */ (document.querySelector(".resultado:not([data-resultado])"));
    if (r) { r.className = "resultado erro"; r.textContent = erro.message; }
    toast(erro.message);
  }
});

// Um link para fora (o WhatsApp, o Maps, uma chave de API). No PC, o painel é uma janela do Zé
// (`--app`, com o perfil dele): o link abre no navegador de quem usa, numa guia nova, pelo Zé.
// Fora do PC (a VPS, o celular), numa guia nova do próprio navegador; nunca no lugar do painel,
// que na janela do Zé não tem como voltar (ADR 0142).
const NO_PC = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
document.addEventListener("click", (ev) => {
  const a = /** @type {HTMLAnchorElement | null} */ (/** @type {HTMLElement} */ (ev.target).closest?.("a[href]"));
  if (!a || ev.defaultPrevented || ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || a.hasAttribute("download")) return;
  let url;
  try { url = new URL(a.href, location.href); } catch { return; }
  if (!/^https?:$/.test(url.protocol) || url.origin === location.origin) return;
  ev.preventDefault();
  const guia = () => window.open(url.href, "_blank", "noopener");
  if (NO_PC) api("link/abrir", { url: url.href }).catch(guia);
  else guia();
});

document.addEventListener("change", async (ev) => {
  const el = /** @type {HTMLInputElement} */ (ev.target);
  try {
    if (el.dataset.mudar && MUDAR[el.dataset.mudar]) await MUDAR[el.dataset.mudar](el);
    else if (el.id === "arquivos") { carregadas.anexar(el.files); el.value = ""; }
  } catch (erro) { toast(erro.message); if (el.type === "checkbox") el.checked = !el.checked; }
});

conteudo.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && (/** @type {HTMLElement} */ (ev.target).dataset.nova || /** @type {HTMLElement} */ (ev.target).dataset.novaConta || /** @type {HTMLElement} */ (ev.target).id === "passo-novo")) { ev.preventDefault(); /** @type {HTMLButtonElement} */ (/** @type {HTMLElement} */ (/** @type {HTMLElement} */ (ev.target).closest(".add")).querySelector("button")).click(); }
});

conteudo.addEventListener("input", (ev) => {
  if (/** @type {HTMLElement} */ (ev.target).id !== "buscar-arquivos") return;
  clearTimeout(compartilhado.buscaPendente);
  compartilhado.buscaPendente = setTimeout(() => carregadas.buscarArquivos().catch((e) => toast(e.message)), 250);
});

// Na captura: o xterm para o evento colado no terminal, e a imagem não chegava aqui.
conteudo.addEventListener("paste", (ev) => {
  if (!$("terminal") || !ev.clipboardData?.files.length || /** @type {HTMLElement} */ (ev.target).id === "md-texto") return;
  ev.preventDefault(); ev.stopPropagation(); carregadas.anexar(ev.clipboardData.files);
}, true);
for (const tipo of ["dragenter", "dragover"]) conteudo.addEventListener(tipo, (ev) => {
  if (!$("terminal") || !/** @type {DragEvent} */ (ev).dataTransfer?.types.includes("Files")) return;
  ev.preventDefault(); /** @type {HTMLElement} */ (document.querySelector(".conversa"))?.classList.add("soltando");
});
conteudo.addEventListener("dragleave", (ev) => { if (!/** @type {Node} */ (/** @type {DragEvent} */ (ev).relatedTarget) || !conteudo.contains(/** @type {Node} */ (/** @type {DragEvent} */ (ev).relatedTarget))) /** @type {HTMLElement} */ (document.querySelector(".conversa"))?.classList.remove("soltando"); });
conteudo.addEventListener("drop", (ev) => {
  if (!$("terminal") || !/** @type {DragEvent} */ (ev).dataTransfer?.files.length) return;
  ev.preventDefault(); /** @type {HTMLElement} */ (document.querySelector(".conversa"))?.classList.remove("soltando"); carregadas.anexar(/** @type {DragEvent} */ (ev).dataTransfer.files);
});
