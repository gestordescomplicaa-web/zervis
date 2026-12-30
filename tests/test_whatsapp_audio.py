"""Testes de resposta em áudio (nota de voz PTT OGG/Opus) no WhatsApp."""

from __future__ import annotations

import base64
import shutil
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from zervis import empresas, empresas_consumo, empresas_harness, empresas_memoria
from zervis.atendimento import grupos, whatsapp, whatsapp_audio
from zervis.cerebro.base import Fim, Texto


class _FluxoFalso:
    def __init__(self, dados: bytes) -> None:
        self._restante = dados

    def read1(self, _n: int = -1, /) -> bytes:
        out, self._restante = self._restante, b""
        return out

    def close(self) -> None:
        return None


class _MotorVozFalso:
    def __init__(self, duracao_s: float = 0.4, taxa: int = 22050) -> None:
        self.duracao_s = duracao_s
        self.taxa = taxa
        self.textos: list[str] = []

    def abrir_fluxo(self, texto: str) -> tuple[int, _FluxoFalso]:
        self.textos.append(texto)
        t = np.linspace(0.0, self.duracao_s, int(self.taxa * self.duracao_s), dtype=np.float32)
        onda = (0.3 * np.sin(2.0 * np.pi * 440.0 * t)).astype("<f4")
        return self.taxa, _FluxoFalso(onda.tobytes())


def test_pediu_audio_positivos_e_negativos() -> None:
    for sim in (
        "Zé, responde em áudio o resumo de hoje",
        "Manda um áudio explicando isso",
        "Pode mandar em áudio por favor?",
        "Me fala por áudio como ficaram as vendas",
        "Resume o relatório em nota de voz",
        "Qual foi o faturamento de ontem em áudio?",
    ):
        assert whatsapp_audio.pediu_audio(sim), f"deveria detectar: {sim}"

    for nao in (
        "Bom dia, como ficaram as vendas?",
        "Ouvi o áudio do cliente agora",
        "O áudio da reunião ficou baixo",
        "Enviei a planilha atualizada",
    ):
        assert not whatsapp_audio.pediu_audio(nao), f"não deveria detectar: {nao}"


def test_deve_responder_audio_politicas() -> None:
    assert not whatsapp_audio.deve_responder_audio(
        "nunca", veio_de_audio=True, texto_pedido="responde em áudio"
    )
    assert whatsapp_audio.deve_responder_audio("sempre", veio_de_audio=False, texto_pedido="oi")
    assert whatsapp_audio.deve_responder_audio(
        "quando_audio", veio_de_audio=True, texto_pedido="qual o saldo?"
    )
    assert whatsapp_audio.deve_responder_audio(
        "quando_audio", veio_de_audio=False, texto_pedido="responde em áudio"
    )
    assert not whatsapp_audio.deve_responder_audio(
        "quando_audio", veio_de_audio=False, texto_pedido="qual o saldo?"
    )
    assert not whatsapp_audio.deve_responder_audio(
        "sempre", veio_de_audio=True, texto_pedido="responde em áudio", canal="telegram"
    )


def test_limpar_para_fala_e_waveform() -> None:
    bruto = (
        "*Resumo comercial*\n"
        "• Vendas: _R$ 12.500_ em https://painel.exemplo.com/relatorio\n"
        "• Ticket médio: `R$ 250`\n"
        '```json\n{"ok": true}\n```'
    )
    limpo = whatsapp_audio.limpar_para_fala(bruto)
    assert "*" not in limpo
    assert "_" not in limpo
    assert "https://" not in limpo
    assert "json" not in limpo
    assert "Resumo comercial" in limpo
    assert "R$ 12.500" in limpo

    amostras = np.linspace(-0.5, 0.5, 4096, dtype=np.float32)
    wf = whatsapp_audio.calcular_waveform(amostras)
    assert len(wf) == whatsapp_audio.BARRAS_WAVEFORM
    assert all(0 <= v <= 100 for v in wf)


def test_sintetizar_ogg_opus_real_ou_stub() -> None:
    motor = _MotorVozFalso(duracao_s=0.5, taxa=22050)
    if shutil.which("ffmpeg") or shutil.which("opusenc"):
        ogg, segundos, wf = whatsapp_audio.sintetizar_ogg_opus(
            "*Fechamento:* tivemos 18 pedidos hoje.", motor=motor
        )
        assert ogg.startswith(b"OggS")
        assert len(ogg) > 100
    else:
        chamadas: list[tuple[list[str], int]] = []

        class _ResFalso:
            returncode = 0
            stdout = b"OggS" + b"\x00" * 120
            stderr = b""

        def _exec_falso(cmd: list[str], **kw: Any) -> _ResFalso:
            chamadas.append((cmd, len(kw.get("input", b""))))
            return _ResFalso()

        ogg, segundos, wf = whatsapp_audio.sintetizar_ogg_opus(
            "*Fechamento:* tivemos 18 pedidos hoje.",
            motor=motor,
            ffmpeg_bin="ffmpeg",
            executar=_exec_falso,
        )
        assert ogg.startswith(b"OggS")
        assert chamadas and "libopus" in chamadas[0][0] and chamadas[0][1] > 1000
    assert segundos >= 1
    assert len(wf) == whatsapp_audio.BARRAS_WAVEFORM
    assert motor.textos == ["Fechamento: tivemos 18 pedidos hoje."]


def test_enviar_ou_fallback_para_texto() -> None:
    enviados_texto: list[str] = []
    enviados_audio: list[tuple[bytes, int, list[int]]] = []

    def _ok_sint(_txt: str) -> tuple[bytes, int, list[int]]:
        return b"OggS" + b"\x00" * 32, 3, [20, 40, 60]

    def _falha_sint(_txt: str) -> tuple[bytes, int, list[int]]:
        raise whatsapp_audio.AudioWhatsAppErro("sem ffmpeg")

    # Caso 1: áudio ok.
    foi_audio = whatsapp_audio.enviar_ou_fallback(
        texto="Faturamento de R$ 5 mil.",
        modo_audio="quando_audio",
        veio_de_audio=True,
        texto_pedido="como foi hoje?",
        canal="whatsapp",
        enviar_texto=lambda: enviados_texto.append("texto"),
        enviar_audio=lambda o, s, w: enviados_audio.append((o, s, w)),
        sintetizar=_ok_sint,
    )
    assert foi_audio is True
    assert len(enviados_audio) == 1
    assert enviados_texto == []

    # Caso 2: síntese falha -> fallback automático para texto.
    foi_audio = whatsapp_audio.enviar_ou_fallback(
        texto="Faturamento de R$ 5 mil.",
        modo_audio="quando_audio",
        veio_de_audio=True,
        texto_pedido="como foi hoje?",
        canal="whatsapp",
        enviar_texto=lambda: enviados_texto.append("fallback"),
        enviar_audio=lambda o, s, w: enviados_audio.append((o, s, w)),
        sintetizar=_falha_sint,
    )
    assert foi_audio is False
    assert enviados_texto == ["fallback"]


def test_tratar_envio_central_valida_e_encaminha() -> None:
    chamadas: list[dict[str, Any]] = []

    class _WaFalso:
        def enviar_audio(self, chat: str, ogg: bytes, seg: int, chave: str, **kw: Any) -> str:
            chamadas.append({"chat": chat, "ogg": ogg, "seg": seg, "chave": chave, **kw})
            return "sid:msg1"

    ogg_valido = b"OggS" + b"\x01" * 40
    code, resp = whatsapp_audio.tratar_envio_central(
        _WaFalso(),
        {
            "chat": "120363000000001@g.us",
            "audio_b64": base64.b64encode(ogg_valido).decode(),
            "segundos": 4,
            "chave": "grupo:audio:1234",
            "grupo": True,
            "waveform": [10, 50, 90],
        },
    )
    assert code == 200
    assert resp == {"id": "sid:msg1"}
    assert chamadas[0]["grupo_empresa"] is True
    assert chamadas[0]["ogg"] == ogg_valido

    # Não-OGG é recusado.
    code_bad, _ = whatsapp_audio.tratar_envio_central(
        _WaFalso(),
        {
            "chat": "120363000000001@g.us",
            "audio_b64": base64.b64encode(b"NAO_EH_OGG_AQUI_12345").decode(),
            "segundos": 4,
            "chave": "grupo:audio:1235",
        },
    )
    assert code_bad == 400


def test_whatsapp_enviar_audio_valida_grupo_ligado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cad = empresas.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "dados",
        grupos=tmp_path / "whatsapp-grupos.json",
    )
    cad.salvar("Padaria Sol", grupo="120363000000099@g.us", ligada=True)
    monkeypatch.setattr(empresas, "PADRAO", cad)

    wa = whatsapp.WhatsApp(lambda _: None, lambda: True, pasta=tmp_path / "wa")
    chamadas_api: list[tuple[str, str, Any]] = []
    monkeypatch.setattr(wa, "_sessao_aberta", lambda: "s1")

    def _fake_api(metodo: str, caminho: str, corpo: Any = None, espera: float = 5.0) -> Any:
        chamadas_api.append((metodo, caminho, corpo))
        return {"acknowledged": True, "message_id": "3EB0AUDIO"}

    monkeypatch.setattr(wa, "_api", _fake_api)

    ogg = b"OggS" + b"\x02" * 30
    res = wa.enviar_audio("120363000000099@g.us", ogg, 5, "grupo:12345678", grupo_empresa=True)
    assert res == "s1:3EB0AUDIO"
    assert chamadas_api[0][1] == "/api/sessions/s1/audio"
    assert chamadas_api[0][2]["seconds"] == 5

    # Grupo não cadastrado é bloqueado.
    with pytest.raises(whatsapp.WhatsAppErro, match="Grupo não ligado"):
        wa.enviar_audio("120363999999999@g.us", ogg, 5, "grupo:12345679", grupo_empresa=True)


def test_salvar_grupo_persiste_responder_audio(tmp_path: Path) -> None:
    cad = empresas.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "dados",
        grupos=tmp_path / "whatsapp-grupos.json",
    )
    emp = cad.salvar("Clinica Viva", grupo="120363000000050@g.us", ligada=True)
    assert emp.grupos[0].responder_audio == "quando_audio"

    _, g = cad.salvar_grupo(
        emp.id,
        "120363000000050@g.us",
        grupo_id=emp.grupos[0].id,
        area="Recepção",
        responder_audio="sempre",
    )
    assert g.responder_audio == "sempre"
    recarregada = cad.achar(emp.id)
    assert recarregada is not None
    assert recarregada.grupos[0].responder_audio == "sempre"

    with pytest.raises(empresas.EmpresaErro, match="áudio"):
        cad.salvar_grupo(
            emp.id,
            "120363000000050@g.us",
            grupo_id=g.id,
            responder_audio="invalido",
        )


def test_harness_envia_nota_de_voz_quando_veio_audio_ou_pedido(tmp_path: Path) -> None:
    cad = empresas.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "dados",
        grupos=tmp_path / "whatsapp-grupos.json",
    )
    emp = cad.salvar("Alfa Log", grupo="120363000000077@g.us", ligada=True)
    cad.salvar_grupo(
        emp.id,
        "120363000000077@g.us",
        grupo_id=emp.grupos[0].id,
        area="Operações",
        modo="leitura_conectores",
        responder_audio="quando_audio",
    )
    mem = empresas_memoria.MemoriaEmpresas(cad.pasta)
    mem.memorizar(emp.id, "Caminhão 4 faz rota sul às 7h.", categoria="processo")

    textos_enviados: list[str] = []
    audios_enviados: list[tuple[str, bytes, int]] = []
    prompts_vistos: list[str] = []
    pronto = threading.Event()

    class _CerebroFalso:
        def __init__(self) -> None:
            self.uso = {"entrada": 100, "saida": 30}
            self.modelo_usado = "teste"

        async def start(self, instrucoes: str, **_kw: Any) -> None:
            prompts_vistos.append(instrucoes)

        async def ask(self, _conteudo: str) -> AsyncIterator[Any]:
            yield Texto("O caminhão quatro sai às sete horas para a rota sul.")
            yield Fim()

        async def close(self) -> None:
            return None

    def _enviar_txt(chat: str, texto: str, _chave: str, _resp: str = "") -> str:
        textos_enviados.append(texto)
        pronto.set()
        return "txt:1"

    def _enviar_aud(
        chat: str, ogg: bytes, seg: int, _chave: str, _resp: str = "", _wf: Any = None
    ) -> str:
        audios_enviados.append((chat, ogg, seg))
        pronto.set()
        return "aud:1"

    harness = empresas_harness.HarnessEmpresas(
        _enviar_txt,
        lambda _ev: None,
        cadastro=cad,
        consumo=empresas_consumo.ConsumoEmpresas(cad.pasta / "consumo.db"),
        memoria=mem,
        enviar_audio_ao_grupo=_enviar_aud,
        sintetizar_audio=lambda _t: (b"OggS" + b"\x03" * 24, 4, [20, 60]),
        criar_cerebro=lambda _e, _esc, _p: _CerebroFalso(),
    )
    try:
        harness.receber(
            {
                "chat": "120363000000077@g.us",
                "quem": "Pedro",
                "telefone": "5511999990000",
                "texto": "Que horas sai o caminhão 4?",
                "chave": "evt:audio:1",
                "veio_audio": True,
            }
        )
        assert pronto.wait(5.0)
        time.sleep(0.05)
        assert len(audios_enviados) == 1
        assert textos_enviados == []
        assert "Caminhão 4 faz rota sul às 7h." in prompts_vistos[0]
    finally:
        harness.parar()


def test_grupos_vitrine_injeta_memoria_e_responde_audio(tmp_path: Path) -> None:
    cad = empresas.Empresas(
        arquivo=tmp_path / "empresas.json",
        pasta=tmp_path / "dados",
        grupos=tmp_path / "whatsapp-grupos.json",
    )
    emp = cad.salvar("Padaria Central", grupo="120363000000088@g.us", ligada=True)
    mem = empresas_memoria.MemoriaEmpresas(cad.pasta)
    mem.memorizar(emp.id, "Pão francês sai quente às 6h e às 16h.", categoria="processo")

    prompts: list[str] = []
    audios: list[tuple[str, bytes, int]] = []
    pronto = threading.Event()

    class _MotorFalso:
        def __init__(self) -> None:
            self.nome = "falso"
            self.modelo = "teste"
            self.uso = {"entrada": 50, "saida": 20}

        async def iniciar(self, instrucoes: str) -> None:
            prompts.append(instrucoes)

        async def gerar(self, _inst: str, _msgs: list[dict[str, str]]) -> AsyncIterator[str]:
            yield "O pão francês sai quente às seis da manhã e às quatro da tarde."

        async def fechar(self) -> None:
            return None

    def _enviar_aud(c: str, o: bytes, s: int, _k: str, _r: str = "", _w: Any = None) -> str:
        audios.append((c, o, s))
        pronto.set()
        return "aud:vitrine"

    svc = grupos.Grupos(
        lambda: _MotorFalso(),  # type: ignore[arg-type, return-value]
        lambda c, t, k, r="": "txt:1",
        lambda *_a, **_kw: None,
        cadastro=cad,
        consumo=empresas_consumo.ConsumoEmpresas(cad.pasta / "consumo.db"),
        memoria=mem,
        agrupar_s=0.05,
        intervalo_s=0.0,
        enviar_audio=_enviar_aud,
        sintetizar_audio=lambda _t: (b"OggS" + b"\x04" * 24, 3, [30, 70]),
    )
    try:
        svc.receber(
            whatsapp.Recebida(
                id="m-audio-1",
                nome="Joana",
                telefone="5511988887777",
                texto="Zé, que horas sai o pão?",
                chat="120363000000088@g.us",
                grupo=True,
                chama=True,
                veio_audio=True,
            )
        )
        assert pronto.wait(5.0)
        assert len(audios) == 1
        assert "Pão francês sai quente às 6h e às 16h." in prompts[0]
    finally:
        svc.parar()
