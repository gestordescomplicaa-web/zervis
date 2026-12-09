import { campoModelo, completo, notaDoQuando, prepararAcesso } from "../modulos/modelos.js";
import { logoMarca } from "../modulos/logos.js";
import { NOME_MOTOR, PAGINAS, api, botao, cabeca, cartao, esc, liga, sub } from "../painel.js";
import { compartilhado } from "../modulos/estado.js";

/** @param {{ mes?: string, custo_api_usd?: number, custo_usd?: number, teto_mensal_usd?: number, aviso_pct?: number, atingido?: boolean }} o */
function cartaoOrcamento(o) {
  const gasto = Number(o?.custo_api_usd || 0);
  const teto = Number(o?.teto_mensal_usd || 0);
  const pct = teto > 0 ? Math.min(100, Math.round(100 * gasto / teto)) : 0;
  const selo = o?.atingido
    ? '<span class="etiqueta erro">Teto atingido</span>'
    : teto > 0
      ? `<span class="etiqueta">${pct}% do teto</span>`
      : '<span class="etiqueta">Sem limite</span>';
  return `<section class="cartao" id="cartao-orcamento">
    <div class="cabeca"><h2>Orçamento mensal de API</h2>${selo}</div>
    ${sub("Vale apenas para chaves de API — contas de assinatura nunca são bloqueadas. Use 0 para deixar sem limite.")}
    <p class="nota">Mês ${esc(o?.mes || "atual")}: <strong>US$ ${gasto.toFixed(2)}</strong> em API (total estimado: US$ ${Number(o?.custo_usd || 0).toFixed(2)}).</p>
    <div class="linha">
      <label>Teto mensal (USD)<input id="orc-teto" type="number" min="0" max="100000" step="1" value="${teto || 0}"></label>
      ${botao("Salvar teto", "orcamento-salvar", "", "principal")}
      <span class="resultado" id="orc-resultado"></span>
    </div>
  </section>`;
}

// Página modelos, carregada sob demanda.
PAGINAS.modelos = async function() {
    const [c, esc_, cfg, ct, orc] = await Promise.all([
      api("cerebro"), api("escuta"), api("configuracao"), api("contas"), api("orcamento").catch(() => ({})),
    ]);
    compartilhado.contasTela = ct;
    compartilhado.modelo = { ...c.via, chaves: c.chaves, listas: c.listas };
    compartilhado.escuta = esc_;
    prepararAcesso(cfg);
    Object.assign(compartilhado.acessoTela, completo(c));
    compartilhado.agentes = c.agentes;
    const sessoes = c.sessoes.total;
    return `${cabeca("Modelos")}${sub("Um modelo para cada tipo de tarefa.")}
      <section class="cartao" id="cartao-acesso" data-contexto="cerebro"></section>
      ${cartao("", `<div class="cabeca"><h2>Respostas rápidas</h2>${liga(c.via.ligada, "via-ligada", "", "Ligada")}</div>
        ${sub("Parte do cérebro: conversa simples com um modelo leve. Pedidos com ação vão ao modelo principal.")}
        <div class="segmentos" role="group" aria-label="Quando">${[["live", "Só no Live"], ["sempre", "Sempre"]].map(([v, n]) => `<button type="button" data-acao="via-quando" data-quando="${v}" aria-pressed="${v === (c.via.quando || "live")}">${n}</button>`).join("")}</div>
        <p class="nota" id="nota-quando">${notaDoQuando(c.via.quando, c.ativa)}</p>
        <div class="segmentos" role="group" aria-label="Provedor">${c.motores.map((m) => `<button type="button" data-acao="motor" data-motor="${m.id}" data-modelo="${esc(m.modelo)}" aria-pressed="${m.id === c.via.motor}">${logoMarca(m.id)}${esc(NOME_MOTOR[m.id] || m.nome)}</button>`).join("")}</div>
        <div class="linha"><label id="campo-modelo">Modelo${campoModelo(c.via.motor, c.via.modelo)}</label>
          <label id="campo-endereco">Endereço<input id="endereco" class="mono" value="${esc(c.via.endereco)}" placeholder="http://127.0.0.1:20128/v1" autocomplete="off" spellcheck="false"></label></div>
        <div id="area-chave"></div>
        <div class="linha">${botao("Salvar", "modelo-salvar", "", "principal")}${botao("Testar", "modelo-testar")}<span class="resultado" id="resultado"></span></div>`)}
      <section class="cartao" id="cartao-contas"></section>
      ${cartaoOrcamento(orc)}
      ${cartao("", `<div class="cabeca"><h2>Sessões de código</h2><span class="etiqueta">${sessoes} ${sessoes === 1 ? "sessão" : "sessões"}</span><a class="externo" href="#sessoes">Abrir sessões</a></div>
        ${sub("Agentes que trabalham nos seus projetos e continuam de onde pararam.")}
        <div class="segmentos" role="group" aria-label="Agente padrão">${[{ id: "", nome: "Automático" }, ...c.sessoes.agentes.filter((a) => a.disponivel)].map((a) => `<button type="button" data-acao="sessoes-agente" data-agente="${esc(a.id)}" aria-pressed="${a.id === (ct.sessoes || "")}">${logoMarca(a.id)}${esc(a.nome)}</button>`).join("")}</div>
        <p class="nota">Agente das sessões novas, também as abertas pela voz. Automático: o primeiro com conta conectada. A conta é a que está em uso em Contas.</p>`)}
      <section class="cartao" id="cartao-escuta"></section>`;
  };
