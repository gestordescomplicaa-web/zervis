"""Ações da página Marketing: carrosséis, marca/fotos e comentários/direct do Instagram."""

import base64
import io
from typing import Any

from zervis import atividade, marca, marketing_posts
from zervis.portal.acoes.pagina import Pagina
from zervis.portal.servidor import PedidoInvalido
from zervis.redes import instagram_comentarios, instagram_direct, instagram_webhook
from zervis.redes.instagram import InstagramErro


class AcoesMarketing(Pagina):
    dependencias = ("sessoes", "jobs")

    def marketing(self) -> dict[str, Any]:
        return {
            "posts": [marketing_posts.PADRAO.para_tela(p) for p in marketing_posts.PADRAO.listar()],
            "comentarios": self._comentarios(),
            "marca": self._marca(),
        }

    # --- os comentários do Instagram viram conversa no direct (ADR 0118) --------------------

    def _comentarios(self) -> dict[str, Any]:
        c = instagram_comentarios.PADRAO
        e = c.estado()
        d = instagram_direct.PADRAO.estado()
        campos = ("etapa", "resumo", "motivo", "pausado", "respostas")
        contatos = [
            {"usuario": u, **{k: x.get(k) for k in campos}}
            for u, x in sorted(d["contatos"].items())
        ]
        w = instagram_webhook.PADRAO.estado()
        base = marketing_posts.endereco_publico()
        return {
            "avisos": {
                "configurado": w["configurado"],
                "recebendo": w["configurado"] and bool(w["ultimo"]),
                "ultimo": w["ultimo"],
                "recusados": w["recusados"],
                "endereco": f"{base}{instagram_webhook.CAMINHO}" if base else "",
                "verificacao": w["verificacao"],
            },
            "direct": {
                "ligado": d["ligado"],
                "link": d["link"],
                "como": d["como"],
                "contatos": contatos,
            },
            "ligado": e["ligado"],
            "conectado": marketing_posts.PADRAO.instagram.conectado,
            "contatos": len(e["contatos"]),
            "ignoradas": e["ignoradas"],
            "recentes": [
                {k: x.get(k) for k in ("autor", "texto", "quando", "publico", "direct", "erro")}
                for x in c.recentes(8)
            ],
        }

    def ligar_comentarios(self, dados: dict[str, Any]) -> dict[str, Any]:
        ligado = dados.get("ligado") is True
        if ligado and not marketing_posts.PADRAO.instagram.conectado:
            raise PedidoInvalido("Conecte o Instagram em Redes sociais.")
        instagram_comentarios.PADRAO.ligar(ligado)
        atividade.PADRAO.registrar(
            "execucao",
            "Respostas aos comentários do Instagram " + ("ligadas" if ligado else "desligadas"),
            origem="painel",
        )
        return {**self.marketing(), "aviso": "Ligado." if ligado else "Desligado."}

    def ignorar_contas(self, dados: dict[str, Any]) -> dict[str, Any]:
        """As contas que nunca recebem resposta automática (amigos, família)."""
        try:
            contas = instagram_comentarios.PADRAO.ignorar(str(dados.get("contas", ""))[:20000])
        except InstagramErro as erro:
            raise PedidoInvalido(str(erro)) from erro
        return {"comentarios": self._comentarios(), "aviso": "Salvo.", "contas": contas}

    def guardar_avisos(self, dados: dict[str, Any]) -> dict[str, Any]:
        """Os avisos na hora (ADR 0122): a chave secreta do app da Meta e a assinatura da conta."""
        if not marketing_posts.PADRAO.instagram.conectado:
            raise PedidoInvalido("Conecte o Instagram em Redes sociais.")
        try:
            instagram_webhook.PADRAO.guardar(str(dados.get("segredo", "")))
        except InstagramErro as erro:
            raise PedidoInvalido(str(erro)) from erro
        atividade.PADRAO.registrar(
            "execucao", "Avisos do Instagram na hora configurados", origem="painel"
        )
        return {**self.marketing(), "aviso": "Salvo."}

    def remover_avisos(self, _dados: dict[str, Any]) -> dict[str, Any]:
        instagram_webhook.PADRAO.esquecer()
        return {**self.marketing(), "aviso": "Removido."}

    def ajustar_direct(self, dados: dict[str, Any]) -> dict[str, Any]:
        """A conversa no direct (ADR 0119): ligada, o link de agendamento e o como conversar."""
        try:
            instagram_direct.PADRAO.ajustar(
                dados.get("ligado") is True, str(dados.get("link", "")), str(dados.get("como", ""))
            )
        except InstagramErro as erro:
            raise PedidoInvalido(str(erro)) from erro
        atividade.PADRAO.registrar(
            "execucao", "Conversa no direct do Instagram ajustada", origem="painel"
        )
        return {**self.marketing(), "aviso": "Salvo."}

    def devolver_direct(self, dados: dict[str, Any]) -> dict[str, Any]:
        instagram_direct.PADRAO.devolver(str(dados.get("usuario", "")))
        return {**self.marketing(), "aviso": "O Zé volta a conversar com esse contato."}

    # --- o Instagram: a marca e os posts (ADR 0093) ---------------------------------------

    def _marca(self) -> dict[str, Any]:
        salva = marca.ler_salva()
        return {
            "nome": salva.nome,
            "arroba": salva.instagram,
            "atual": dict(salva.cores),
            "instagram": marketing_posts.PADRAO.instagram.conectado,
            "publicavel": bool(marketing_posts.PADRAO.endereco()),
        }

    def _posts(self, fazer: Any) -> Any:
        try:
            return fazer()
        except marketing_posts.PostErro as erro:
            raise PedidoInvalido(str(erro)) from erro

    def guardar_paleta(self, dados: dict[str, Any]) -> dict[str, Any]:
        cruas = dados.get("cores")
        cores: dict[str, Any] = cruas if isinstance(cruas, dict) else {}
        nome = str(dados["nome"]) if "nome" in dados else None
        arroba = str(dados["arroba"]) if "arroba" in dados else None
        marca.salvar_paleta(cores, nome=nome, instagram=arroba)
        return {**self.marketing(), "aviso": "Salvo."}

    def criar_post(self, dados: dict[str, Any]) -> dict[str, Any]:
        self._posts(lambda: marketing_posts.PADRAO.criar(str(dados.get("tema", ""))))
        return {
            **self.marketing(),
            "aviso": "Criando o post. Aviso quando a prévia estiver pronta.",
        }

    def ver_post(self, dados: dict[str, Any]) -> dict[str, Any]:
        posts = marketing_posts.PADRAO
        post = self._posts(lambda: posts.ler(str(dados.get("id", ""))))
        return posts.para_tela(post, com_imagens=True)

    def refazer_post(self, dados: dict[str, Any]) -> dict[str, Any]:
        id_, instrucao = str(dados.get("id", "")), str(dados.get("instrucao", ""))
        self._posts(lambda: marketing_posts.PADRAO.refazer(id_, instrucao))
        return {**self.marketing(), "aviso": "Refazendo o post."}

    def publicar_post(self, dados: dict[str, Any]) -> dict[str, Any]:
        self._posts(lambda: marketing_posts.PADRAO.publicar(str(dados.get("id", ""))))
        return {**self.marketing(), "aviso": "Publicando no Instagram."}

    def descartar_post(self, dados: dict[str, Any]) -> dict[str, Any]:
        self._posts(lambda: marketing_posts.PADRAO.descartar(str(dados.get("id", ""))))
        return {**self.marketing(), "aviso": "Descartado."}

    # --- as fotos da marca (a capa dos posts) ---------------------------------------------

    def enviar_foto(self, corpo: bytes, consulta: dict[str, str]) -> dict[str, Any]:
        nome = self._posts(
            lambda: marketing_posts.PADRAO.adicionar_foto(consulta.get("nome", ""), corpo)
        )
        return {"nome": nome, "aviso": "Foto salva."}

    def fotos_da_marca(self, _dados: dict[str, Any]) -> list[dict[str, str]]:
        """As fotos, com uma miniatura cada (o painel não lê a pasta)."""
        from PIL import Image

        posts, lista = marketing_posts.PADRAO, []
        for nome in posts.fotos():
            with Image.open(io.BytesIO(posts.foto(nome))) as imagem:
                imagem.thumbnail((240, 240))
                saida = io.BytesIO()
                imagem.convert("RGB").save(saida, "JPEG", quality=80)
            miniatura = "data:image/jpeg;base64," + base64.b64encode(saida.getvalue()).decode()
            lista.append({"nome": nome, "miniatura": miniatura})
        return lista

    def remover_foto(self, dados: dict[str, Any]) -> list[dict[str, str]]:
        self._posts(lambda: marketing_posts.PADRAO.remover_foto(str(dados.get("nome", ""))))
        return self.fotos_da_marca({})
