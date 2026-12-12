"""Banco de fotos e vídeos gratuitos, com uso comercial liberado.

Fornecedores (usa o primeiro que tiver chave em Configurações):
  - Pixabay: chave grátis e imediata em https://pixabay.com/api/docs/ (fotos + vídeos)
  - Pexels:  https://www.pexels.com/api/
Sem nenhuma chave, as artes usam os fundos gráficos da marca.
"""
from __future__ import annotations

import hashlib
import logging
import random
from pathlib import Path

import httpx

from ..config import settings

log = logging.getLogger(__name__)


def fornecedores() -> list[str]:
    s = settings()
    return [nome for nome, chave in (("pixabay", s.pixabay_api_key), ("pexels", s.pexels_api_key)) if chave]


def disponivel() -> bool:
    return bool(fornecedores())


def _pasta() -> Path:
    p = settings().dir_dados / "banco"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _baixar(url: str, ext: str) -> Path:
    destino = _pasta() / (hashlib.sha1(url.encode()).hexdigest()[:16] + ext)
    if not destino.exists():
        tmp = destino.with_suffix(".parcial")
        with httpx.stream("GET", url, timeout=180, follow_redirects=True) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for parte in r.iter_bytes():
                    f.write(parte)
        tmp.rename(destino)
    return destino


# ---------------------------------------------------------------- Pixabay
def _pixabay(caminho: str, **params) -> dict:
    params.update(key=settings().pixabay_api_key, safesearch="true", per_page=30)
    r = httpx.get(f"https://pixabay.com/api/{caminho}", params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def _pixabay_foto(termos: str, vertical: bool, usadas: set[str]) -> str | None:
    dados = _pixabay("", q=termos[:100], image_type="photo", orientation="vertical" if vertical else "horizontal")
    fotos = [f for f in dados.get("hits", []) if f"pixabay-{f['id']}" not in usadas]
    if not fotos:
        return None
    f = random.choice(fotos[:10])
    usadas.add(f"pixabay-{f['id']}")
    return f.get("largeImageURL") or f.get("webformatURL")


def _pixabay_video(termos: str, usados: set[str]) -> str | None:
    dados = _pixabay("videos/", q=termos[:100])
    candidatos = []
    for v in dados.get("hits", []):
        if f"pixabay-{v['id']}" in usados or v.get("duration", 0) < 3:
            continue
        arquivos = [a for a in v.get("videos", {}).values() if a.get("url") and a.get("height", 0) >= 720]
        if not arquivos:
            continue
        melhor = min(arquivos, key=lambda a: abs(max(a["height"], a["width"]) - 1920))
        vertical = melhor["height"] > melhor["width"]
        candidatos.append((not vertical, random.random(), v["id"], melhor["url"]))  # verticais primeiro
    if not candidatos:
        return None
    _, _, vid, url = min(candidatos)
    usados.add(f"pixabay-{vid}")
    return url


# ---------------------------------------------------------------- Pexels
def _pexels(caminho: str, **params) -> dict:
    r = httpx.get(f"https://api.pexels.com{caminho}", params=params,
                  headers={"Authorization": settings().pexels_api_key}, timeout=30)
    r.raise_for_status()
    return r.json()


def _pexels_foto(termos: str, vertical: bool, usadas: set[str]) -> str | None:
    dados = _pexels("/v1/search", query=termos, orientation="portrait" if vertical else "landscape", per_page=15)
    fotos = [f for f in dados.get("photos", []) if f"pexels-{f['id']}" not in usadas]
    if not fotos:
        return None
    f = random.choice(fotos[:8])
    usadas.add(f"pexels-{f['id']}")
    return f["src"].get("large2x") or f["src"]["original"]


def _pexels_video(termos: str, usados: set[str]) -> str | None:
    dados = _pexels("/videos/search", query=termos, orientation="portrait", size="medium", per_page=15)
    videos = [v for v in dados.get("videos", []) if f"pexels-{v['id']}" not in usados and v.get("duration", 0) >= 3]
    random.shuffle(videos)
    for v in videos:
        arquivos = [a for a in v.get("video_files", []) if a.get("file_type") == "video/mp4"
                    and a.get("height") and a.get("width") and a["height"] > a["width"] and 960 <= a["height"] <= 2160]
        if arquivos:
            usados.add(f"pexels-{v['id']}")
            return min(arquivos, key=lambda a: abs(a["height"] - 1920))["link"]
    return None


_FOTO = {"pixabay": _pixabay_foto, "pexels": _pexels_foto}
_VIDEO = {"pixabay": _pixabay_video, "pexels": _pexels_video}


# ---------------------------------------------------------------- interface
def buscar_foto(termos: str, vertical: bool = True, usadas: set[str] | None = None) -> Path | None:
    """Baixa uma foto para os termos (em inglês funciona melhor). None se não achar."""
    usadas = usadas if usadas is not None else set()
    for nome in fornecedores():
        try:
            url = _FOTO[nome](termos, vertical, usadas) if termos else None
            if url:
                return _baixar(url, ".jpg")
        except Exception:
            log.exception("%s: falha buscando foto '%s'", nome, termos)
    return None


def buscar_video(termos: str, usados: set[str] | None = None) -> Path | None:
    """Baixa um vídeo curto em HD para os termos. None se não achar."""
    usados = usados if usados is not None else set()
    for nome in fornecedores():
        try:
            url = _VIDEO[nome](termos, usados) if termos else None
            if url:
                return _baixar(url, ".mp4")
        except Exception:
            log.exception("%s: falha buscando vídeo '%s'", nome, termos)
    return None
