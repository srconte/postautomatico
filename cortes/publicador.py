"""Agenda e publica: cada corte aprovado sai uma única vez, na sua vaga."""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta

from . import db, youtube
from .config import POR_PESSOA, settings

log = logging.getLogger(__name__)
ATRASO_MAXIMO = timedelta(hours=1)


def proximas_vagas(n: int = 1, depois: datetime | None = None, pessoa: str = "", menos: int | None = None) -> list[str]:
    """Próximos horários livres da sua agenda. Com `pessoa`, pula os dias que já têm o máximo dela (sem contar o corte `menos`)."""
    s = settings()
    depois = depois or db.agora() + timedelta(minutes=10)
    agenda, vagas = [x for x in db.agenda() if x[0] != menos], []
    ocupados, dela = {quando for _, quando, _ in agenda}, Counter(quando[:10] for _, quando, quem in agenda if pessoa and quem == pessoa)
    for i in range(730):
        dia = depois.date() + timedelta(days=i)
        for h in s.lista_horarios:
            quando = datetime.fromisoformat(f"{dia}T{h}:00").replace(tzinfo=s.fuso)
            if quando > depois and quando.isoformat() not in ocupados and dela[str(dia)] < POR_PESSOA:
                vagas.append(quando.isoformat())
                dela[str(dia)] += bool(pessoa)
                if len(vagas) == n:
                    return vagas
    return vagas


def _vaga_para(c: db.Corte) -> str:
    v = db.video(c.video_id)
    return proximas_vagas(pessoa=db.pessoa(v.opcoes) if v else "", menos=c.id)[0]


def tem_vaga(dias: int, pessoa: str = "") -> bool:
    """Ainda cabe um Short (dessa pessoa) nos próximos dias?"""
    return datetime.fromisoformat(proximas_vagas(pessoa=pessoa)[0]) < db.agora() + timedelta(days=dias)


def aprovar(c: db.Corte) -> db.Corte:
    """Aprova e, se não tiver data futura, põe na próxima vaga livre."""
    if not c.agendado_para or datetime.fromisoformat(c.agendado_para) <= db.agora():
        c.agendado_para = _vaga_para(c)
    c.status, c.tentativas, c.erro = db.APROVADO, 0, ""
    return db.salvar(c)


def publicar(c: db.Corte) -> db.Corte:
    if not db.reservar_para_publicar(c.id):
        return db.corte(c.id) or c  # outro processo já está enviando
    c.status = db.PUBLICANDO
    try:
        video = settings().dir_cortes / c.arquivo
        if not c.arquivo or not video.exists():
            c.tentativas = 3
            raise RuntimeError("o arquivo deste corte não está mais no servidor. Crie o corte de novo.")
        if settings().tiktok_ligado and not settings().modo_teste:
            db.tiktok_pedir(c.id)   # vai junto, mas um não atrapalha o outro
        c.id_externo, c.link = youtube.YouTube().publicar(c, video)
        c.status, c.erro, c.publicado_em = db.PUBLICADO, "", db.agora().isoformat()
        log.info("Publicado #%s %s", c.id, c.link)
    except Exception as e:  # noqa: BLE001 - qualquer falha fica escrita no corte
        c.tentativas += 1
        c.erro = str(e)[:800]
        c.status = db.ERRO if c.tentativas >= 3 else db.APROVADO
        log.exception("Falha ao publicar #%s", c.id)
    return db.salvar(c)


def publicar_pendentes() -> list[db.Corte]:
    """Roda a cada minuto. O que ficou para trás (sistema desligado, canal sem confirmar) volta para uma vaga livre:
    nunca despeja vários Shorts de uma vez."""
    if settings().falta_para_publicar():
        return []
    agora, feitos = db.agora(), []
    for c in db.vencidos(agora.isoformat()):
        if c.tentativas == 0 and agora - datetime.fromisoformat(c.agendado_para) > ATRASO_MAXIMO:
            c.agendado_para = _vaga_para(c)
            db.salvar(c)
        elif not feitos:
            feitos.append(publicar(c))
    return feitos
