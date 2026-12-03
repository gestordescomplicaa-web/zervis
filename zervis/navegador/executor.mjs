// Repete um roteiro do navegador (ADR 0145) no Chromium do Zé, sem o modelo a cada clique.
//
// Usa o playwright-core que já vem com o Playwright MCP (mesma versão e integridade, nada novo
// instalado), ligado ao mesmo Chromium pela porta de depuração local (connectOverCDP): o Zé e
// quem assiste veem a mesma aba. Cada passo acha o elemento pelo papel e pelo nome, como na
// gravação, com a espera do próprio Playwright.
//
// Quem manda é o Python do Zé (zervis/navegador/executor.py), por linhas JSON:
// - entrada (stdin): primeiro o roteiro {cdp, playwright, url, passos, tempo_ms}; depois, antes
//   de cada passo, "seguir" ou "parar" (o Python espera o ritmo de gente, a pausa e o Assumir);
// - saída (stdout): {"tipo": "pronto"}, {"tipo": "vez", "n"} pedindo a vez de cada passo,
//   {"tipo": "ok", "n"}, {"tipo": "parou", "n", "motivo", "detalhe"} e {"tipo": "fim", "url",
//   "titulo"}.
// Motivos de parar: "nao_achou" (o site mudou: o modelo resolve), "captcha", "bloqueio" (acesso
// negado, excesso de pedidos), "login" (o site pede para entrar), "parado" (quem usa parou) e
// "erro". O executor nunca tenta passar por captcha nem por login.
//
// Downloads (ADR 0145, ponto 9): quem salva o que o site baixa é o Playwright MCP, dono do
// navegador, na pasta dele (`saida`). Ligado com `noDefaults`, o executor não toma os downloads
// para si: sem isso, o Playwright do executor trocava a pasta de downloads do navegador pela dele
// e, desde o primeiro roteiro, o MCP não conseguia mais salvar nada (medido em 02/12/2026). O
// executor só fica sabendo pelo CDP da página (`Page.downloadWillBegin` e `downloadProgress`),
// espera o MCP pôr o arquivo na pasta e diz {"tipo": "baixou", "arquivo"}; antes do "fim", espera
// os downloads em andamento terminarem.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";

const CAPTCHA = 'iframe[src*="hcaptcha"], iframe[src*="recaptcha"], iframe[src*="challenges.cloudflare.com"], iframe[title*="captcha" i]';
const BLOQUEIO = /access denied|acesso negado|too many requests|muitas (requisi|solicita)|forbidden|you have been blocked/i;
const DIGITAR_ASSIM = new Set(["combobox", "searchbox"]); // sugestões aparecem tecla a tecla
const ALERTA = '[role="alert"], .alert-danger, .invalid-feedback, .error-message, .mensagem-erro, .erro';

const linhas = readline.createInterface({ input: process.stdin });
const fila = [];
let esperando = null;
linhas.on("line", (linha) => { if (esperando) { const r = esperando; esperando = null; r(linha); } else fila.push(linha); });
linhas.on("close", () => { if (esperando) esperando("parar"); fila.push("parar"); });
const ler = () => fila.length ? Promise.resolve(fila.shift()) : new Promise((r) => { esperando = r; });
const dizer = (dado) => process.stdout.write(JSON.stringify(dado) + "\n");
const esperar = (ms) => new Promise((r) => setTimeout(r, ms));

/** O nome que o Playwright MCP dá ao arquivo baixado (o `sanitizeForFilePath` dele). */
function nomeNaSaida(sugerido) {
  const limpar = (s) => s.replace(/[\x00-\x2C\x2E-\x2F\x3A-\x40\x5B-\x60\x7B-\x7F]+/g, "-");
  const ponto = sugerido.lastIndexOf(".");
  return ponto === -1 ? limpar(sugerido) : limpar(sugerido.slice(0, ponto)) + "." + limpar(sugerido.slice(ponto + 1));
}

/** Espera o MCP pôr o arquivo na pasta dele, com o tamanho parado (a cópia acabou). */
async function naSaida(arquivo, ate) {
  let antes = -1;
  while (Date.now() < ate) {
    const tamanho = fs.statSync(arquivo, { throwIfNoEntry: false })?.size ?? -1;
    if (tamanho >= 0 && tamanho === antes) return true;
    antes = tamanho;
    await esperar(300);
  }
  return false;
}

/** O elemento do passo: o papel e o nome exatos; sem achar, o nome contido. */
async function achar(pagina, alvo, tempo) {
  const papel = String(alvo.papel || ""), nome = String(alvo.nome || "");
  const n = Math.max(0, Number(alvo.n) || 0); // entre os de mesmo papel e nome, qual (ADR 0147)
  const por = (exato) => papel === "text"
    ? pagina.getByText(nome, { exact: exato })
    : pagina.getByRole(papel, nome ? { name: nome, exact: exato } : {});
  for (const exato of [true, false]) {
    const local = por(exato);
    try {
      await local.first().waitFor({ state: "visible", timeout: exato ? tempo : 1500 });
      return n && (await local.count()) > n ? local.nth(n) : local.first();
    } catch { /* tenta o próximo jeito */ }
  }
  return null;
}

async function bloqueado(pagina) {
  if (await pagina.locator(CAPTCHA).first().isVisible().catch(() => false)) return "captcha";
  const titulo = await pagina.title().catch(() => "");
  if (BLOQUEIO.test(titulo)) return "bloqueio";
  return "";
}

async function principal() {
  const roteiro = JSON.parse(await ler());
  const require = createRequire(roteiro.playwright + "/package.json");
  const { chromium } = require("playwright-core");
  const navegador = await chromium.connectOverCDP(roteiro.cdp, { noDefaults: true });
  const contexto = navegador.contexts()[0];
  let pagina = contexto.pages().find((p) => p.url() === roteiro.url) || contexto.pages().at(-1) || await contexto.newPage();
  await pagina.bringToFront();
  const tempo = Number(roteiro.tempo_ms) || 15000;
  let resposta = null; // o status da última navegação (403, 429: bloqueio)
  // Os downloads em andamento (guid -> nome na pasta do MCP) e os que já foram ditos.
  const baixando = new Map();
  const vigiar = async (aba) => {
    if (!roteiro.saida) return;
    const sessao = await contexto.newCDPSession(aba).catch(() => null);
    if (!sessao) return;
    sessao.on("Page.downloadWillBegin", (e) => baixando.set(e.guid, nomeNaSaida(String(e.suggestedFilename || "arquivo"))));
    sessao.on("Page.downloadProgress", async (e) => {
      if (e.state === "canceled") baixando.delete(e.guid);
      if (e.state !== "completed" || !baixando.has(e.guid)) return;
      const arquivo = path.join(roteiro.saida, baixando.get(e.guid));
      if (await naSaida(arquivo, Date.now() + tempo)) dizer({ tipo: "baixou", arquivo });
      baixando.delete(e.guid);
    });
    await sessao.send("Page.enable").catch(() => {});
  };
  const terminarDownloads = async () => {
    const ate = Date.now() + tempo * 2;
    while (baixando.size && Date.now() < ate) await esperar(300);
  };
  await Promise.all(contexto.pages().map(vigiar));
  contexto.on("page", (nova) => { pagina = nova; vigiar(nova); });
  dizer({ tipo: "pronto" });
  for (const [i, passo] of roteiro.passos.entries()) {
    const n = i + 1;
    dizer({ tipo: "vez", n });
    if ((await ler()) !== "seguir") { dizer({ tipo: "parou", n, motivo: "parado" }); return; }
    const motivo = await bloqueado(pagina);
    if (motivo) { dizer({ tipo: "parou", n, motivo, detalhe: pagina.url() }); return; }
    try {
      switch (passo.acao) {
        case "abrir":
          resposta = await pagina.goto(passo.url, { waitUntil: "domcontentloaded", timeout: tempo * 2 });
          if (resposta && [403, 429].includes(resposta.status())) { dizer({ tipo: "parou", n, motivo: "bloqueio", detalhe: `HTTP ${resposta.status()}` }); return; }
          break;
        case "aba": {
          const host = new URL(passo.url).host;
          const achada = contexto.pages().find((p) => { try { return new URL(p.url()).host === host; } catch { return false; } });
          pagina = achada || await contexto.waitForEvent("page", { timeout: tempo });
          await pagina.bringToFront();
          break;
        }
        case "voltar":
          await pagina.goBack({ waitUntil: "domcontentloaded", timeout: tempo });
          break;
        case "tecla":
          await pagina.keyboard.press(passo.tecla);
          break;
        case "clicar":
        case "escolher":
        case "digitar": {
          const alvo = passo.alvo || {};
          const elemento = await achar(pagina, alvo, tempo);
          if (alvo.segredo) {
            // Senha nunca é repetida: com o campo na tela, o site pede para entrar.
            if (elemento) { dizer({ tipo: "parou", n, motivo: "login", detalhe: alvo.nome || "" }); return; }
            break; // já entrou: o login ficou no perfil do Zé
          }
          if (!elemento) { dizer({ tipo: "parou", n, motivo: "nao_achou", detalhe: `${alvo.papel} "${alvo.nome}"` }); return; }
          if (passo.acao === "clicar") await elemento.click({ timeout: tempo });
          else if (passo.acao === "escolher") {
            const opcao = String(passo.texto ?? "");
            await elemento.selectOption({ label: opcao }, { timeout: tempo }).catch(() => elemento.selectOption(opcao, { timeout: tempo }));
          }
          else if (DIGITAR_ASSIM.has(alvo.papel)) {
            await elemento.fill("");
            await elemento.pressSequentially(String(passo.texto ?? ""), { delay: 45 });
          } else await elemento.fill(String(passo.texto ?? ""), { timeout: tempo });
          break;
        }
        case "esperar": {
          // Um texto aparecer (ou sumir): o "Conversão concluída" antes de baixar (ADR 0147).
          const texto = pagina.getByText(String(passo.texto ?? ""), { exact: false }).first();
          await texto.waitFor({ state: passo.sumir ? "hidden" : "visible", timeout: Math.max(tempo * 4, 60000) });
          break;
        }
        case "enviar": {
          // O anexo do pedido (a cópia que o Zé preparou): direto no campo de arquivo da página,
          // sem abrir a escolha; sem campo, o clique gravado abre a escolha e o arquivo vai nela.
          const arquivo = String(passo.texto ?? "");
          const campo = pagina.locator('input[type="file"]');
          if (await campo.count()) { await campo.first().setInputFiles(arquivo, { timeout: tempo }); break; }
          const alvo = passo.alvo || {};
          const elemento = alvo.papel || alvo.nome ? await achar(pagina, alvo, tempo) : null;
          if (!elemento) { dizer({ tipo: "parou", n, motivo: "nao_achou", detalhe: "campo de arquivo" }); return; }
          const [escolha] = await Promise.all([pagina.waitForEvent("filechooser", { timeout: tempo }), elemento.click({ timeout: tempo })]);
          await escolha.setFiles(arquivo);
          break;
        }
        default:
          dizer({ tipo: "parou", n, motivo: "erro", detalhe: `passo desconhecido: ${passo.acao}` });
          return;
      }
      await pagina.waitForLoadState("domcontentloaded", { timeout: tempo }).catch(() => {});
      dizer({ tipo: "ok", n });
    } catch (erro) {
      dizer({ tipo: "parou", n, motivo: "nao_achou", detalhe: String(erro?.message || erro).split("\n")[0].slice(0, 200) });
      return;
    }
  }
  await terminarDownloads(); // o arquivo do último passo é desta vez, não da próxima linha
  const motivo = await bloqueado(pagina);
  if (motivo) { dizer({ tipo: "parou", n: roteiro.passos.length, motivo, detalhe: pagina.url() }); return; }
  // Um aviso de erro na página no fim (o site recusou o dado): o lote marca a linha.
  const alerta = await pagina.locator(ALERTA).filter({ visible: true }).first().innerText({ timeout: 800 }).catch(() => "");
  dizer({ tipo: "fim", url: pagina.url(), titulo: await pagina.title().catch(() => ""), alerta });
}

principal()
  .catch((erro) => dizer({ tipo: "parou", n: 0, motivo: "erro", detalhe: String(erro?.message || erro).split("\n")[0].slice(0, 200) }))
  .finally(() => process.exit(0)); // sai sem fechar o navegador: ele é do Zé
