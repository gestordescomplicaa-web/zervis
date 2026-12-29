"""Os testes nunca leem nem escrevem os dados de verdade (docs/plano-distribuicao.md).

Antes de qualquer módulo do Zé ser importado, as três raízes (config, dados, estado) apontam para
uma pasta temporária: sem perfil, sem chaves e sem memória da máquina de quem roda os testes.
"""

import os
import tempfile

import pytest

for _antigo in ("JARVIS_RAIZ", "JARVIS_PERFIL", "JARVIS_FUSO", "JARVIS_PAINEL_PORTA"):
    os.environ.pop(_antigo, None)  # o nome de antes de 20/10/2026 não pode vazar da máquina
os.environ["ZERVIS_RAIZ"] = tempfile.mkdtemp(prefix="ze-testes-")
os.environ.pop("ZERVIS_PERFIL", None)
os.environ["ZERVIS_FUSO"] = "America/Recife"  # as datas dos testes foram escritas nesse fuso
# Os testes não abrem `parec` no monitor de áudio da máquina; test_eco_midia usa processo falso.
os.environ.setdefault("ZERVIS_SEM_MONITOR_MIDIA", "1")
# A captura das sessões não pode alcançar a memória da pessoa que roda os testes.
os.environ["AI_MEMORY_DATA_DIR"] = os.path.join(os.environ["ZERVIS_RAIZ"], "ai-memory")
os.environ["AI_MEMORY_SERVER_URL"] = "http://127.0.0.1:1"
os.environ.pop("AI_MEMORY_AUTH_TOKEN", None)
# Nem as contas dos agentes desta máquina: pastas de login vazias, sem ninguém logado.
for _variavel in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
    os.environ[_variavel] = os.path.join(os.environ["ZERVIS_RAIZ"], "contas-vazias", _variavel)

# Os testes do modo imersivo abrem a página num Chromium de verdade (sem tela) e levam minutos:
# rodam em dois processos, no alvo próprio `make check-imersivo` (que o `make check` inclui).
collect_ignore = [] if os.environ.get("ZE_TESTES_IMERSIVO") else ["imersivo"]


@pytest.fixture(autouse=True)
def _sem_o_agy_desta_maquina(monkeypatch: pytest.MonkeyPatch) -> None:
    """O login do Antigravity fica no chaveiro do sistema, que os testes não isolam: o catálogo e a
    reserva dos cérebros (ADR 0152) não veem o agy desta máquina. Quem testa o Antigravity liga."""
    from zervis.cerebro import roteamento

    monkeypatch.setattr("zervis.cerebro.agy.instalado", lambda: False)
    roteamento.SAUDE.limpar()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Com `ZE_SEM_PULOS=1` (a CI), teste pulado é falha. Sem Chromium ou sem os modelos de som,
    a prova que o teste daria some sem aviso e o `make check` passaria assim mesmo (lição de
    16/10/2026: o painel no navegador pulado numa máquina sem Chromium)."""
    if not os.environ.get("ZE_SEM_PULOS") or exitstatus != pytest.ExitCode.OK:
        return
    relator = session.config.pluginmanager.get_plugin("terminalreporter")
    if relator is not None and relator.stats.get("skipped"):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    if os.environ.get("ZE_SEM_PULOS") and (pulados := terminalreporter.stats.get("skipped")):
        terminalreporter.write_line(
            f"ZE_SEM_PULOS: {len(pulados)} teste(s) pulado(s) contam como falha.", red=True
        )


@pytest.fixture(autouse=True)
def _sem_hyprland_de_verdade(monkeypatch: pytest.MonkeyPatch) -> None:
    """Os testes nunca mexem nas janelas de quem roda (a área do navegador do Zé, ADR 0143): o
    Hyprland da máquina fica de fora; os testes da janela usam um de mentira."""
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)


@pytest.fixture(autouse=True)
def _voz_remota_sem_eco(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """O cancelador de eco da voz remota (ADR 0051) filtra o áudio: fora dos testes dele, a voz
    passa intacta, para os testes do transporte compararem os bytes."""
    if request.module.__name__.endswith("test_eco"):
        return
    monkeypatch.setattr("zervis.transporte.eco._modulo", lambda ruido: None)
