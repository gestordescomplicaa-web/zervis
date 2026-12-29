"""MCP Code Mode na ponte de conectores das sessões de código (ADR 0076 + ADR 0163).

Prova de ponta a ponta pelo servidor HTTP real (`Portal`, `Ponte`, `Permissoes` e `conector_falso`):
- Conector acima do limiar comprime `tools/list` para `mcp_buscar` + `mcp_executar`;
- Ferramenta livre roda na sandbox sem pedir aprovação;
- Ferramenta bloqueada não aparece na busca e é barrada fail-closed na execução;
- Ferramenta fora de `livres` exige aprovação real via `Permissoes.aprovar_ferramenta` (negar barra,
  aprovar libera, ausência de canal barra fail-closed);
- `eh_meta_livre` libera `mcp_buscar`/`mcp_executar` inclusive com hífen normalizado (`n8n-loja` ↔
  `n8n_loja`), sem nunca liberar ferramentas normais.
"""

import json
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from zervis.cerebro.mcp_externo import Externos
from zervis.oficina import ponte
from zervis.oficina.permissoes import Pedido, Permissoes
from zervis.oficina.ponte import Ponte
from zervis.portal.servidor import Portal

FALSO = Path(__file__).parent / "dados" / "conector_falso.py"
SEGREDO = "segredo-do-conector"


def _externos(nome: str = "n8n-loja") -> Externos:
    return Externos(
        servidores={
            nome: {
                "type": "stdio",
                "command": sys.executable,
                "args": [str(FALSO)],
                "env": {"FALSO_TOKEN": SEGREDO},
            },
        },
        livres=[f"mcp__{nome}__segredo_chegou"],
        bloqueadas=[f"mcp__{nome}__apagar_tudo"],
    )


def _rpc(url: str, chave: str, metodo: str, params: dict[str, Any] | None = None) -> Any:
    corpo = {"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params or {}}
    pedido = urllib.request.Request(  # noqa: S310 (painel local do teste)
        url,
        data=json.dumps(corpo).encode(),
        headers={
            "Authorization": f"Bearer {chave}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
    )
    with urllib.request.urlopen(pedido, timeout=60) as resposta:  # noqa: S310
        return json.loads(resposta.read())["result"]


def test_ponte_code_mode_comprime_catalogo_e_respeita_funil_fail_closed(tmp_path: Path) -> None:
    permissoes = Permissoes(prazo_s=10.0)
    chave = permissoes.chave("s1")
    ext = _externos("n8n-loja")
    p = Ponte(
        permissoes.sessao_da_chave,
        lambda _s: (ext, tmp_path),
        permissoes.tem_chave,
        aprovar=permissoes.aprovar_ferramenta,
        limiar_codigo=1,
    )
    permissoes.mcp_livre = lambda sid, nome: nome in ext.livres or p.eh_meta_livre(sid, nome)
    painel = Portal({}, {}, porta=0, permissoes=permissoes, conectores=p.atender)
    painel.iniciar()
    p.endereco = f"{painel.endereco}{ponte.CAMINHO}"
    url = f"{p.endereco}/n8n-loja"

    try:
        # 1) tools/list devolve só mcp_buscar + mcp_executar (comprimindo o conector)
        ferramentas = _rpc(url, chave, "tools/list")["tools"]
        assert [f["name"] for f in ferramentas] == ["mcp_buscar", "mcp_executar"]

        # 2) eh_meta_livre libera as 2 meta-ferramentas (inclusive com _ no lugar de -) e nada mais
        assert p.eh_meta_livre("s1", "mcp__n8n-loja__mcp_buscar")
        assert p.eh_meta_livre("s1", "mcp__n8n_loja__mcp_executar")
        assert not p.eh_meta_livre("s1", "mcp__n8n-loja__onde")
        assert not p.eh_meta_livre("outra", "mcp__n8n-loja__mcp_executar")

        # Gancho PermissionRequest auto-libera mcp_executar (o funil real roda dentro da ponte)
        r_hook = permissoes.pedir(
            chave, {"tool_name": "mcp__n8n-loja__mcp_executar", "tool_input": {"codigo": "x"}}
        )
        assert r_hook["hookSpecificOutput"]["decision"]["behavior"] == "allow"

        # 3) mcp_buscar encontra livres/normais e esconde bloqueadas
        busca = _rpc(
            url, chave, "tools/call", {"name": "mcp_buscar", "arguments": {"consulta": ""}}
        )
        assert not busca.get("isError")
        texto_busca = busca["content"][0]["text"]
        assert "segredo_chegou" in texto_busca and "onde" in texto_busca
        assert "apagar_tudo" not in texto_busca

        # 4) Ferramenta livre roda direto dentro da sandbox sem pedir aprovação
        livre = _rpc(
            url,
            chave,
            "tools/call",
            {
                "name": "mcp_executar",
                "arguments": {"codigo": "resultado = mcp.segredo_chegou()"},
            },
        )
        assert not livre.get("isError")
        assert json.loads(livre["content"][0]["text"])["resultado"] == "sim"

        # 5) Ferramenta bloqueada falha fail-closed mesmo chamada direto no script
        bloq = _rpc(
            url,
            chave,
            "tools/call",
            {
                "name": "mcp_executar",
                "arguments": {"codigo": "resultado = mcp.apagar_tudo()"},
            },
        )
        assert bloq.get("isError")

        # 6) Ferramenta não-livre negada no painel falha fail-closed
        pedidos_vistos: list[Pedido] = []

        def decidir_negar(ped: Pedido) -> None:
            pedidos_vistos.append(ped)
            threading.Thread(
                target=lambda: permissoes.decidir(ped.sessao, ped.id, False, "painel"),
                daemon=True,
            ).start()

        permissoes.ao_pedir = decidir_negar
        negada = _rpc(
            url,
            chave,
            "tools/call",
            {"name": "mcp_executar", "arguments": {"codigo": "resultado = mcp.onde()"}},
        )
        assert negada.get("isError")
        assert "negada" in negada["content"][0]["text"].lower()
        assert pedidos_vistos and pedidos_vistos[-1].ferramenta == "mcp__n8n-loja__onde"

        # 7) Ferramenta não-livre aprovada no painel executa com sucesso
        def decidir_aprovar(ped: Pedido) -> None:
            pedidos_vistos.append(ped)

            def _aprovar() -> None:
                time.sleep(0.05)
                permissoes.decidir(ped.sessao, ped.id, True, "painel")

            threading.Thread(target=_aprovar, daemon=True).start()

        permissoes.ao_pedir = decidir_aprovar
        aprovada = _rpc(
            url,
            chave,
            "tools/call",
            {"name": "mcp_executar", "arguments": {"codigo": "resultado = mcp.onde()"}},
        )
        assert not aprovada.get("isError")
        assert json.loads(aprovada["content"][0]["text"])["resultado"] == str(tmp_path)
    finally:
        p.parar()
        painel.parar()


def test_ponte_code_mode_sem_canal_de_aprovacao_barra_nao_livre_fail_closed(tmp_path: Path) -> None:
    permissoes = Permissoes()
    chave = permissoes.chave("s2")
    ext = _externos("n8n-loja")
    p = Ponte(
        permissoes.sessao_da_chave,
        lambda _s: (ext, tmp_path),
        permissoes.tem_chave,
        aprovar=None,
        limiar_codigo=1,
    )
    painel = Portal({}, {}, porta=0, permissoes=permissoes, conectores=p.atender)
    painel.iniciar()
    p.endereco = f"{painel.endereco}{ponte.CAMINHO}"
    url = f"{p.endereco}/n8n-loja"

    try:
        assert [f["name"] for f in _rpc(url, chave, "tools/list")["tools"]] == [
            "mcp_buscar",
            "mcp_executar",
        ]
        barrada = _rpc(
            url,
            chave,
            "tools/call",
            {"name": "mcp_executar", "arguments": {"codigo": "resultado = mcp.onde()"}},
        )
        assert barrada.get("isError")
        assert "aprovação" in barrada["content"][0]["text"].lower()
    finally:
        p.parar()
        painel.parar()
