import { botao, cartao, esc, item, sub, vazio } from "../painel.js";
import { listaGrupos } from "./empresas-grupos.js";

// Submódulo da página Empresas: painel consolidado por empresa (relatórios agendados e envio
// imediato da vitrine, histórico de conversas/encaminhamentos e exportação/remoção LGPD).

/** @param {number | string | undefined} quando */
function dataCurta(quando) {
  if (!quando) return "";
  const d = typeof quando === "number" ? new Date(quando * 1000) : new Date(String(quando));
  if (Number.isNaN(d.getTime())) return String(quando);
  return d.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

/** @param {any} e @param {any | null} hist @param {boolean} carregando */
export function painelEmpresa(e, hist, carregando) {
  const gs = listaGrupos(e);
  if (carregando && !hist) {
    return cartao(
      `Painel de ${esc(e.nome)}`,
      `<div class="linha" style="margin-bottom:10px">${botao("Fechar", "empresa-painel-fechar", "", "discreta")}</div>${sub("Carregando histórico e relatórios…")}`,
    );
  }
  const dados = hist || { vitrine_arquivos: [], conversas: [], encaminhados: [], relatorios: [], agendados: [] };
  const arquivos = Array.isArray(dados.vitrine_arquivos) ? dados.vitrine_arquivos : [];
  const agendados = Array.isArray(dados.agendados) ? dados.agendados : [];
  const relatorios = Array.isArray(dados.relatorios) ? dados.relatorios : [];
  const conversas = Array.isArray(dados.conversas) ? dados.conversas : [];
  const encaminhados = Array.isArray(dados.encaminhados) ? dados.encaminhados : [];

  const opcoesGrupo = gs.length
    ? gs.map((g) => `<option value="${esc(g.id)}">${esc(g.area || g.nome || g.id)}${g.ligado ? "" : " (pausado)"}</option>`).join("")
    : `<option value="">Nenhum grupo</option>`;
  const campoArquivo = arquivos.length
    ? `<label>Arquivo da vitrine<select id="relatorio-arquivo">${arquivos.map((a) => `<option value="${esc(a)}">${esc(a)}</option>`).join("")}</select></label>`
    : `<label>Arquivo da vitrine (.md ou .txt)<input id="relatorio-arquivo" placeholder="relatorio-diario.md" autocomplete="off"></label>`;

  const formRelatorio = gs.length
    ? `<div class="cartao" style="margin:12px 0">
        <strong>Relatórios no grupo</strong>
        ${sub("Envia um arquivo da vitrine desta empresa ao grupo escolhido, no horário agendado ou agora.")}
        <div class="campos" style="margin-top:10px">
          <label>Grupo destino<select id="relatorio-grupo">${opcoesGrupo}</select></label>
          ${campoArquivo}
          <label>Agenda<input id="relatorio-agenda" placeholder="cron 0 8 * * * ou a cada 24h" autocomplete="off"></label>
          <label>Cabeçalho (opcional)<input id="relatorio-cabecalho" maxlength="160" placeholder="Relatório diário"></label>
        </div>
        <div class="linha">
          ${botao("Agendar", "empresa-relatorio-agendar", `data-empresa="${esc(e.id)}"`, "principal")}
          ${botao("Enviar agora", "empresa-relatorio-enviar", `data-empresa="${esc(e.id)}"`, "discreta")}
        </div>
        <p class="resultado" id="resultado-relatorio"></p>
      </div>`
    : sub("Cadastre ao menos um grupo na empresa para agendar ou enviar relatórios.");

  const listaAgendados = agendados.length
    ? agendados.map((a) => {
      const grp = gs.find((g) => g.id === a.grupo_id);
      const nomeGrupo = grp ? (grp.area || grp.nome || grp.id) : a.grupo_id;
      const prox = a.proxima ? `Próxima: ${dataCurta(a.proxima)}` : "Sem próxima";
      const ult = a.ultimo_status && a.ultimo_status !== "nunca" ? `Último: ${esc(a.ultimo_status)}` : "";
      const detalhe = [nomeGrupo, esc(a.arquivo), esc(a.agenda), prox, ult].filter(Boolean).join(" · ");
      const etiqueta = a.ativo ? `<span class="etiqueta bom">Ativo</span>` : `<span class="etiqueta">Pausado</span>`;
      return item(
        `${esc(a.nome)} ${etiqueta}`,
        detalhe,
        botao("Remover", "empresa-relatorio-remover", `data-empresa="${esc(e.id)}" data-job="${esc(a.id)}"`, "discreta"),
      );
    }).join("")
    : vazio("Nenhum relatório agendado.");

  const listaEnviados = relatorios.length
    ? relatorios.slice(0, 10).map((r) => item(
      `${esc(r.arquivo)} <span class="etiqueta">${esc(r.area || r.grupo_id || "")}</span>`,
      `${dataCurta(r.em)} · ${esc(r.origem || "agendado")} · ${Number(r.tamanho || 0)} caracteres`,
      "",
    )).join("")
    : vazio("Nenhum relatório enviado ainda.");

  const listaConversas = conversas.length
    ? conversas.slice(0, 15).map((c) => {
      const meta = [
        dataCurta(c.em),
        c.area ? esc(c.area) : "",
        c.tokens ? `${Number(c.tokens).toLocaleString("pt-BR")} tokens` : "",
      ].filter(Boolean).join(" · ");
      const enc = c.encaminhado ? ` · <b>Encaminhado:</b> ${esc(c.encaminhado)}` : "";
      const corpo = `<b>${esc(c.quem || "Grupo")}:</b> ${esc(String(c.pergunta || "").slice(0, 140))}<br><b>Zé:</b> ${esc(String(c.resposta || "").slice(0, 200))}${enc}`;
      return item(meta || "Turno do grupo", corpo, "");
    }).join("")
    : vazio("Nenhuma conversa registrada nos grupos desta empresa.");

  const resumoEnc = encaminhados.length ? ` (${encaminhados.length} encaminhados ao gestor)` : "";

  return cartao(
    `Painel de ${esc(e.nome)}`,
    `<div class="linha" style="margin-bottom:12px">
      ${botao("Exportar JSON", "empresa-exportar", `data-id="${esc(e.id)}"`, "discreta")}
      ${botao("Apagar dados (LGPD)", "empresa-apagar-dados", `data-id="${esc(e.id)}"`, "discreta")}
      ${botao("Fechar", "empresa-painel-fechar", "", "discreta")}
    </div>
    ${formRelatorio}
    <strong style="display:block;margin:14px 0 6px">Agendamentos (${agendados.length})</strong>
    <div class="lista">${listaAgendados}</div>
    <strong style="display:block;margin:14px 0 6px">Relatórios enviados (${relatorios.length})</strong>
    <div class="lista">${listaEnviados}</div>
    <strong style="display:block;margin:14px 0 6px">Conversas recentes (${conversas.length})${resumoEnc}</strong>
    <div class="lista">${listaConversas}</div>`,
  );
}
