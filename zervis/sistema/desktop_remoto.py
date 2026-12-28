"""Driver remoto de desktop para o Skydive operar um PC a partir de uma VPS (ADR 0162).

Implementa o protocolo `DriverDesktop` (e os extras de desempenho do Skydive: captura em memória,
dimensões lógicas, arrastar em chamada única, maximizar, redimensionar e arquivos recentes)
encaminhando cada ação pelo `EstacaoHub` para o computador pareado e conectado em `/estacao/ws`.

Zero alteração na lógica de visão, zoom 1:1, escala, TTL, VigiaDeriva ou seletor de cérebro:
`ControladorDesktop` trata o `DriverRemoto` como qualquer driver nativo.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from zervis.sistema import desktop_arquivos, estacao, maquina
from zervis.sistema.desktop_drivers import (
    CapacidadesDesktop,
    DriverDesktop,
    DriverErro,
    ElementoUI,
    Janela,
    detectar_driver,
)
from zervis.sistema.estacao import EstacaoErro, EstacaoHub


def _int(valor: Any, padrao: int = 0) -> int:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return padrao


def _janela(item: dict[str, Any]) -> Janela:
    return Janela(
        id=str(item.get("id") or ""),
        app=str(item.get("app") or ""),
        titulo=str(item.get("titulo") or ""),
        x=_int(item.get("x")),
        y=_int(item.get("y")),
        largura=_int(item.get("largura")),
        altura=_int(item.get("altura")),
        ativa=bool(item.get("ativa")),
        workspace=str(item.get("workspace") or ""),
    )


def _elemento(item: dict[str, Any]) -> ElementoUI:
    return ElementoUI(
        papel=str(item.get("papel") or ""),
        nome=str(item.get("nome") or ""),
        x=_int(item.get("x")),
        y=_int(item.get("y")),
        largura=_int(item.get("largura")),
        altura=_int(item.get("altura")),
        valor=str(item.get("valor") or ""),
    )


class DriverRemoto:
    """Ponte transparente que pluga o `EstacaoHub` no `ControladorDesktop`."""

    remoto = True

    def __init__(self, hub: EstacaoHub | None = None, *, estacao_id: str | None = None) -> None:
        self._hub = hub or estacao.PADRAO
        self._estacao_id = estacao_id

    def _chamar(self, acao: str, args: dict[str, Any] | None = None) -> Any:
        try:
            return self._hub.chamar(acao, args, estacao_id=self._estacao_id)
        except EstacaoErro as erro:
            raise DriverErro(str(erro)) from None

    def capacidades(self) -> CapacidadesDesktop:
        sessao = self._hub.sessao_ativa(self._estacao_id)
        if sessao is None:
            return CapacidadesDesktop(
                plataforma="remoto",
                backend="estacao-desconectada",
                janelas=False,
                tela=False,
                mouse=False,
                teclado=False,
                arvore=False,
                clipboard=False,
            )
        caps = sessao.get("capacidades") or {}
        return CapacidadesDesktop(
            plataforma=str(sessao.get("so") or "remoto"),
            backend=f"estacao:{sessao.get('backend') or 'remoto'}",
            janelas=bool(caps.get("janelas", True)),
            tela=bool(caps.get("tela", True)),
            mouse=bool(caps.get("mouse", True)),
            teclado=bool(caps.get("teclado", True)),
            arvore=bool(caps.get("arvore", False)),
            clipboard=bool(caps.get("clipboard", True)),
        )

    def dimensoes_logicas(self) -> tuple[int, int] | None:
        sessao = self._hub.sessao_ativa(self._estacao_id)
        if sessao is None:
            return None
        caps = sessao.get("capacidades") or {}
        larg, alt = _int(caps.get("largura")), _int(caps.get("altura"))
        return (larg, alt) if larg > 0 and alt > 0 else None

    def listar_janelas(self) -> list[Janela]:
        dados = self._chamar("listar_janelas")
        if not isinstance(dados, list):
            return []
        return [_janela(item) for item in dados if isinstance(item, dict)]

    def janela_ativa(self) -> Janela | None:
        if self._hub.sessao_ativa(self._estacao_id) is None:
            return None
        try:
            dados = self._chamar("janela_ativa")
        except DriverErro:
            return None
        return _janela(dados) if isinstance(dados, dict) and dados else None

    def focar_janela(self, alvo: str) -> Janela:
        dados = self._chamar("focar_janela", {"alvo": alvo})
        if isinstance(dados, dict) and dados:
            return _janela(dados)
        return Janela(id=alvo, app=alvo, titulo="", ativa=True)

    def capturar_tela_bytes(self, *, qualidade: int = 75) -> bytes | None:
        dados = self._chamar("capturar_tela_bytes", {"qualidade": int(qualidade)})
        if isinstance(dados, dict):
            bruto = dados.get("bytes")
            if isinstance(bruto, (bytes, bytearray)) and bruto:
                return bytes(bruto)
        raise DriverErro("Estação não devolveu uma imagem válida da tela.")

    def capturar_tela(self, destino: Path) -> Path:
        bruto = self.capturar_tela_bytes(qualidade=82)
        if not bruto:
            raise DriverErro("Falha ao capturar tela na estação remota.")
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(bruto)
        destino.chmod(0o600)
        return destino

    def arvore_ativa(self, limite: int = 80) -> list[ElementoUI]:
        dados = self._chamar("arvore_ativa", {"limite": int(limite)})
        if not isinstance(dados, list):
            return []
        return [_elemento(item) for item in dados if isinstance(item, dict)]

    def posicao_cursor(self) -> tuple[int, int] | None:
        if self._hub.sessao_ativa(self._estacao_id) is None:
            return None
        try:
            dados = self._chamar("posicao_cursor")
        except DriverErro:
            return None
        if isinstance(dados, dict) and "x" in dados and "y" in dados:
            return _int(dados["x"]), _int(dados["y"])
        if isinstance(dados, (list, tuple)) and len(dados) == 2:
            return _int(dados[0]), _int(dados[1])
        return None

    def mover(self, x: int, y: int) -> None:
        self._chamar("mover", {"x": int(x), "y": int(y)})

    def clicar(self, x: int, y: int, *, botao: str = "esquerdo", duplo: bool = False) -> None:
        self._chamar("clicar", {"x": int(x), "y": int(y), "botao": botao, "duplo": bool(duplo)})

    def arrastar(
        self,
        origem_x: int,
        origem_y: int,
        destino_x: int,
        destino_y: int,
        *,
        botao: str = "esquerdo",
    ) -> None:
        """Arraste em uma única viagem RPC para manter baixa latência pela internet."""
        self._chamar(
            "arrastar",
            {
                "origem_x": int(origem_x),
                "origem_y": int(origem_y),
                "destino_x": int(destino_x),
                "destino_y": int(destino_y),
                "botao": botao,
            },
        )

    def rolar(self, dx: int, dy: int, *, x: int | None = None, y: int | None = None) -> None:
        args: dict[str, Any] = {"dx": int(dx), "dy": int(dy)}
        if x is not None and y is not None:
            args["x"], args["y"] = int(x), int(y)
        self._chamar("rolar", args)

    def digitar(self, texto: str) -> None:
        self._chamar("digitar", {"texto": texto})

    def tecla(self, nome: str) -> None:
        self._chamar("tecla", {"nome": nome})

    def atalho(self, teclas: list[str]) -> None:
        self._chamar("atalho", {"teclas": list(teclas)})

    def abrir_app(self, nome: str) -> None:
        self._chamar("abrir_app", {"nome": nome})

    def ir_workspace(self, alvo: str) -> None:
        self._chamar("ir_workspace", {"alvo": alvo})

    def maximizar_janela(self) -> None:
        self._chamar("maximizar")

    def redimensionar_janela(self, largura: int, altura: int) -> None:
        self._chamar("redimensionar", {"largura": int(largura), "altura": int(altura)})

    def ler_clipboard(self) -> str:
        dados = self._chamar("ler_clipboard")
        if isinstance(dados, dict):
            return str(dados.get("texto") or "")
        return str(dados or "")

    def escrever_clipboard(self, texto: str) -> None:
        self._chamar("escrever_clipboard", {"texto": texto})

    def arquivos_recentes(
        self, pasta: str = "", extensao: str = "", limite: int = 10
    ) -> dict[str, Any]:
        dados = self._chamar(
            "arquivos_recentes",
            {"pasta": pasta, "extensao": extensao, "limite": int(limite)},
        )
        return desktop_arquivos.sanitizar_recentes_remotos(dados, limite=limite)


def selecionar_driver(
    *, servidor: bool | None = None, hub: EstacaoHub | None = None
) -> DriverDesktop:
    """Na VPS (`servidor=True`) usa o `DriverRemoto`; no PC local usa o driver nativo."""
    em_servidor = maquina.detectar().servidor if servidor is None else servidor
    if em_servidor:
        return DriverRemoto(hub or estacao.PADRAO)
    return detectar_driver()
