"""Onde o Zé guarda tudo: três raízes no padrão XDG, decididas só aqui (docs/plano-distribuicao.md).

- CONFIG (`~/.config/zervis`): `config.toml`, chaves (0600), conectores MCP;
- DADOS (`~/.local/share/zervis`): memória curta, skills, conversas, Foco, sessões, automações;
- ESTADO (`~/.local/state/zervis`): o momento (status, tempos, consumo, avisos).

`ZERVIS_PERFIL=teste` troca as três de uma vez (`zervis-teste`), para testar uma instalação do
zero ao lado da de sempre. `ZERVIS_RAIZ=<pasta>` põe as três dentro de uma pasta só (testes,
instalação portátil). Os `XDG_*_HOME` do sistema são respeitados.
"""

import os
import re
from pathlib import Path

from zervis import ambiente


def _base(variavel: str, padrao: str) -> Path:
    valor = os.environ.get(variavel, "").strip()
    return Path(valor).expanduser() if valor else Path.home() / padrao


_PERFIL_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


def validar_perfil(perfil: str) -> str:
    limpo = perfil.strip()
    if limpo and not _PERFIL_RE.fullmatch(limpo):
        raise ValueError(f"ZERVIS_PERFIL inválido: {limpo!r} (minúsculas, números e hífen)")
    return limpo


def _nome() -> str:
    perfil = validar_perfil(ambiente.ler("PERFIL"))
    return f"zervis-{perfil}" if perfil else "zervis"


def raizes() -> tuple[Path, Path, Path]:
    """(config, dados, estado), lidas do ambiente agora."""
    if raiz := ambiente.ler("RAIZ").strip():
        base = Path(raiz).expanduser()
        return base / "config", base / "dados", base / "estado"
    nome = _nome()
    return (
        _base("XDG_CONFIG_HOME", ".config") / nome,
        _base("XDG_DATA_HOME", ".local/share") / nome,
        _base("XDG_STATE_HOME", ".local/state") / nome,
    )


def recarregar() -> tuple[Path, Path, Path]:
    """Recalcula `CONFIG`, `DADOS`, `ESTADO` e `PERFIL` após trocar `ZERVIS_PERFIL`."""
    global CONFIG, DADOS, ESTADO, PERFIL
    CONFIG, DADOS, ESTADO = raizes()
    PERFIL = validar_perfil(ambiente.ler("PERFIL")) or "padrão"
    return CONFIG, DADOS, ESTADO


def listar_perfis() -> list[dict[str, str | bool]]:
    """Lista os perfis existentes nesta máquina (`padrão` + pastas `zervis-<perfil>`)."""
    atual = validar_perfil(ambiente.ler("PERFIL")) or "padrão"
    achados: set[str] = {"padrão"}
    if atual != "padrão":
        achados.add(atual)
    bases = (
        _base("XDG_CONFIG_HOME", ".config"),
        _base("XDG_DATA_HOME", ".local/share"),
        _base("XDG_STATE_HOME", ".local/state"),
    )
    for base in bases:
        if not base.is_dir():
            continue
        for item in base.iterdir():
            if item.is_dir() and item.name.startswith("zervis-"):
                sufixo = item.name.removeprefix("zervis-")
                if _PERFIL_RE.fullmatch(sufixo):
                    achados.add(sufixo)
    ordenados = ["padrão", *sorted(achados - {"padrão"})]
    saida: list[dict[str, str | bool]] = []
    for nome in ordenados:
        pasta = "zervis" if nome == "padrão" else f"zervis-{nome}"
        saida.append(
            {
                "nome": nome,
                "ativo": nome == atual,
                "config": str(bases[0] / pasta),
                "dados": str(bases[1] / pasta),
            }
        )
    return saida


CONFIG, DADOS, ESTADO = raizes()
PERFIL = validar_perfil(ambiente.ler("PERFIL")) or "padrão"
