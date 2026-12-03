import { icone } from "./casca.js";
import { botao } from "../painel.js";

// As peças da página Apps (ADR 0148) que não dependem do estado dela: o logo guardado pelo Zé, as
// datas, o cartão da primeira vez e o seletor de permissão.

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
