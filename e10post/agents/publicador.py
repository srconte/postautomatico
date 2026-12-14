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
    return db.salvar(p)


def publicar_pendentes() -> list[db.Post]:
    agora = datetime.now(settings().fuso).isoformat()
    return [publicar_post(p) for p in db.prontos_para_publicar(agora)]
