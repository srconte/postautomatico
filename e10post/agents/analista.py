"""Agente Analista de Desempenho: descobre o que JÁ DEU CERTO na conta da E10.

Lê do Instagram os posts da conta (inclusive os antigos, feitos antes do sistema) com
likes, comentários e visualizações, e guarda um ranking. O Estrategista usa os
"campeões" para remodelar o que funcionou: mesmo assunto/gancho/formato, roupa nova.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime

import httpx

from ..config import settings

log = logging.getLogger(__name__)


def _arquivo():
    return settings().dir_dados / "desempenho.json"


def pontuacao(views: int, likes: int, comentarios: int) -> int:
    return int(views + 25 * likes + 60 * comentarios)


def atualizar(http: httpx.Client | None = None, limite: int = 60) -> list[dict]:
    s = settings()
    if not (s.ig_user_id and s.ig_token):
        return []
    http = http or httpx.Client(timeout=30)
    base = s.ig_api_base.rstrip("/")
    r = http.get(f"{base}/{s.ig_user_id}/media", params={
        "fields": "id,caption,media_type,media_product_type,like_count,comments_count,permalink,timestamp",
        "limit": limite, "access_token": s.ig_token})
    if r.status_code >= 400:
        log.warning("Analista: não consegui ler os posts: %s", r.text[:300])
        return campeoes(99)
    itens = []
    for m in r.json().get("data", []):
        views = 0
        i = http.get(f"{base}/{m['id']}/insights", params={"metric": "views", "access_token": s.ig_token})
        if i.status_code == 200:
            for met in i.json().get("data", []):
                valores = met.get("values") or [{}]
                views = int(met.get("total_value", {}).get("value") or valores[0].get("value") or 0)
        likes, coment = int(m.get("like_count") or 0), int(m.get("comments_count") or 0)
        tipo = "reel" if m.get("media_product_type") == "REELS" else (
            "carrossel" if m.get("media_type") == "CAROUSEL_ALBUM" else "foto")
        itens.append({"id": m["id"], "tipo": tipo, "legenda": (m.get("caption") or "")[:400], "likes": likes,
                      "comentarios": coment, "views": views, "link": m.get("permalink", ""),
                      "data": m.get("timestamp", ""), "pontos": pontuacao(views, likes, coment)})
    itens.sort(key=lambda x: x["pontos"], reverse=True)
    _arquivo().write_text(json.dumps({"atualizado_em": datetime.now(s.fuso).isoformat(), "posts": itens},
                                     ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("Analista: %d posts analisados", len(itens))
    return itens


def dados() -> dict:
    try:
        return json.loads(_arquivo().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"atualizado_em": "", "posts": []}


def campeoes(n: int = 6) -> list[dict]:
    """Os posts da E10 que mais performaram (só os que têm legenda, para dar contexto)."""
    return [p for p in dados()["posts"] if p.get("legenda")][:n]
