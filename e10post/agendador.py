"""Rotina diária (roda junto com o painel web)."""
from __future__ import annotations

import logging
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import db
from .agents import cacador, publicador
from .config import agenda, settings
from .orquestrador import amanha, gerar_dia

log = logging.getLogger(__name__)


def _hm(txt: str) -> tuple[int, int]:
    h, m = txt.split(":")
    return int(h), int(m)


def _seguro(nome, fn, *a):
    try:
        return fn(*a)
    except Exception:
        log.exception("Erro na tarefa %s", nome)


def iniciar() -> BackgroundScheduler:
    s = settings()
    ag = agenda()
    sched = BackgroundScheduler(timezone=s.fuso)

    h, m = _hm(ag.get("hora_tendencias", "19:00"))
    sched.add_job(lambda: _seguro("tendencias", cacador.cacar), CronTrigger(hour=h, minute=m), id="tendencias")

    h, m = _hm(ag.get("hora_geracao", "20:00"))
    sched.add_job(lambda: _seguro("gerar", gerar_dia, amanha()), CronTrigger(hour=h, minute=m), id="gerar")

    sched.add_job(lambda: _seguro("publicar", publicador.publicar_pendentes), "interval", minutes=1, id="publicar")

    # Ao iniciar: se ainda não existe nada para hoje, gera agora (recupera dias perdidos)
    hoje = datetime.now(s.fuso).date().isoformat()
    if not any(p.agendado_para.startswith(hoje) for p in db.listar(limite=50)):
        sched.add_job(lambda: _seguro("gerar_hoje", gerar_dia, None), id="gerar_hoje")

    sched.start()
    log.info("Agendador iniciado: %s", [j.id for j in sched.get_jobs()])
    return sched
