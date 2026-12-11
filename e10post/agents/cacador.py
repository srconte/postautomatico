"""Agente Caçador de Tendências: procura vídeos/assuntos virais de telecom na web.

Ele NÃO baixa nem reposta vídeos de terceiros automaticamente (isso viola
direitos autorais e as regras do Instagram/YouTube/TikTok). Ele:
  1. encontra o que está viralizando sobre telecom/vendas de internet;
  2. explica por que viralizou;
  3. sugere como a E10 pode recriar a ideia com conteúdo próprio.
O Estrategista usa essas ideias no Reel de "tendência".
Se você tiver AUTORIZAÇÃO do criador para repostar um vídeo, coloque o
arquivo em data/repost_autorizado/ (veja o README).
"""
from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from .. import db
from ..config import settings
from ..llm import gerar_estruturado, pesquisar_web
from .base import contexto_marca

log = logging.getLogger(__name__)


class Tendencia(BaseModel):
    titulo: str
    url: str = Field(description="Link direto do vídeo ou da matéria")
    plataforma: str = Field(description="instagram, tiktok, youtube, linkedin, notícia...")
    autor: str = ""
    por_que_viralizou: str
    ideia_e10: str = Field(description="Como a E10 pode recriar esse assunto com conteúdo próprio")


class ListaTendencias(BaseModel):
    tendencias: list[Tendencia]


def cacar(quantidade: int = 5) -> list[Tendencia]:
    if not settings().tem_claude:
        log.warning("Caçador de tendências precisa da ANTHROPIC_API_KEY.")
        return []
    sistema = (
        "Você é o Caçador de Tendências da E10 Educacional. Pesquisa na web vídeos curtos e assuntos "
        "que estão viralizando AGORA (últimos 30 dias) sobre telecom, provedores de internet, fibra óptica, "
        "5G, Wi-Fi, atendimento ao cliente e vendas de internet, de preferência no Brasil.\n\n" + contexto_marca()
    )
    pedido = (
        f"Encontre {quantidade} vídeos/assuntos virais recentes. Para cada um: título, link, plataforma, "
        "autor, por que viralizou e uma ideia de como a E10 pode criar um Reel PRÓPRIO inspirado nele "
        "(com dica de vendas/atendimento). Evite tragédias, polêmicas políticas e ataques a empresas."
    )
    relatorio = pesquisar_web(sistema, pedido)
    lista = gerar_estruturado(
        "Converta o relatório em uma lista estruturada. Use somente links que aparecem no relatório.",
        relatorio, ListaTendencias, esforco="low",
    )
    novas = [t for t in lista.tendencias if t.url.startswith("http") and db.salvar_tendencia(t.model_dump())]
    log.info("Caçador: %d tendências novas", len(novas))
    return novas
