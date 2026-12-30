// Logos SVG das empresas/provedores (API, assinaturas e agentes de sessões).
// Módulo carregado sob demanda (Modelos e Sessões): zero bytes no pacote de abertura.

/** @type {Record<string, string>} */
const MARCAS = {
  // Anthropic / Claude — estrela solar característica em terracota (#D97757)
  claude: '<g fill="#D97757"><path d="M12 2l1.3 6.2L17.9 4l-2.6 5.7 6.2-1.2-5 3.9 5.5 2.4-6.3.7 3.7 5.2-5.4-3.3-.7 6.6-2-6.1-4.8 4.4 2.4-5.9-6.4.4 5.2-3.7-5.2-3.2 6.3.2-3.2-5.5 5.1 3.7L12 2z"/></g>',
  // OpenAI / Codex — flor hexagonal entrelaçada (#10A37F)
  openai: '<path fill="#10A37F" d="M22.28 9.82a5.98 5.98 0 0 0-.52-4.91 6.05 6.05 0 0 0-6.51-2.9A6.07 6.07 0 0 0 4.98 4.18a5.98 5.98 0 0 0-4 2.9 6.05 6.05 0 0 0 .74 7.1 5.98 5.98 0 0 0 .51 4.91 6.05 6.05 0 0 0 6.51 2.9A5.98 5.98 0 0 0 13.26 24a6.06 6.06 0 0 0 5.77-4.2 5.99 5.99 0 0 0 4-2.9 6.06 6.06 0 0 0-.75-7.08zm-9.02 12.6a4.48 4.48 0 0 1-2.88-1.04l.14-.08 4.78-2.76a.8.8 0 0 0 .4-.68v-6.74l2.02 1.17a.07.07 0 0 1 .04.05v5.58a4.5 4.5 0 0 1-4.5 4.5zm-9.66-4.12a4.47 4.47 0 0 1-.54-3.01l.14.08 4.78 2.76a.77.77 0 0 0 .78 0l5.84-3.37v2.33a.08.08 0 0 1-.03.06L9.74 19.95a4.5 4.5 0 0 1-6.14-1.65zM2.34 7.9a4.49 4.49 0 0 1 2.37-1.97V11.6a.77.77 0 0 0 .39.68l5.81 3.35-2.02 1.17a.08.08 0 0 1-.07 0L4.04 14.04A4.5 4.5 0 0 1 2.34 7.9zm16.6 3.86-5.84-3.37 2.02-1.16a.08.08 0 0 1 .07 0l4.83 2.79a4.5 4.5 0 0 1-.68 8.1v-5.68a.79.79 0 0 0-.4-.68zm2.01-3.02-.14-.09-4.77-2.78a.78.78 0 0 0-.79 0L9.41 9.23V6.9a.07.07 0 0 1 .03-.06l4.83-2.79a4.5 4.5 0 0 1 6.68 4.66zM8.31 12.86 6.29 11.7a.08.08 0 0 1-.04-.06V6.07a4.5 4.5 0 0 1 7.38-3.45l-.14.08-4.78 2.76a.8.8 0 0 0-.4.68zm1.1-2.36 2.6-1.5 2.6 1.5v3l-2.6 1.5-2.6-1.5z"/>',
  // Google / Antigravity — G oficial de 4 cores do Google
  google: '<path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.77h3.57c2.08-1.92 3.27-4.74 3.27-8.1z"/><path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/><path fill="#FBBC05" d="M5.84 14.1a6.97 6.97 0 0 1 0-4.2V7.06H2.18a11 11 0 0 0 0 9.88l3.66-2.84z"/><path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"/>',
  // Google Gemini — estrela de 4 pontas do Gemini (#4285F4)
  gemini: '<path fill="#4285F4" d="M12 2c.7 5.2 4.8 9.3 10 10-5.2.7-9.3 4.8-10 10-.7-5.2-4.8-9.3-10-10 5.2-.7 9.3-4.8 10-10z"/>',
  // OpenRouter — roteador com dois caminhos (#6366F1)
  openrouter: '<path fill="none" stroke="#818CF8" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" d="M3 12h6l4-5h7m0 0-3-3m3 3-3 3M9 12l4 5h7m0 0-3-3m3 3-3 3"/>',
  // OpenCode — moldura geométrica de terminal/código (#F59E0B)
  opencode: '<rect x="3" y="4" width="18" height="16" rx="3.5" fill="none" stroke="#F59E0B" stroke-width="2"/><path fill="none" stroke="#F59E0B" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M8 9.5 11 12l-3 2.5M13 14.5h3.5"/>',
  // OmniRoute — hub multi-provedor (#38BDF8)
  omniroute: '<circle cx="12" cy="12" r="3" fill="#38BDF8"/><path fill="none" stroke="#38BDF8" stroke-width="2" stroke-linecap="round" d="M12 3v4m0 10v4M3 12h4m10 0h4M5.6 5.6l2.8 2.8m7.2 7.2 2.8 2.8M18.4 5.6l-2.8 2.8M8.4 15.6l-2.8 2.8"/>',
  // Local / Ollama — processador local (#94A3B8)
  local: '<rect x="6" y="6" width="12" height="12" rx="2.5" fill="none" stroke="#94A3B8" stroke-width="2"/><path fill="none" stroke="#94A3B8" stroke-width="2" stroke-linecap="round" d="M9 2v4m6-4v4M9 18v4m6-4v4M2 9h4m-4 6h4M18 9h4m-4 6h4"/>',
  // Ponte — conexão direta (#94A3B8)
  ponte: '<path fill="none" stroke="#94A3B8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M9 7H6a5 5 0 0 0 0 10h3m6-10h3a5 5 0 0 1 0 10h-3M8 12h8"/>',
  // WhatsApp — balão verde oficial (#25D366) com telefone branco
  whatsapp: '<path fill="#25D366" d="M12 2a10 10 0 0 0-8.66 15l-1.3 4.76 4.88-1.28A10 10 0 1 0 12 2z"/><path fill="#fff" d="M17.47 14.38c-.3-.15-1.76-.87-2.03-.97-.27-.1-.47-.15-.67.15-.2.3-.77.97-.94 1.16-.17.2-.35.22-.64.08-.3-.15-1.26-.46-2.4-1.48-.89-.79-1.48-1.77-1.66-2.07-.17-.3-.02-.46.13-.6.13-.13.3-.35.45-.52.15-.17.2-.3.3-.5.1-.2.05-.37-.02-.52-.08-.15-.67-1.61-.92-2.21-.24-.58-.49-.5-.67-.51h-.57c-.2 0-.52.07-.79.37-.27.3-1.04 1.02-1.04 2.48s1.07 2.88 1.21 3.07c.15.2 2.1 3.2 5.08 4.49.71.3 1.26.49 1.69.62.71.23 1.36.2 1.87.12.57-.08 1.76-.72 2.01-1.41.25-.7.25-1.29.17-1.42-.07-.12-.27-.2-.57-.35z"/>',
  // Telegram — círculo azul oficial (#26A5E4) com avião de papel branco
  telegram: '<circle cx="12" cy="12" r="10" fill="#26A5E4"/><path fill="#fff" d="M16.95 7.77 15.1 16.5c-.14.62-.5.77-1.02.48l-2.82-2.08-1.36 1.31c-.15.15-.28.28-.57.28l.2-2.87 5.23-4.72c.23-.2-.05-.31-.35-.11L8.04 12.8l-2.77-.87c-.6-.19-.61-.6.13-.89l10.82-4.17c.5-.19.94.12.73.9z"/>',
  // Instagram — gradiente oficial com câmera branca (ID único por renderização)
  instagram: '<defs><linearGradient id="__IG__" x1="0%" y1="100%" x2="100%" y2="0%"><stop offset="0%" stop-color="#FEDA75"/><stop offset="25%" stop-color="#FA7E1E"/><stop offset="55%" stop-color="#D62976"/><stop offset="80%" stop-color="#962FBF"/><stop offset="100%" stop-color="#4F5BD5"/></linearGradient></defs><rect x="2" y="2" width="20" height="20" rx="5.5" fill="url(#__IG__)"/><rect x="5.5" y="5.5" width="13" height="13" rx="3.5" fill="none" stroke="#fff" stroke-width="1.6"/><circle cx="12" cy="12" r="3.1" fill="none" stroke="#fff" stroke-width="1.6"/><circle cx="16.1" cy="7.9" r="1" fill="#fff"/>',
};

/** @type {Record<string, string>} */
const MAPA = {
  claude: "claude",
  plano: "claude",
  anthropic: "claude",
  anthropic_api: "claude",
  codex: "openai",
  openai: "openai",
  gpt: "openai",
  antigravity: "google",
  gemini: "gemini",
  gemini_api: "gemini",
  openrouter: "openrouter",
  opencode: "opencode",
  omniroute: "omniroute",
  auto: "omniroute",
  local: "local",
  ponte: "ponte",
  whatsapp: "whatsapp",
  telegram: "telegram",
  instagram: "instagram",
};

let gradSeq = 0;

/**
 * Devolve o SVG da marca para um agente, provedor ou canal, ou string vazia.
 * @param {string | undefined | null} id
 * @param {number} [tamanho]
 * @returns {string}
 */
export function logoMarca(id, tamanho = 16) {
  const chave = MAPA[String(id || "").toLowerCase()];
  let corpo = chave ? MARCAS[chave] : "";
  if (!corpo) return "";
  if (corpo.includes("__IG__")) corpo = corpo.replaceAll("__IG__", `lg-ig-${++gradSeq}`);
  return `<svg class="logo-marca" data-marca="${chave}" width="${tamanho}" height="${tamanho}" viewBox="0 0 24 24" aria-hidden="true">${corpo}</svg>`;
}

export const GRUPOS_CEREBRO = [
  { titulo: "Assinaturas", ids: ["claude", "codex", "antigravity", "opencode"] },
  { titulo: "Chave de API", ids: ["anthropic_api", "gemini_api", "openrouter", "openai"] },
  { titulo: "Gateway / Local", ids: ["omniroute", "local"] },
];

export const GRUPOS_RAPIDAS = [
  { titulo: "Assinaturas", ids: ["contas", "plano", "codex", "antigravity", "opencode"] },
  { titulo: "Chave de API", ids: ["gemini", "openai", "anthropic", "openrouter"] },
  { titulo: "Gateway / Local", ids: ["omniroute", "ponte", "local"] },
];

export const GRUPOS_SESSOES = [
  { titulo: "Assinaturas", ids: ["", "claude", "codex", "antigravity"] },
  { titulo: "API · 75+ provedores", ids: ["opencode"] },
];

/** @type {Record<string, string>} */
export const TIPO_CONTA = {
  claude: "Assinatura",
  codex: "Assinatura",
  antigravity: "Assinatura",
  opencode: "API · 75+ provedores",
};

/**
 * Agrupa botões de provedores/agentes em blocos visuais (Assinaturas vs Chave de API).
 * @param {Array<{ id: string } & Record<string, any>>} lista
 * @param {Array<{ titulo: string, ids: string[] }>} grupos
 * @param {(item: { id: string } & Record<string, any>) => string} render
 * @returns {string}
 */
export function agruparProvedores(lista, grupos, render) {
  const usados = new Set();
  /** @type {string[]} */
  const blocos = [];
  for (const g of grupos) {
    /** @type {Array<{ id: string } & Record<string, any>>} */
    const itens = [];
    for (const id of g.ids) {
      const achado = lista.find((x) => x.id === id);
      if (achado) { itens.push(achado); usados.add(achado.id); }
    }
    if (itens.length) {
      blocos.push(`<div class="grupo-provedor" style="display:grid;gap:4px"><span class="rotulo">${g.titulo}</span><div class="segmentos" role="group" aria-label="${g.titulo}">${itens.map(render).join("")}</div></div>`);
    }
  }
  const resto = lista.filter((x) => !usados.has(x.id));
  if (resto.length) {
    blocos.push(`<div class="grupo-provedor" style="display:grid;gap:4px"><span class="rotulo">Outros</span><div class="segmentos" role="group" aria-label="Outros">${resto.map(render).join("")}</div></div>`);
  }
  return `<div class="linha" style="gap:14px;align-items:flex-start">${blocos.join("")}</div>`;
}
