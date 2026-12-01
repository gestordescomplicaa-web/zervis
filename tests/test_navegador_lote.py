"""Uma lista: o mesmo roteiro, uma vez por linha (ADR 0145, ponto 7). Vale para qualquer roteiro
e qualquer lista: as colunas viram os valores, e o nome, o botão e os estados vêm do roteiro."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zervis import navegador as navegador_ze
from zervis.cerebro import navegador as politica
from zervis.navegador import controle, executor, lote
from zervis.portal.acoes.navegador import AcoesNavegador
from zervis.portal.acoes.pagina import Servicos
from zervis.portal.servidor import PedidoInvalido

CADASTRO: dict[str, Any] = {
    "nome": "cadastro-de-cliente",
    "titulo": "Cadastro de cliente",
    "valores": [
        {"chave": "nome", "rotulo": "Nome", "exemplo": "Ana"},
        {"chave": "email", "rotulo": "E-mail", "exemplo": "ana@x.com"},
        {"chave": "plano", "rotulo": "Plano", "exemplo": "Mensal"},
    ],
    "passos": [
        {"acao": "abrir", "url": "https://crm.exemplo.com/novo"},
        {"acao": "digitar", "alvo": {"papel": "textbox", "nome": "Nome"}, "texto": "{nome}"},
        {"acao": "digitar", "alvo": {"papel": "textbox", "nome": "E-mail"}, "texto": "{email}"},
        {"acao": "escolher", "alvo": {"papel": "combobox", "nome": "Plano"}, "texto": "{plano}"},
        {"acao": "clicar", "alvo": {"papel": "button", "nome": "Cadastrar cliente"}},
    ],
}
LINHAS = [
    {"nome": "Ana Ribeiro", "email": "ana@x.com", "plano": "Mensal"},
    {"nome": "Pedro Alves", "email": "pedro@x.com", "plano": "Anual"},
    {"nome": "Carla Dias", "email": "carla@", "plano": "Mensal"},
]


class _Sincrono:
    """A linha do lote rodando na hora, no teste."""

    def __init__(self, target: Any, args: tuple[Any, ...] = (), **_: Any) -> None:
        self.target, self.args = target, args

    def start(self) -> None:
        self.target(*self.args)


@pytest.fixture
def pasta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(lote, "LOTES", tmp_path / "lotes")
    monkeypatch.setattr("zervis.navegador.lote.threading.Thread", _Sincrono)
    return tmp_path


def _rodada(
    c: controle.Controle,
    resultados: list[executor.Resultado],
    chat: list[str],
    chamadas: list[tuple[dict[str, Any], int]] | None = None,
    dormir: Any = None,
) -> lote.Rodada:
    fila = list(resultados)

    def repetir(
        roteiro: dict[str, Any], valores: dict[str, Any], _c: Any, a_partir_de: int, **_: Any
    ) -> executor.Resultado:
        if chamadas is not None:
            chamadas.append((valores, a_partir_de))
        return fila.pop(0)

    ritmo = SimpleNamespace(conferir=lambda host, agora: "")
    return lote.Rodada(
        {"cadastro-de-cliente": CADASTRO}.get, c, lambda texto, extra: chat.append(texto),
        repetir=repetir, dormir=dormir or (lambda s: None), sortear=lambda a, b: a, ritmo=ritmo,  # type: ignore[arg-type]
    )  # fmt: skip


def _ok(alerta: str = "") -> executor.Resultado:
    return executor.Resultado(True, 5, feitos=5, url="https://crm.exemplo.com/ok", alerta=alerta)


# --- Montar ---------------------------------------------------------------------------------


def test_a_planilha_do_excel_vira_linhas_pelo_cabecalho() -> None:
    planilha = (
        "Cliente;E-MAIL;Plano contratado\r\nAna Ribeiro;ana@x.com;Mensal\r\n;;\r\n"
        "José Ávila;jose@x.com;Anual\r\n"
    )
    texto = lote.texto_do_arquivo(planilha.encode("cp1252"))  # o CSV do Excel em português
    linhas = lote.linhas_do_csv(
        texto, {"nome": "cliente", "email": "e-mail", "plano": "Plano contratado"}
    )
    assert linhas == [
        {"nome": "Ana Ribeiro", "email": "ana@x.com", "plano": "Mensal"},
        {"nome": "José Ávila", "email": "jose@x.com", "plano": "Anual"},
    ]
    with pytest.raises(lote.LoteErro, match="Telefone"):
        lote.linhas_do_csv(texto, {"nome": "Cliente", "fone": "Telefone"})


def test_o_botao_e_o_nome_vem_do_roteiro(pasta: Path) -> None:
    feito = lote.montar("cadastro-de-cliente", CADASTRO, LINHAS, "clientes")
    assert lote.rotulo_do_botao(feito) == "Cadastrar 3 clientes"  # o passo com efeito
    sem_efeito = {**CADASTRO, "passos": CADASTRO["passos"][:4]}
    assert lote.rotulo_do_botao(lote.montar("x", sem_efeito, LINHAS)) == "Rodar 3 vezes"
    cartao = lote.cartao(feito["id"])
    assert cartao is not None and cartao["estado"] == "proposto" and cartao["total"] == 3
    assert [c["rotulo"] for c in cartao["colunas"]] == ["Nome", "E-mail", "Plano"]
    assert cartao["minutos"] >= 1
    with pytest.raises(lote.LoteErro, match="linha 2"):
        lote.montar("x", CADASTRO, [LINHAS[0], {"nome": "Pedro"}])
    with pytest.raises(lote.LoteErro, match="vazia"):
        lote.montar("x", CADASTRO, [])


# --- Rodar ----------------------------------------------------------------------------------


def test_roda_linha_por_linha_e_o_erro_de_uma_nao_para_as_outras(pasta: Path) -> None:
    c, chat = controle.Controle(), list[str]()
    feito = lote.montar("cadastro-de-cliente", CADASTRO, LINHAS, "clientes")
    pausas: list[float] = []
    vistos: list[Any] = []

    def dormir(s: float) -> None:
        pausas.append(s)
        vistos.append(dict(c.lote or {}))

    rodada = _rodada(c, [_ok(), _ok(), _ok("E-mail inválido")], chat, dormir=dormir)
    rodada.comecar(feito["id"])
    final = lote.cartao(feito["id"])
    assert final is not None and final["estado"] == "concluido"
    assert [x["estado"] for x in final["linhas"]] == ["feita", "feita", "erro"]
    assert final["linhas"][2]["detalhe"] == "E-mail inválido"  # o aviso da própria página
    assert chat == ["Pronto: 2 de 3 feitas. A linha 3 deu erro; veja no cartão."]
    assert pausas == [lote.PAUSA_LINHAS_S[0]] * 2  # entre as linhas, não antes da primeira
    assert vistos[0]["linha"] == 1 and vistos[1]["linha"] == 2 and vistos[0]["itens"] == "clientes"
    assert c.lote is None and rodada.rodando == ""


def test_captcha_espera_quem_usa_e_continua_do_mesmo_passo(pasta: Path) -> None:
    c, chat = controle.Controle(), list[str]()
    feito = lote.montar("cadastro-de-cliente", CADASTRO, LINHAS[:2])
    chamadas: list[tuple[dict[str, Any], int]] = []
    esperando: list[bool] = []

    def dormir(_s: float) -> None:
        esperando.append(bool((c.lote or {}).get("espera")))
        if c.modo == controle.ZE and len(esperando) == 1:
            c.assumir()  # quem usa tocou em Assumir e resolveu o captcha
        elif c.modo == controle.VOCE:
            c.continuar()  # e devolveu

    captcha = executor.Resultado(False, 5, feitos=2, motivo="captcha", n=3)
    rodada = _rodada(c, [captcha, _ok(), _ok()], chat, chamadas, dormir)
    rodada.comecar(feito["id"])
    assert [n for _v, n in chamadas] == [1, 3, 1]  # a linha 1 de novo, do passo 3
    assert (
        chat[0] == "O site pediu um captcha na linha 1. Toque em Assumir, resolva e devolva; "
        "eu continuo de onde parei."
    )
    assert esperando[0] is True  # o player dizia "Precisa de você"
    assert (lote.cartao(feito["id"]) or {})["estado"] == "concluido"


def test_o_site_que_mudou_para_o_lote(pasta: Path) -> None:
    c, chat = controle.Controle(), list[str]()
    feito = lote.montar("cadastro-de-cliente", CADASTRO, LINHAS)
    sumiu = executor.Resultado(False, 5, feitos=3, motivo="nao_achou", n=4)
    _rodada(c, [_ok(), sumiu], chat).comecar(feito["id"])
    final = lote.cartao(feito["id"]) or {}
    assert final["estado"] == "parado"
    assert [x["estado"] for x in final["linhas"]] == ["feita", "erro", "fila"]
    assert "passo 4" in chat[0] and "linha 2" in chat[0]


def test_parar_e_refazer_so_as_linhas_pedidas(pasta: Path) -> None:
    c, chat = controle.Controle(), list[str]()
    feito = lote.montar("cadastro-de-cliente", CADASTRO, LINHAS)
    _rodada(c, [_ok(), _ok(), _ok("Já cadastrado")], chat).comecar(feito["id"])
    chamadas: list[tuple[dict[str, Any], int]] = []
    lote.corrigir(feito["id"], {"3": {"email": "carla@x.com"}})
    _rodada(c, [_ok()], chat, chamadas).comecar(feito["id"], [3])
    assert chamadas == [({"nome": "Carla Dias", "email": "carla@x.com", "plano": "Mensal"}, 1)]
    assert [x["estado"] for x in (lote.cartao(feito["id"]) or {})["linhas"]] == ["feita"] * 3
    c.parar()
    outro = lote.montar("cadastro-de-cliente", CADASTRO, LINHAS)
    _rodada(c, [], chat).comecar(outro["id"])
    assert (lote.cartao(outro["id"]) or {})["estado"] == "parado"
    with pytest.raises(lote.LoteErro, match="não existe"):
        lote.corrigir(outro["id"], {"9": {"email": "x"}})


def test_o_limite_do_site_faz_o_lote_esperar(pasta: Path) -> None:
    c, chat = controle.Controle(), list[str]()
    feito = lote.montar("cadastro-de-cliente", CADASTRO, LINHAS[:1])
    respostas = ["o limite de 30 vezes por hora em crm.exemplo.com", ""]
    rodada = _rodada(c, [_ok()], chat)
    rodada.ritmo = SimpleNamespace(conferir=lambda host, agora: respostas.pop(0))  # type: ignore[assignment]
    esperas: list[float] = []
    rodada.dormir = lambda s: esperas.append(s)
    rodada.comecar(feito["id"])
    assert esperas == [30.0] and (lote.cartao(feito["id"]) or {})["estado"] == "concluido"


def test_um_lote_de_cada_vez_e_o_cancelado_nao_roda(pasta: Path) -> None:
    c = controle.Controle()
    feito = lote.montar("cadastro-de-cliente", CADASTRO, LINHAS)
    rodada = _rodada(c, [], [])
    rodada.rodando = "outro"
    with pytest.raises(lote.LoteErro, match="Já há"):
        rodada.comecar(feito["id"])
    rodada.rodando = ""
    lote.cancelar(feito["id"])
    with pytest.raises(lote.LoteErro):
        rodada.comecar(feito["id"])
    assert (lote.cartao(feito["id"]) or {})["estado"] == "cancelado"
    sem_roteiro = lote.montar("sumiu", CADASTRO, LINHAS)
    with pytest.raises(lote.LoteErro, match="não existe mais"):
        rodada.comecar(sem_roteiro["id"])


# --- O painel e a aprovação ----------------------------------------------------------------


def test_o_painel_roda_refaz_e_cancela(pasta: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = controle.Controle()
    feito = lote.montar("cadastro-de-cliente", CADASTRO, LINHAS)
    monkeypatch.setattr(navegador_ze, "RODADA", _rodada(c, [_ok(), _ok(), _ok()], []))
    acoes = AcoesNavegador(SimpleNamespace(), Servicos({}))
    r = acoes.rodar_lote({"id": feito["id"]})
    assert r["lote"]["estado"] == "concluido" and r["aviso"] == "Começando."
    with pytest.raises(PedidoInvalido, match="quais linhas"):
        acoes.refazer_lote({"id": feito["id"], "linhas": []})
    outro = lote.montar("cadastro-de-cliente", CADASTRO, LINHAS)
    assert acoes.cancelar_lote({"id": outro["id"]})["lote"]["estado"] == "cancelado"
    with pytest.raises(PedidoInvalido):
        acoes.cancelar_lote({"id": feito["id"]})  # já rodou


def test_o_sim_do_lote_diz_quantas_linhas_e_o_que_cada_uma_faz(
    pasta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feito = lote.montar("cadastro-de-cliente", CADASTRO, LINHAS, "clientes")
    monkeypatch.setattr(politica, "LER_LOTE", lambda id_: lote.ler(id_))
    monkeypatch.setattr(politica, "LER_ROTEIRO", {"cadastro-de-cliente": CADASTRO}.get)
    frase = politica.descrever("mcp__jarvis__roteiro_lote_rodar", {"id": feito["id"]})
    assert (
        frase == "Vou rodar o roteiro Cadastro de cliente em 3 linhas; "
        'cada uma clica em "Cadastrar cliente".'
    )
    # Rodar um lote nunca é livre: sempre o sim (pelo botão ou pela voz).
    assert not politica.autoaprovar("mcp__jarvis__roteiro_lote_rodar", {"id": feito["id"]})
    assert json.loads(json.dumps(lote.ler(feito["id"])))["verbo"] == "Cadastrar"
