"""Configuração do `jarvisd`: padrões + `~/.config/zervis/config.toml`, validados na carga.

Erro de config = mensagem clara e o serviço não sobe meio configurado (docs/06-qualidade.md):
seção ou chave desconhecida, tipo errado ou versão diferente param a carga. Segredos nunca
ficam aqui; vêm do ambiente do serviço.
"""

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from zervis import lugares, modulos

VERSAO = 1
CAMINHO = lugares.CONFIG / "config.toml"

PADRAO: dict[str, dict[str, Any]] = {
    # modo: "auto" (detecta tela/áudio), "pc" ou "servidor" (VPS/Docker, ADR 0158).
    "maquina": {"modo": "auto"},
    # Módulos opcionais fora do núcleo (ADR 0158): todos desligados por padrão numa instalação
    # limpa; podem ser ligados aqui ou em Ajustes → Módulos (`modulos.json`).
    "modulos": modulos.padrao(),
    "presenca": {"classe_janela": "chrome-127.0.0.1__stage.html-Default"},
    "audio": {"microfone": "omarchy_mic_fx"},
    "ativacao": {
        # "Ei Zé" / "Hey Zé": o chamado universal, treinado com vozes sintéticas e que vem no
        # repositório (voz/treino_universal.py), funciona para qualquer pessoa sem gravar nada.
        # Quem quiser pode treinar com a própria voz (voz/treino_ativacao.py) e apontar para
        # o modelo dela aqui.
        "modelo": str(Path(__file__).resolve().parent / "voz/modelos/ei_ze.npz"),
        "modelos_onnx": str(lugares.DADOS / "modelos"),
        "paciencia": 3,
        # Volume mínimo do chamado (pico de 100 ms, dBFS): abaixo disso é silêncio, um vídeo
        # vazando no fone ou alguém longe, não a pessoa falando ao microfone (13/10/2026). É o
        # piso: no microfone do computador, o mínimo sobe com a voz de quem usa (voz/nivel_chamado).
        "nivel_minimo_dbfs": -45.0,
    },
    # conversa_s: quanto tempo a conversa espera a próxima pergunta antes de encerrar sozinha.
    # registrar_texto: diagnóstico; põe o que foi transcrito no log. Desligado por padrão.
    # pausar_midia: enquanto o Zé ouve ou fala, pausa vídeo e música (MPRIS) e depois retoma.
    "escuta": {
        "pausar_midia": True,
        "limiar_vad": 0.35,
        "conversa_s": 8.0,
        "registrar_texto": False,
        # Smart Turn: fecha o pedido pela entonação antes do silêncio longo (0 desliga). As
        # durações da pausa e do silêncio vêm da escolha "Espera" da página Voz (voz/espera.py).
        "limiar_fim_de_turno": 0.7,
        # Escuta só pelo Deepgram (streaming, ADR 0012; decisão de 09/10/2026): sem a chave, a
        # voz fica desligada. A chave fica num arquivo fora do repositório (600).
        "chave_deepgram": str(lugares.CONFIG / "deepgram.key"),
    },
    # pasta_jarvis: as notas que o Zé escreve sobre si (memória, skills, automações,
    # aprendizado, consumo) para a bolha "Zé" do Barehands; só leitura para o usuário.
    # desenvolvedor: o modo imersivo mostra medidores de CPU, GPU, baterias dos modelos e tokens.
    "barehands": {
        "pasta_estado": str(lugares.DADOS / "imersivo/state"),
        "pasta_jarvis": str(lugares.DADOS / "pasta"),
        "desenvolvedor": False,
        # O que o Zé mostra no modo imersivo (orbe Acervo): imagens/ e 3d/.
        "pasta_acervo": str(lugares.DADOS / "acervo"),
    },
    # motor: "piper" (Cadu pelo Piper, dentro do processo; ADR 0013). O ElevenLabs é escolhido no
    # painel (página Voz, guardado em <config>/voz.json), com o Cadu de reserva (ADR 0041).
    "voz": {"motor": "piper"},
    # Ações do Omarchy forçadas a um nível (docs/07): "update" pede senha num terminal e, por voz,
    # travaria; vai para proibido (faz-se pelo menu do Omarchy).
    "sistema": {"proibidos": ["update"], "confirmar": [], "livres": []},
    # raiz_projetos: onde nasce um projeto novo criado por voz (só criar, nunca apagar).
    # aprovar_sozinho: numa sessão protegida, o Zé aprova sem perguntar os comandos e as edições
    # que não são perigosos (ficam presos na cópia do projeto); conectores, perguntas, planos e o
    # perigoso continuam pedindo. Tudo vai para a Atividade.
    "oficina": {"raiz_projetos": "~/projetos", "aprovar_sozinho": True},
    # Limites rígidos da memória curta (caracteres): cheia, o cérebro consolida antes de gravar.
    # Skills: uma pasta por skill com SKILL.md (padrão agentskills.io); pôr a pasta ali já basta.
    # arquivar_apos_dias: curadoria; skill sem uso há tanto tempo sai do catálogo para
    # `.arquivo/` (nada se perde). 0 desliga.
    "skills": {"pasta": str(lugares.DADOS / "skills"), "arquivar_apos_dias": 30.0},
    # Revisão em segundo plano (ADR 0011): só no fim de conversa com correção ou longa.
    "revisao": {
        "ligada": True,
        "modelo": "claude-haiku-4-5-20251001",
        "max_por_dia": 8,
        # Fato novo na memória entra sem pedir (ADR 0090); trocar, tirar e skill pedem.
        "gravar_fatos_novos": True,
        "pensamento_tokens": 1500,  # 0 desliga (mais barato, aprende pior; ADR 0011)
        "pendencias": str(lugares.DADOS / "pendencias.json"),
    },
    "memoria": {
        "pasta": str(lugares.DADOS / "memoria"),
        "limite_usuario": 2000,
        "limite_jarvis": 2500,
    },
    # ferramentas: embutidas do Claude Code; cada uso pede aprovação falada.
    # tempo_limite_s: espera máxima pelo começo da resposta; depois disso, aviso de falha.
    # omniroute_*: o mesmo cérebro pelo gateway local (ADR 0008). A chave vem de
    # OMNIROUTER_API_KEY ou do arquivo indicado, lida só no uso; nunca fica aqui.
    # reserva: provedor usado se o OmniRoute estiver parado ou sem chave (com aviso no log).
    # provedor é só o ponto de partida: a troca por voz ou no Barehands fica gravada no estado.
    "cerebro": {
        "provedor": "claude",
        "modelo": "claude-sonnet-5-5",
        "modelo_codex": "",  # vazio: o padrão da conta do Codex, sem lista fixa
        "modelo_antigravity": "",  # vazio: o padrão da conta Google do agy (ADR 0152)
        "modelo_opencode": "",  # vazio: o padrão do OpenCode (75+ provedores)
        "modelo_anthropic_api": "claude-sonnet-4-5",
        "modelo_gemini_api": "gemini-3-flash-preview",
        "modelo_openrouter": "google/gemini-2.5-flash",
        "modelo_openai": "gpt-4o",
        "ferramentas": ["WebSearch", "WebFetch"],
        "tempo_limite_s": 30.0,
        # Conversa parada há tanto tempo recomeça do zero (a memória fica): o histórico longo é
        # relido a cada turno e gasta a cota. 0 desliga.
        "nova_conversa_apos_min": 30.0,
        "omniroute_endereco": "http://127.0.0.1:20128",
        "omniroute_rota": "auto/subscription",
        "omniroute_arquivo_chave": str(lugares.CONFIG / "omniroute.key"),
        # Só leitura: as cotas que o OmniRoute guarda de cada conta (baterias, ADR 0010).
        "omniroute_banco": "~/.config/omniroute/storage.sqlite",
        "reserva": "claude",
        # O cérebro local (ADR 0063): um modelo no Ollama desta máquina, sem gastar os planos.
        # Só em loopback; o contexto cabe a persona e as ferramentas (mais de 19 mil tokens).
        "modelo_local": "gemma4:e4b",
        "local_endereco": "http://127.0.0.1:11434",
        "local_contexto": 32768,
    },
    # Via rápida (docs/plano-voz-rapida.md, 09/10/2026): a conversa simples vai a um motor
    # rápido com a persona enxuta; o que precisa de ferramenta segue para o cérebro acima.
    # motor: plano (Claude pela assinatura), anthropic, openai, openrouter ou ponte (qualquer
    # proxy no formato OpenAI; endereco obrigatório). A chave vem de arquivo_chave (chmod 600)
    # ou da variável do motor (ANTHROPIC_API_KEY, OPENAI_API_KEY, OPENROUTER_API_KEY,
    # ZERVIS_PONTE_API_KEY); nunca desta config. raciocinio: só para GPT-5 e série "o".
    # espera_s: sem a primeira palavra nesse tempo, o pedido vai ao cérebro completo.
    # quando: "live" (só na conversa em tempo real, ADR 0042) ou "sempre".
    "via_rapida": {
        "ligada": True,
        "quando": "live",
        "motor": "plano",
        "modelo": "claude-sonnet-5-5",
        "endereco": "",
        "arquivo_chave": "",
        "raciocinio": "low",
        "max_tokens": 300,
        "espera_s": 3.0,
        "historico": 12,
    },
}
PROVEDORES = {
    "eco",
    "claude",
    "codex",
    "antigravity",
    "opencode",
    "omniroute",
    "local",
    "anthropic_api",
    "gemini_api",
    "openrouter",
    "openai",
}
RESERVAS = {
    "eco",
    "claude",
    "codex",
    "antigravity",
    "opencode",
    "local",
    "anthropic_api",
    "gemini_api",
    "openrouter",
    "openai",
}
MODOS_MAQUINA = {"auto", "pc", "servidor"}
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class ConfigInvalida(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    secoes: dict[str, dict[str, Any]]

    def __getitem__(self, secao: str) -> dict[str, Any]:
        return self.secoes[secao]

    def caminho(self, secao: str, chave: str) -> Path:
        return Path(str(self.secoes[secao][chave])).expanduser()


def validar(dados: dict[str, Any], origem: str) -> Config:
    versao = dados.pop("versao", VERSAO)
    if versao != VERSAO:
        raise ConfigInvalida(f"{origem}: versao {versao!r}, esperado {VERSAO}")
    secoes = {nome: dict(valores) for nome, valores in PADRAO.items()}
    for nome, valores in dados.items():
        if nome not in PADRAO:
            raise ConfigInvalida(f"{origem}: seção desconhecida [{nome}]")
        if not isinstance(valores, dict):
            raise ConfigInvalida(f"{origem}: [{nome}] precisa ser uma seção")
        for chave, valor in valores.items():
            if chave not in PADRAO[nome]:
                raise ConfigInvalida(f"{origem}: chave desconhecida {nome}.{chave}")
            esperado = type(PADRAO[nome][chave])
            if esperado is float and isinstance(valor, int) and not isinstance(valor, bool):
                valor = float(valor)
            if esperado is list and not (
                isinstance(valor, list) and all(isinstance(v, str) for v in valor)
            ):
                raise ConfigInvalida(f"{origem}: {nome}.{chave} precisa ser lista de textos")
            if type(valor) is not esperado:
                raise ConfigInvalida(
                    f"{origem}: {nome}.{chave} precisa ser {esperado.__name__}, "
                    f"veio {type(valor).__name__}"
                )
            secoes[nome][chave] = valor
    if secoes["maquina"]["modo"] not in MODOS_MAQUINA:
        raise ConfigInvalida(f"{origem}: maquina.modo deve ser auto, pc ou servidor")
    cerebro = secoes["cerebro"]
    if cerebro["provedor"] not in PROVEDORES:
        raise ConfigInvalida(
            f"{origem}: cerebro.provedor deve ser um de {sorted(PROVEDORES)} nesta fase"
        )
    if secoes["via_rapida"]["motor"] not in (
        "plano",
        "codex",
        "contas",
        "anthropic",
        "gemini",
        "openai",
        "openrouter",
        "ponte",
        "omniroute",
    ):
        raise ConfigInvalida(
            f"{origem}: via_rapida.motor deve ser plano, codex, contas, "
            "anthropic, gemini, openai, openrouter ou ponte"
        )
    if secoes["via_rapida"]["quando"] not in ("live", "sempre"):
        raise ConfigInvalida(f"{origem}: via_rapida.quando deve ser live ou sempre")
    if secoes["via_rapida"]["motor"] == "ponte" and not secoes["via_rapida"]["endereco"]:
        raise ConfigInvalida(f"{origem}: via_rapida.endereco é obrigatório na ponte")
    if secoes["voz"]["motor"] != "piper":
        raise ConfigInvalida(f"{origem}: voz.motor deve ser piper")
    if cerebro["reserva"] not in RESERVAS:
        raise ConfigInvalida(f"{origem}: cerebro.reserva deve ser um de {sorted(RESERVAS)}")
    if cerebro["tempo_limite_s"] <= 0:
        raise ConfigInvalida(f"{origem}: cerebro.tempo_limite_s precisa ser positivo")
    local_ = urlsplit(cerebro["local_endereco"])
    if local_.scheme != "http" or local_.hostname not in LOOPBACK:
        raise ConfigInvalida(f"{origem}: cerebro.local_endereco precisa ser http em loopback")
    if not 4096 <= int(cerebro["local_contexto"]) <= 262144:
        raise ConfigInvalida(f"{origem}: cerebro.local_contexto deve ficar entre 4096 e 262144")
    endereco = urlsplit(cerebro["omniroute_endereco"])
    local = endereco.scheme == "http" and endereco.hostname in LOOPBACK
    if not local and not (endereco.scheme == "https" and endereco.hostname):
        raise ConfigInvalida(
            f"{origem}: cerebro.omniroute_endereco precisa ser https, ou http em loopback"
        )
    return Config(secoes)


def carregar(caminho: Path = CAMINHO) -> Config:
    if not caminho.exists():
        return validar({}, "padrão")
    try:
        dados = tomllib.loads(caminho.read_text())
    except tomllib.TOMLDecodeError as erro:
        raise ConfigInvalida(f"{caminho}: TOML inválido: {erro}") from None
    return validar(dados, str(caminho))
