"""O navegador do Zé: o estado dele e continuar uma leitura que o filtro cortou.

As outras ferramentas do navegador são do Playwright MCP. `navegador_continuar` é do Zé porque a
leitura inteira, já mascarada, fica gravada aqui, e o cérebro não lê arquivos;
`navegador_estado` conta o que quem usa vê ao lado da conversa (ADR 0143), e
`navegador_esconder` tira a janela da frente se ela escapar (ponto 14); `navegador_gravar` e
`navegador_gravacao_concluir` gravam uma tarefa que quem usa faz, para virar roteiro, e
`roteiro_usar` repete um roteiro salvo sem o modelo a cada clique (ADR 0145);
`navegador_resultado` é o "Funcionou?" da última tarefa, pela voz (ADR 0147).
"""

import asyncio
import contextlib
from datetime import datetime
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from zervis import navegador as navegador_ze
from zervis.automacoes.agenda import FUSO
from zervis.automacoes.jobs import JobErro, Jobs
from zervis.cerebro import navegador
from zervis.cerebro.ferramentas.comum import _erro, _texto
from zervis.habilidades.skills import SkillErro, Skills
from zervis.memoria import anexos, planilha
from zervis.navegador import (
    arquivos,
    cofre,
    executor,
    front,
    janela,
    lote,
    roteiros,
    rpa,
    tela,
    turbo,
)

MODOS = {"ze": "com o Zé", "pausado": "pausado", "voce": "com quem usa (assumiu)"}
RESULTADOS = {
    "sim": "sim", "funcionou": "sim", "parte": "parte", "em parte": "parte", "nao": "nao",
    "não": "nao",
}  # fmt: skip
ESTADOS = {
    "salvo": "Roteiro salvo", "atualizado": "Roteiro atualizado", "confirmado": "Confirmado",
    "anotado": "Anotado", "pausado": "Roteiro pausado", "erro": "Não deu para guardar",
}  # fmt: skip


def resumo(estado: dict[str, Any]) -> str:
    """O estado do navegador numa linha por assunto, para o cérebro contar pela voz."""
    if not estado.get("disponivel"):
        return f"O navegador do Zé não está disponível nesta máquina: {estado.get('falta')}"
    if not estado.get("aberto"):
        linhas = ["Navegador fechado (abre sozinho quando o Zé usa)."]
    else:
        linhas = [f"Aberto em {estado.get('titulo') or 'uma página'} ({estado.get('endereco')})."]
    linhas.append(f"Controle: {MODOS.get(str(estado.get('modo')), estado.get('modo'))}.")
    if estado.get("parado"):
        linhas.append("Parado por quem usa neste pedido.")
    if gravacao := estado.get("gravacao"):
        feitos = gravacao.get("passos") or []
        linhas.append(
            f"Gravando um roteiro: quem usa faz a tarefa ({len(feitos)} passos até agora"
            + (": " + "; ".join(feitos[-8:]) if feitos else "")
            + ")."
        )
    elif estado.get("propondo"):
        linhas.append("A gravação acabou e o roteiro está sendo montado para o chat.")
    passos = estado.get("passos") or []
    if passos and not estado.get("gravacao"):
        linhas.append("Passos da última tarefa: " + "; ".join(p["frase"] for p in passos[-8:]))
    return "\n".join(linhas)


def _com_anexos(roteiro: dict[str, Any], valores: dict[str, Any]) -> dict[str, Any]:
    """Os valores com a cópia preparada de cada anexo que um passo "Enviar" manda (ADR 0147),
    pelas regras do `navegador_anexar`: só os anexos dos últimos pedidos, num pedido que manda
    fazer. O nome do anexo (o valor) vira o caminho da cópia, que o executor confere."""
    saida = dict(valores)
    chaves = {
        chave
        for passo in roteiro.get("passos") or []
        if passo.get("acao") == "enviar"
        for chave in roteiros.MARCA.findall(str(passo.get("texto", "")))
    }
    for chave in sorted(chaves):
        if not navegador.pedido_manda_fazer():
            raise ValueError("O pedido de agora não manda enviar nada a um site.")
        guardado = arquivos.achar_anexo(saida.get(chave), navegador.anexos_do_pedido())
        if guardado is None:
            raise ValueError(
                f"O valor {chave} é o anexo que vai ao site: o nome de um anexo deste pedido "
                "(do [anexos: ...])."
            )
        saida[chave] = str(arquivos.preparar_envio([guardado])[0])
    return saida


def ferramentas(skills: Skills | None = None, jobs: Jobs | None = None) -> list[SdkMcpTool[Any]]:
    if skills is not None:  # a regra de aprovação lê o roteiro antes de liberar (ADR 0145)
        navegador.LER_ROTEIRO = lambda nome: roteiros.ler(skills, nome)
    navegador.LER_LOTE = lambda id_: lote.cartao(id_) and lote.ler(id_)

    @tool(
        navegador.CONTINUAR,
        "Continua a leitura de uma página que o navegador cortou (o aviso de corte traz a "
        "leitura e a linha, e o índice das seções que ficaram de fora). Devolve o trecho "
        "seguinte com o mesmo teto. Use a linha da seção que interessa, não leia tudo.",
        {"leitura": str, "linha": int},
    )
    async def navegador_continuar(args: dict[str, Any]) -> dict[str, Any]:
        try:
            return _texto(navegador.continuar(str(args["leitura"]), int(args["linha"])))
        except (ValueError, KeyError) as erro:
            return _erro(ValueError(str(erro)))

    @tool(
        "navegador_estado",
        "O navegador do Zé, que quem usa vê ao lado da conversa: aberto ou fechado, a página, "
        "quem está no controle (o Zé, pausado ou quem usa) e os passos da última tarefa.",
        {},
    )
    async def navegador_estado(_args: dict[str, Any]) -> dict[str, Any]:
        return _texto(resumo(navegador_ze.estado()))

    @tool(
        "navegador_esconder",
        "Tira a janela do navegador do Zé da frente e volta ao Zérvis, sem fechar a página nem "
        "parar a tarefa. Use quando pedirem para tirar o navegador da frente ou voltar ao "
        "Zérvis; browser_close só quando pedirem para fechar a página.",
        {},
    )
    async def navegador_esconder(_args: dict[str, Any]) -> dict[str, Any]:
        movidas = await asyncio.to_thread(janela.guardar)
        escondida = await asyncio.to_thread(janela.esconder)
        if movidas or escondida:
            return _texto(
                "Pronto: o navegador saiu da frente e continua aberto ao lado da conversa."
            )
        return _texto("O navegador já estava fora da frente, ao lado da conversa.")

    @tool(
        "navegador_anexar",
        "Prepara, para enviar a um site, anexos que quem usa mandou no chat (os nomes do "
        "[anexos: ...] do pedido). Só quando o pedido manda anexar ou enviar o arquivo no site: "
        "um anexo mandado para você ler não vai a site nenhum. Devolve os caminhos: clique no "
        "campo de arquivo da página e chame browser_file_upload com eles.",
        {"anexos": list[str]},
    )
    async def navegador_anexar(args: dict[str, Any]) -> dict[str, Any]:
        nomes = [str(n) for n in args.get("anexos") or []]
        if not nomes:
            return _erro(ValueError("Diga quais anexos (os nomes do [anexos: ...])."))
        if not navegador.pedido_manda_fazer():
            return _erro(ValueError("O pedido de agora não manda fazer nada num site."))
        if fora := [n for n in nomes if n not in navegador.anexos_do_pedido()]:
            return _erro(
                ValueError(
                    f"Só vão a um site os anexos dos últimos pedidos; não: {', '.join(fora)}."
                )
            )
        try:
            copias = arquivos.preparar_envio(nomes)
        except (arquivos.ArquivoErro, OSError) as erro:
            return _erro(ValueError(str(erro)))
        caminhos = ", ".join(f'"{c}"' for c in copias)
        return _texto(f"Prontos. browser_file_upload com paths: [{caminhos}].")

    @tool(
        "navegador_comprovante",
        "O print da página de agora vai para a conversa, como comprovante. No fim de uma "
        "tarefa que fez algo (enviou, emitiu, cadastrou, agendou) e não gerou arquivo: na "
        'página que confirma (protocolo, número, "realizado com sucesso"). Se o site gerou '
        "o arquivo (a nota, o recibo), ele já é a prova. titulo = o que foi feito, curto.",
        {"titulo": str},
    )
    async def navegador_comprovante(args: dict[str, Any]) -> dict[str, Any]:
        try:
            png = await asyncio.to_thread(tela.print_da_pagina)
            guardado = arquivos.comprovante(png, str(args.get("titulo") or ""))
        except (tela.TelaErro, OSError) as erro:
            return _erro(ValueError(str(erro) or "Sem o print da página."))
        navegador_ze.CONTROLE.baixados.append(guardado)
        return _texto("Comprovante na conversa. Diga isso junto com o resultado.")

    @tool(
        "navegador_gravar",
        "Começa a gravar uma tarefa que quem usa vai fazer no seu navegador, para virar um "
        'roteiro ("presta atenção", "vou te mostrar como..."). Antes, abra a página onde a '
        "tarefa começa (browser_navigate). Ela assume o navegador ao lado da conversa e cada "
        "clique e campo vira um passo; senha nunca é gravada. pedido = o que ela disse.",
        {"pedido": str},
    )
    async def navegador_gravar(args: dict[str, Any]) -> dict[str, Any]:
        if motivo := navegador_ze.gravar(str(args.get("pedido", ""))):
            return _erro(ValueError(motivo))
        return _texto("Gravando. Diga só que ela pode fazer a tarefa no navegador ao lado.")

    @tool(
        "navegador_gravacao_concluir",
        'Acaba a gravação de um roteiro ("pronto", "terminei", "é isso"): o roteiro '
        "proposto aparece no chat para quem usa conferir e salvar. descartar = true quando ela "
        "pedir para cancelar a gravação.",
        {"descartar": bool},
    )
    async def navegador_gravacao_concluir(args: dict[str, Any]) -> dict[str, Any]:
        descartar = bool(args.get("descartar"))
        passos = navegador_ze.concluir(descartar=descartar)
        if passos is None:
            return _erro(ValueError("Nenhuma gravação em andamento."))
        if descartar:
            return _texto("Gravação descartada.")
        if not passos:
            return _texto("A gravação acabou sem nenhum passo: não há roteiro a propor.")
        return _texto(
            f"Gravação concluída ({passos} passos). O roteiro proposto aparece no chat em "
            "instantes; diga que ela confere e salva por lá."
        )

    @tool(
        "navegador_resultado",
        "O que quem usa disse pela voz sobre a última tarefa no navegador, como os botões "
        '"Funcionou?" do chat: resultado = "sim" (funcionou, "guarda isso"), "parte" ou "nao". '
        "observacao = o que faltou ou deu errado, nas palavras dela (vazio se não disse). O sim "
        "numa tarefa nova a guarda como roteiro, para repetir sem pensar a cada clique.",
        {"resultado": str, "observacao": str},
    )
    async def navegador_resultado(args: dict[str, Any]) -> dict[str, Any]:
        tarefa = navegador_ze.CONTROLE.ultima_tarefa
        if not tarefa:
            return _erro(ValueError("Não há tarefa recente no navegador."))
        resultado = RESULTADOS.get(str(args.get("resultado") or "").strip().lower(), "")
        if not resultado:
            return _erro(ValueError('resultado = "sim", "parte" ou "nao".'))
        obs = " ".join(str(args.get("observacao") or "").split())
        try:
            cartao = await asyncio.to_thread(
                navegador_ze.responder,
                tarefa,
                resultado,
                obs if resultado != "sim" else None,
                resultado != "sim" and not obs,
            )
        except roteiros.RoteiroErro as erro:
            return _erro(erro)
        titulo = ESTADOS.get(str(cartao.get("estado")), "Anotado")
        detalhe = cartao.get("detalhe")
        return _texto(f"{titulo}{': ' + str(detalhe) if detalhe else ''}. Diga isso em uma frase.")

    @tool(
        "roteiro_usar",
        "Repete um roteiro do navegador (skill com roteiro: sim) com os valores do pedido, sem "
        "pensar a cada clique: o Zé faz os passos no ritmo de quem usa o site, e quem usa "
        "assiste. valores = {chave: valor}, com as chaves da seção Valores do SKILL.md (um "
        "Arquivo é o nome do anexo do pedido, do [anexos: ...]). "
        "a_partir_de = o passo de onde continuar, depois de quem usa entrar no site ou resolver "
        "um captcha. rapido = true acelera os intervalos entre passos (modo turbo). Abra antes a "
        "página do primeiro passo se o navegador estiver fechado.",
        {
            "type": "object",
            "properties": {
                "nome": {"type": "string"},
                "valores": {"type": "object"},
                "a_partir_de": {"type": "integer"},
                "rapido": {"type": "boolean"},
            },
            "required": ["nome"],
        },
    )
    async def roteiro_usar(args: dict[str, Any]) -> dict[str, Any]:
        nome = str(args.get("nome", ""))
        roteiro = roteiros.ler(skills, nome) if skills is not None else None
        if roteiro is None or skills is None:
            return _erro(ValueError(f"Roteiro {nome} não encontrado."))
        valores = args.get("valores") or {}
        if not isinstance(valores, dict):
            return _erro(ValueError("valores precisa ser {chave: valor}."))
        originais = {str(k): v for k, v in valores.items()}
        try:
            para_rodar = await asyncio.to_thread(_com_anexos, roteiro, originais)
        except (ValueError, arquivos.ArquivoErro, OSError) as erro:
            return _erro(ValueError(str(erro)))
        with contextlib.suppress(SkillErro):
            skills.ver(nome)  # conta como um uso da skill
        navegador_ze.CONTROLE.roteiro_do_pedido = nome
        try:
            resultado = await asyncio.to_thread(
                executor.repetir,
                roteiro,
                para_rodar,
                navegador_ze.CONTROLE,
                max(1, int(args.get("a_partir_de") or 1)),
                rapido=bool(args.get("rapido")),
            )
        except executor.ExecutorErro as erro:
            return _erro(erro)
        navegador_ze.CONTROLE.baixados.extend(resultado.arquivos)  # vai ao chat, "Do site"
        if resultado.motivo == "nao_achou":  # o caminho que o modelo fizer dali vira a correção
            navegador_ze.CONTROLE.roteiro_parou(nome, resultado.n, originais)
        return _texto(executor.para_o_modelo(resultado, roteiro))

    @tool(
        "roteiro_lote",
        "Monta uma lista para um roteiro: o roteiro uma vez por linha (cadastrar 30 clientes, "
        "emitir 12 notas, qualquer tarefa). A lista vem de um anexo CSV ou planilha do Excel "
        "(.xlsx; anexo = o nome do "
        "anexo; colunas = {chave do roteiro: nome da coluna}, lendo o cabeçalho antes com "
        "anexo_ler) ou de linhas que quem usa colou (linhas = [{chave: valor}]). itens = o que "
        'cada linha é, no plural ("notas", "clientes"). O cartão vai ao chat com as '
        "primeiras linhas e o total; nada roda antes do sim de quem usa.",
        {
            "type": "object",
            "properties": {
                "nome": {"type": "string"},
                "anexo": {"type": "string"},
                "colunas": {"type": "object"},
                "linhas": {"type": "array", "items": {"type": "object"}},
                "itens": {"type": "string"},
            },
            "required": ["nome"],
        },
    )
    async def roteiro_lote(args: dict[str, Any]) -> dict[str, Any]:
        nome = str(args.get("nome", ""))
        roteiro = roteiros.ler(skills, nome) if skills is not None else None
        if roteiro is None:
            return _erro(ValueError(f"Roteiro {nome} não encontrado."))
        try:
            if anexo := str(args.get("anexo") or ""):
                caminho = anexos.PADRAO.caminho(anexo)
                if caminho is None or caminho.suffix.lower() not in (".csv", ".txt", ".xlsx"):
                    raise lote.LoteErro("Anexo não encontrado (a lista vai em CSV ou em .xlsx).")
                colunas = {str(k): str(v) for k, v in (args.get("colunas") or {}).items()}
                dados = await asyncio.to_thread(caminho.read_bytes)
                if caminho.suffix.lower() == ".xlsx":  # a primeira aba, como CSV
                    try:
                        texto = planilha.como_csv(dados)
                    except planilha.PlanilhaErro as erro:
                        raise lote.LoteErro(str(erro)) from None
                else:
                    texto = lote.texto_do_arquivo(dados)
                linhas = lote.linhas_do_csv(texto, colunas)
            else:
                linhas = [dict(x) for x in args.get("linhas") or [] if isinstance(x, dict)]
            feito = await asyncio.to_thread(
                lote.montar, nome, roteiro, linhas, str(args.get("itens") or "")
            )
        except lote.LoteErro as erro:
            return _erro(erro)
        navegador_ze.CONTROLE.lote_do_pedido = feito["id"]
        return _texto(
            f"Lote montado: {len(feito['linhas'])} linhas do roteiro {feito['titulo']} (id "
            f"{feito['id']}). O cartão vai no chat com as primeiras linhas e o botão "
            f'"{lote.rotulo_do_botao(feito)}". Diga o total em uma frase e peça para conferir '
            "no cartão; se ela disser que pode, roteiro_lote_rodar com esse id."
        )

    @tool(
        "roteiro_lote_rodar",
        "Roda um lote montado por roteiro_lote, depois do sim de quem usa: linha por linha, no "
        "ritmo de gente, parando em captcha ou login (você é avisado no chat). id = o do lote.",
        {"id": str},
    )
    async def roteiro_lote_rodar(args: dict[str, Any]) -> dict[str, Any]:
        return await _rodar_lote(str(args.get("id", "")), None)

    @tool(
        "roteiro_lote_refazer",
        "Refaz linhas de um lote (as que deram erro, ou outras). Se quem usa corrigiu um dado, "
        'valores = {"número da linha": {chave: valor}} troca antes de refazer.',
        {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "linhas": {"type": "array", "items": {"type": "integer"}},
                "valores": {"type": "object"},
            },
            "required": ["id", "linhas"],
        },
    )
    async def roteiro_lote_refazer(args: dict[str, Any]) -> dict[str, Any]:
        id_ = str(args.get("id", ""))
        linhas = [int(n) for n in args.get("linhas") or [] if str(n).isdigit()]
        try:
            if trocas := args.get("valores"):
                await asyncio.to_thread(lote.corrigir, id_, trocas)
        except lote.LoteErro as erro:
            return _erro(erro)
        return await _rodar_lote(id_, linhas)

    async def _rodar_lote(id_: str, linhas: list[int] | None) -> dict[str, Any]:
        if navegador_ze.RODADA is None:
            return _erro(ValueError("Os lotes não estão ligados."))
        try:
            await asyncio.to_thread(navegador_ze.RODADA.comecar, id_, linhas)
        except lote.LoteErro as erro:
            return _erro(erro)
        return _texto(
            "Lote rodando: o cartão no chat mostra o progresso, e você é avisado se o site "
            "pedir captcha ou login. Diga isso em uma frase."
        )

    @tool(
        "navegador_cofre_listar",
        "Lista as credenciais guardadas no Cofre do navegador (apenas chave, rótulo, domínios "
        "autorizados e nomes dos campos — nunca devolve senhas ou segredos).",
        {},
    )
    async def navegador_cofre_listar(_args: dict[str, Any]) -> dict[str, Any]:
        itens = await asyncio.to_thread(cofre.PADRAO.listar_seguro)
        if not itens:
            return _texto("Cofre vazio. Quem usa pode cadastrar acessos em Skills → Cofre.")
        return _texto(itens)

    @tool(
        "navegador_cofre_preencher",
        "Preenche um campo focado do navegador com um segredo do Cofre (usuario, senha, totp...) "
        "diretamente pelo servidor, sem expor o valor ao modelo. Clique no campo antes de chamar. "
        "Só funciona se a aba aberta estiver num domínio autorizado daquela entrada.",
        {"chave": str, "campo": str},
    )
    async def navegador_cofre_preencher(args: dict[str, Any]) -> dict[str, Any]:
        chave = str(args.get("chave", ""))
        campo = str(args.get("campo", ""))

        def _resolver(url_atual: str) -> tuple[str, str]:
            valor, rotulo, host = cofre.PADRAO.resolver_valor(chave, campo, url_atual)
            return valor, f"Campo '{campo}' de '{rotulo}' preenchido em {host} pelo Cofre."

        try:
            resumo_preenchido = await asyncio.to_thread(tela.inserir_segredo, _resolver)
        except (cofre.CofreErro, tela.TelaErro) as erro:
            return _erro(erro)
        return _texto(resumo_preenchido)

    @tool(
        "navegador_passos",
        "Modo Turbo: executa até 10 ações encadeadas no navegador num único turno via CDP "
        "(abrir, voltar, clicar, digitar, escolher, tecla, esperar), sem precisar de novo "
        "snapshot a cada passo. Use quando já conhece os alvos visíveis da página. Nunca envia "
        "senhas ou segredos (use o Cofre).",
        {
            "type": "object",
            "properties": {
                "titulo": {"type": "string"},
                "passos": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "acao": {"type": "string"},
                            "url": {"type": "string"},
                            "alvo": {"type": "string"},
                            "papel": {"type": "string"},
                            "texto": {"type": "string"},
                            "tecla": {"type": "string"},
                            "sumir": {"type": "boolean"},
                            "n": {"type": "integer"},
                        },
                        "required": ["acao"],
                    },
                },
            },
            "required": ["passos"],
        },
    )
    async def navegador_passos(args: dict[str, Any]) -> dict[str, Any]:
        titulo = str(args.get("titulo") or "Ações em lote")
        try:
            resultado = await asyncio.to_thread(
                turbo.executar, args.get("passos"), navegador_ze.CONTROLE, titulo=titulo
            )
        except (turbo.TurboErro, executor.ExecutorErro) as erro:
            return _erro(erro)
        navegador_ze.CONTROLE.baixados.extend(resultado.arquivos)
        return _texto(executor.para_o_modelo(resultado, {"titulo": titulo, "passos": []}))

    @tool(
        "navegador_ver_front",
        "Inspeciona um front-end local (apenas localhost, 127.0.0.1 ou [::1]) no navegador do "
        "Zé: abre a página, captura print PNG, coleta erros do console, exceções JS, falhas HTTP "
        "(status >= 400) e resumo do DOM. Ideal para sessões de código conferirem a tela.",
        {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "sessao": {"type": "string"},
                "esperar_ms": {"type": "integer"},
            },
            "required": ["url"],
        },
    )
    async def navegador_ver_front(args: dict[str, Any]) -> dict[str, Any]:
        url = str(args.get("url") or "")
        sessao = str(args.get("sessao") or "front")
        esperar_ms = int(args.get("esperar_ms") or front.ESPERA_PADRAO_MS)
        try:
            res = await asyncio.to_thread(
                front.inspecionar, url, sessao=sessao, esperar_ms=esperar_ms
            )
        except front.FrontErro as erro:
            return _erro(erro)
        return _texto(res.para_dict())

    @tool(
        "roteiro_agendar",
        "Transforma um roteiro salvo do navegador em Automação agendada (RPA). Na hora marcada, "
        "roda sem o modelo a cada clique; se o roteiro tiver ação com efeito fora da tela e "
        "confirmar_antes = true (padrão), pede confirmação antes de executar.",
        {
            "type": "object",
            "properties": {
                "nome": {"type": "string"},
                "roteiro": {"type": "string"},
                "quando": {"type": "string"},
                "valores": {"type": "object"},
                "rapido": {"type": "boolean"},
                "confirmar_antes": {"type": "boolean"},
            },
            "required": ["nome", "roteiro", "quando"],
        },
    )
    async def roteiro_agendar(args: dict[str, Any]) -> dict[str, Any]:
        if skills is None or jobs is None:
            return _erro(ValueError("As automações de roteiro não estão disponíveis agora."))
        nome_roteiro = str(args.get("roteiro") or "").strip()
        valores = args.get("valores") or {}
        if not isinstance(valores, dict):
            return _erro(ValueError("valores precisa ser {chave: valor}."))
        try:
            payload = rpa.montar_pedido(
                skills,
                nome_roteiro,
                valores,
                rapido=bool(args.get("rapido", False)),
                confirmar_antes=bool(args.get("confirmar_antes", True)),
            )
            job = jobs.criar(
                str(args.get("nome") or nome_roteiro),
                str(args.get("quando") or ""),
                "roteiro",
                payload,
                datetime.now(FUSO),
            )
        except (rpa.RpaErro, JobErro) as erro:
            return _erro(erro)
        return _texto(f"Automação de roteiro agendada: {job.resumo()} (id {job.id}).")

    return [
        navegador_continuar,
        navegador_estado,
        navegador_esconder,
        navegador_anexar,
        navegador_comprovante,
        navegador_gravar,
        navegador_gravacao_concluir,
        navegador_resultado,
        navegador_cofre_listar,
        navegador_cofre_preencher,
        navegador_passos,
        navegador_ver_front,
        roteiro_usar,
        roteiro_agendar,
        roteiro_lote,
        roteiro_lote_rodar,
        roteiro_lote_refazer,
    ]
