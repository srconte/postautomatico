"""Tarefas com hora marcada (rodam junto com o painel)."""
from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import busca, desempenho, oficina, publicador, radar, tiktok
from .config import settings

log = logging.getLogger(__name__)


def _seguro(nome, fn):
    def rodar():
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            log.warning("Tarefa %s: %s", nome, e)
    return rodar


def _medir() -> None:
    if settings().youtube_refresh_token and settings().canal_confirmado:
        desempenho.atualizar()
        oficina.limpar()   # o que o YouTube já confirmou no ar sai da VPS


def _radar() -> None:
    if settings().youtube_refresh_token:
        radar.atualizar()


def _buscar() -> None:
    if busca.automatico():
        oficina.chamar()


def iniciar() -> BackgroundScheduler:
    fuso = settings().fuso
    sched = BackgroundScheduler(timezone=fuso)
    sched.add_job(_seguro("publicar", publicador.publicar_pendentes), "interval", minutes=1, max_instances=1, coalesce=True)
    sched.add_job(_seguro("tiktok", tiktok.trabalhar), "interval", minutes=1, max_instances=1, coalesce=True)
    sched.add_job(_seguro("medir", _medir), "interval", hours=1)
    sched.add_job(_seguro("radar", _radar), CronTrigger(hour=8, minute=20, timezone=fuso))
    sched.add_job(_seguro("busca", _buscar), "interval", hours=1, max_instances=1, coalesce=True)
    sched.add_job(_seguro("limpeza", oficina.limpar), CronTrigger(hour=4, minute=10, timezone=fuso))
    sched.add_job(_seguro("limpeza", oficina.limpar))
    sched.start()
    return sched
