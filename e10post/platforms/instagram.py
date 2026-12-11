"""Publicação no Instagram via Instagram Graph API (conta Profissional/Business).

Fluxo oficial: cria um "container" de mídia -> espera processar -> publica.
Docs: https://developers.facebook.com/docs/instagram-platform/content-publishing
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import httpx

from ..config import settings
from .base import Plataforma, ResultadoPublicacao

log = logging.getLogger(__name__)


class ErroInstagram(RuntimeError):
    pass


class Instagram(Plataforma):
    nome = "instagram"
    formatos = ("feed", "carrossel", "story", "reel")

    def __init__(self) -> None:
        s = settings()
        self.base = s.ig_api_base.rstrip("/")
        self.user = s.ig_user_id
        self.token = s.ig_token
        self.http = httpx.Client(timeout=60)

    # ---------- chamadas à API ----------
    def _req(self, metodo: str, caminho: str, **params) -> dict:
        params["access_token"] = self.token
        r = self.http.request(metodo, f"{self.base}/{caminho}", params=params)
        dados = r.json() if r.content else {}
        if r.status_code >= 400 or "error" in dados:
            erro = dados.get("error", {})
            raise ErroInstagram(f"{erro.get('message', r.text)} (código {erro.get('code')})")
        return dados

    def _container(self, **params) -> str:
        return self._req("POST", f"{self.user}/media", **params)["id"]

    def _esperar(self, container: str, limite_s: int = 600) -> None:
        inicio = time.time()
        while time.time() - inicio < limite_s:
            st = self._req("GET", container, fields="status_code,status").get("status_code")
            if st == "FINISHED":
                return
            if st in ("ERROR", "EXPIRED"):
                raise ErroInstagram(f"Processamento da mídia falhou: {st}")
            time.sleep(5)
        raise ErroInstagram("Tempo esgotado processando a mídia")

    def _publicar_container(self, container: str) -> ResultadoPublicacao:
        self._esperar(container)
        mid = self._req("POST", f"{self.user}/media_publish", creation_id=container)["id"]
        try:
            link = self._req("GET", mid, fields="permalink").get("permalink", "")
        except ErroInstagram:
            link = ""
        return ResultadoPublicacao(id_externo=mid, link=link)

    # ---------- interface ----------
    def publicar(self, formato: str, midias: list[Path], legenda: str) -> ResultadoPublicacao:
        urls = [self.url_publica(m) for m in midias]
        if settings().modo_teste:
            log.info("[MODO TESTE] Instagram %s: %s", formato, urls)
            return ResultadoPublicacao(id_externo=f"teste-{int(time.time())}")
        if not (self.user and self.token):
            raise ErroInstagram("Configure IG_USER_ID e IG_ACCESS_TOKEN no .env")

        if formato == "feed":
            c = self._container(image_url=urls[0], caption=legenda)
        elif formato == "carrossel":
            filhos = [self._container(image_url=u, is_carousel_item="true") for u in urls[:10]]
            for f in filhos:
                self._esperar(f)
            c = self._container(media_type="CAROUSEL", children=",".join(filhos), caption=legenda)
        elif formato == "story":
            if urls[0].endswith(".mp4"):
                c = self._container(media_type="STORIES", video_url=urls[0])
            else:
                c = self._container(media_type="STORIES", image_url=urls[0])
        elif formato == "reel":
            c = self._container(media_type="REELS", video_url=urls[0], caption=legenda, share_to_feed="true")
        else:
            raise ErroInstagram(f"Formato não suportado: {formato}")
        return self._publicar_container(c)

    def limite_publicacao(self) -> dict:
        """Quantos posts foram feitos nas últimas 24h (limite da API: 100)."""
        return self._req("GET", f"{self.user}/content_publishing_limit", fields="quota_usage,config")
