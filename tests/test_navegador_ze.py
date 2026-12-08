"""O navegador do Zé ao lado da conversa (ADR 0143): instalação, controle, política e tela."""

import asyncio
import json
import os
import shutil
import subprocess
import time
import urllib.parse
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import navegador as navegador_ze
from zervis.cerebro import claude, mcp_externo, navegador
from zervis.cerebro.claude import ClaudeBrain
from zervis.cerebro.ferramentas import navegador as g_navegador
from zervis.navegador import controle, instalacao, janela, tela
from zervis.portal.acoes.navegador import AcoesNavegador
from zervis.portal.acoes.pagina import Servicos
from zervis.portal.servidor import PedidoInvalido

P = navegador.PREFIXO
CHROMIUM = instalacao.chromium()

ARVORE = """- generic [ref=e1]:
  - link "Rotas" [ref=e2]:
    - /url: /maps/dir
  - combobox "Escolha o ponto de partida" [ref=e3]
  - searchbox "Pesquisar no Google Maps" [ref=e4]
  - textbox "Mensagem" [ref=e5]
  - button "Enviar" [ref=e6]
  - button "Mais opções" [ref=e7]
  - link "Excluir conta" [ref=e8]
  - textbox "Origem" [ref=e9]
"""


@pytest.fixture(autouse=True)
def _limpo() -> Iterator[None]:
    navegador._ALVOS.clear()
    navegador._DIGITADO[0] = ""
    navegador.esquecer_pedidos()
    yield
    navegador._ALVOS.clear()
    navegador._DIGITADO[0] = ""
    navegador.esquecer_pedidos()


@pytest.fixture
def instalado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Um Playwright MCP de mentira na versão certa, e Node e Chromium "na máquina"."""
    cli = tmp_path / "mcp" / "cli.js"
    cli.parent.mkdir(parents=True)
    cli.write_text("")
    (cli.parent / "package.json").write_text(json.dumps({"version": instalacao.VERSAO}))
    monkeypatch.setattr(instalacao, "CLI", cli)
    monkeypatch.setattr(instalacao, "PERFIL", tmp_path / "perfil")
    monkeypatch.setattr(instalacao, "SAIDA", tmp_path / "saida")
    monkeypatch.setattr(instalacao, "CONFIG", tmp_path / "saida" / "config.json")
    reais = {"node": "/usr/bin/node", "npm": "/usr/bin/npm", "chromium": "/usr/bin/chromium"}
    monkeypatch.setattr(shutil, "which", lambda nome: reais.get(nome))
    monkeypatch.setattr(instalacao, "versao_node", lambda _c: (22, 23, 5))
    return tmp_path


# Instalação: ligado sozinho, com o perfil próprio e a porta de depuração


def test_sem_node_ou_chromium_diz_o_que_falta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _nome: None)
    assert instalacao.falta() == "Chromium não instalado."
    assert instalacao.servidor() is None
    estado = navegador_ze.estado()
    assert not estado["disponivel"] and estado["falta"] == "Chromium não instalado."
    assert "não está disponível" in g_navegador.resumo(estado)


def test_o_servidor_usa_o_perfil_do_ze_e_a_porta_de_depuracao(instalado: Path) -> None:
    assert instalacao.falta() == ""
    bloco = instalacao.servidor()
    assert bloco is not None and bloco["command"] == "/usr/bin/node"
    assert bloco["args"][:3] == [str(instalacao.CLI), "--config", str(instalacao.CONFIG)]
    config = json.loads(instalacao.CONFIG.read_text())["browser"]
    assert config["userDataDir"] == str(instalado / "perfil")
    assert "--remote-debugging-port=0" in config["launchOptions"]["args"]
    # Com tela, uma janela de verdade; sem tela, sem janela (tests/test_navegador_janela.py).
    assert config["launchOptions"]["headless"] is (not janela.tem_tela())
    assert (instalado / "perfil").stat().st_mode & 0o777 == 0o700
    assert instalacao.CONFIG.stat().st_mode & 0o777 == 0o600


def test_versao_errada_conta_como_nao_instalado(instalado: Path) -> None:
    (instalacao.CLI.parent / "package.json").write_text(json.dumps({"version": "0.0.1"}))
    assert instalacao.falta() == "Navegador não instalado."
    assert instalacao.servidor() is None


def test_node_antigo_recusa_antes_de_subir_o_playwright(
    instalado: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalacao, "versao_node", lambda _c: (18, 19, 1))
    assert instalacao.falta() == "Node 20 ou mais novo necessário (encontrado: 18.19)."
    assert instalacao.servidor() is None


def test_no_conteiner_usa_no_sandbox_e_acha_mcp_da_imagem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    imagem = tmp_path / "imagem-mcp"
    cli = imagem / "node_modules" / "@playwright" / "mcp" / "cli.js"
    cli.parent.mkdir(parents=True)
    cli.write_text("")
    (cli.parent / "package.json").write_text(json.dumps({"version": instalacao.VERSAO}))
    monkeypatch.setenv("ZERVIS_CONTEINER", "1")
    monkeypatch.setattr(instalacao, "CLI", tmp_path / "nao-existe" / "cli.js")
    monkeypatch.setattr(instalacao, "PASTA_IMAGEM", imagem)
    monkeypatch.setattr(instalacao, "PERFIL", tmp_path / "perfil")
    monkeypatch.setattr(instalacao, "SAIDA", tmp_path / "saida")
    monkeypatch.setattr(instalacao, "CONFIG", tmp_path / "saida" / "config.json")
    reais = {"node": "/opt/ferramentas/bin/node", "chromium": "/usr/bin/chromium"}
    monkeypatch.setattr(shutil, "which", lambda nome: reais.get(nome))
    monkeypatch.setattr(instalacao, "versao_node", lambda _c: (22, 23, 5))

    bloco = instalacao.servidor()
    assert bloco is not None and bloco["args"][0] == str(cli)
    args = json.loads(instalacao.CONFIG.read_text())["browser"]["launchOptions"]["args"]
    assert "--no-sandbox" in args and "--disable-dev-shm-usage" in args


def test_o_lock_fixa_a_versao_com_integridade() -> None:
    lock = json.loads((instalacao.AQUI / "package-lock.json").read_text())["packages"]
    mcp = lock["node_modules/@playwright/mcp"]
    assert mcp["version"] == instalacao.VERSAO
    assert all(p["integrity"].startswith("sha512-") for n, p in lock.items() if n)
    pacote = json.loads((instalacao.AQUI / "package.json").read_text())
    assert pacote["dependencies"]["@playwright/mcp"] == instalacao.VERSAO


def test_entra_sozinho_na_conversa_sem_tirar_o_do_mcp_toml(instalado: Path, tmp_path: Path) -> None:
    externos = mcp_externo.para_conversa(tmp_path / "nao-existe.toml", env={})
    assert externos.servidores["navegador"]["command"] == "/usr/bin/node"
    assert P + "browser_navigate" in externos.livres
    assert P + "browser_evaluate" in externos.bloqueadas
    assert P + "browser_click" not in externos.livres  # passa pela política
    manual = tmp_path / "mcp.toml"
    manual.write_text('[servidores.navegador]\ncomando = "/bin/meu"\n')
    assert mcp_externo.para_conversa(manual, env={}).servidores["navegador"]["command"] == (
        "/bin/meu"
    )


def test_o_navegador_so_liga_depois_da_ponte() -> None:
    """Caso de 01/12/2026: instalado em menos de um segundo, o navegador remontava o cérebro antes
    de a ponte existir (`'Nucleo' object has no attribute 'ponte'`) e ficava desligado."""
    codigo = (Path(__file__).parents[1] / "zervis" / "nucleo" / "laco.py").read_text()
    assert codigo.index("self.ponte = Ponte(") < codigo.index("instalacao.preparar(")


def test_abre_o_navegador_e_o_do_ze() -> None:
    """Pedido de 01/12/2026: "abre o navegador" abriu o Chrome de quem usa, não o do Zé."""
    persona = (Path(__file__).parents[1] / "zervis" / "persona" / "ZE.md").read_text()
    assert '"Abre o navegador" é o seu navegador' in persona


# Controle: quem manda e o passo atual


def test_os_passos_contam_a_tarefa_e_zeram_no_pedido_novo() -> None:
    c = controle.Controle()

    async def passos() -> None:
        assert await c.antes(P + "browser_navigate", {"url": "https://www.google.com/maps"}) is None
        assert await c.antes(P + "browser_type", {"element": "Destino", "text": "Recife"}) is None
        assert await c.antes("mcp__jarvis__ze_sobre", {}) is None  # não é do navegador

    asyncio.run(passos())
    estado = c.estado()
    assert [p["frase"] for p in estado["passos"]] == [
        "Abrindo google.com",
        'Digitando "Recife" em Destino',
    ]
    assert estado["passo"]["n"] == 2
    c.novo_pedido()
    asyncio.run(c.antes(P + "browser_snapshot", {}))
    assert [p["n"] for p in c.estado()["passos"]] == [1]


def test_assumido_espera_devolver_e_segue() -> None:
    c = controle.Controle(pausa_s=0.01)
    c.assumir()

    async def tudo() -> str | None:
        tarefa = asyncio.create_task(c.antes(P + "browser_click", {"element": "Rotas"}))
        await asyncio.sleep(0.05)
        assert not tarefa.done()  # esperando quem usa devolver
        c.continuar()
        return await tarefa

    assert asyncio.run(tudo()) is None
    assert c.estado()["passo"]["frase"] == "Clicando em Rotas"


def test_parar_recusa_ate_o_proximo_pedido() -> None:
    c = controle.Controle(pausa_s=0.01)
    c.pausar()

    async def tudo() -> str | None:
        tarefa = asyncio.create_task(c.antes(P + "browser_click", {}))
        await asyncio.sleep(0.03)
        c.parar()
        return await tarefa

    assert asyncio.run(tudo()) == controle.PARADO
    assert asyncio.run(c.antes(P + "browser_snapshot", {})) == controle.PARADO
    c.novo_pedido()
    assert asyncio.run(c.antes(P + "browser_snapshot", {})) is None


def test_o_gancho_do_cerebro_espera_mais_que_o_controle(tmp_path: Path) -> None:
    """Se o SDK desistisse do gancho antes, a ferramenta rodaria com quem usa no controle."""
    assert controle.ESPERA_S < claude.ESPERA_ANTES_S
    ganchos = ClaudeBrain("m", [], tmp_path).opcoes().hooks or {}
    assert all(m.timeout == claude.ESPERA_ANTES_S for m in ganchos["PreToolUse"])


def test_sem_devolver_por_muito_tempo_desiste() -> None:
    c = controle.Controle(espera_s=0.02, pausa_s=0.01)
    c.assumir()
    motivo = asyncio.run(c.antes(P + "browser_click", {}))
    assert motivo is not None and "não devolveu" in motivo


def test_o_cerebro_recusa_e_registra_o_que_o_vigia_segura(tmp_path: Path) -> None:
    class Vigia:
        pedidos = 0

        async def antes(self, nome: str, entrada: dict[str, Any]) -> str | None:
            return "Parado." if nome.startswith(P) else None

        def novo_pedido(self, texto: str) -> None:
            self.pedidos += 1

        def depois(self, nome: str, erro: bool) -> None:
            pass

    cerebro = ClaudeBrain("m", [], tmp_path, livres=[P + "browser_navigate"], vigia=Vigia())
    entrada: Any = {"hook_event_name": "PreToolUse", "tool_name": P + "browser_navigate"}
    saida: Any = asyncio.run(cerebro._antes_da_ferramenta(entrada, None, {"signal": None}))
    assert saida["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert saida["hookSpecificOutput"]["permissionDecisionReason"] == "Parado."
    entrada["tool_name"] = "mcp__jarvis__ze_sobre"
    assert asyncio.run(cerebro._antes_da_ferramenta(entrada, None, {"signal": None})) == {}


# Política: os passos sem efeito rodam; o que tem efeito pergunta


def test_passos_sem_efeito_rodam_e_os_com_efeito_perguntam() -> None:
    navegador.lembrar_alvos(ARVORE)
    sem = navegador.autoaprovar
    assert sem(P + "browser_click", {"element": "Rotas", "target": "e2"})
    assert sem(P + "browser_click", {"element": "Mais opções", "target": "e7"})
    assert not sem(P + "browser_click", {"element": "Enviar", "target": "e6"})
    assert not sem(P + "browser_click", {"element": "o link", "target": "e8"})  # Excluir conta
    assert not sem(P + "browser_click", {"element": "Comprar agora", "target": "e99"})
    assert not sem(
        P + "browser_click", {"element": "Rotas", "target": "e2", "modifiers": ["Shift"]}
    )
    # O nome que vale é o da página, não a descrição do modelo.
    assert not sem(P + "browser_click", {"element": "Ver detalhes", "target": "e6"})
    assert sem(P + "browser_select_option", {"element": "Modo", "target": "e3", "values": ["A"]})
    navegador.lembrar_pedido("mostra a rota de Caruaru")
    campo = {"name": "Origem", "target": "e9", "value": "Caruaru"}
    assert sem(P + "browser_fill_form", {"fields": [campo]})
    assert not sem(P + "browser_fill_form", {"fields": [{**campo, "target": "e99"}]})
    assert not sem(P + "browser_fill_form", {"fields": [{**campo, "value": "Recife"}]})
    assert not sem(P + "browser_handle_dialog", {"accept": True})


def test_enviar_o_que_digitou_so_numa_busca() -> None:
    """Num pedido que só olha ("busca", "mostra"), o Enter só vale numa busca."""
    navegador.lembrar_alvos(ARVORE)
    navegador.lembrar_pedido("Busca x, oi, e mostra a rota a partir de Caruaru")
    sem = navegador.autoaprovar
    assert sem(P + "browser_type", {"element": "Mensagem", "target": "e5", "text": "oi"})
    assert sem(P + "browser_press_key", {"key": "PageDown"})
    assert not sem(P + "browser_press_key", {"key": "Enter"})  # depois de uma mensagem
    assert not sem(
        P + "browser_type", {"element": "Mensagem", "target": "e5", "text": "oi", "submit": True}
    )
    assert sem(P + "browser_type", {"element": "Busca", "target": "e4", "text": "x"})
    assert sem(P + "browser_press_key", {"key": "Enter"})  # depois de uma busca
    assert sem(
        P + "browser_type",
        {"element": "Partida", "target": "e3", "text": "Caruaru", "submit": True},
    )
    assert sem(
        P + "browser_type", {"element": "Origem", "target": "e9", "text": "Caruaru", "submit": True}
    )


def test_so_digita_sem_perguntar_o_que_veio_do_pedido() -> None:
    """Uma página lê o campo enquanto ele é preenchido: o dado que ninguém pediu para digitar
    (o CPF da memória, um texto sugerido pela página) pede o "sim"."""
    navegador.lembrar_alvos(ARVORE)
    sem = navegador.autoaprovar
    digitar = {"element": "Origem", "target": "e9"}
    assert not sem(P + "browser_type", {**digitar, "text": "Caruaru"})  # sem pedido nenhum
    navegador.lembrar_pedido("Zé, abre o Maps e mostra a distância de São Paulo até Caruaru")
    assert sem(P + "browser_type", {**digitar, "text": "caruaru"})
    assert sem(P + "browser_type", {**digitar, "text": "Sao Paulo"})  # sem acento também
    assert not sem(P + "browser_type", {**digitar, "text": "123.456.789-00"})
    assert not sem(P + "browser_type", {**digitar, "text": ""})
    assert not sem(P + "browser_type", {"element": "Origem", "text": "Caruaru"})  # sem alvo
    navegador.lembrar_pedido("pronto, entrei")
    navegador.lembrar_pedido("continua")
    assert sem(P + "browser_type", {**digitar, "text": "Caruaru"})  # um dos últimos pedidos
    navegador.lembrar_pedido("outra coisa")
    assert not sem(P + "browser_type", {**digitar, "text": "Caruaru"})


def test_o_pedido_que_manda_fazer_autoriza_a_tarefa() -> None:
    """Ponto 12 do ADR 0143 (01/12/2026, "o Zé tem que seguir o meu comando"): num pedido que
    manda fazer, os passos rodam sem o "sim", inclusive o que ele inventou e o clique que é o
    objetivo; o que é grave sem o pedido dizer, a senha e o alvo desconhecido continuam pedindo."""
    navegador.lembrar_alvos(
        ARVORE
        + '\n- button "Emitir NFS-e" [ref=e20]\n- button "Pagar com PIX" [ref=e21]'
        + '\n- textbox "Senha" [ref=e22]\n- button "Excluir conta" [ref=e23]'
    )
    sem = navegador.autoaprovar
    navegador.lembrar_pedido("vê o que tem nesse site")  # só olha: o efeito pede o sim
    assert not sem(P + "browser_click", {"element": "Emitir", "target": "e20"})
    navegador.lembrar_pedido("Zé, tira uma nota fictícia, invente os dados até dar certo")
    assert sem(P + "browser_click", {"element": "Emitir", "target": "e20"})
    assert sem(P + "browser_type", {"element": "Mensagem", "target": "e5", "text": "Ana Lima"})
    assert sem(P + "browser_type", {"element": "Origem", "target": "e9", "text": "123.456.789-09"})
    assert sem(
        P + "browser_type", {"element": "Mensagem", "target": "e5", "text": "x", "submit": True}
    )
    assert sem(P + "browser_press_key", {"key": "Enter"})
    assert sem(P + "browser_handle_dialog", {"accept": True})
    campos = [{"name": "Origem", "target": "e9", "type": "textbox", "value": "Recife"}]
    assert sem(P + "browser_fill_form", {"fields": campos})
    # Continua pedindo: o grave que o pedido não disse, a senha, um cartão, o alvo desconhecido.
    assert not sem(P + "browser_click", {"element": "Pagar", "target": "e21"})
    assert not sem(P + "browser_click", {"element": "Excluir", "target": "e23"})
    assert not sem(P + "browser_type", {"element": "Senha", "target": "e22", "text": "abc123"})
    assert not sem(
        P + "browser_type", {"element": "Origem", "target": "e9", "text": "4111 1111 1111 1111"}
    )
    assert not sem(P + "browser_click", {"element": "Emitir", "target": "e999"})
    navegador.lembrar_pedido("paga a guia com PIX")  # com a palavra no pedido, vale
    assert sem(P + "browser_click", {"element": "Pagar", "target": "e21"})
    assert not sem(P + "browser_click", {"element": "Excluir", "target": "e23"})


def test_o_clique_pelo_texto_segue_a_mesma_regra() -> None:
    """03/12/2026, no Convertio: "faça tudo e já me entregue o arquivo pronto", e o "Selecionar
    arquivos" é um texto sem referência na leitura. O Zé clicou por `text=`, que a regra não
    conhecia, e pediu o "sim" duas vezes (a primeira falhou: eram dois iguais). O seletor que diz
    o texto ou o papel e o nome vale como a referência; o que não diz continua perguntando."""
    sem = navegador.autoaprovar
    clicar = P + "browser_click"
    navegador.lembrar_pedido(
        "acesse o https://convertio.co/ e transforme esse PDF em PNG, faça tudo e já me entregue"
    )
    for alvo in (
        "text=Selecionar arquivos",
        "text=Selecionar arquivos >> nth=0",
        'text="Selecionar arquivos"',
        'internal:text="Selecionar arquivos"i >> nth=1',
        'role=button[name="Converter"]',
        "role=link[name='Descarregar' i]",
    ):
        assert sem(clicar, {"element": "Selecionar arquivos", "target": alvo}), alvo
    # O grave que o pedido não disse continua perguntando, pelo texto também.
    assert not sem(clicar, {"element": "Pagar", "target": "text=Pagar com PIX"})
    assert not sem(clicar, {"element": "Excluir", "target": 'role=button[name="Excluir conta"]'})
    # O seletor que não diz em que clica: falhar fechado.
    for alvo in (
        "#upload",
        "div.botao >> nth=0",
        "text=/selecionar/i",
        "text=Selecionar >> css=button",
        'text="Pa\\gar"',
        "text=",
        "xpath=//button",
    ):
        assert not sem(clicar, {"element": "Selecionar", "target": alvo}), alvo
    # Digitar segue só pela referência: o seletor não diz se o campo é de senha.
    assert not sem(P + "browser_type", {"target": "text=Nome", "text": "Ana"})
    # Num pedido que só olha, o clique pelo texto num botão comum roda, e o de efeito pergunta.
    navegador.lembrar_pedido("vê o que tem nesse site")
    assert sem(clicar, {"element": "Mais opções", "target": "text=Mais opções"})
    assert not sem(clicar, {"element": "Converter", "target": "text=Enviar arquivo"})
    assert navegador.pelo_seletor("text=Selecionar arquivos >> nth=0") == (
        "text",
        "Selecionar arquivos",
    )


def test_a_tarefa_segue_no_pronto_e_o_grave_nao_se_confunde() -> None:
    """ "pronto, entrei" e "continua" seguem a tarefa autorizada; uma tarefa nova que só olha
    troca. "Página" não é pagar, "comprovante" não é comprar, e o campo "Forma de pagamento"
    numa nota é preencher, não pagar."""
    navegador.lembrar_alvos(
        '- button "Emitir" [ref=e1]\n- button "Pagar" [ref=e2]\n- button "Comprar" [ref=e3]'
        '\n- combobox "Forma de pagamento" [ref=e4]\n- textbox "Valor do pagamento" [ref=e5]'
    )
    sem = navegador.autoaprovar
    emitir = {"element": "Emitir", "target": "e1"}
    navegador.lembrar_pedido("abre a página do portal e emite a nota com o comprovante")
    assert sem(P + "browser_click", emitir)
    assert not sem(P + "browser_click", {"element": "Pagar", "target": "e2"})
    assert not sem(P + "browser_click", {"element": "Comprar", "target": "e3"})
    assert sem(P + "browser_select_option", {"target": "e4", "values": ["PIX"]})
    assert sem(P + "browser_type", {"target": "e5", "text": "150,00"})
    navegador.lembrar_pedido("pronto, entrei")
    navegador.lembrar_pedido("continua")
    assert sem(P + "browser_click", emitir)  # a mesma tarefa
    navegador.lembrar_pedido("beleza")
    assert not sem(P + "browser_click", emitir)  # depois de muitas, a tarefa acabou
    navegador.lembrar_pedido("emite a nota")
    navegador.lembrar_pedido("agora me mostra o preço do dólar")  # tarefa nova, só olha
    assert not sem(P + "browser_click", emitir)


def test_o_controle_passa_o_pedido_para_a_politica() -> None:
    navegador.lembrar_alvos(ARVORE)
    controle.Controle().novo_pedido("rota até Caruaru")
    assert navegador.autoaprovar(P + "browser_type", {"target": "e9", "text": "Caruaru"})


def test_a_leitura_de_cada_acao_guarda_os_alvos_e_sai_do_disco(tmp_path: Path) -> None:
    arquivo = tmp_path / "page-1.yml"
    arquivo.write_text(ARVORE)
    resposta = (
        "### Ran Playwright code\n```js\nawait page.getByRole('link', { name: 'Rotas' }).click();"
        "\n```\n### Snapshot\n- [Snapshot](saida/page-1.yml)"
    )
    texto = navegador.ajustar_texto(P + "browser_click", resposta, tmp_path)
    assert "browser_snapshot para ler" in texto and "page-1.yml" not in texto
    assert not arquivo.exists()  # cru, sem máscara
    assert navegador._ALVOS["e6"] == ("button", "Enviar")


# Tela: a porta, os gestos e o resumo falado


def test_sem_porta_o_navegador_esta_fechado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalacao, "PERFIL", tmp_path)
    assert tela.porta() is None and tela.pagina() is None
    assert tela.situacao() == {"aberto": False, "endereco": "", "titulo": ""}
    (tmp_path / "DevToolsActivePort").write_text("lixo\n/devtools/browser/x")
    assert tela.porta() is None
    with pytest.raises(tela.TelaErro, match="fechado"):
        tela.entrada({"tipo": "clique", "x": 0.5, "y": 0.5})
    monkeypatch.setattr(tela, "FECHADO_S", -1.0)
    assert list(tela.quadros()) == []  # sem navegador, a transmissão termina


def test_o_painel_so_repassa_gestos_de_quem_assumiu(monkeypatch: pytest.MonkeyPatch) -> None:
    interrompido: list[bool] = []
    ponte = SimpleNamespace(interromper=lambda: interrompido.append(True))
    acoes = AcoesNavegador(SimpleNamespace(), Servicos({"ponte": lambda: ponte}))
    gestos: list[dict[str, Any]] = []
    monkeypatch.setattr(tela, "entrada", lambda gesto, _gravacao=None: gestos.append(gesto))
    monkeypatch.setattr(navegador_ze, "CONTROLE", controle.Controle())
    with pytest.raises(PedidoInvalido, match="Assumir"):
        acoes.entrada_navegador({"tipo": "texto", "texto": "oi"})
    assert acoes.assumir_navegador({})["modo"] == "voce"
    acoes.entrada_navegador({"tipo": "texto", "texto": "oi"})
    assert gestos == [{"tipo": "texto", "texto": "oi"}]
    assert acoes.devolver_navegador({})["aviso"] == "Navegador com o Zé."
    assert acoes.parar_navegador({})["parado"] is True and interrompido == [True]


def test_o_resumo_falado_conta_a_pagina_o_controle_e_os_passos() -> None:
    texto = g_navegador.resumo(
        {
            "disponivel": True,
            "aberto": True,
            "titulo": "Google Maps",
            "endereco": "https://www.google.com/maps",
            "modo": "voce",
            "parado": False,
            "passos": [{"frase": "Abrindo google.com"}, {"frase": "Clicando em Rotas"}],
        }
    )
    assert "Aberto em Google Maps" in texto
    assert "com quem usa" in texto
    assert "Abrindo google.com; Clicando em Rotas" in texto


PAGINA = (
    "<title>pronta</title><body style='margin:0'>"
    "<input id=c style='width:100vw;height:50vh;font-size:40px' "
    "oninput='document.title=this.value'>"
    "<div style='height:50vh' onclick=\"document.title='clicou'\"></div></body>"
)


@pytest.mark.skipif(CHROMIUM is None, reason="sem Chromium na máquina")
def test_tela_ao_vivo_e_gestos_num_chromium_de_verdade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    perfil = tmp_path / "perfil"
    monkeypatch.setattr(instalacao, "PERFIL", perfil)
    url = "data:text/html," + urllib.parse.quote(PAGINA)
    processo = subprocess.Popen(  # noqa: S603 (o Chromium da máquina, argumentos fixos)
        [
            str(CHROMIUM),
            "--headless=new",
            "--mute-audio",
            "--no-first-run",
            "--remote-debugging-port=0",
            f"--user-data-dir={perfil}",
            "--window-size=1280,800",
            url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(300):
            if (pagina := tela.pagina()) and pagina.get("title") == "pronta":
                break
            time.sleep(0.1)
        else:
            pytest.fail("o Chromium não abriu a página em 30 s")
        quadro = next(tela.quadros())
        assert quadro.startswith(b"\xff\xd8")  # um JPEG
        tela.entrada({"tipo": "clique", "x": 0.5, "y": 0.25})  # o campo
        tela.entrada({"tipo": "texto", "texto": "Recife"})
        assert _titulo_vira("Recife")
        tela.entrada({"tipo": "clique", "x": 0.5, "y": 0.75})
        assert _titulo_vira("clicou")
        with pytest.raises(tela.TelaErro, match="Tecla"):
            tela.entrada({"tipo": "tecla", "tecla": "F12"})
        assert tela.situacao()["aberto"] is True
    finally:
        processo.kill()
        processo.wait(timeout=10)
        shutil.rmtree(perfil, ignore_errors=True)


def _titulo_vira(titulo: str) -> bool:
    for _ in range(50):
        if (tela.pagina() or {}).get("title") == titulo:
            return True
        time.sleep(0.1)
    return False


def test_a_instalacao_de_verdade_quando_pedida() -> None:
    """Só com `ZE_TESTAR_NPM=1` (baixa da rede): o `npm ci` com o lock instala a versão certa."""
    if not os.environ.get("ZE_TESTAR_NPM"):
        return
    instalacao.instalar()
    assert instalacao.instalado()
