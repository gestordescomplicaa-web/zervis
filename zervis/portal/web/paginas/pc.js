import { ACOES, MUDAR } from "../modulos/acoes.js";
import { PAGINAS, $, api, botao, cabeca, cartao, esc, mostrar, ocupado, sub } from "../painel.js";

// Caixa dedicada "Controle do PC" (Modo Skydive): ativa/desativa o controle direto do computador
// com 1 clique, mostra janelas abertas, capacidades do SO e captura da tela ao vivo.

/** @param {number} s */
function tempoRestante(s) {
  const m = Math.floor(s / 60);
  const seg = s % 60;
  return `${m}m ${String(seg).padStart(2, "0")}s`;
}

/** @param {any} c */
function selosCapacidades(c) {
  if (!c) return "";
  /** @type {[string, boolean][]} */
  const itens = [
    ["Janelas", !!c.janelas],
    ["Tela", !!c.tela],
    ["Teclado", !!c.teclado],
    ["Cliques mouse", !!c.mouse],
    ["Clipboard", !!c.clipboard],
  ];
  return `<div class="linha" style="flex-wrap:wrap;gap:6px;margin-top:8px">${itens
    .map(([rotulo, ok]) => `<span class="etiqueta ${ok ? "bom" : ""}">${esc(rotulo)}: ${ok ? "OK" : "—"}</span>`)
    .join("")}</div>`;
}

/** @param {any} s */
function campoCerebroSkydive(s) {
  if (!s || !Array.isArray(s.opcoes) || !s.opcoes.length) return "";
  const opcoes = s.opcoes
    .map(
      (/** @type {any} */ o) =>
        `<option value="${esc(o.id)}" ${o.id === s.modo ? "selected" : ""}>${esc(o.titulo)}</option>`
    )
    .join("");
  return `<label>Cérebro do Skydive
      <select id="pc-cerebro" data-mudar="pc-cerebro">${opcoes}</select>
    </label>
    <p class="sub" style="margin-top:4px"><strong>Em uso agora:</strong> ${esc(s.em_uso || "")} — ${esc(s.detalhe || "")}</p>`;
}

/** @param {any} d */
function cartaoControle(d) {
  const ativo = !!d.controle_ativo;
  const etiqueta = ativo
    ? `<span class="etiqueta bom">Ativo · ${esc(tempoRestante(Number(d.segundos_restantes || 0)))}</span>`
    : `<span class="etiqueta">Desligado</span>`;
  const apps = (d.apps_permitidos || []).join(", ");
  const foco = d.janela_ativa ? `${d.janela_ativa.app} — ${d.janela_ativa.titulo}` : "Nenhuma detectada";
  return cartao(
    `Modo Skydive ${etiqueta}`,
    `${sub("Quando ligado, o Zé já sabe que pode operar janelas, mouse, teclado e atalhos pelos seus comandos de voz ou chat, sem pedir permissão a cada passo.")}
    <div class="campos">
      ${campoCerebroSkydive(d.skydive)}
      <label>Duração da sessão
        <select id="pc-duracao">
          <option value="300">5 minutos</option>
          <option value="600" selected>10 minutos</option>
          <option value="1800">30 minutos</option>
        </select>
      </label>
      <label>Limitar a aplicativos (opcional, separados por vírgula)
        <input id="pc-apps" value="${esc(apps)}" placeholder="Ex.: code, libreoffice, firefox" spellcheck="false">
      </label>
    </div>
    <p class="sub"><strong>Janela em foco:</strong> ${esc(foco)}</p>
    ${selosCapacidades(d.capacidades)}
    ${d.aviso_mouse ? `<p class="aviso" style="margin-top:10px">${esc(d.aviso_mouse)}</p>` : ""}
    <div class="linha" style="margin-top:12px">
      ${ativo ? botao("Parar controle agora", "pc-parar", "", "perigo") : botao("Ativar Controle do PC", "pc-iniciar", "", "principal")}
      ${botao("Atualizar", "pc-atualizar", "", "discreta")}
      ${botao("Ver tela agora", "pc-tela", "", "discreta")}
    </div>
    <p class="resultado" id="resultado-pc"></p>`
  );
}

/** @param {any} d */
function cartaoJanelas(d) {
  const lista = d.janelas || [];
  if (d.erro_janelas) return cartao("Janelas abertas", `<p class="aviso">${esc(d.erro_janelas)}</p>`);
  if (!lista.length) return cartao("Janelas abertas", sub("Nenhuma janela listada nesta sessão."));
  const linhas = lista
    .map((/** @type {any} */ j) => {
      const tag = j.sensivel
        ? '<span class="etiqueta">Protegida</span>'
        : j.ativa
          ? '<span class="etiqueta bom">Em foco</span>'
          : "";
      const acao = j.sensivel ? "" : botao("Focar", "pc-focar", `data-alvo="${esc(j.id || j.app)}"`, "discreta");
      return `<div class="linha" style="justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid var(--borda)">
        <div><strong>${esc(j.app || "app")}</strong> ${tag}<div class="sub">${esc(j.titulo || "")}</div></div>
        <div>${acao}</div>
      </div>`;
    })
    .join("");
  return cartao(`Janelas abertas (${lista.length})`, linhas);
}

/** @param {any} d */
function cartaoTelaEHistorico(d) {
  const img = d.imagem
    ? `<img src="${d.imagem}" alt="Captura da tela atual" style="width:100%;border-radius:8px;border:1px solid var(--borda);margin-top:8px">`
    : sub('Clique em "Ver tela agora" para visualizar uma captura atual (salva localmente com permissão privada).');
  const hist = (d.historico || []).length
    ? `<ul class="sub" style="margin-top:8px;padding-left:18px">${d.historico
        .map((/** @type {any} */ h) => `<li><code>${esc(h.acao)}</code></li>`)
        .join("")}</ul>`
    : sub("Nenhuma ação executada ainda nesta sessão.");
  return `${cartao("Tela atual", img)}${cartao("Últimas ações no PC", hist)}`;
}

/** @param {any} d */
function atualizarPonto(d) {
  const ponto = $("ponto-pc");
  if (ponto) ponto.hidden = !d.controle_ativo;
}

/** @param {any} d */
function cartaoEstacoes(d) {
  const est = d.estacoes || { estacoes: [], ativa_id: "", online: 0 };
  const lista = Array.isArray(est.estacoes) ? est.estacoes : [];
  const online = Number(est.online || 0);
  const selo = online > 0
    ? `<span class="etiqueta bom">${online} conectado${online > 1 ? "s" : ""}</span>`
    : '<span class="etiqueta">Nenhum conectado</span>';
  const origem = typeof location !== "undefined" && location.origin ? location.origin : "https://sua-vps";
  const releases = "https://github.com/gestordescomplicaa-web/zervis/releases/latest";
  const blocoCodigo = d.codigo
    ? `<div style="margin-top:10px;padding:10px 12px;border:1px solid var(--borda);border-radius:8px">
        <div class="linha" style="justify-content:space-between;align-items:center">
          <span><strong>Código:</strong> <code style="font-size:1.1em;letter-spacing:0.08em">${esc(d.codigo)}</code></span>
          <span class="sub">Válido por 10 min</span>
        </div>
        <p class="sub" style="margin-top:6px">No computador que deseja controlar, baixe o <code>zervis-estacao</code> (<a href="${releases}" target="_blank" rel="noopener">Linux, Windows ou macOS</a>) e rode:</p>
        <pre style="margin-top:6px;white-space:pre-wrap;word-break:break-all"><code>zervis-estacao --temporario ${esc(origem)} ${esc(d.codigo)}</code></pre>
      </div>`
    : "";
  const linhas = lista.length
    ? lista
        .map((/** @type {any} */ e) => {
          const estado = e.online
            ? '<span class="etiqueta bom">Online</span>'
            : '<span class="etiqueta">Desconectado</span>';
          const ativa = e.ativa ? ' <span class="etiqueta bom">Ativo</span>' : "";
          const temp = e.temporaria ? ' <span class="etiqueta">Temporário</span>' : "";
          const meta = [e.so, e.backend].filter(Boolean).join(" · ");
          const usar = e.ativa
            ? ""
            : botao("Usar este", "pc-estacao-selecionar", `data-id="${esc(e.id)}"`, "discreta");
          const revogar = botao("Remover", "pc-estacao-remover", `data-id="${esc(e.id)}"`, "discreta");
          return `<div class="linha" style="justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid var(--borda)">
            <div><strong>${esc(e.nome || "Computador")}</strong> ${estado}${ativa}${temp}${meta ? `<div class="sub">${esc(meta)}</div>` : ""}</div>
            <div class="linha" style="gap:6px">${usar}${revogar}</div>
          </div>`;
        })
        .join("")
    : sub("Nenhum computador pareado. Use uma estação para controlar seu PC a partir de uma VPS sem instalar o Zérvis nele.");
  const avisoTunel = location.hostname.endsWith(".trycloudflare.com")
    ? `<p class="aviso" style="margin-top:8px">Endereço temporário (<span class="mono">${esc(location.hostname)}</span>): muda ao reiniciar o servidor e desconecta estações pareadas. <a href="#voz">Fixar domínio no Cloudflare →</a></p>`
    : "";
  return cartao(
    `Computadores conectados ${selo}`,
    `${sub("Conecte um computador Linux, Windows ou macOS pelo executável portátil zervis-estacao (conexão de saída via HTTPS, sem abrir portas).")}
    ${avisoTunel}
    <div style="margin-top:8px">${linhas}</div>
    ${blocoCodigo}
    <div class="linha" style="margin-top:12px">
      ${botao("Conectar computador", "pc-estacao-codigo", "", "discreta")}
    </div>`
  );
}

/** @param {any} d */
function desenharTudo(d) {
  atualizarPonto(d);
  return `${cartaoControle(d)}${cartaoEstacoes(d)}${cartaoJanelas(d)}${cartaoTelaEHistorico(d)}`;
}

/** @param {any} d */
function redesenhar(d) {
  const box = $("caixa-pc");
  if (box) box.innerHTML = desenharTudo(d);
  if (d.aviso) mostrar("resultado-pc", true, d.aviso);
}

PAGINAS.pc = async () => {
  const d = await api("pc");
  atualizarPonto(d);
  return `${cabeca("Controle do PC")}<div id="caixa-pc">${desenharTudo(d)}</div>`;
};

Object.assign(ACOES, {
  "pc-iniciar": async (/** @type {HTMLButtonElement} */ b) => {
    const duracao = Number(/** @type {HTMLSelectElement | null} */ ($("pc-duracao"))?.value || 600);
    const apps = /** @type {HTMLInputElement | null} */ ($("pc-apps"))?.value || "";
    try {
      redesenhar(await ocupado(b, () => api("pc/iniciar", { duracao_s: duracao, apps_permitidos: apps })));
    } catch (erro) {
      mostrar("resultado-pc", false, erro.message);
    }
  },
  "pc-parar": async (/** @type {HTMLButtonElement} */ b) => {
    try {
      redesenhar(await ocupado(b, () => api("pc/parar", {})));
    } catch (erro) {
      mostrar("resultado-pc", false, erro.message);
    }
  },
  "pc-atualizar": async (/** @type {HTMLButtonElement} */ b) => {
    try {
      redesenhar(await ocupado(b, () => api("pc")));
    } catch (erro) {
      mostrar("resultado-pc", false, erro.message);
    }
  },
  "pc-focar": async (/** @type {HTMLButtonElement} */ b) => {
    const alvo = b.dataset.alvo || "";
    try {
      redesenhar(await ocupado(b, () => api("pc/focar", { alvo })));
    } catch (erro) {
      mostrar("resultado-pc", false, erro.message);
    }
  },
  "pc-tela": async (/** @type {HTMLButtonElement} */ b) => {
    try {
      redesenhar(await ocupado(b, () => api("pc/tela", {})));
    } catch (erro) {
      mostrar("resultado-pc", false, erro.message);
    }
  },
  "pc-estacao-codigo": async (/** @type {HTMLButtonElement} */ b) => {
    try {
      redesenhar(await ocupado(b, () => api("pc/estacao/codigo", {})));
    } catch (erro) {
      mostrar("resultado-pc", false, erro.message);
    }
  },
  "pc-estacao-selecionar": async (/** @type {HTMLButtonElement} */ b) => {
    const id = b.dataset.id || "";
    try {
      redesenhar(await ocupado(b, () => api("pc/estacao/selecionar", { id })));
    } catch (erro) {
      mostrar("resultado-pc", false, erro.message);
    }
  },
  "pc-estacao-remover": async (/** @type {HTMLButtonElement} */ b) => {
    const id = b.dataset.id || "";
    try {
      redesenhar(await ocupado(b, () => api("pc/estacao/remover", { id })));
    } catch (erro) {
      mostrar("resultado-pc", false, erro.message);
    }
  },
});

Object.assign(MUDAR, {
  "pc-cerebro": async (/** @type {HTMLSelectElement} */ el) => {
    el.disabled = true;
    try {
      redesenhar(await api("pc/cerebro", { modo: el.value }));
    } catch (erro) {
      el.disabled = false;
      mostrar("resultado-pc", false, erro.message);
    }
  },
});
