import { icone } from "./casca.js";
import { botao, esc, sub } from "../painel.js";

// As peças da página Apps (ADR 0148 e 0149) que não dependem do estado dela: o logo guardado pelo
// Zé, as datas, o cartão da primeira vez, o seletor de permissão, a espera do login, os ajustes e o
// projeto ainda sem app.

export const CHAVE_COMPOSIO = "https://dashboard.composio.dev/~/project/settings/api-keys";
export const PAINEL_COMPOSIO = "https://dashboard.composio.dev";
export const VITRINE = ["gmail", "notion", "googlecalendar", "whatsapp", "googlesheets", "slack", "hubspot", "instagram"];
export const PERMISSOES = [["livre", "Livre"], ["pergunta", "Pede aprovação"], ["bloqueada", "Bloqueada"]];

export const logo = (app, tamanho = "") => `<span class="ap-logo ${tamanho}"><img src="/fluxo/apps/logo?app=${encodeURIComponent(app)}" alt="" loading="lazy"></span>`;
export const quantas = (n, um, varios) => `${n.toLocaleString("pt-BR")} ${n === 1 ? um : varios}`;
export const desde = (iso) => {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toDateString() === new Date().toDateString() ? "Desde hoje" : `Desde ${d.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" })}`;
};
export const externo = (texto, url) => `<a class="ap-externo" href="${url}" target="_blank" rel="noopener noreferrer">${texto} ${icone("arrow-up-right")}</a>`;

export const inicio = () => `<section class="cartao ap-inicio">
  <div>
    <h2>Conecte seus apps</h2>
    <p>Gmail, Notion, Google Calendar, WhatsApp e outros serviços, para o Zé usar nas tarefas. A conexão é feita pelo Composio, com a sua conta.</p>
    <div class="ap-form">
      <label>Chave de projeto do Composio<div class="linha"><input id="ap-chave" class="mono" placeholder="ak_…" autocomplete="off" spellcheck="false">${botao("Salvar", "ap-chave", "", "principal")}</div></label>
      ${externo("Obter chave de API", CHAVE_COMPOSIO)}
    </div>
  </div>
  <div class="ap-mosaico" aria-hidden="true">${VITRINE.map((a) => logo(a, "g")).join("")}</div>
</section>`;

export const segmento = (grupo, atual) => `<div class="ap-segmento" role="group" data-grupo="${grupo}">${PERMISSOES.map(([v, r]) =>
  `<button type="button" data-acao="ap-segmento" data-valor="${v}" aria-pressed="${v === atual}">${r}</button>`).join("")}</div>`;

/** O cartão do Composio na aba Ajustes, com a chave guardada (só os quatro últimos). */
export const ajustesHtml = (fim) => `<section class="cartao">
    <div class="cabeca"><h2>Composio</h2><span class="etiqueta bom">Configurado</span></div>
    ${sub("A conta que conecta os apps.")}
    <div class="ap-chave" id="ap-chave-atual"><span>Chave de projeto</span><span class="mono">ak_••••••••••••${esc(fim)}</span>
      ${botao("Trocar chave", "ap-trocar")}<span class="botoes">${botao("Remover", "ap-chave-remover", "", "perigo")}</span></div>
    ${externo("Abrir o Composio", PAINEL_COMPOSIO)}
  </section>`;

/** O projeto que ainda não tem app: o que fazer, em uma linha. */
export const semApps = (nome) => `<div class="ap-vazio"><span class="ap-icone-vazio">${icone("folder")}</span><div><strong>Nenhum app neste projeto</strong>
  <small>Conecte as contas do cliente. As sessões de ${esc(nome)} passam a usar.</small></div></div>`;

/** A folha esperando o login: o arco do Zé em volta do logo e os passos. @param {any} f */
export const esperaHtml = (f, nome) => `<div class="ap-corpo">
    <div class="ap-espera">
      <div class="ap-arco"><svg viewBox="0 0 92 92" aria-hidden="true"><circle cx="46" cy="46" r="44" stroke="var(--borda-forte)"/><circle cx="46" cy="46" r="44" stroke="${f.falhou ? "var(--alerta)" : "var(--acento)"}" stroke-linecap="round" stroke-dasharray="70 400" transform="rotate(-90 46 46)"/></svg>${logo(f.app, "g")}</div>
      <strong>${f.falhou ? "Login não concluído" : `Aguardando o login no ${esc(nome)}`}</strong>
      <small>${f.falhou ? "A conta não foi conectada." : "Conclua na aba que abriu."}</small>
      <div class="botoes">${f.falhou ? botao("Tentar de novo", "ap-tentar", "", "principal") : `<a class="acao" href="${esc(f.url)}" target="_blank" rel="noopener noreferrer">Abrir de novo ${icone("arrow-up-right")}</a>`}</div>
    </div>
    <ol class="ap-passos">
      <li class="ap-feito">${icone("circle-check")}Link de login criado</li>
      <li class="${f.falhou ? "" : "ap-agora"}">${icone(f.falhou ? "circle" : "circle-dot")}Login no ${esc(nome)}</li>
      <li>${icone("circle")}Conta disponível para o Zé</li>
    </ol>
  </div>
  <footer>${botao("Cancelar", "ap-cancelar")}</footer>`;
