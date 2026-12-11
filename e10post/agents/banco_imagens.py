"""Banco de fotos e vídeos (Pexels: gratuito, uso comercial permitido, sem atribuição obrigatória).

Chave grátis em https://www.pexels.com/api/  -> cole em Configurações.
Sem chave, as artes usam os fundos gráficos da marca.
"""
from __future__ import annotations

import hashlib
import logging
import random
from pathlib import Path

import httpx

from ..config import settings

log = logging.getLogger(__name__)
API = "https://api.pexels.com"


def disponivel() -> bool:
    return bool(settings().pexels_api_key)


def _pasta() -> Path:
    p = settings().dir_dados / "banco"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _get(caminho: str, **params) -> dict:
    r = httpx.get(f"{API}{caminho}", params=params, headers={"Authorization": settings().pexels_api_key}, timeout=30)
    r.raise_for_status()
    return r.json()


def _baixar(url: str, ext: str) -> Path:
    destino = _pasta() / (hashlib.sha1(url.encode()).hexdigest()[:16] + ext)
    if not destino.exists():
        with httpx.stream("GET", url, timeout=120, follow_redirects=True) as r:
            r.raise_for_status()
            with open(destino, "wb") as f:
                for parte in r.iter_bytes():
                    f.write(parte)
    return destino


def buscar_foto(termos: str, vertical: bool = True, usadas: set[str] | None = None) -> Path | None:
    """Baixa uma foto para os termos (em inglês funciona melhor). None se não achar."""
    if not disponivel() or not termos:
        return None
    try:
        dados = _get("/v1/search", query=termos, orientation="portrait" if vertical else "landscape", per_page=15)
        fotos = [f for f in dados.get("photos", []) if str(f["id"]) not in (usadas or set())]
        if not fotos:
            return None
        foto = random.choice(fotos[:8])
        if usadas is not None:
            usadas.add(str(foto["id"]))
        return _baixar(foto["src"].get("large2x") or foto["src"]["original"], ".jpg")
    except Exception:
        log.exception("Pexels: falha buscando foto '%s'", termos)
        return None


def buscar_video(termos: str, usados: set[str] | None = None) -> Path | None:
    """Baixa um vídeo vertical curto (HD) para os termos. None se não achar."""
    if not disponivel() or not termos:
        return None
    try:
        dados = _get("/videos/search", query=termos, orientation="portrait", size="medium", per_page=15)
        videos = [v for v in dados.get("videos", []) if str(v["id"]) not in (usados or set()) and v.get("duration", 0) >= 3]
        random.shuffle(videos)
        for v in videos:
            arquivos = [a for a in v.get("video_files", [])
                        if a.get("file_type") == "video/mp4" and a.get("height") and a.get("width")
                        and a["height"] > a["width"] and 960 <= a["height"] <= 2160]
            if not arquivos:
                continue
            melhor = min(arquivos, key=lambda a: abs(a["height"] - 1920))
            if usados is not None:
                usados.add(str(v["id"]))
            return _baixar(melhor["link"], ".mp4")
    except Exception:
        log.exception("Pexels: falha buscando vídeo '%s'", termos)
    return None
