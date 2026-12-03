// A folha da página Apps (ADR 0148): só as variáveis do painel.css, e fora da abertura (a página
// é sob demanda). As classes começam com "ap-": uma regra genérica daqui não vaza para outra página.
document.head.appendChild(Object.assign(document.createElement("style"), { textContent: `
.ap-logo { width: 40px; height: 40px; flex: none; display: grid; place-items: center; border-radius: 10px; background: var(--texto);
  box-shadow: inset 0 0 0 1px rgb(255 255 255 / .5), 0 1px 2px rgb(0 0 0 / .4); }
.ap-logo img { width: 24px; height: 24px; object-fit: contain; }
.ap-logo.p { width: 34px; height: 34px; border-radius: 9px; }
.ap-logo.p img { width: 20px; height: 20px; }
.ap-logo.g { width: 52px; height: 52px; border-radius: 13px; }
.ap-logo.g img { width: 32px; height: 32px; }
.ap-titulo { display: flex; align-items: baseline; gap: 8px; margin: 6px 0 0; }
.ap-titulo h2 { margin: 0; }
.ap-titulo .ap-n { color: var(--apagado); font-size: 14px; font-variant-numeric: tabular-nums; }
.ap-titulo .ap-direita { margin-left: auto; font-size: 13px; color: var(--suave); font-variant-numeric: tabular-nums; }
.ap-lista { border: 1px solid var(--borda); border-radius: var(--raio); background: var(--vidro); overflow: hidden; }
.ap-linha { display: flex; align-items: center; gap: 14px; padding: 12px 16px; transition: background .15s; }
.ap-linha + .ap-linha { border-top: 1px solid var(--borda); }
.ap-linha:hover { background: rgb(255 255 255 / .02); }
.ap-texto { flex: 1; min-width: 0; }
.ap-texto strong { display: block; font-weight: 500; }
.ap-texto small { display: block; color: var(--suave); font-size: 13px; }
.ap-texto small b { font-weight: 500; color: var(--texto); }
.ap-estado { display: inline-flex; align-items: center; gap: 7px; font-size: 13px; color: var(--suave); white-space: nowrap; min-width: 96px; }
.ap-estado::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: var(--bom); }
.ap-estado.expirado { color: var(--alerta); }
.ap-estado.expirado::before { background: var(--alerta); }
.ap-linha .acao, .ap-linha .confirmar { padding: 6px 12px; font-size: 13px; }
.ap-busca { position: relative; display: block; }
.ap-busca svg.i { position: absolute; left: 13px; top: 50%; translate: 0 -50%; color: var(--apagado); width: 17px; height: 17px; }
.ap-busca input { width: 100%; height: 42px; padding-left: 40px; border-radius: 11px; background: var(--vidro); }
.ap-busca kbd { position: absolute; right: 10px; top: 50%; translate: 0 -50%; font: 500 11px var(--mono); color: var(--apagado);
  border: 1px solid var(--borda-forte); border-radius: 6px; padding: 2px 6px; }
.ap-filtros { display: flex; gap: 6px; overflow-x: auto; scrollbar-width: none; padding-bottom: 2px; mask-image: linear-gradient(90deg, #000 calc(100% - 48px), transparent); }
.ap-filtro { flex: none; height: 30px; padding: 0 12px; border-radius: 15px; border: 1px solid var(--borda-forte); background: none;
  color: var(--suave); font: 500 13px var(--sans); cursor: pointer; transition: color .15s, background .15s, border-color .15s; }
.ap-filtro:hover { color: var(--texto); border-color: #33454f; }
.ap-filtro[aria-pressed="true"] { background: var(--acento-suave); border-color: transparent; color: var(--acento); }
.ap-grade { display: grid; grid-template-columns: repeat(auto-fill, minmax(236px, 1fr)); gap: 10px; }
.ap-app { display: flex; align-items: center; gap: 12px; padding: 12px; border-radius: 12px; border: 1px solid var(--borda);
  background: var(--vidro); color: inherit; font: inherit; text-align: left; cursor: pointer; transition: background .15s, border-color .15s, transform .12s; }
.ap-app:hover { background: var(--vidro-forte); border-color: var(--borda-forte); }
.ap-app:active { transform: scale(.985); }
.ap-app .ap-texto strong { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ap-app .ap-texto small { font-size: 12.5px; }
.ap-texto small.ligado { color: var(--bom); }
.ap-texto small.expirado { color: var(--alerta); }
.ap-mais { width: 28px; height: 28px; display: grid; place-items: center; border-radius: 8px; color: var(--apagado); transition: color .15s, background .15s; }
.ap-mais svg.i { width: 16px; height: 16px; }
.ap-app:hover .ap-mais { color: var(--acento); background: var(--acento-suave); }
.ap-rodape { display: flex; justify-content: center; }
.ap-inicio { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 40px; align-items: center; padding: 28px 32px; }
.ap-inicio h2 { font-size: 20px; letter-spacing: -.015em; margin: 0 0 6px; }
.ap-inicio p { color: var(--suave); max-width: 52ch; }
.ap-form { display: grid; gap: 8px; margin-top: 20px; max-width: 520px; }
.ap-inicio .linha input { flex: 1 1 260px; }
.ap-externo { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; width: fit-content; color: var(--acento); text-decoration: none; }
.ap-externo:hover { text-decoration: underline; text-underline-offset: 3px; }
.ap-externo svg.i { width: 14px; height: 14px; }
.ap-mosaico { display: grid; grid-template-columns: repeat(4, 52px); gap: 12px; }
.ap-mosaico .ap-logo:nth-child(odd) { translate: 0 8px; }
.ap-veu { position: fixed; inset: 0; background: rgb(3 6 8 / .62); z-index: 40; animation: ap-aparecer .2s var(--saida); }
.ap-folha { position: fixed; top: 0; right: 0; bottom: 0; width: min(480px, 100%); z-index: 41; display: flex; flex-direction: column;
  background: var(--fundo-2); border-left: 1px solid var(--borda-forte); box-shadow: -24px 0 60px rgb(0 0 0 / .45); animation: ap-entrar .28s var(--saida); }
@keyframes ap-aparecer { from { opacity: 0; } }
@keyframes ap-entrar { from { transform: translateX(32px); opacity: 0; } }
.ap-folha header { display: flex; align-items: center; gap: 14px; padding: 22px 24px 18px; border-bottom: 1px solid var(--borda); }
.ap-folha header h2 { margin: 0; font-size: 18px; }
.ap-folha header small { color: var(--suave); }
.ap-folha header .x { margin-left: auto; align-self: flex-start; }
.ap-corpo { flex: 1; overflow-y: auto; padding: 22px 24px; display: grid; gap: 26px; align-content: start; }
.ap-folha footer { display: flex; gap: 8px; justify-content: flex-end; padding: 16px 24px; border-top: 1px solid var(--borda); }
.ap-folha footer > .botoes:first-child { margin-right: auto; }
.ap-folha footer .botoes .acao { padding: 9px 14px; font-size: 13.5px; }
.ap-bloco { display: grid; gap: 10px; }
.ap-bloco > h3 { margin: 0; font-size: 13px; font-weight: 500; color: var(--suave); }
.ap-dica { margin: -4px 0 0; color: var(--apagado); font-size: 12.5px; }
.ap-folha label input { width: 100%; }
.ap-folha .ap-lista { background: transparent; }
.ap-folha .ap-linha { padding: 11px 14px; }
.ap-folha a { color: var(--acento); }
.ap-adicionar { display: flex; align-items: center; gap: 8px; width: 100%; padding: 11px 14px; border: 0; border-top: 1px solid var(--borda);
  background: none; color: var(--acento); font: 500 13.5px var(--sans); cursor: pointer; }
.ap-adicionar:hover { background: var(--acento-suave); }
.ap-adicionar svg.i { width: 16px; height: 16px; }
.ap-regra { display: flex; align-items: center; gap: 12px; padding: 12px 14px; }
.ap-regra + .ap-regra { border-top: 1px solid var(--borda); }
.ap-regra .ap-texto strong { font-size: 13.5px; }
.ap-regra .ap-texto small { color: var(--apagado); font-size: 12px; white-space: nowrap; }
.ap-segmento { display: inline-flex; padding: 3px; gap: 2px; border-radius: 9px; background: var(--fundo); border: 1px solid var(--borda); flex: none; }
.ap-segmento button { height: 26px; padding: 0 9px; border: 0; border-radius: 6px; background: none; color: var(--suave); font: 500 12.5px var(--sans); cursor: pointer; white-space: nowrap; }
.ap-segmento button:hover { color: var(--texto); }
.ap-segmento button[aria-pressed="true"] { background: var(--vidro-forte); color: var(--texto); box-shadow: 0 1px 2px rgb(0 0 0 / .4), inset 0 0 0 1px var(--borda-forte); }
.ap-segmento button[aria-pressed="true"][data-valor="livre"] { color: var(--bom); }
.ap-segmento button[aria-pressed="true"][data-valor="pergunta"] { color: var(--alerta); }
.ap-segmento button[aria-pressed="true"][data-valor="bloqueada"] { color: var(--erro); }
.ap-link { justify-self: start; border: 0; background: none; padding: 0; color: var(--acento); font: 500 13px var(--sans); cursor: pointer; }
.ap-link:hover { text-decoration: underline; text-underline-offset: 3px; }
.ap-ferramenta { display: flex; align-items: center; gap: 10px; padding: 9px 14px; font-size: 13px; }
.ap-ferramenta + .ap-ferramenta { border-top: 1px solid var(--borda); }
.ap-ferramenta .ap-texto strong { font-size: 13px; overflow-wrap: anywhere; }
.ap-ferramenta select { padding: 5px 8px; font-size: 12.5px; flex: none; }
.ap-espera { display: grid; justify-items: center; text-align: center; gap: 6px; padding: 34px 0 10px; }
.ap-arco { position: relative; width: 92px; height: 92px; display: grid; place-items: center; margin-bottom: 14px; }
.ap-arco svg { position: absolute; inset: 0; width: 100%; height: 100%; animation: ap-girar 1.1s linear infinite; }
.ap-arco circle { fill: none; stroke-width: 2.5; }
@keyframes ap-girar { to { rotate: 1turn; } }
.ap-espera strong { font-size: 15px; font-weight: 600; }
.ap-espera small { color: var(--suave); }
.ap-espera .botoes { margin-top: 14px; }
.ap-passos { margin: 0; padding: 14px 16px; list-style: none; display: grid; gap: 10px; border: 1px solid var(--borda); border-radius: 12px; }
.ap-passos li { display: flex; align-items: center; gap: 10px; font-size: 13px; color: var(--suave); }
.ap-passos li svg.i { width: 15px; height: 15px; }
.ap-passos li.ap-feito { color: var(--texto); }
.ap-passos li.ap-feito svg.i { color: var(--bom); }
.ap-passos li.ap-agora { color: var(--texto); }
.ap-passos li.ap-agora svg.i { color: var(--acento); }
.ap-escopo { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-top: 2px; }
.ap-escopo .escolha-botao { gap: 9px; max-width: 300px; padding: 8px 14px 8px 12px; border: 1px solid var(--borda-forte); background: var(--vidro); font: 500 13.5px var(--sans); color: var(--texto); border-radius: 10px; }
.ap-escopo .escolha-botao svg.i { width: 16px; height: 16px; color: var(--acento); }
.ap-escopo .escolha-menu { min-width: 300px; }
.ap-escopo p { margin: 0; color: var(--suave); font-size: 13px; }
.ap-escopo p .mono { color: var(--apagado); font-size: 12px; margin-left: 6px; }
.ap-vazio { display: flex; align-items: center; gap: 16px; padding: 20px 22px; border: 1px dashed var(--borda-forte); border-radius: var(--raio); }
.ap-icone-vazio { width: 44px; height: 44px; flex: none; display: grid; place-items: center; border-radius: 11px; background: var(--acento-suave); color: var(--acento); }
.ap-icone-vazio svg.i { width: 20px; height: 20px; }
.ap-vazio strong { display: block; font-weight: 500; }
.ap-vazio small { color: var(--suave); }
.ap-folha header small svg.i { width: 13px; height: 13px; vertical-align: -2px; margin-right: 3px; }
.ap-sessao-apps .ap-linha { padding: 10px 14px; }
.ap-sessao-apps .ap-logo.p { width: 30px; height: 30px; }
.ap-sessao-apps .sub { margin: 8px 0 0; }
.ap-chave { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.ap-nova-chave { flex: 1; }
.ap-chave .mono { padding: 8px 12px; border-radius: 9px; background: var(--fundo-2); border: 1px solid var(--borda); color: var(--suave); }
@media (prefers-reduced-motion: reduce) { .ap-arco svg { animation-duration: 3s; } .ap-folha, .ap-veu { animation: none; } }
@media (max-width: 700px) {
  .ap-inicio { grid-template-columns: 1fr; padding: 22px 20px; gap: 24px; }
  .ap-mosaico { grid-template-columns: repeat(4, 44px); order: -1; }
  .ap-mosaico .ap-logo { width: 44px; height: 44px; }
  .ap-grade { grid-template-columns: 1fr 1fr; gap: 8px; }
  .ap-app { flex-direction: column; align-items: flex-start; gap: 10px; padding: 14px; }
  .ap-app .ap-texto { width: 100%; }
  .ap-mais { display: none; }
  .ap-busca kbd { display: none; }
  .ap-linha { flex-wrap: wrap; gap: 10px 12px; }
  .ap-linha .ap-texto { flex-basis: calc(100% - 60px); }
  .ap-linha .ap-estado { margin-left: 48px; min-width: 0; }
  .ap-linha .acao { margin-left: auto; }
  .ap-folha .ap-linha .ap-estado { margin-left: 0; }
  .ap-regra { flex-wrap: wrap; }
}
` }));
