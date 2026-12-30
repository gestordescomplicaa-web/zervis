import { $, api, botao, confirmar, esc, item, mostrar, ocupado, sub, toast, vazio } from "../painel.js";

// Submódulo da página Empresas: memória isolada por empresa (decisões, clientes, regras e contexto).

/** @type {Record<string, string>} */
const ROTULO_CAT = {
  contexto: "Contexto",
  decisao: "Decisão",
  cliente: "Cliente",
  regra: "Regra",
  processo: "Processo",
};

const CATEGORIAS = Object.entries(ROTULO_CAT);

/** @param {number | undefined} quando */
function dataCurta(quando) {
  if (!quando) return "";
  const d = new Date(quando * 1000);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

/**
 * @param {any} e
 * @param {{memorias?: any[], total?: number, consulta?: string, categoria?: string} | null} dados
 * @param {boolean} carregando
 */
export function abaMemoria(e, dados, carregando) {
  const estado = dados || { memorias: [], total: Number(e.memorias_total || 0), consulta: "", categoria: "" };
  const lista = Array.isArray(estado.memorias) ? estado.memorias : [];
  const consulta = String(estado.consulta || "");
  const catFiltro = String(estado.categoria || "");
  const total = Number(estado.total ?? lista.length);

  const opcoesCat = CATEGORIAS.map(([v, rot]) => `<option value="${v}">${rot}</option>`).join("");
  const opcoesFiltro = `<option value="">Todas as categorias</option>` + CATEGORIAS.map(
    ([v, rot]) => `<option value="${v}" ${catFiltro === v ? "selected" : ""}>${rot}</option>`,
  ).join("");

  const itensHtml = carregando && !dados
    ? sub("Carregando memória isolada…")
    : lista.length
      ? `<div class="lista">${lista.map((m) => {
        const cat = ROTULO_CAT[String(m.categoria || "contexto")] || String(m.categoria || "Contexto");
        const meta = [
          m.tags ? `Tags: ${esc(m.tags)}` : "",
          m.autor ? `Por: ${esc(m.autor)}` : "",
          dataCurta(m.atualizado_em || m.criado_em),
        ].filter(Boolean).join(" · ");
        const btn = botao("Remover", "empresa-memoria-remover", `data-empresa="${esc(e.id)}" data-memoria="${Number(m.id)}"`, "discreta");
        return item(`<span class="etiqueta">${esc(cat)}</span> ${esc(m.conteudo)}`, meta, btn);
      }).join("")}</div>`
      : vazio(consulta || catFiltro ? "Nenhuma memória encontrada com esse filtro." : "Nenhuma memória registrada. Adicione fatos e regras abaixo para manter contexto isolado desta empresa.");

  return `<div class="emp-bloco">
      <h3 class="subtitulo">Memória isolada de ${esc(e.nome)} (${total})</h3>
      ${sub("Decisões, detalhes de clientes, regras e processos guardados aqui ficam num banco SQLite exclusivo desta empresa — nunca se misturam com a sua memória pessoal nem com outras empresas, e são apagados juntos no botão LGPD.")}
      <div class="emp-campos">
        <label class="largo">Nova memória<textarea id="empresa-memoria-conteudo" rows="3" maxlength="1200" placeholder="Ex.: Cliente Acme fecha faturamento todo dia 5 e prefere relatórios em tópicos curtos."></textarea></label>
        <label>Categoria<select id="empresa-memoria-categoria">${opcoesCat}</select></label>
        <label>Tags (opcional)<input id="empresa-memoria-tags" maxlength="200" placeholder="faturamento, cliente, prazo"></label>
      </div>
      <div class="linha">${botao("Salvar memória", "empresa-memoria-salvar", `data-empresa="${esc(e.id)}"`, "principal")}</div>
      <p class="resultado" id="resultado-memoria"></p>
    </div>
    <div class="emp-bloco">
      <div class="emp-campos">
        <label>Buscar na memória<input id="empresa-memoria-busca" value="${esc(consulta)}" placeholder="Palavra-chave (cliente, regra, decisão…)"></label>
        <label>Filtrar por categoria<select id="empresa-memoria-filtro-cat">${opcoesFiltro}</select></label>
      </div>
      <div class="linha">${botao("Filtrar", "empresa-memoria-buscar", `data-empresa="${esc(e.id)}"`, "discreta")}</div>
      ${itensHtml}
    </div>`;
}

/**
 * @param {{
 *   empresaId: () => string,
 *   setMemoria: (dados: any) => void,
 *   atualizarTotal: (id: string, total: number) => void,
 * }} ctx
 */
export function acoesMemoriaEmpresa(ctx) {
  return {
    "empresa-memoria-salvar": async (/** @type {HTMLButtonElement} */ b) => {
      const id = b.dataset.empresa || ctx.empresaId();
      const conteudo = (/** @type {HTMLTextAreaElement | null} */ ($("empresa-memoria-conteudo"))?.value || "").trim();
      const categoria = /** @type {HTMLSelectElement | null} */ ($("empresa-memoria-categoria"))?.value || "contexto";
      const tags = (/** @type {HTMLInputElement | null} */ ($("empresa-memoria-tags"))?.value || "").trim();
      if (!conteudo) {
        mostrar("resultado-memoria", false, "Escreva o que deseja guardar nesta empresa.");
        return;
      }
      try {
        const res = await ocupado(b, () => api("empresas/memoria/salvar", { id, conteudo, categoria, tags }));
        toast(res.aviso || "Memória salva.");
        ctx.atualizarTotal(id, Number(res.total || 0));
        ctx.setMemoria({ ...res, consulta: "", categoria: "" });
      } catch (erro) {
        mostrar("resultado-memoria", false, erro.message);
      }
    },
    "empresa-memoria-buscar": async (/** @type {HTMLButtonElement} */ b) => {
      const id = b.dataset.empresa || ctx.empresaId();
      const consulta = (/** @type {HTMLInputElement | null} */ ($("empresa-memoria-busca"))?.value || "").trim();
      const categoria = /** @type {HTMLSelectElement | null} */ ($("empresa-memoria-filtro-cat"))?.value || "";
      try {
        const res = await ocupado(b, () => api("empresas/memoria/listar", { id, consulta, categoria }));
        ctx.setMemoria({ ...res, consulta, categoria });
      } catch (erro) {
        mostrar("resultado-memoria", false, erro.message);
      }
    },
    "empresa-memoria-remover": (/** @type {HTMLButtonElement} */ b) => confirmar(b, "Remover esta memória da empresa?", async () => {
      const id = b.dataset.empresa || ctx.empresaId();
      const memoria_id = Number(b.dataset.memoria || 0);
      const res = await api("empresas/memoria/remover", { id, memoria_id });
      toast(res.aviso || "Memória removida.");
      ctx.atualizarTotal(id, Number(res.total || 0));
      ctx.setMemoria({ ...res, consulta: "", categoria: "" });
    }),
  };
}
