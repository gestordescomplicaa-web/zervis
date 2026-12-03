"""O contrato do site com o Zé (ADR 0091): o `zervis.json` na raiz do repositório declara o
blog (o manual, a pasta dos artigos, o modelo, os comandos e os campos do cabeçalho), lido aqui
sem tocar em nada. Tirado de `marketing.py`, que reexporta o que os outros usam."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MANIFESTO = "zervis.json"  # o contrato do site com o Zé, na raiz do repositório
VERSAO = 1
CAMPOS = {"titulo": "title", "categoria": "category", "data": "date", "rascunho": "draft"}
COMANDO = re.compile(r"[\w@./=:{}, -]+")  # um comando do zervis.json: sem caractere de shell
# Numa cópia isolada e protegida, sem como enviar nada: a sessão segue sem esperar ninguém.
GIT_LIVRES = [f"Bash(git {c}:*)" for c in ("status", "diff", "log", "add", "commit", "show")]


class MarketingErro(ValueError):
    """Mensagem curta para o painel e para a voz."""


@dataclass(frozen=True)
class Blog:
    """O que o `zervis.json` do site declara do blog (`docs/integrar-site.md`)."""

    manual: str
    artigos: str
    modelo: str = ""
    validar: str = ""  # o comando que valida um artigo; {slug} vira o nome do arquivo
    instalar: str = ""  # o comando que instala as dependências (npm ci, por exemplo)
    marcador: str = ""  # o começo do marcador que o site exige preencher antes de publicar
    campos: tuple[tuple[str, str], ...] = tuple(CAMPOS.items())

    def campo(self, nome: str) -> str:
        return dict(self.campos)[nome]


def _caminho(valor: Any) -> str:
    """Um caminho dentro do repositório: relativo, sem subir de pasta."""
    texto = str(valor or "").strip().strip("/")
    if not texto or ".." in Path(texto).parts or str(valor).startswith("/"):
        raise MarketingErro("O zervis.json do site tem um caminho inválido.")
    return texto


def ler_manifesto(texto: str) -> Blog | None:
    """O blog declarado no `zervis.json` (None se ele não declarar blog)."""
    try:
        dados = json.loads(texto)
    except ValueError as erro:
        raise MarketingErro("O zervis.json do site não é um JSON válido.") from erro
    if not isinstance(dados, dict) or dados.get("zervis") != VERSAO:
        raise MarketingErro(f'O zervis.json do site precisa de "zervis": {VERSAO}.')
    blog = dados.get("blog")
    if blog is None:
        return None
    if not isinstance(blog, dict):
        raise MarketingErro("O blog do zervis.json precisa ser um objeto.")
    campos = {**CAMPOS, **{k: str(v) for k, v in (blog.get("campos") or {}).items() if k in CAMPOS}}
    return Blog(
        manual=_caminho(blog.get("manual")),
        artigos=_caminho(blog.get("artigos")),
        modelo=_caminho(blog["modelo"]) if blog.get("modelo") else "",
        validar=_comando(blog.get("validar")),
        instalar=_comando(blog.get("instalar") or dados.get("instalar")),
        marcador=str(blog.get("marcador", "")).strip(),
        campos=tuple(campos.items()),
    )


def _comando(valor: Any) -> str:
    texto = " ".join(str(valor or "").split())
    if texto and not COMANDO.fullmatch(texto):
        raise MarketingErro("O zervis.json do site tem um comando inválido.")
    return texto


def livres(blog: Blog | None) -> list[str]:
    """O que a sessão de marketing roda sem pedir: o git da cópia e os comandos do site."""
    regras = list(GIT_LIVRES)
    if blog is not None and blog.instalar:
        regras.append(f"Bash({blog.instalar})")
    if blog is not None and blog.validar:
        prefixo = re.sub(r"\s*--\s*$", "", blog.validar.split("{slug}")[0].strip())
        if prefixo:
            regras += [f"Bash({prefixo})", f"Bash({prefixo}:*)"]
    return regras


def frente(texto: str) -> dict[str, Any]:
    """Os campos simples do cabeçalho de um artigo (`chave: valor` no primeiro nível): título,
    categoria, data e rascunho. Listas e blocos (tags, faq) ficam de fora; o site valida o resto."""
    achado = re.match(r"---\n(.*?)\n---", texto, re.DOTALL)
    if not achado:
        return {}
    dados: dict[str, Any] = {}
    for linha in achado.group(1).splitlines():
        campo = re.match(r"([A-Za-z_]\w*):\s*(.*)$", linha)
        if not campo:
            continue
        valor = campo.group(2)
        if valor and valor[0] in "\"'":
            fecho = valor.find(valor[0], 1)
            valor = valor[1:fecho] if fecho > 0 else valor[1:]
        else:
            valor = valor.split(" #", 1)[0].strip()
        if valor in ("true", "false"):
            dados[campo.group(1)] = valor == "true"
        elif valor and not valor.startswith(("[", "{", "|", ">")):
            dados[campo.group(1)] = valor
    return dados
