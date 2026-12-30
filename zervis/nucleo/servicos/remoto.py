"""Serviço de remoto; pode ser exercitado com dependências próprias, sem subir o núcleo."""

import contextlib
import hashlib
import logging
import secrets
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import segno

from zervis import usuario
from zervis.avisos import modo as modo_fala
from zervis.filho import porta_ocupada
from zervis.nucleo import estados as e
from zervis.portal import remoto, tunel
from zervis.preparar import PrepararErro
from zervis.transporte import servidor_livekit
from zervis.transporte.navegador import ASSUMIDA, VozNavegador
from zervis.transporte.remoto import SalaRemota
from zervis.transporte.websocket import Conexao
from zervis.voz import eco_midia

log = logging.getLogger(__name__)
ENTREGA_S = 2.0  # o app acabou de conectar: as fotos que esperavam vão depois disto


class ContextoRemoto(Protocol):
    _digitado_em: Any
    _fonte: Any
    acesso: Any
    captura: Any
    eventos: Any
    livekit: Any
    maquina: Any
    modo_fala: Any
    portal: Any
    remota: Any
    rostos: Any
    tunel: Any
    voz: Any

    def _fonte_remota(self, fonte: Any, conectada: bool) -> None: ...
    def _leads_ao_celular(self) -> None: ...
    def _na_linha(self, tipo: str, texto: str) -> None: ...
    def _quadro_remoto(self, fonte: Any, quadro: bytes) -> None: ...
    def decidir_ligacao(self, atender: bool) -> str: ...
    def dispensar_lead(self, ident: str) -> str: ...
    def encerrar_ligacao(self) -> str: ...
    def ouvir_lead(self, ident: str) -> None: ...
    @property
    def microfone_travado(self) -> bool: ...


class ServicoRemoto:
    def __init__(self, contexto: ContextoRemoto) -> None:
        self.n = contexto
        self._trava_remota = threading.Lock()
        self._rede_remota: tuple[str, str] = ("", "")

    def _no_proprio_pc(self) -> bool:
        """O pedido em curso veio do microfone do próprio PC (não do celular nem digitado)."""
        return (
            getattr(self.n, "_digitado_em", None) is None
            and getattr(self.n, "_fonte", None) is None
        )

    def _origem(self) -> str:
        """De onde veio o pedido em curso, para a atividade."""
        if self.n._digitado_em is not None:
            return "texto"
        return "voz remota" if isinstance(getattr(self.n, "_fonte", None), VozNavegador) else "voz"

    def _ligar_voz_remota(self) -> None:
        """Prepara a rede do acesso remoto sem subir o LiveKit nem a sala WebRTC à toa: eles sobem
        sob demanda no primeiro pedido de token (`token_voz_remota`), economizando o processo
        `livekit-server`, as threads Tokio/WebRTC e o driver de vídeo em repouso."""
        rede = remoto.rede(self.n.portal.porta) if self.n.portal is not None else remoto.Rede()
        if rede.ativo and self.n.portal is not None:
            self.n.portal.permitir(rede.nome)  # o celular já alcançava o painel antes do reinício
        self._rede_remota = (rede.ip, rede.casa) if rede.ativo else ("", "")

    def _garantir_voz_remota(self) -> bool:
        """Sobe o LiveKit e põe o Zé na sala na primeira vez que alguém pede a voz remota."""
        with self._trava_remota:
            if self.n.remota is not None:
                return True
            if not self.n.livekit.iniciar(*self._rede_remota):
                return False
            chave, segredo = servidor_livekit.credenciais()
            self.n.remota = SalaRemota(
                self.n.livekit.url,
                lambda: servidor_livekit.token(chave, segredo, "ze", "Zé", validade_s=3600),
                lambda quadro: self.n._quadro_remoto(self.n.remota, quadro),
                lambda conectada: self.n._fonte_remota(self.n.remota, conectada),
                pronto=lambda: porta_ocupada(self.n.livekit.porta),
            )
            self.n.remota.iniciar()
            return True

    def _fonte_remota(self, fonte: Any, conectada: bool) -> None:
        """Uma voz remota (o navegador pelo HTTPS do painel ou a sala LiveKit) conectou ou saiu:
        a entrada e a saída de áudio trocam de lado, e o aparelho conectado vale como rosto
        (ADR 0021). Uma fonte por vez: a nova assume e a anterior é desligada, para duas não
        escreverem juntas na mesma fila."""
        anterior = self.n._fonte
        if conectada:
            self.n._fonte = fonte
            if isinstance(anterior, VozNavegador) and anterior is not fonte:
                anterior.conexao.fechar(ASSUMIDA)
        elif anterior is fonte:
            self.n._fonte = None
        else:
            return  # saiu uma fonte que já não era a atual
        ligada = self.n._fonte is not None
        # No Silencioso, o app de voz fala e ouve; quando ele sai, o PC volta a ficar mudo e
        # com o microfone fechado (sem isto, a entrada aberta religaria o microfone do PC).
        travado = self.n.microfone_travado
        if travado:
            self.n.captura.fechar()
        self.n.captura.remota(ligada)
        if (
            self.n.modo_fala == "silencioso"
            and not travado
            and self.n.maquina.estado is not e.Estado.INATIVO
        ):
            self.n.captura.abrir()  # o app chegou no Silencioso: a entrada fechada passa a ouvi-lo
        if travado and not self.n.voz.muda:
            self.n.voz.parar()
        self.n.voz.muda = travado
        self.n.voz.destino = self.n._fonte.tocador if self.n._fonte is not None else None
        if (anterior is None) != (self.n._fonte is None):
            self.n.rostos.marcar("remoto", ligada)
        # Conectada, a voz é ao vivo (ADR 0023), menos a do app no modo chamado; trocar uma pela
        # outra (o navegador e o app) também troca o modo.
        desejado = ligada and bool(getattr(self.n._fonte, "ao_vivo", True))
        self._ligar_live(desejado and not travado)
        if desejado != self.n.maquina.ao_vivo or (anterior is None) != (self.n._fonte is None):
            self.n.eventos.put(e.AoVivo(desejado))
        if conectada and getattr(fonte, "do_app", False):
            # As fotos que esperavam o celular vão agora (um instante: o app termina de abrir).
            threading.Timer(ENTREGA_S, self.entregar_pendentes).start()

    def _ligar_live(self, ao_vivo: bool) -> None:
        """Ao vivo pelo navegador ou pelo app (o WebSocket da voz), o Live assume a conversa;
        sem ele (sem o modelo, sem a chave, a sessão que não abriu), segue o recorte de sempre."""
        live = getattr(self.n, "live", None)
        if live is None:
            return
        fonte = self.n._fonte
        antes = live.ativo
        if ao_vivo and isinstance(fonte, VozNavegador) and live.disponivel:
            if live.fonte is not fonte and not live.ligar(fonte):
                log.warning("Live não abriu (%s): a voz ao vivo usa o recorte", live.erro)
        elif live.ativo:
            live.desligar()
        if live.ativo != antes and hasattr(self.n, "aplicar_via_rapida"):
            # A via rápida só no Live (ADR 0042, etapa 2): o motor entra e sai com ele, sem
            # reiniciar o cérebro completo; em segundo plano, para a voz não esperar o motor subir.
            threading.Thread(
                target=self.n.aplicar_via_rapida, name="via-rapida-live", daemon=True
            ).start()

    def _quadro_remoto(self, fonte: Any, quadro: bytes) -> None:
        ponte = getattr(self.n, "ponte_ligacao", None)
        if ponte is not None and ponte.ativa and ponte.voz is fonte:
            ponte.enviar(quadro)  # numa ligação (ADR 0066): a sua voz vai para a pessoa
            return
        if fonte is not self.n._fonte or self.n.microfone_travado:
            return
        live = getattr(self.n, "live", None)
        if not getattr(fonte, "do_app", False):
            eco_midia.obter(self.n).gravar_microfone(quadro)
        if live is not None and live.ativo and live.fonte is fonte:
            live.receber(quadro)  # o Live ouve sem parar, inclusive com o Zé falando
        else:
            self.n.captura.receber(quadro)

    def voz_pelo_navegador(self, conexao: Conexao, taxa: int) -> None:
        """O botão "Conectar voz" do navegador abriu o canal de voz pelo HTTPS do painel (roteiro,
        passo 4.2); fica aqui, na thread da conexão, até ela fechar."""
        if self.n.modo_fala == "silencioso":
            log.info("voz pelo navegador: recusada no modo Silencioso")
            conexao.fechar()
            return
        voz = VozNavegador(conexao, taxa)
        log.info("voz pelo navegador: conectada (%d Hz)", voz.taxa)
        eco_midia.obter(self.n).ligar("navegador")
        self.n._fonte_remota(voz, True)
        try:
            voz.ouvir(lambda quadro: self.n._quadro_remoto(voz, quadro))
        finally:
            eco_midia.obter(self.n).desligar("navegador")
            self.n._fonte_remota(voz, False)
            log.info("voz pelo navegador: desconectada")

    def voz_pelo_app(
        self, conexao: Conexao, taxa: int, modo: str, aparelho: dict[str, Any]
    ) -> None:
        """O app de voz do Android (`zervis/portal/voz_app.py`): o celular bloqueado, no bolso.
        No modo chamado, o Zé trata o áudio como o do microfone do PC ("Ei Zé" e o botão do
        fone); ao vivo, como o navegador. Vale também no Silencioso, que é do PC: conectar o app
        já é pedir para falar com o Zé (26/10/2026)."""
        voz = VozNavegador(conexao, taxa, ao_vivo=modo == "ao_vivo", do_app=True)
        log.info("app de voz: %s conectado (%s, %d Hz)", aparelho.get("nome"), modo, voz.taxa)
        self.n._fonte_remota(voz, True)
        self.n._leads_ao_celular()  # os leads que já esperam resposta (ADR 0053)

        def controle(mensagem: dict[str, object]) -> None:
            if voz is not self.n._fonte:
                return
            tipo, lead = mensagem.get("tipo"), str(mensagem.get("id", ""))[:16]
            if tipo == "apertar" and not self.n.microfone_travado:
                self.n.eventos.put(e.Apertou())
            elif tipo == "soltar":
                self.n.eventos.put(e.Soltou())
            elif tipo == "whatsapp_ouvir":  # os botões da notificação do lead
                self.n.ouvir_lead(lead)
            elif tipo == "whatsapp_visto":
                self.n.dispensar_lead(lead)
            elif tipo in ("ligacao_atender", "ligacao_recusar"):  # a notificação da ligação
                threading.Thread(
                    target=self.n.decidir_ligacao, args=(tipo == "ligacao_atender",),
                    name="ligacao-decidir", daemon=True,
                ).start()  # fmt: skip
            elif tipo == "ligacao_encerrar":
                threading.Thread(
                    target=self.n.encerrar_ligacao, name="ligacao-encerrar", daemon=True
                ).start()

        try:
            voz.ouvir(lambda quadro: self.n._quadro_remoto(voz, quadro), controle)
        finally:
            self.n._fonte_remota(voz, False)
            log.info("app de voz: desconectado")

    def imagem_ao_aparelho(
        self,
        caminho: Path,
        titulo: str,
        texto: str = "",
        salvar: bool = False,
        guardar: bool = False,
    ) -> str:
        """Mostra uma imagem a quem fala de outro aparelho (ADR 0086): "celular" (o app de voz,
        numa notificação), "navegador" (sobre o painel) ou "" (ninguém conectado: quem fala
        está no PC, ou a imagem não foi)."""
        fonte = getattr(self.n, "_fonte", None)
        entregue = ""
        if isinstance(fonte, VozNavegador):
            entregue = self._enviar_imagem(fonte, caminho, titulo, texto, salvar)
        if entregue != "celular" and guardar and (fila := getattr(self.n, "fila_celular", None)):
            # O app não estava: a foto espera e vai quando ele conectar (ADR 0087).
            fila.guardar(caminho, titulo, texto)
        return entregue

    @staticmethod
    def _enviar_imagem(fonte: Any, caminho: Path, titulo: str, texto: str, salvar: bool) -> str:
        try:
            jpeg = caminho.read_bytes()
            quando = caminho.stat().st_mtime
        except OSError:
            return ""
        ident = hashlib.sha256(str(caminho).encode()).hexdigest()[:12]
        if not fonte.imagem(jpeg, titulo, texto, salvar=salvar, quando=quando, ident=ident):
            return ""
        return "celular" if fonte.do_app else "navegador"

    def entregar_pendentes(self) -> int:
        """As fotos que esperavam o app, agora que ele conectou, na ordem em que foram tiradas."""
        fila = getattr(self.n, "fila_celular", None)
        fonte = getattr(self.n, "_fonte", None)
        if fila is None or not isinstance(fonte, VozNavegador) or not fonte.do_app:
            return 0
        entregues: int = fila.entregar(
            lambda f: (
                self._enviar_imagem(
                    fonte, Path(f["caminho"]), f["titulo"], f.get("texto", ""), True
                )
                == "celular"
            )
        )
        if entregues:
            log.info("celular: %d foto(s) que esperavam o app foram entregues", entregues)
        return entregues

    def estado_remoto(self) -> dict[str, Any]:
        rede = remoto.rede(self.n.portal.porta if self.n.portal else 0).para_tela()
        endereco = self.n.tunel.endereco
        qr = (
            segno.make(endereco, error="m").svg_inline(
                scale=5, dark="#070c11", light="#ffffff", border=2
            )
            if endereco
            else ""
        )
        return {
            **rede,
            "senha": self.n.acesso.tem_senha,
            "codigo": self.n.acesso.tem_codigo,
            "aparelhos": self.n.acesso.aparelhos(),
            "lista": self.n.acesso.lista(),
            "tunel": {
                "ativo": self.n.tunel.ativo,
                "endereco": endereco,
                "qr": qr,
                "fixo": tunel.fixo(),
                "porta": self.n.portal.porta if self.n.portal else 0,
            },
        }

    def _aparelho_entrou(self, nome: str) -> None:
        """Quem entra de outro aparelho não passa em silêncio: aviso na tela e, se o modo de
        fala deixar, falado."""
        texto = f"Um aparelho entrou no painel: {nome}."
        log.warning("painel: %s", texto)
        self.n._na_linha("aviso", texto)
        if modo_fala.falar(modo_fala.efetivo(self.n), "urgente"):
            self.n.eventos.put(e.Aviso(texto))

    def _tunel_pronto(self, endereco: str) -> None:
        if self.n.portal is not None:
            self.n.portal.permitir(urlsplit(endereco).netloc)

    def _tunel_caiu(self, endereco: str) -> None:
        if self.n.portal is not None:
            self.n.portal.proibir(urlsplit(endereco).netloc)

    def _subir_tunel(self) -> None:
        if self.n.portal is None:
            return
        try:
            self.n.tunel.iniciar(self.n.portal.porta, tunel.garantir())
        except (PrepararErro, OSError) as erro:
            log.warning("túnel não subiu: %s", erro)

    def ativar_tunel(self) -> str:
        """Acesso de qualquer lugar, sem nada no celular além do navegador (Cloudflare)."""
        if self.n.portal is None:
            raise remoto.RemotoErro("Painel indisponível.")
        if not (self.n.acesso.tem_senha and self.n.acesso.tem_codigo):
            raise remoto.RemotoErro("Defina a senha e ligue o código do autenticador antes.")
        try:
            self.n.tunel.iniciar(self.n.portal.porta, tunel.garantir())
        except (PrepararErro, OSError) as erro:
            raise remoto.RemotoErro("Não consegui baixar o túnel do Cloudflare.") from erro
        tunel.escolher(True)
        for _ in range(150):  # o endereço sai em alguns segundos
            if self.n.tunel.endereco or not self.n.tunel.ativo:
                break
            time.sleep(0.1)
        if not self.n.tunel.endereco:
            raise remoto.RemotoErro("O túnel não respondeu. Tente de novo em instantes.")
        return "Acesso de qualquer lugar ativo."

    def fixar_tunel(self, colado: str, digitado: str) -> str:
        """O túnel fixo, num domínio da pessoa no Cloudflare: guarda o token, troca o túnel e
        confere se o endereço chega mesmo a este painel. Se o túnel novo não conectar, faz
        rollback automático para o anterior para nunca trancar quem acessa uma VPS remota."""
        if self.n.portal is None:
            raise remoto.RemotoErro("Painel indisponível.")
        if not (self.n.acesso.tem_senha and self.n.acesso.tem_codigo):
            raise remoto.RemotoErro("Defina a senha e ligue o código do autenticador antes.")
        anterior = tunel.snapshot_config()
        estava_ativo = self.n.tunel.ativo or tunel.escolhido()
        try:
            endereco = tunel.guardar_fixo(colado, digitado)
        except tunel.TunelErro as erro:
            raise remoto.RemotoErro(str(erro)) from None
        self._trocar_tunel()
        for _ in range(300):  # o túnel fixo conecta em poucos segundos
            if self.n.tunel.endereco or not self.n.tunel.ativo:
                break
            time.sleep(0.1)
        if not self.n.tunel.endereco:
            tunel.restaurar_config(anterior)
            if estava_ativo:
                with contextlib.suppress(remoto.RemotoErro, OSError):
                    self._trocar_tunel()
            else:
                self.n.tunel.parar()
            raise remoto.RemotoErro(
                "O túnel não conectou ao Cloudflare; mantive a configuração anterior. "
                "Confira se colou o token ou comando do túnel certo."
            )
        if not chega_ao_painel(endereco):
            porta = self.n.portal.porta
            return (
                f"O túnel conectou, mas {endereco} ainda não chega ao Zé. No Cloudflare, o "
                f"endereço público do túnel precisa apontar para HTTP 127.0.0.1:{porta}."
            )
        return f"Endereço fixo ativo: {endereco}."

    def tunel_rapido(self) -> str:
        """Volta ao endereço automático (trycloudflare), que muda a cada reinício."""
        tunel.esquecer_fixo()
        if self.n.tunel.ativo or tunel.escolhido():
            self._trocar_tunel()
        return "De volta ao endereço automático."

    def _trocar_tunel(self) -> None:
        """Para o túnel em uso e sobe o escolhido agora (o registro do anterior não vale)."""
        if self.n.portal is None:
            raise remoto.RemotoErro("Painel indisponível.")
        antigo = self.n.tunel.endereco
        self.n.tunel.parar()
        if antigo:
            self.n.portal.proibir(urlsplit(antigo).netloc)
        try:
            self.n.tunel.iniciar(self.n.portal.porta, tunel.garantir())
        except (PrepararErro, OSError) as erro:
            raise remoto.RemotoErro("Não consegui baixar o túnel do Cloudflare.") from erro
        tunel.escolher(True)

    def desativar_tunel(self) -> str:
        tunel.escolher(False)
        endereco = self.n.tunel.endereco
        self.n.tunel.parar()
        if self.n.portal is not None and endereco:
            self.n.portal.proibir(urlsplit(endereco).netloc)
        return "Acesso de qualquer lugar desativado."

    def ativar_remoto(self) -> str:
        """Publica o painel e a sala de voz na rede privada (Voz > Acesso pelo celular)."""
        if self.n.portal is None:
            raise remoto.RemotoErro("Painel indisponível.")
        if not self.n.acesso.tem_senha:
            raise remoto.RemotoErro("Defina a senha de acesso antes de ativar.")
        rede = remoto.rede(self.n.portal.porta)
        if not rede.conectado:
            raise remoto.RemotoErro("Tailscale desconectado neste computador.")
        remoto.ativar(self.n.portal.porta, self.n.livekit.porta)
        self.n.portal.permitir(rede.nome)
        self._rede_remota = (rede.ip, rede.casa)
        if self.n.remota is not None:
            self.n.livekit.reiniciar(rede.ip, rede.casa)
        log.info("acesso pelo celular: %s", rede.endereco)
        return "Acesso pelo celular ativo."

    def desativar_remoto(self) -> str:
        rede = remoto.rede(self.n.portal.porta if self.n.portal else 0)
        remoto.desativar()
        if self.n.portal is not None and rede.nome:
            self.n.portal.proibir(rede.nome)
        self._rede_remota = ("", "")
        if self.n.remota is not None:
            self.n.livekit.reiniciar("")
        return "Acesso pelo celular desativado."

    def token_voz_remota(self) -> dict[str, str]:
        """Um token curto para o navegador entrar na sala e falar com o Zé."""
        if not self._garantir_voz_remota() or self.n.remota is None:
            raise ValueError("Voz remota indisponível.")
        chave, segredo = servidor_livekit.credenciais()
        identidade = f"pessoa-{secrets.token_hex(4)}"
        return {
            "url": self.n.livekit.url,
            "token": servidor_livekit.token(chave, segredo, identidade, usuario.PERFIL.rotulo),
        }


def chega_ao_painel(endereco: str, abrir: Any = urllib.request.urlopen) -> bool:
    """O endereço público responde com o manifesto deste painel (aberto sem entrar)."""
    try:
        with abrir(f"{endereco}/manifest.webmanifest", timeout=10) as resposta:
            return "Zérvis" in resposta.read(4096).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError):
        return False
