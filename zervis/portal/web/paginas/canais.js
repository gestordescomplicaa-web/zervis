import { ACOES, recarregar } from "../modulos/acoes.js";
import { acoesTelegram, blocoTelegram } from "../modulos/empresas-telegram.js";
import { compartilhado } from "../modulos/estado.js";
import { logoMarca } from "../modulos/logos.js";
import { PAGINAS, api, cabeca, esc, sub } from "../painel.js";
import { blocoWhatsapp, cartaoInstagram, vigiarAtendimento } from "./atendimento.js";

// Workspace Canais: WhatsApp, Telegram e Instagram em abas internas, acessível desde o Core.

const CHAVE_ABA = "ze.canais-aba";
/** @type {[string, string][]} */
const ABAS_CANAIS = [
  ["whatsapp", "WhatsApp"],
  ["telegram", "Telegram"],
  ["instagram", "Instagram"],
];

let abaCanal = "whatsapp";
try {
  const salva = localStorage.getItem(CHAVE_ABA);
  if (salva && ABAS_CANAIS.some(([id]) => id === salva)) abaCanal = salva;
} catch { /* sem armazenamento */ }

/** @param {string} id */
function salvarAba(id) {
  abaCanal = id;
  try { localStorage.setItem(CHAVE_ABA, id); } catch { /* vale só agora */ }
}

/** @param {string} ativa */
function barraAbas(ativa) {
  return `<div class="abas" role="tablist" aria-label="Canais">${ABAS_CANAIS
    .map(([id, nome]) => `<button type="button" role="tab" class="aba" data-acao="canais-aba" data-aba="${id}" aria-selected="${id === ativa}">${logoMarca(id, 17)}<span>${esc(nome)}</span></button>`)
    .join("")}</div>`;
}

/** @param {string} id @param {string} ativa @param {string} corpo */
const painelAba = (id, ativa, corpo) => `<div class="painel-aba" role="tabpanel" data-painel-canal="${id}"${id === ativa ? "" : " hidden"}>${corpo}</div>`;

PAGINAS.canais = async () => {
  try {
    const salva = localStorage.getItem(CHAVE_ABA);
    if (salva && ABAS_CANAIS.some(([id]) => id === salva)) abaCanal = salva;
  } catch { /* sem armazenamento */ }
  const [a, tg] = await Promise.all([api("atendimento"), api("telegram")]);
  vigiarAtendimento(a.whatsapp.estado);
  const empresasAtivo = compartilhado.modulos?.empresas !== false;
  const notaTg = empresasAtivo
    ? '<p class="nota">Para ligar grupos de empresas ao bot do Telegram, abra <a href="#empresas">Empresas</a>.</p>'
    : '<p class="nota">Use o bot no privado com seu ID autorizado. Para gerenciar grupos corporativos, ative <strong>Empresas</strong> em <a href="#modulos">Ajustes → Módulos</a>.</p>';
  return `${cabeca("Canais")}${sub("WhatsApp, Telegram e Instagram conectados ao Zérvis.")}
    ${barraAbas(abaCanal)}
    ${painelAba("whatsapp", abaCanal, blocoWhatsapp(a))}
    ${painelAba("telegram", abaCanal, `${blocoTelegram(tg)}${notaTg}`)}
    ${painelAba("instagram", abaCanal, cartaoInstagram(a.instagram))}`;
};

Object.assign(ACOES, {
  /** @param {HTMLButtonElement} b */
  "canais-aba": (b) => {
    const alvo = b.dataset.aba || "whatsapp";
    if (!ABAS_CANAIS.some(([id]) => id === alvo)) return;
    salvarAba(alvo);
    document.querySelectorAll('[data-acao="canais-aba"]').forEach((el) => {
      el.setAttribute("aria-selected", String(/** @type {HTMLElement} */ (el).dataset.aba === alvo));
    });
    document.querySelectorAll("[data-painel-canal]").forEach((el) => {
      /** @type {HTMLElement} */ (el).hidden = /** @type {HTMLElement} */ (el).dataset.painelCanal !== alvo;
    });
  },
  ...acoesTelegram({
    atualizar: () => { recarregar(); },
  }),
});
