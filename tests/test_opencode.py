"""OpenCode como 4º agente opcional das sessões (detecção, comando, chaves e isolamento)."""

from __future__ import annotations

import json
import shutil
import stat
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from zervis.cerebro import contas, logins, mcp_externo
from zervis.oficina import agentes, isolamento, opencode
from zervis.oficina.permissoes import Permissoes
from zervis.oficina.sessoes import Sessao, Sessoes


def test_comando_opencode_com_standalone_sessao_e_pedido() -> None:
    s = SimpleNamespace(modelo="google/gemini-2.5-flash", sdk_sessao="sess_123")
    assert opencode.comando(s, "rode os testes") == [
        "opencode",
        "--standalone",
        "-s",
        "sess_123",
        "--prompt",
        "rode os testes",
    ]
    assert opencode.comando(SimpleNamespace(modelo="", sdk_sessao=""), "") == [
        "opencode",
        "--standalone",
    ]


def test_chaves_do_cofre_e_isolamento_de_segredos(tmp_path: Path) -> None:
    chaves = tmp_path / "chaves"
    chaves.mkdir()
    (chaves / "gemini.key").write_text("AIza-gemini-123\n")
    (chaves / "openrouter.key").write_text("sk-or-456\n")

    env = opencode.ambiente_chaves(pasta_chaves=chaves, ambiente={})
    assert env == {
        "GEMINI_API_KEY": "AIza-gemini-123",
        "GOOGLE_GENERATIVE_AI_API_KEY": "AIza-gemini-123",
        "OPENROUTER_API_KEY": "sk-or-456",
    }

    # sem_segredos libera as chaves do OpenCode, mas continua barrando segredos de outros serviços
    filtrado = agentes.sem_segredos(
        {
            "PATH": "/usr/bin",
            "GEMINI_API_KEY": "AIza-gemini-123",
            "GOOGLE_GENERATIVE_AI_API_KEY": "AIza-gemini-123",
            "OPENROUTER_API_KEY": "sk-or-456",
            "N8N_API_KEY": "segredo-externo",
            "DATABASE_PASSWORD": "senha",
        },
        "opencode",
    )
    assert filtrado["GEMINI_API_KEY"] == "AIza-gemini-123"
    assert filtrado["OPENROUTER_API_KEY"] == "sk-or-456"
    assert "N8N_API_KEY" not in filtrado
    assert "DATABASE_PASSWORD" not in filtrado


def test_credenciais_presentes_por_chave_ou_login_local(tmp_path: Path) -> None:
    chaves = tmp_path / "chaves"
    chaves.mkdir()
    assert opencode.credenciais_presentes(casa=tmp_path, pasta_chaves=chaves, ambiente={}) == (
        False,
        "",
    )

    (chaves / "gemini.key").write_text("AIza-test\n")
    ok, plano = opencode.credenciais_presentes(casa=tmp_path, pasta_chaves=chaves, ambiente={})
    assert ok is True
    assert "Gemini" in plano

    auth = tmp_path / ".local" / "share" / "opencode" / "auth.json"
    auth.parent.mkdir(parents=True)
    auth.write_text('{"google": {"type": "api"}}')
    ok2, plano2 = opencode.credenciais_presentes(casa=tmp_path, pasta_chaves=chaves, ambiente={})
    assert ok2 is True
    assert "Login local" in plano2 and "Gemini" in plano2


def test_contas_e_atalho_oficial_do_opencode(tmp_path: Path) -> None:
    cs = contas.Contas(tmp_path / "contas.json", tmp_path / "pastas")
    padrao = cs.em_uso("opencode")
    assert padrao.id == "opencode:padrao"
    assert padrao.nome == "Padrão"
    assert padrao.comando_login() == ["env", "opencode", "auth", "login"]
    assert contas.INSTALAR_CLI["opencode"]["url"] == "https://opencode.ai/docs"
    assert (
        contas.INSTALAR_CLI["opencode"]["comando"]
        == "curl -fsSL https://opencode.ai/install | bash"
    )
    with pytest.raises(contas.ContaErro, match="única conta"):
        cs.adicionar("opencode", "Segunda")


def test_sessao_opencode_aceita_isolamento_bwrap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    projeto = tmp_path / "proj"
    projeto.mkdir()
    monkeypatch.setattr(isolamento, "disponivel", lambda: True)
    sessoes = Sessoes(tmp_path / "sessoes", (tmp_path,))
    s = sessoes.criar("Teste OpenCode", str(projeto), motor="opencode", protegida=True)
    assert s.motor == "opencode"
    assert s.protegida is True
    assert s.conta == "opencode:padrao"
    assert ".opencode" in isolamento.DA_CASA

    cmd = agentes.comando_terminal(
        Sessao(
            id="1", nome="x", pasta=str(projeto), motor="opencode", modelo="google/gemini-2.5-flash"
        ),
        "analise o projeto",
        tmp_path / "ev.jsonl",
    )
    assert cmd == ["opencode", "--standalone", "--prompt", "analise o projeto"]


def test_login_opencode_nunca_cai_no_codex(monkeypatch: pytest.MonkeyPatch) -> None:
    conta = contas.Conta("opencode:padrao", "opencode", "Padrão")
    monkeypatch.setattr(shutil, "which", lambda p: "/usr/bin/opencode" if p == "opencode" else None)
    assert logins.comando(conta) == ["opencode", "auth", "login"]
    monkeypatch.setattr(shutil, "which", lambda _p: None)
    with pytest.raises(contas.ContaErro, match="OpenCode indisponível"):
        logins.comando(conta)
    with pytest.raises(contas.ContaErro, match="desconhecido"):
        logins.comando(contas.Conta("x:padrao", "desconhecido", "Padrão"))


def test_conectores_mcp_e_modelo_via_opencode_config_content(tmp_path: Path) -> None:
    pasta = str(tmp_path)
    externos = mcp_externo.Externos(
        servidores={
            "crm": {
                "type": "http",
                "url": "http://127.0.0.1:9999/mcp/crm",
                "headers": {"Authorization": "Bearer sessao-xyz"},
            },
            "fs": {
                "type": "stdio",
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-filesystem", pasta],
                "env": {"NODE_ENV": "production"},
            },
        },
        livres=["mcp__crm__listar"],
        bloqueadas=["mcp__crm__apagar"],
    )
    s = SimpleNamespace(modelo="google/gemini-2.5-flash")
    env = opencode.ambiente(
        s, tmp_path / "ev.jsonl", "chave-1", "http://127.0.0.1:8765/p", externos
    )
    cfg = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    assert cfg["model"] == "google/gemini-2.5-flash"
    assert cfg["mcp"]["servers"]["crm"] == {
        "type": "remote",
        "url": "http://127.0.0.1:9999/mcp/crm",
        "headers": {"Authorization": "Bearer sessao-xyz"},
    }
    assert cfg["mcp"]["servers"]["fs"] == {
        "type": "local",
        "command": ["npx", "-y", "@modelcontextprotocol/server-filesystem", pasta],
        "environment": {"NODE_ENV": "production"},
    }
    assert cfg["permission"] == {"crm_apagar": "deny"}
    assert env["ZE_PERMISSAO"] == "chave-1"
    assert env["ZE_PERMISSAO_URL"] == "http://127.0.0.1:8765/p"


def test_plugin_temporario_cria_0600_e_limpa_sem_sujar_pasta(tmp_path: Path) -> None:
    plugin = opencode.preparar_plugin(tmp_path)
    assert plugin == tmp_path / ".opencode" / "plugins" / "zervis.js"
    assert plugin.is_file()
    assert stat.S_IMODE(plugin.stat().st_mode) == 0o600
    assert 'ctx.permission.hook("evaluate"' in plugin.read_text()
    opencode.limpar_plugin(tmp_path)
    assert not plugin.exists()
    assert not (tmp_path / ".opencode").exists()


def test_aprovacao_por_voz_e_painel_no_opencode() -> None:
    perguntados: list[str] = []

    def ao_pedir(p: object) -> None:
        perguntados.append(str(getattr(p, "ferramenta", "")))
        pid = str(getattr(p, "id", ""))
        threading.Thread(
            target=lambda: perms.decidir("s1", pid, aprovado=True, por="voz"), daemon=True
        ).start()

    perms = Permissoes(prazo_s=5.0)
    perms.ao_pedir = ao_pedir
    perms.mcp_livre = lambda sid, nome: sid == "s1" and nome == "mcp__crm__listar"
    chave = perms.chave("s1")

    # Comando de teste livre: aprova sem perguntar
    r_teste = perms.pedir(
        chave,
        {
            opencode.SINAL: {
                "sessionID": "oc_1",
                "action": "bash",
                "resources": ["pytest -q"],
                "effect": "ask",
            }
        },
    )
    assert r_teste == {"effect": "allow"}
    assert perguntados == []

    # Ferramenta livre de conector MCP: aprova sem perguntar
    r_mcp_livre = perms.pedir(
        chave,
        {
            opencode.SINAL: {
                "sessionID": "oc_1",
                "action": "mcp",
                "resources": ["crm:listar"],
                "effect": "ask",
            }
        },
    )
    assert r_mcp_livre == {"effect": "allow"}
    assert perguntados == []

    # Comando comum: pergunta pela voz/painel e devolve allow ao aprovar
    r_voz = perms.pedir(
        chave,
        {
            opencode.SINAL: {
                "sessionID": "oc_1",
                "action": "bash",
                "resources": ["rm -rf dist"],
                "effect": "ask",
            }
        },
    )
    assert r_voz == {"effect": "allow"}
    assert perguntados == ["Bash"]

    # Ação que não exige o Zé (ex: read allow): devolve efeito original sem perguntar
    r_read = perms.pedir(
        chave,
        {
            opencode.SINAL: {
                "sessionID": "oc_1",
                "action": "read",
                "resources": ["README.md"],
                "effect": "allow",
            }
        },
    )
    assert r_read == {"effect": "allow"}
    assert perguntados == ["Bash"]
