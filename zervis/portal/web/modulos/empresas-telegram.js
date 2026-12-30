import { $, api, botao, cartao, esc, mostrar, ocupado, toast } from "../painel.js";
import { logoMarca } from "./logos.js";

// Cartão e ações do Bot do Telegram (usado em Canais → Telegram, ADR 0166).

function garantirEstiloTelegram() {
  if (document.getElementById("estilo-tg-campos")) return;
  document.head.appendChild(Object.assign(document.createElement("style"), {
    id: "estilo-tg-campos",
    textContent: `.emp-campos{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}.emp-campos .largo{grid-column:1 / -1}`,
  }));
}

/** @param {any} estadoTg */
export function blocoTelegram(estadoTg) {
  garantirEstiloTelegram();
  const st = estadoTg.ativo
    ? `<span class="etiqueta bom">Ativo · @${esc(estadoTg.bot_username || "bot")}</span>`
    : estadoTg.configurado
      ? `<span class="etiqueta">Pausado · @${esc(estadoTg.bot_username || "bot")}</span>`
      : `<span class="etiqueta">Desconectado</span>`;
  const gruposTxt = (estadoTg.grupos_vistos || []).length
    ? `<p class="nota">Grupos vistos: ${(estadoTg.grupos_vistos || []).map((g) => `<code>${esc(g.chat)}</code> (${esc(g.nome)})`).join(" · ")}</p>`
    : `<p class="nota">Adicione o bot a um grupo do Telegram e mande uma mensagem lá para ele aparecer na lista de grupos das empresas.</p>`;
  const pend = (estadoTg.pendentes || []).length
    ? `<p class="nota">IDs que tentaram falar no privado: ${(estadoTg.pendentes || []).map((p) => `<code>${esc(p.id)}</code> (${esc(p.nome)})`).join(", ")}</p>`
    : "";
  return cartao("", `<div class="cabeca"><h2>${logoMarca("telegram", 20)}Bot do Telegram</h2>${st}</div><div class="emp-campos">
    <label>Token do @BotFather<input id="tg-token" type="password" placeholder="${estadoTg.configurado ? "Salvo (deixe vazio para manter)" : "123456:ABC..."}" autocomplete="off"></label>
    <label>IDs pessoais autorizados (privado)<input id="tg-pessoais" value="${esc((estadoTg.chats_pessoais || []).join(", "))}" placeholder="Ex.: 123456789 (opcional)" autocomplete="off"></label>
    <label class="interruptor"><input type="checkbox" id="tg-ativo" ${estadoTg.ativo || !estadoTg.configurado ? "checked" : ""}> Bot ligado</label>
  </div>
  ${gruposTxt}${pend}
  <div class="linha">${botao("Salvar Telegram", "tg-salvar", "", "principal")}${estadoTg.configurado ? botao("Desconectar Telegram", "tg-desconectar", "", "discreta") : ""}</div>
  <p class="resultado" id="tg-resultado"></p>`);
}

/** @param {{ atualizar: (dados: any) => void }} ctx */
export function acoesTelegram({ atualizar }) {
  return {
    "tg-salvar": async (/** @type {HTMLButtonElement} */ b) => {
      const token = (/** @type {HTMLInputElement | null} */ ($("tg-token"))?.value || "").trim();
      const chats_pessoais = (/** @type {HTMLInputElement | null} */ ($("tg-pessoais"))?.value || "").trim();
      const ativo = Boolean(/** @type {HTMLInputElement | null} */ ($("tg-ativo"))?.checked);
      try {
        const res = await ocupado(b, () => api("telegram/salvar", { token, ativo, chats_pessoais }));
        toast(res.aviso || "Telegram salvo.");
        atualizar(res);
      } catch (erro) { mostrar("tg-resultado", false, erro.message); }
    },
    "tg-desconectar": async (/** @type {HTMLButtonElement} */ b) => {
      const res = await ocupado(b, () => api("telegram/desconectar", {}));
      toast(res.aviso || "Telegram desconectado.");
      atualizar(res);
    },
  };
}
