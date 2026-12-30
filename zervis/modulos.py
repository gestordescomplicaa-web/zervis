"""Módulos opcionais fora do Zérvis Core (ADR 0158).

Uma instalação limpa (no PC ou na VPS) nasce só com o núcleo universal: voz, chat, navegador com
roteiros, sessões de código, foco, automações, pesquisas, memória, skills, apps, conectores,
atividade e autodesenvolvimento. O que é vertical de negócio ou hardware local entra como módulo
opcional — desligado por padrão e ativável em Ajustes → Módulos (`modulos.json`) ou em
`config.toml` (`[modulos]`).
"""

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

from zervis import lugares

ARQUIVO = lugares.CONFIG / "modulos.json"


class ModuloInvalido(ValueError):
    """Identificador de módulo desconhecido."""


class Modulo(NamedTuple):
    id: str
    nome: str
    descricao: str
    paginas: tuple[str, ...]
    grupos: tuple[str, ...]
    so_pc: bool = False


OPCIONAIS: tuple[Modulo, ...] = (
    Modulo(
        "atendimento",
        "Redes sociais",
        "WhatsApp conectado, atendimento automático e Instagram.",
        ("atendimento",),
        ("whatsapp", "instagram"),
    ),
    Modulo(
        "empresas",
        "Empresas",
        "Grupos de WhatsApp e Telegram, vitrines, memória isolada e resposta em áudio.",
        ("empresas",),
        (),
    ),
    Modulo(
        "marketing",
        "Marketing",
        "Site, blog, posts, vídeos e métricas do Instagram.",
        ("marketing",),
        ("marketing", "metricas", "imagens"),
    ),
    Modulo(
        "prospeccao",
        "Prospecção",
        "Busca de empresas, qualificação e envio pelo WhatsApp.",
        ("prospeccao",),
        ("prospeccao",),
    ),
    Modulo(
        "imersao",
        "Imersão 3D",
        "Avatar holográfico, cenas 3D e controle por gestos.",
        ("imersao",),
        ("tela", "modelos"),
    ),
    Modulo(
        "projetos3d",
        "Projetos 3D",
        "Peças 3D, fatiamento e impressão.",
        ("projetos3d",),
        ("projetos3d",),
        so_pc=True,
    ),
    Modulo(
        "dispositivos",
        "Dispositivos",
        "Aparelhos da rede local (câmera, impressora e TV).",
        ("dispositivos", "camera", "impressora", "tv"),
        ("dispositivos", "camera", "tela_tv"),
        so_pc=True,
    ),
)

POR_ID: dict[str, Modulo] = {m.id: m for m in OPCIONAIS}
IDS: tuple[str, ...] = tuple(m.id for m in OPCIONAIS)
PAGINA_PARA_MODULO: dict[str, str] = {p: m.id for m in OPCIONAIS for p in m.paginas}


def padrao() -> dict[str, bool]:
    """Núcleo limpo: todos os módulos opcionais desligados por padrão."""
    return {m.id: False for m in OPCIONAIS}


def ler(
    da_config: Mapping[str, Any] | None = None,
    arquivo: Path | None = None,
) -> dict[str, bool]:
    """Estado efetivo dos módulos: padrão (Core) < `config.toml` < `modulos.json`."""
    ativos = padrao()
    if da_config:
        for chave, valor in da_config.items():
            if chave in ativos and isinstance(valor, bool):
                ativos[chave] = valor
    try:
        dados = json.loads((arquivo or ARQUIVO).read_text())
    except (OSError, ValueError):
        return ativos
    if isinstance(dados, dict):
        for chave, valor in dados.items():
            if chave in ativos and isinstance(valor, bool):
                ativos[chave] = valor
    return ativos


def gravar(ativos: Mapping[str, bool], arquivo: Path | None = None) -> dict[str, bool]:
    """Salva o estado dos módulos atomicamente com permissão privada."""
    resultado = padrao()
    for chave, valor in ativos.items():
        if chave not in POR_ID:
            raise ModuloInvalido(f"Módulo desconhecido: {chave}")
        resultado[chave] = bool(valor)
    destino = arquivo or ARQUIVO
    destino.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporario = destino.with_suffix(".next")
    fd = os.open(temporario, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as saida:
        json.dump(resultado, saida, ensure_ascii=False, indent=1)
    temporario.replace(destino)
    return resultado


def definir(
    modulo: str,
    ativo: bool,
    da_config: Mapping[str, Any] | None = None,
    arquivo: Path | None = None,
) -> dict[str, bool]:
    """Liga ou desliga um módulo opcional e grava a escolha."""
    if modulo not in POR_ID:
        raise ModuloInvalido(f"Módulo desconhecido: {modulo}")
    atual = ler(da_config, arquivo)
    atual[modulo] = bool(ativo)
    return gravar(atual, arquivo)


def grupos_desligados(ativos: Mapping[str, bool]) -> frozenset[str]:
    """Grupos de ferramentas que ficam fora do cérebro quando o módulo está desligado."""
    return frozenset(g for m in OPCIONAIS if not ativos.get(m.id, False) for g in m.grupos)


def pagina_ativa(secao: str, ativos: Mapping[str, bool] | None) -> bool:
    """Se uma página do painel pertence ao núcleo ou a um módulo ativo."""
    if ativos is None:
        return True
    modulo = PAGINA_PARA_MODULO.get(secao)
    return modulo is None or bool(ativos.get(modulo, False))


def desativados(ativos: Mapping[str, bool]) -> list[Modulo]:
    return [m for m in OPCIONAIS if not ativos.get(m.id, False)]


def para_painel(ativos: Mapping[str, bool], modo: str, servidor: bool) -> dict[str, Any]:
    """Dados da página Ajustes → Módulos."""
    return {
        "modo": modo,
        "servidor": servidor,
        "ativos": {m.id: bool(ativos.get(m.id, False)) for m in OPCIONAIS},
        "itens": [
            {
                "id": m.id,
                "nome": m.nome,
                "descricao": m.descricao,
                "ativo": bool(ativos.get(m.id, False)),
                "so_pc": m.so_pc,
            }
            for m in OPCIONAIS
        ],
    }
