"""Orquestrador: coordena os agentes para produzir o conteúdo de um dia.

Estrategista -> Redator -> Revisor -> Designer -> (Editor de Vídeo) -> fila
"""
from __future__ import annotations

import logging
import shutil
from datetime import date, datetime, timedelta

from . import db
from .agents import banco_imagens, designer, editor_video, estrategista, redator, revisor
from .config import agenda, marca, settings

log = logging.getLogger(__name__)


def _pasta(dia: date, nome: str):
    return settings().dir_midia / dia.isoformat() / nome


def _busca(slide, i: int, visual: dict) -> str:
    padrao = visual.get("buscas_padrao") or []
    return slide.busca_imagem or (padrao[i % len(padrao)] if padrao else "")


def escolher_estilo(post: db.Post) -> str:
    estilos = marca().get("visual", {}).get("estilos") or ["gradiente"]
    return estilos[(post.id or 0) % len(estilos)]


def renderizar(post: db.Post, conteudo: redator.Conteudo) -> db.Post:
    """(Re)gera as artes e o vídeo de um post a partir do conteúdo."""
    dia = datetime.fromisoformat(post.agendado_para).date()
    pasta = _pasta(dia, f"{post.id:05d}_{post.formato}")
    if pasta.exists():
        shutil.rmtree(pasta)
    visual = marca().get("visual", {})
    estilo = post.conteudo.get("estilo") or escolher_estilo(post)
    post.conteudo["estilo"] = estilo

    fotos: list = []
    if estilo == "foto" and visual.get("usar_fotos", True) and banco_imagens.disponivel():
        usadas: set[str] = set()
        qtd = 1 if post.formato == "carrossel" else len(conteudo.slides)
        fotos = [banco_imagens.buscar_foto(_busca(s, i, visual), True, usadas)
                 for i, s in enumerate(conteudo.slides[:qtd])]
    artes = designer.criar_artes(conteudo, post.formato, pasta, estilo, fotos)
    midias = list(artes)
    if post.formato == "reel":
        cenas = [editor_video.Cena(imagem=a) for a in artes]
        if visual.get("usar_videos") and banco_imagens.disponivel():
            usados: set[str] = set()
            textos = designer.legendas_video(conteudo, pasta)
            for i, (c, s) in enumerate(zip(cenas, conteudo.slides)):
                c.video = banco_imagens.buscar_video(_busca(s, i, visual), usados)
                c.texto = textos[i]
        midias.append(editor_video.montar_cenas(cenas, pasta / "reel.mp4"))
    post.midias = [m.relative_to(settings().dir_midia).as_posix() for m in midias]
    post.titulo, post.legenda = conteudo.titulo, conteudo.legenda
    post.conteudo = {**post.conteudo, **conteudo.model_dump()}
    return db.salvar(post)


def _status_pos_revisao(post: db.Post, parecer) -> None:
    post.revisao = "\n".join(parecer.problemas)
    if not parecer.aprovado:
        post.status = db.AGUARDANDO
        post.revisao = "REPROVADO PELO REVISOR:\n" + post.revisao
    else:
        post.status = db.AGUARDANDO if settings().aprovacao_manual else db.APROVADO


def produzir(pauta: estrategista.Pauta, dia: date) -> db.Post:
    quando = estrategista.horario_para_iso(dia, pauta.horario)
    conteudo = redator.escrever(pauta)
    conteudo, parecer = revisor.revisar(pauta.formato, conteudo)
    post = db.salvar(db.Post(plataforma=pauta.plataforma, formato=pauta.formato, pilar=pauta.pilar,
                             agendado_para=quando, titulo=conteudo.titulo,
                             conteudo={"tema": pauta.tema, "angulo": pauta.angulo, "referencia": pauta.referencia}))
    _status_pos_revisao(post, parecer)
    return renderizar(post, conteudo)


def refazer_com_ia(post: db.Post, instrucao: str = "") -> db.Post:
    """Pede ao Redator uma nova versão do post (mesmo horário/formato)."""
    c = post.conteudo
    pauta = estrategista.Pauta(plataforma=post.plataforma, formato=post.formato, pilar=post.pilar,
                               horario=post.agendado_para[11:16], tema=c.get("tema", ""),
                               angulo=(c.get("angulo", "") + (f"\nPEDIDO DO GESTOR: {instrucao}" if instrucao else "")),
                               referencia=c.get("referencia", ""))
    conteudo = redator.escrever(pauta)
    conteudo, parecer = revisor.revisar(post.formato, conteudo)
    _status_pos_revisao(post, parecer)
    return renderizar(post, conteudo)


def conteudo_do_post(post: db.Post) -> redator.Conteudo:
    c = post.conteudo
    return redator.Conteudo(titulo=post.titulo, slides=c.get("slides", []), legenda=post.legenda,
                            hashtags=c.get("hashtags", []))


def importar_reposts(dia: date) -> list[db.Post]:
    """Vídeos com autorização do criador colocados em data/repost_autorizado/.

    Para cada video.mp4, crie video.txt com:  1ª linha = crédito (ex: @criador),
    demais linhas = legenda. Sempre exige aprovação manual no painel.
    """
    origem = settings().dir_dados / "repost_autorizado"
    criados = []
    for mp4 in sorted(origem.glob("*.mp4")):
        txt = mp4.with_suffix(".txt")
        linhas = txt.read_text(encoding="utf-8").splitlines() if txt.exists() else []
        if not linhas:
            log.warning("Repost %s ignorado: falta o arquivo .txt com o crédito do autor", mp4.name)
            continue
        credito, legenda = linhas[0].strip(), "\n".join(linhas[1:]).strip()
        destino = _pasta(dia, "repost") / mp4.name
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(mp4), destino)
        txt.unlink()
        post = db.Post(plataforma="instagram", formato="reel", pilar="repost_autorizado",
                       agendado_para=estrategista.horario_para_iso(dia, agenda().get("horario_repost", "21:00")),
                       titulo=f"Repost {credito}", legenda=f"{legenda}\n\n🎥 Créditos: {credito}".strip(),
                       midias=[destino.relative_to(settings().dir_midia).as_posix()],
                       conteudo={"hashtags": []}, status=db.AGUARDANDO,
                       revisao="Repost: confirme que você tem autorização do criador.")
        criados.append(db.salvar(post))
    return criados


def gerar_dia(dia: date | None = None, incluir_passados: bool = False) -> list[db.Post]:
    agora = datetime.now(settings().fuso)
    dia = dia or agora.date()
    log.info("Gerando conteúdo de %s", dia)
    feitos: list[db.Post] = []
    for pauta in estrategista.planejar(dia):
        quando = estrategista.horario_para_iso(dia, pauta.horario)
        if db.existe_no_dia(pauta.plataforma, pauta.formato, quando):
            continue
        if not incluir_passados and datetime.fromisoformat(quando) < agora:
            continue  # horário já passou
        try:
            feitos.append(produzir(pauta, dia))
        except Exception:  # um post com problema não derruba o dia inteiro
            log.exception("Falha produzindo %s %s", pauta.formato, pauta.horario)
    feitos += importar_reposts(dia)
    log.info("%d posts criados para %s", len(feitos), dia)
    return feitos


def amanha() -> date:
    return datetime.now(settings().fuso).date() + timedelta(days=1)
