"""Aprender com o resultado (ADR 0147): toda tarefa que o Zé faz no navegador guarda o caminho,
inclusive o clique pelo texto, o envio do anexo do pedido e a espera; embaixo da resposta,
"Funcionou?". O Sim numa tarefa nova salva o roteiro sozinho; num roteiro, conta no placar e
salva a correção; Em parte guarda o que faltou; Não não salva nada, e dois seguidos pausam o
roteiro. Nada aqui é de um site: o Convertio é só o caso medido em 03/12/2026."""

import asyncio
import json
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import atividade
from zervis import navegador as navegador_ze
from zervis.automacoes.agenda import FUSO
from zervis.cerebro import navegador
from zervis.cerebro.consumo import gasto
from zervis.cerebro.ferramentas import navegador as g_navegador
from zervis.habilidades.skills import Skills
from zervis.memoria import anexos
from zervis.memoria.conversas import Turno
from zervis.navegador import aprender, arquivos, controle, executor, roteiros
from zervis.navegador.gravacao import frase
from zervis.portal.acoes.inicio import AcoesInicio
from zervis.portal.acoes.navegador import AcoesNavegador
from zervis.portal.acoes.pagina import Servicos
from zervis.portal.servidor import PedidoInvalido

P = navegador.PREFIXO
ANEXO = "20261203-093048-a5cb60-automacao-e-ia.png"
PEDIDO = f"Acesse o convertio, transforme esse documento em PDF e me envie [anexos: {ANEXO}]"
ARVORE = """- generic [ref=e1]:
  - button "Converter" [ref=e5]
  - link "Descarregar" [ref=e8]"""
# O que o modelo propõe para a tarefa: os formatos no endereço viram valores.
PROPOSTA = {
    "titulo": "Converter arquivo no Convertio",
    "quando": "Quando eu pedir para converter um arquivo no Convertio.",
    "valores": [
        {"chave": "origem", "rotulo": "Formato de origem", "exemplo": "png"},
        {"chave": "destino", "rotulo": "Formato de destino", "exemplo": "pdf"},
    ],
    "trocas": [{"passo": 1, "campo": "url", "de": "png-pdf", "para": "{origem}-{destino}"}],
    "pronto": "O arquivo convertido chega ao chat.",
}


@pytest.fixture
def skills(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Skills:
    monkeypatch.setattr(roteiros, "PROPOSTAS", tmp_path / "propostas")
    monkeypatch.setattr(roteiros, "TAREFAS", tmp_path / "tarefas")
    monkeypatch.setattr(navegador, "ENVIOS", tmp_path / "envios")
    monkeypatch.setattr(arquivos, "ENVIOS", tmp_path / "envios")
    pastas = Skills(tmp_path / "skills")
    monkeypatch.setattr(navegador_ze, "SKILLS", pastas)
    navegador.lembrar_alvos(ARVORE)
    navegador.esquecer_pedidos()
    return pastas


def _perguntar(prompts: list[str], resposta: dict[str, Any] = PROPOSTA) -> Any:
    def perguntar(prompt: str) -> tuple[str, int]:
        prompts.append(prompt)
        return json.dumps(resposta), 3100

    return perguntar


def _copia(tmp_path: Path) -> Path:
    """A cópia do anexo que o `navegador_anexar` prepara (a pasta de onde o navegador envia)."""
    copia = navegador.ENVIOS / "ab12cd34" / "automacao-e-ia.png"
    copia.parent.mkdir(parents=True, exist_ok=True)
    copia.write_bytes(b"\x89PNG")
    arquivos._COPIAS[str(copia)] = ANEXO
    return copia


def _tarefa_no_convertio(c: controle.Controle, copia: Path) -> None:
    """O caminho de 03/12/2026: o clique pelo texto que falhou (dois iguais), o que deu certo, o
    envio, o Converter, a espera e o Descarregar."""
    passos: list[tuple[str, dict[str, Any], bool]] = [
        ("browser_navigate", {"url": "https://convertio.co/pt/png-pdf/"}, False),
        ("browser_find", {"regex": "/escolher|arquivo/i"}, False),  # ler não vira passo
        ("browser_click", {"element": "Selecionar", "target": "text=Selecionar arquivos"}, True),
        (
            "browser_click",
            {"element": "Selecionar", "target": "text=Selecionar arquivos >> nth=0"},
            False,
        ),
        ("browser_file_upload", {"paths": [str(copia)]}, False),
        ("browser_click", {"element": "Converter", "target": "e5"}, False),
        ("browser_wait_for", {"text": "Conversão concluída"}, False),
        ("browser_wait_for", {"time": 2}, False),  # esperar um tempo não vira passo
        ("browser_click", {"element": "Descarregar", "target": "e8"}, False),
    ]
    for nome, entrada, erro in passos:
        assert asyncio.run(c.antes(P + nome, entrada)) is None
        c.depois(P + nome, erro)


def test_clique_pelo_texto_envio_e_espera_viram_passos(skills: Skills, tmp_path: Path) -> None:
    c = controle.Controle()
    c.novo_pedido(PEDIDO)
    _tarefa_no_convertio(c, _copia(tmp_path))
    feitos = c.tarefa_guardavel()
    assert feitos is not None
    assert [frase(p) for p in feitos] == [
        "Abrir convertio.co/pt/png-pdf",
        'Enviar "automacao-e-ia.png"',  # o clique que abriu a escolha entrou no envio
        'Clicar em "Converter"',
        'Esperar "Conversão concluída"',
        'Clicar em "Descarregar"',
    ]
    enviar = feitos[1]
    assert enviar["texto"] == ANEXO  # o anexo, nunca o caminho da cópia
    assert enviar["alvo"] == {"papel": "text", "nome": "Selecionar arquivos", "segredo": False}


def test_o_ze_que_disse_que_nao_deu_nao_guarda(skills: Skills, tmp_path: Path) -> None:
    c = controle.Controle()
    c.novo_pedido(PEDIDO)
    _tarefa_no_convertio(c, _copia(tmp_path))
    c.emocao = "tristeza"  # a resposta começou com [tristeza]
    assert c.tarefa_guardavel() is None
    c.novo_pedido("outro pedido")
    assert c.emocao == ""


def test_um_envio_que_nao_e_anexo_do_pedido_nao_deixa_guardar(skills: Skills) -> None:
    c = controle.Controle()
    c.novo_pedido(PEDIDO)
    asyncio.run(c.antes(P + "browser_navigate", {"url": "https://exemplo.com"}))
    asyncio.run(c.antes(P + "browser_file_upload", {"paths": ["/etc/passwd"]}))
    assert c.tarefa_guardavel() is None


def _tarefa_guardada(tmp_path: Path, tokens: int = 478_019) -> str:
    c = controle.Controle()
    c.novo_pedido(PEDIDO)
    _tarefa_no_convertio(c, _copia(tmp_path))
    feitos = c.tarefa_guardavel()
    assert feitos is not None
    return roteiros.guardar_tarefa(feitos, PEDIDO, tokens=tokens)


def test_sim_salva_o_roteiro_sozinho(
    skills: Skills, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts: list[str] = []
    monkeypatch.setattr(roteiros, "_perguntar", _perguntar(prompts))
    id_ = _tarefa_guardada(tmp_path)
    assert aprender.retorno(id_) == {"tarefa": id_, "estado": "pergunta", "resultado": ""}
    acoes = AcoesNavegador(SimpleNamespace(), Servicos({}))
    cartao = acoes.retorno_navegador({"tarefa": id_, "resultado": "sim"})["retorno"]
    assert cartao["estado"] == "salvo"
    assert cartao["detalhe"] == "Converter arquivo no Convertio · 5 passos"
    assert "automacao" not in prompts[0]  # o anexo não vai ao modelo, nem pelo pedido
    nome = cartao["nome"]
    roteiro = roteiros.ler(skills, nome)
    assert roteiro is not None
    assert roteiro["origem"] == "aprendido" and roteiro["tokens_primeira"] == 478_019
    assert roteiro["passos"][0]["url"] == "https://convertio.co/pt/{origem}-{destino}/"
    assert roteiro["passos"][1]["texto"] == "{arquivo}"
    assert {"chave": "arquivo", "rotulo": "Arquivo", "exemplo": "automacao-e-ia.png"} in roteiro[
        "valores"
    ]
    assert "roteiro: sim" in skills.atual(nome)
    with pytest.raises(PedidoInvalido, match="já foi respondida"):
        acoes.retorno_navegador({"tarefa": id_, "resultado": "nao"})
    (item,) = roteiros.listar(skills)
    assert (item["origem"], item["tokens_primeira"], item["respostas"]) == ("aprendido", 478_019, 0)


def test_em_parte_pede_o_que_faltou_e_guarda_a_observacao(
    skills: Skills, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(roteiros, "_perguntar", _perguntar([]))
    id_ = _tarefa_guardada(tmp_path)
    campo = aprender.responder(skills, id_, "parte")
    assert (campo["estado"], campo["resultado"]) == ("campo", "parte")
    assert roteiros.listar(skills) == []  # nada salvo antes de dizer o que faltou
    obs = "o arquivo devia sair com o nome do cliente"
    cartao = aprender.responder(skills, id_, "parte", obs)
    assert cartao["estado"] == "anotado"
    assert cartao["detalhe"] == "Na próxima vez, o Zé faz com essa correção."
    (item,) = roteiros.listar(skills)
    assert item["observacoes"] == [obs]
    assert "## Observações" in skills.atual(item["nome"]) and obs in skills.atual(item["nome"])


def test_nao_nao_salva_nada_e_vira_correcao_na_atividade(
    skills: Skills, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registro = atividade.Atividade(tmp_path / "atividade.db")
    monkeypatch.setattr(atividade, "PADRAO", registro)
    id_ = _tarefa_guardada(tmp_path)
    assert navegador_ze.responder(id_, "nao")["estado"] == "campo"
    cartao = navegador_ze.responder(id_, "nao", "converteu para o formato errado")
    assert (cartao["estado"], cartao["detalhe"]) == ("anotado", "Nada foi salvo.")
    assert roteiros.listar(skills) == []
    (correcao,) = registro.listar(tipos=("correcao",))
    assert correcao["titulo"] == "Navegador: converteu para o formato errado"
    # Pular também fecha a pergunta, sem salvar.
    outra = _tarefa_guardada(tmp_path)
    assert aprender.responder(skills, outra, "parte", pular=True)["estado"] == "anotado"
    assert roteiros.listar(skills) == []


def _roteiro_aprendido(skills: Skills, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(roteiros, "_perguntar", _perguntar([]))
    return str(aprender.responder(skills, _tarefa_guardada(tmp_path), "sim")["nome"])


def test_o_roteiro_pergunta_ate_tres_sins_e_pausa_com_dois_nao(
    skills: Skills, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nome = _roteiro_aprendido(skills, tmp_path, monkeypatch)

    def usar(resultado: str, obs: str | None = None) -> dict[str, Any]:
        id_ = roteiros.guardar_tarefa([], "converte esse", roteiro=nome)
        if resultado != "sim":
            return aprender.responder(skills, id_, resultado, obs, pular=obs is None)
        return aprender.responder(skills, id_, resultado)

    for vez in range(1, 4):
        assert aprender.pergunta_do_roteiro(skills, nome)
        cartao = usar("sim")
        assert cartao["detalhe"] == f"Converter arquivo no Convertio · funcionou {vez} de {vez}"
    assert not aprender.pergunta_do_roteiro(skills, nome)  # três seguidos: roda sem perguntar
    assert usar("nao", "baixou o arquivo errado")["estado"] == "anotado"
    pausou = usar("nao")
    assert pausou["estado"] == "pausado"
    assert pausou["detalhe"] == "Converter arquivo no Convertio · falhou 2 vezes seguidas"
    assert roteiros.ler(skills, nome) is None  # desligado: o modelo volta a fazer a tarefa
    (item,) = roteiros.listar(skills)
    assert (item["ligada"], item["pausado"], item["funcionou"], item["respostas"]) == (
        False,
        True,
        3,
        5,
    )
    assert item["observacoes"] == ["baixou o arquivo errado"]
    # Quem usa liga de novo: as falhas recomeçam, e um Não não pausa outra vez.
    skills.ligar(nome, True)
    assert usar("nao")["estado"] == "anotado"
    assert roteiros.ler(skills, nome) is not None


def test_sim_num_roteiro_corrigido_salva_a_correcao(
    skills: Skills, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nome = _roteiro_aprendido(skills, tmp_path, monkeypatch)
    converter = {"papel": "button", "nome": "Converter agora", "segredo": False}
    do_modelo: list[dict[str, Any]] = [
        {"acao": "clicar", "alvo": converter},
        {"acao": "esperar", "texto": "Conversão concluída"},
        {"acao": "clicar", "alvo": {"papel": "link", "nome": "Descarregar", "segredo": False}},
    ]
    valores = {"origem": "pdf", "destino": "png", "arquivo": "comprovante.pdf"}
    correcao = roteiros.propor_correcao(skills, nome, 3, valores, do_modelo)
    assert correcao
    id_ = roteiros.guardar_tarefa([], "converte", roteiro=nome, correcao=correcao)
    cartao = aprender.responder(skills, id_, "sim")
    assert (cartao["estado"], cartao["detalhe"]) == (
        "atualizado",
        "Converter arquivo no Convertio · 1 passo mudou",
    )
    roteiro = roteiros.ler(skills, nome)
    assert roteiro is not None and roteiro["passos"][2]["alvo"] == converter
    assert roteiro["placar"]["sim"] == 1  # a correção manteve o placar


def test_a_mesma_tarefa_no_mesmo_site_atualiza_o_roteiro(
    skills: Skills, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nome = _roteiro_aprendido(skills, tmp_path, monkeypatch)
    cartao = aprender.responder(skills, _tarefa_guardada(tmp_path), "sim")
    assert (cartao["estado"], cartao["nome"]) == ("atualizado", nome)
    assert [r["nome"] for r in roteiros.listar(skills)] == [nome]


def test_o_chat_mostra_o_funcionou_no_estado_de_agora(
    skills: Skills, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    id_ = _tarefa_guardada(tmp_path)
    em = datetime(2026, 12, 3, 9, 31, tzinfo=FUSO)
    nav = {"passos": ["Abrindo convertio.co"], "total": 11, "tarefa": id_}
    turno = Turno(em, PEDIDO, "Converti a imagem em PDF.", {"navegador": nav}, "")
    conversas = SimpleNamespace(do_dia=lambda _dia: [turno])
    linha = SimpleNamespace(entre=lambda *_a: [])
    inicio = AcoesInicio(
        SimpleNamespace(),
        Servicos({"conversas": lambda: conversas, "linha": lambda: linha}),
    )

    def resposta() -> dict[str, Any]:
        return next(i for i in inicio._do_dia(date(2026, 12, 3)) if i["tipo"] == "ze")

    assert resposta()["retorno"]["estado"] == "pergunta"
    aprender.responder(skills, id_, "nao")
    assert resposta()["retorno"] == {"tarefa": id_, "estado": "campo", "resultado": "nao"}


def test_o_fim_do_pedido_guarda_a_tarefa_com_a_pergunta(
    skills: Skills, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from zervis.nucleo.servicos.memoria import ServicoMemoria

    monkeypatch.setattr(atividade, "PADRAO", atividade.Atividade(tmp_path / "atividade.db"))
    c = controle.Controle()
    monkeypatch.setattr(navegador_ze, "CONTROLE", c)
    c.novo_pedido(PEDIDO)
    _tarefa_no_convertio(c, _copia(tmp_path))
    registrados: list[Any] = []

    def registrar(*args: Any) -> None:
        registrados.append(args)
        raise OSError("só o que ia para a conversa importa aqui")

    n = SimpleNamespace(
        voz=SimpleNamespace(muda=False),
        _gasto_do_turno={"partes": [gasto({"cache_read_input_tokens": 465_314}, "completo")]},
        conversas=SimpleNamespace(registrar=registrar),
        _pedido_quando=0.0,
        skills=skills,
    )
    ServicoMemoria(n)._registrar_turno({"pessoa": PEDIDO, "jarvis": "Converti."})
    tarefa = registrados[0][3]["navegador"]["tarefa"]
    assert c.ultima_tarefa == tarefa
    guardada = roteiros.ler_tarefa(tarefa)
    assert guardada["pergunta"] and guardada["tokens"] == 465_314
    # Um pedido feito por um roteiro que já acertou três vezes seguidas não pergunta.
    nome = _roteiro_aprendido(skills, tmp_path, monkeypatch)
    roteiro = roteiros.ler(skills, nome)
    assert roteiro is not None
    roteiro["placar"] = {"sim": 3, "seguidos": 3}
    (skills.pasta / nome / roteiros.ARQUIVO).write_text(json.dumps(roteiro))
    c.novo_pedido("converte esse")
    c.passo('Clicando em "Converter"', 1)
    c.roteiro_do_pedido = nome
    registrados.clear()
    ServicoMemoria(n)._registrar_turno({"pessoa": "converte esse", "jarvis": "Pronto."})
    assert "tarefa" not in registrados[0][3]["navegador"]


def test_o_roteiro_usar_manda_so_o_anexo_do_pedido(skills: Skills, tmp_path: Path) -> None:
    roteiro = {"passos": [{"acao": "enviar", "texto": "{arquivo}"}]}
    navegador.lembrar_pedido(PEDIDO)
    original = tmp_path / "anexos" / ANEXO
    original.parent.mkdir()
    original.write_bytes(b"\x89PNG")
    origem = SimpleNamespace(caminho=lambda nome: original if nome == ANEXO else None)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(anexos, "PADRAO", origem)
        valores = g_navegador._com_anexos(roteiro, {"arquivo": "automacao-e-ia.png"})
        copia = Path(valores["arquivo"])
        assert copia.name == "automacao-e-ia.png" and navegador.do_envio(copia)
        with pytest.raises(ValueError, match="anexo deste pedido"):
            g_navegador._com_anexos(roteiro, {"arquivo": "outro.pdf"})
        navegador.lembrar_pedido("vê o que tem nesse site")  # só olhar: nada vai a um site
        with pytest.raises(ValueError, match="não manda enviar"):
            g_navegador._com_anexos(roteiro, {"arquivo": ANEXO})
    # O executor só manda a cópia preparada: nunca um caminho escrito no roteiro.
    with pytest.raises(executor.ExecutorErro, match="não é um anexo"):
        executor.repetir(
            {"passos": [{"acao": "enviar", "texto": "/etc/passwd"}]}, {}, controle.Controle()
        )


def test_enviar_arquivo_e_efeito_na_regra_de_aprovacao() -> None:
    assert not navegador.roteiro_sem_efeito([{"acao": "enviar", "texto": "{arquivo}"}])
    assert navegador.roteiro_sem_efeito([{"acao": "esperar", "texto": "Pronto"}])


def test_a_voz_responde_o_funcionou(
    skills: Skills, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(roteiros, "_perguntar", _perguntar([]))
    c = controle.Controle()
    monkeypatch.setattr(navegador_ze, "CONTROLE", c)
    resultado = next(f for f in g_navegador.ferramentas(skills) if f.name == "navegador_resultado")

    async def dizer(args: dict[str, Any]) -> Any:
        return await resultado.handler(args)

    assert "Não há tarefa" in asyncio.run(dizer({"resultado": "sim"}))["content"][0]["text"]
    c.ultima_tarefa = _tarefa_guardada(tmp_path)
    texto = asyncio.run(dizer({"resultado": "funcionou", "observacao": ""}))["content"][0]["text"]
    assert texto.startswith("Roteiro salvo: Converter arquivo no Convertio · 5 passos")


def test_a_ferramenta_que_falhou_no_cerebro_nao_vira_passo(skills: Skills, tmp_path: Path) -> None:
    """No Claude, a ferramenta com erro dispara o PostToolUseFailure (o PostToolUse não vem): o
    vigia fica sabendo, e o clique em dois elementos iguais sai da tarefa."""
    from zervis.cerebro.claude import ClaudeBrain

    c = controle.Controle()
    c.novo_pedido(PEDIDO)
    cerebro = ClaudeBrain("m", [], tmp_path, vigia=c)
    ganchos = cerebro.opcoes().hooks or {}
    assert ganchos["PostToolUseFailure"]
    asyncio.run(c.antes(P + "browser_navigate", {"url": "https://convertio.co/pt/png-pdf/"}))
    clique = {"element": "Selecionar", "target": "text=Selecionar arquivos"}
    asyncio.run(c.antes(P + "browser_click", clique))
    falhou: Any = {
        "hook_event_name": "PostToolUseFailure",
        "tool_name": P + "browser_click",
        "error": "strict mode violation",
    }
    assert asyncio.run(cerebro._ferramenta_falhou(falhou, None, {"signal": None})) == {}
    asyncio.run(c.antes(P + "browser_click", {"element": "Converter", "target": "e5"}))
    feitos = c.tarefa_guardavel()
    assert feitos is not None
    assert [frase(p) for p in feitos] == ["Abrir convertio.co/pt/png-pdf", 'Clicar em "Converter"']


def test_entre_dois_elementos_iguais_o_roteiro_guarda_qual(skills: Skills) -> None:
    """O Convertio tem dois "Converter" (o do menu e o da conversão): a posição na leitura
    inteira da página vai no passo, e o executor clica no mesmo."""
    navegador.lembrar_alvos(
        """- banner:
  - button "Converter" [expanded] [ref=e43]
- main:
  - button "Converter" [ref=e605]""",
        inteira=True,
    )
    assert (navegador.posicao("e43"), navegador.posicao("e605")) == (0, 1)
    assert navegador.posicao("text=Selecionar arquivos >> nth=1") == 1
    c = controle.Controle()
    c.novo_pedido(PEDIDO)
    asyncio.run(c.antes(P + "browser_navigate", {"url": "https://convertio.co/pt/png-pdf/"}))
    asyncio.run(c.antes(P + "browser_click", {"element": "Converter", "target": "e605"}))
    feitos = c.tarefa_guardavel()
    assert feitos is not None
    assert feitos[1]["alvo"] == {"papel": "button", "nome": "Converter", "segredo": False, "n": 1}
