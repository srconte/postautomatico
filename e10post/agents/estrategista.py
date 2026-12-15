"""Agente Estrategista: decide o assunto de cada post do dia."""
from __future__ import annotations

import logging
from datetime import date, datetime

from pydantic import BaseModel, Field

from .. import db
from ..config import agenda, config_motion, pilares, settings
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
    inspiracao: str = ""    # o que viralizou e por quê (estrutura a seguir, nunca copiar)
    reaproveitar: bool = False  # YouTube/TikTok: usar o Reel do Instagram do mesmo dia


class TemaEscolhido(BaseModel):
    indice: int
    tema: str = Field(description="Assunto específico do post, em uma frase")
    angulo: str = Field(description="Gancho/abordagem para prender atenção")
    campeao: str = Field(default="", description="código do post CAMPEÃO da própria E10 que este post remodela "
                         "(ex.: 'C2'; vazio = nenhum)")
    tendencia_id: int = Field(default=0, description="id da tendência do RADAR usada como referência de formato/gancho "
                              "(0 = nenhuma)")


class PlanoDoDia(BaseModel):
    itens: list[TemaEscolhido]


def _formato_feed(pilar: str) -> str:
    return "carrossel" if pilares().get(pilar, {}).get("carrossel") else "feed"


def montar_grade(dia: date) -> list[Pauta]:
    """Converte a agenda.yaml nos slots do dia (sem LLM)."""
    hoje = DIAS_SEMANA[dia.weekday()]
    ag = agenda().get("instagram", {})
    ag = {sec: [s for s in ag.get(sec, []) if not s.get("dias") or hoje in s["dias"]]
          for sec in ("feed", "reels", "stories")}  # cada horário pode valer só em alguns dias da semana
    n = dia.toordinal()
    grade: list[Pauta] = []
    for slot in ag.get("feed", []):
        lista = slot.get("pilares_rotativos") or ["frase_vendas"]
        pilar = lista[n % len(lista)]
        grade.append(Pauta(plataforma="instagram", formato=_formato_feed(pilar), pilar=pilar, horario=slot["horario"]))
    motion = motion_do_dia(dia)
    for slot in ag.get("reels", []):
        if motion and slot["horario"] == motion.horario:
            continue  # dia de vídeo animado: ele ocupa o lugar do Reel desse horário
        lista = list(slot.get("pilares_rotativos") or ["dica_vendas_video"])
        if config_motion().get("todos_reels", True):  # entram no rodízio dos Reels (pedido do dono)
            lista += [x for x in ("motion_cliente_bravo", "motion_tecnico") if x not in lista]
        grade.append(Pauta(plataforma="instagram", formato="reel", pilar=lista[n % len(lista)], horario=slot["horario"]))
    if motion:
        grade.append(motion)
    for slot in ag.get("stories", []):
        grade.append(Pauta(plataforma="instagram", formato="story", pilar=slot["pilar"], horario=slot["horario"]))
    # YouTube Shorts e TikTok (só vídeo)
    rotacao = [x for s in ag.get("reels", []) for x in s.get("pilares_rotativos", [])] or ["dica_vendas_video"]
    tem_reel = any(p.formato == "reel" for p in grade)
    for plat in PLATAFORMAS_VIDEO:
        cfg = agenda().get(plat, {}) or {}
        if not cfg.get("ativo"):
            continue
        for i, slot in enumerate(cfg.get("videos") or cfg.get("shorts") or []):
            if slot.get("reaproveitar_reel", True) and not tem_reel:
                continue  # dia sem Reel: não há vídeo para copiar
            grade.append(Pauta(plataforma=plat, formato="reel", pilar=rotacao[(n + i + 1) % len(rotacao)],
                               horario=slot["horario"], reaproveitar=bool(slot.get("reaproveitar_reel", True))))
    return grade


PLATAFORMAS_VIDEO = ("youtube", "tiktok")
DIAS_SEMANA = ["seg", "ter", "qua", "qui", "sex", "sab", "dom"]


def motion_do_dia(dia: date) -> Pauta | None:
    """Vídeo animado (motion graphics) nos dias escolhidos; o assunto roda a cada vídeo."""
    cfg = config_motion()
    dias = [d for d in cfg.get("dias", []) if d in DIAS_SEMANA]
    lista = [p for p in cfg.get("pilares_rotativos", []) if p in pilares()]
    if not cfg.get("ativo") or not dias or not lista or DIAS_SEMANA[dia.weekday()] not in dias:
        return None
    ordem = sorted(dias, key=DIAS_SEMANA.index)
    numero = (dia.toordinal() // 7) * len(ordem) + ordem.index(DIAS_SEMANA[dia.weekday()])
    return Pauta(plataforma="instagram", formato="reel", pilar=lista[numero % len(lista)],
                 horario=cfg.get("horario") or "18:30")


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
                p.inspiracao = _inspiracao(t)
            else:
                p.pilar = "dica_vendas_video"  # sem tendência nova: troca por dica

    if not settings().tem_ia:
        return grade

    para_planejar = [p for p in grade if not p.reaproveitar]
    lista = "\n".join(
        f"{i}. {p.plataforma} {p.formato} às {p.horario} | pilar={p.pilar}: {descricao_pilar(p.pilar)}"
        + (f" | TENDÊNCIA: {p.tema} ({p.referencia})" if p.referencia else "")
        for i, p in enumerate(para_planejar)
    )
    recentes = "\n".join(f"- {t}" for t in db.historico_titulos()) or "(nenhum ainda)"
    radar = {t["id"]: t for t in db.tendencias_recentes()}
    texto_radar = "\n".join(
        f"[id {t['id']}] {t['titulo']} ({t.get('plataforma', '')}) | por que viralizou: {t.get('por_que_viralizou', '')}"
        f" | formato: {t.get('formato_viral', '') or '-'} | números: {t.get('engajamento', '') or '?'}"
        f" | ideia E10: {t.get('ideia_e10', '')}"
        for t in radar.values()) or "(vazio)"
    from . import analista
    campeoes = {f"C{i + 1}": c for i, c in enumerate(analista.campeoes())}
    texto_campeoes = "\n".join(
        f"[{k}] {c['tipo']} · {c['views']} views · {c['likes']} likes · {c['comentarios']} comentários | "
        f"{c['legenda'][:220].replace(chr(10), ' ')}" for k, c in campeoes.items()) or "(ainda sem dados)"
    sistema = (
        "Você é o Estrategista de conteúdo da E10 Educacional no Instagram. "
        "Escolhe assuntos específicos, úteis e variados para o público da marca.\n\n" + contexto_marca()
    )
    pedido = (
        f"Data: {dia.strftime('%A, %d/%m/%Y')}.\n"
        f"Posts de hoje:\n{lista}\n\n"
        f"Assuntos já usados recentemente (NÃO repita):\n{recentes}\n\n"
        f"CAMPEÕES DA E10 (posts da própria conta que mais deram certo):\n{texto_campeoes}\n\n"
        f"RADAR DE TENDÊNCIAS (o que está viralizando agora, ordenado por visualizações):\n{texto_radar}\n\n"
        "PRIORIDADE: remodelar o que JÁ PROVOU que funciona (mais views e likes). Em pelo menos metade dos posts "
        "do dia, use um CAMPEÃO da E10 (informe o código em 'campeao': mesmo assunto/gancho/formato com roupagem "
        "e ângulo novos, sem repetir igual) ou uma tendência do radar (informe 'tendencia_id'). O restante pode ser "
        "conteúdo próprio novo.\n"
        "Para cada post (use o mesmo índice), defina um tema específico e um ângulo/gancho. "
        "Use o radar como referência sempre que combinar com o tipo do post (principalmente Reels e carrosséis): "
        "aproveite o ASSUNTO quente e/ou o FORMATO que viralizou, adaptado à E10, e informe o tendencia_id. "
        "Nunca copie o conteúdo de terceiros. "
        "Os stories do dia devem conversar entre si; considere datas comemorativas e o dia da semana."
    )
    plano = gerar_estruturado(sistema, pedido, PlanoDoDia, esforco="medium")
    for item in plano.itens:
        if 0 <= item.indice < len(para_planejar):
            alvo = para_planejar[item.indice]
            alvo.tema = alvo.tema or item.tema
            alvo.angulo = alvo.angulo or item.angulo
            c = campeoes.get((item.campeao or "").strip().upper())
            if c and not alvo.inspiracao:
                alvo.inspiracao = (f"REMODELAR um post da própria E10 que deu muito certo ({c['views']} views, "
                                   f"{c['likes']} likes, {c['comentarios']} comentários, {c['tipo']}): "
                                   f"\"{c['legenda'][:300]}\". Mantenha o que funcionou (assunto, gancho, formato) "
                                   "com roupagem, exemplos e ângulo novos; não repita o texto.")
                alvo.referencia = alvo.referencia or c.get("link", "")
            t = radar.get(item.tendencia_id)
            if t and not alvo.inspiracao:
                alvo.inspiracao = _inspiracao(t)
                alvo.referencia = alvo.referencia or t["url"]
    return grade


def _inspiracao(t: dict) -> str:
    return (f"{t['titulo']} ({t.get('plataforma', '')}, {t['url']}). Por que viralizou: {t.get('por_que_viralizou', '')}. "
            f"Números: {t.get('engajamento', '') or 'não informados'}. "
            f"Formato que funcionou: {t.get('formato_viral', '') or 'não informado'}. Ideia para a E10: {t.get('ideia_e10', '')}")


def horario_para_iso(dia: date, hhmm: str) -> str:
    h, m = map(int, hhmm.split(":"))
    return datetime(dia.year, dia.month, dia.day, h, m, tzinfo=settings().fuso).isoformat()
