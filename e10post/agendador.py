"""Rotina diária (roda junto com o painel web)."""
from __future__ import annotations

import logging
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import db
from .agents import analista, cacador, publicador
from .config import agenda, settings
from .orquestrador import amanha, gerar_dia, limpar_publicados

log = logging.getLogger(__name__)


def _hm(txt: str) -> tuple[int, int]:
    h, m = txt.split(":")
    return int(h), int(m)


def _seguro(nome, fn, *a):
    try:
        return fn(*a)
    except Exception:
        log.exception("Erro na tarefa %s", nome)


_sched: BackgroundScheduler | None = None


def _programar_horarios(sched: BackgroundScheduler) -> None:
    ag = agenda()
    h, m = _hm(ag.get("hora_tendencias", "12:00"))
    fuso = settings().fuso
    # likes/views dos seus posts: todo dia (não gasta IA)
    sched.add_job(lambda: _seguro("desempenho", analista.atualizar), CronTrigger(hour=h, minute=m, timezone=fuso),
                  id="desempenho", replace_existing=True)
    # pesquisa de tendências na web (gasta IA): na frequência escolhida
    quando = {"diaria": {}, "semanal": {"day_of_week": "mon"}, "quinzenal": {"day": "1,15"},
              "mensal": {"day": "1"}}.get(ag.get("frequencia_tendencias", "semanal"), {"day_of_week": "mon"})
    sched.add_job(lambda: _seguro("tendencias", cacador.cacar), CronTrigger(hour=h, minute=m, timezone=fuso, **quando),
                  id="tendencias", replace_existing=True)

    h, m = _hm(ag.get("hora_geracao", "14:00"))
    sched.add_job(lambda: _seguro("gerar", gerar_dia, amanha()), CronTrigger(hour=h, minute=m, timezone=settings().fuso),
                  id="gerar", replace_existing=True)
    # repescagem: o que deu erro é refeito sozinho 2 h e 4 h depois (o que já existe não é refeito)
    for extra in (2, 4):
        sched.add_job(lambda: _seguro("repescagem", repescar), CronTrigger(hour=(h + extra) % 24, minute=m,
                      timezone=settings().fuso), id=f"repescagem_{extra}h", replace_existing=True)


def repescar() -> int:
    """Refaz só se a última produção (do dia seguinte) teve erro ou ficou faltando algo."""
    from .orquestrador import ultima_producao
    rel = ultima_producao()
    alvo = amanha()
    if rel.get("dia") == alvo.isoformat() and not any(i["situacao"] in ("erro", "sem_reel") for i in rel.get("itens", [])):
        return 0
    log.info("Repescagem: refazendo o que faltou para %s", alvo)
    return len(gerar_dia(alvo))


def reprogramar() -> None:
    """Chamado pelo painel quando você muda os horários."""
    if _sched:
        _programar_horarios(_sched)


def proximas_execucoes() -> dict[str, str]:
    if not _sched:
        return {}
    return {j.id: j.next_run_time.strftime("%d/%m %H:%M") for j in _sched.get_jobs() if j.next_run_time}


def iniciar() -> BackgroundScheduler:
    global _sched
    s = settings()
    sched = BackgroundScheduler(timezone=s.fuso)
    _programar_horarios(sched)
    sched.add_job(lambda: _seguro("publicar", publicador.publicar_pendentes), "interval", minutes=1, id="publicar")
    from .platforms.instagram import manter_token_em_dia
    sched.add_job(lambda: _seguro("token_instagram", manter_token_em_dia), "interval", hours=12, id="token_instagram",
                  next_run_time=datetime.now(s.fuso))

    # disco: arquivos de posts publicados há mais de 3 dias (de madrugada e uma vez ao subir)
    sched.add_job(lambda: _seguro("limpeza", limpar_publicados), CronTrigger(hour=4, minute=10, timezone=s.fuso),
                  id="limpeza")
    sched.add_job(lambda: _seguro("limpeza", limpar_publicados), id="limpeza_inicial")

    # Ao iniciar: se ainda não existe nada para hoje, gera agora (recupera dias perdidos)
    hoje = datetime.now(s.fuso).date().isoformat()
    if not any(p.agendado_para.startswith(hoje) for p in db.listar(limite=50)):
        sched.add_job(lambda: _seguro("gerar_hoje", gerar_dia, None), id="gerar_hoje")

    sched.start()
    _sched = sched
    log.info("Agendador iniciado: %s", [j.id for j in sched.get_jobs()])
    return sched
