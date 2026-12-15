"""Agente Publicador: posta o que está aprovado e chegou no horário."""
from __future__ import annotations

import logging
from datetime import datetime

from .. import db
from ..config import settings
from ..platforms import obter

log = logging.getLogger(__name__)


def legenda_final(p: db.Post) -> str:
    tags = " ".join(p.conteudo.get("hashtags", []))
    return f"{p.legenda}\n\n{tags}".strip() if p.formato != "story" else ""


def publicar_post(p: db.Post) -> db.Post:
    """Publica uma única vez: se outro processo (agendador x botão) já está enviando, não envia de novo."""
    if not db.reservar_para_publicar(p.id):
        log.info("Post #%s já está sendo publicado (ou não está aprovado); ignorando", p.id)
        return db.buscar(p.id) or p
    p.status = db.PUBLICANDO
    midias = [settings().dir_midia / m for m in p.midias]
    if p.formato == "reel":
        midias = [m for m in midias if m.suffix == ".mp4"]
    try:
        r = obter(p.plataforma).publicar(p.formato, midias, legenda_final(p), titulo=p.titulo)
        p.status, p.id_externo, p.link, p.erro = db.PUBLICADO, r.id_externo, r.link, ""
        p.publicado_em = datetime.now(settings().fuso).isoformat()
        log.info("Publicado #%s (%s %s) %s", p.id, p.plataforma, p.formato, r.link)
    except Exception as e:  # noqa: BLE001 - registramos qualquer falha no post
        p.tentativas += 1
        p.erro = str(e)[:1000]
        p.status = db.ERRO if p.tentativas >= 3 else db.APROVADO
        log.exception("Falha ao publicar #%s", p.id)
    p = db.salvar(p)
    if p.status == db.PUBLICADO and p.plataforma == "instagram" and p.formato == "reel":
        try:
            garantir_copias(p)
        except Exception:  # noqa: BLE001 - o Reel já saiu; a cópia não pode derrubar nada
            log.exception("Falha preparando o YouTube/TikTok do Reel #%s", p.id)
    return p


def _destinos_video() -> list[str]:
    """Para onde todo Reel também vai: YouTube sempre que a conta estiver conectada; TikTok se ligado."""
    from ..config import agenda
    destinos = []
    for plat in ("youtube", "tiktok"):
        ligado = bool((agenda().get(plat) or {}).get("ativo"))
        if ligado or (plat == "youtube" and settings().youtube_refresh_token):
            destinos.append(plat)
    return destinos


def garantir_copias(reel: db.Post) -> list[db.Post]:
    """O Reel saiu no Instagram: o mesmo vídeo vai para o YouTube/TikTok logo em seguida.

    Cria a cópia se ela não existir (Reel feito à mão, refeito, etc.) e aprova as que estavam esperando.
    """
    from ..agents import estrategista
    from ..orquestrador import _clonar_video
    agora = datetime.now(settings().fuso).replace(microsecond=0).isoformat()
    copias = [c for c in db.listar(limite=2000) if c.conteudo.get("copia_do_post") == reel.id]
    feitas = []
    for plat in _destinos_video():
        minhas = [c for c in copias if c.plataforma == plat]
        if not minhas:
            pauta = estrategista.Pauta(plataforma=plat, formato="reel", pilar=reel.pilar, horario=agora[11:16],
                                       reaproveitar=True)
            minhas = [_clonar_video(reel, pauta, agora)]
            log.info("Reel #%s: criada a cópia para %s", reel.id, plat)
        for c in minhas:
            if c.status in (db.PUBLICADO, db.PUBLICANDO):
                continue
            c.status, c.tentativas, c.erro = db.APROVADO, 0, ""
            c.titulo, c.legenda = reel.titulo, reel.legenda
            c.conteudo["hashtags"] = reel.conteudo.get("hashtags", [])
            if c.agendado_para > agora:
                c.agendado_para = agora  # sai junto com o Reel (no próximo minuto)
            feitas.append(db.salvar(c))
    return feitas


def publicar_pendentes() -> list[db.Post]:
    agora = datetime.now(settings().fuso).isoformat()
    return [publicar_post(p) for p in db.prontos_para_publicar(agora)]


def reels_recentes_sem_copia(horas: int = 48) -> int:
    """Reels publicados nas últimas horas que não foram para o YouTube/TikTok: manda agora."""
    from datetime import timedelta
    limite = (datetime.now(settings().fuso) - timedelta(hours=horas)).isoformat()
    n = 0
    for p in db.listar(db.PUBLICADO, limite=200):
        if p.plataforma == "instagram" and p.formato == "reel" and (p.publicado_em or "") >= limite:
            n += len(garantir_copias(p))
    return n
