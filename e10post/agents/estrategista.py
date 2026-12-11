"""Agente Estrategista: decide o assunto de cada post do dia."""
from __future__ import annotations

import logging
from datetime import date, datetime

from pydantic import BaseModel, Field

from .. import db
from ..config import agenda, pilares, settings
from ..llm import gerar_estruturado
from .base import contexto_marca, descricao_pilar

log = logging.getLogger(__name__)


class Pauta(BaseModel):
    plataforma: str
    formato: str            # feed | carrossel | story | reel
    pilar: str
    horario: str            # HH:MM
    tema: str = ""          # assunto específico escolhido pelo estrategista
    angulo: str = ""        # abordagem / gancho
    referencia: str = ""    # link de tendência, se houver


class TemaEscolhido(BaseModel):
    indice: int
    tema: str = Field(description="Assunto específico do post, em uma frase")
    angulo: str = Field(description="Gancho/abordagem para prender atenção")


class PlanoDoDia(BaseModel):
    itens: list[TemaEscolhido]


def _formato_feed(pilar: str) -> str:
    return "carrossel" if pilares().get(pilar, {}).get("carrossel") else "feed"


def montar_grade(dia: date) -> list[Pauta]:
    """Converte a agenda.yaml nos slots do dia (sem LLM)."""
    ag = agenda().get("instagram", {})
    n = dia.toordinal()
    grade: list[Pauta] = []
    for slot in ag.get("feed", []):
        lista = slot.get("pilares_rotativos") or ["frase_vendas"]
        pilar = lista[n % len(lista)]
        grade.append(Pauta(plataforma="instagram", formato=_formato_feed(pilar), pilar=pilar, horario=slot["horario"]))
    for slot in ag.get("reels", []):
        lista = slot.get("pilares_rotativos") or ["dica_vendas_video"]
        grade.append(Pauta(plataforma="instagram", formato="reel", pilar=lista[n % len(lista)], horario=slot["horario"]))
    for slot in ag.get("stories", []):
        grade.append(Pauta(plataforma="instagram", formato="story", pilar=slot["pilar"], horario=slot["horario"]))
    return grade


def planejar(dia: date) -> list[Pauta]:
    grade = montar_grade(dia)

    # Se houver pauta de tendência, usa o vídeo viral mais recente encontrado pelo Caçador
    for p in grade:
        if p.pilar == "tendencia_telecom":
            t = db.proxima_tendencia()
            if t:
                p.tema = t["titulo"]
                p.angulo = t.get("ideia_e10", "")
                p.referencia = t["url"]
            else:
                p.pilar = "dica_vendas_video"  # sem tendência nova: troca por dica

    if not settings().tem_claude:
        return grade

    lista = "\n".join(
        f"{i}. {p.formato} às {p.horario} | pilar={p.pilar}: {descricao_pilar(p.pilar)}"
        + (f" | TENDÊNCIA: {p.tema} ({p.referencia})" if p.referencia else "")
        for i, p in enumerate(grade)
    )
    recentes = "\n".join(f"- {t}" for t in db.historico_titulos()) or "(nenhum ainda)"
    sistema = (
        "Você é o Estrategista de conteúdo da E10 Educacional no Instagram. "
        "Escolhe assuntos específicos, úteis e variados para o público da marca.\n\n" + contexto_marca()
    )
    pedido = (
        f"Data: {dia.strftime('%A, %d/%m/%Y')}.\n"
        f"Posts de hoje:\n{lista}\n\n"
        f"Assuntos já usados recentemente (NÃO repita):\n{recentes}\n\n"
        "Para cada post (use o mesmo índice), defina um tema específico e um ângulo/gancho. "
        "Os stories do dia devem conversar entre si; considere datas comemorativas e o dia da semana."
    )
    plano = gerar_estruturado(sistema, pedido, PlanoDoDia, esforco="medium")
    for item in plano.itens:
        if 0 <= item.indice < len(grade):
            grade[item.indice].tema = grade[item.indice].tema or item.tema
            grade[item.indice].angulo = grade[item.indice].angulo or item.angulo
    return grade


def horario_para_iso(dia: date, hhmm: str) -> str:
    h, m = map(int, hhmm.split(":"))
    return datetime(dia.year, dia.month, dia.day, h, m, tzinfo=settings().fuso).isoformat()
