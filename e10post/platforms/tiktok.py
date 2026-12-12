"""TikTok (Content Posting API - Direct Post).

Configuração (uma vez):
 1. developers.tiktok.com -> Manage apps -> Connect an app
 2. Adicione os produtos "Login Kit" e "Content Posting API" (ligue "Direct Post")
 3. Escopos: user.info.basic e video.publish
 4. Redirect URI (Login Kit): https://SEU_DOMINIO/tiktok/callback   (o TikTok exige HTTPS)
 5. Cole o Client key e o Client secret no painel e clique em "Conectar TikTok"

Atenção: até o app passar pela auditoria do TikTok, os vídeos só podem ser postados
como "Somente eu" (privados). Depois da auditoria, o sistema passa a postar em público.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from ..config import salvar_ajustes, settings
from .base import Plataforma, ResultadoPublicacao, video_de

log = logging.getLogger(__name__)

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com/v2"
ESCOPOS = "user.info.basic,video.publish"
MAX_PEDACO = 64 * 1024 * 1024
PEDACO = 10 * 1024 * 1024


class ErroTikTok(RuntimeError):
    pass


def url_autorizacao(redirect_uri: str, state: str) -> str:
    return AUTH_URL + "?" + urlencode({"client_key": settings().tiktok_client_key, "scope": ESCOPOS,
                                       "response_type": "code", "redirect_uri": redirect_uri, "state": state})


def _token(dados: dict, http: httpx.Client) -> dict:
    s = settings()
    r = http.post(f"{API}/oauth/token/", data={"client_key": s.tiktok_client_key,
                                               "client_secret": s.tiktok_client_secret, **dados},
                  headers={"Content-Type": "application/x-www-form-urlencoded"})
    j = r.json()
    if r.status_code >= 400 or "access_token" not in j:
        raise ErroTikTok(f"TikTok recusou o login: {j.get('error_description') or j.get('error') or r.text[:300]}")
    return j


def trocar_codigo(codigo: str, redirect_uri: str, http: httpx.Client | None = None) -> dict:
    http = http or httpx.Client(timeout=30)
    j = _token({"code": codigo, "grant_type": "authorization_code", "redirect_uri": redirect_uri}, http)
    usuario = ""
    u = http.get(f"{API}/user/info/", params={"fields": "display_name,username"},
                 headers={"Authorization": f"Bearer {j['access_token']}"})
    if u.status_code == 200:
        d = u.json().get("data", {}).get("user", {})
        usuario = d.get("username") or d.get("display_name", "")
    salvar_ajustes({"tiktok_refresh_token": j["refresh_token"], "tiktok_usuario": usuario})
    return {"usuario": usuario}


class TikTok(Plataforma):
    nome = "tiktok"
    formatos = ("reel",)

    def __init__(self, http: httpx.Client | None = None) -> None:
        self.http = http or httpx.Client(timeout=300)

    def _acesso(self) -> str:
        s = settings()
        if not (s.tiktok_client_key and s.tiktok_client_secret and s.tiktok_refresh_token):
            raise ErroTikTok("TikTok não conectado (painel → YouTube e TikTok)")
        j = _token({"grant_type": "refresh_token", "refresh_token": s.tiktok_refresh_token}, self.http)
        if j.get("refresh_token") and j["refresh_token"] != s.tiktok_refresh_token:
            salvar_ajustes({"tiktok_refresh_token": j["refresh_token"]})  # o TikTok pode trocar o refresh token
        return j["access_token"]

    def _post(self, caminho: str, token: str, corpo: dict) -> dict:
        r = self.http.post(f"{API}{caminho}", json=corpo,
                           headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"})
        j = r.json() if r.content else {}
        erro = j.get("error", {})
        if r.status_code >= 400 or (erro.get("code") not in (None, "", "ok")):
            raise ErroTikTok(f"TikTok: {erro.get('message') or r.text[:400]} ({erro.get('code')})")
        return j.get("data", {})

    def publicar(self, formato: str, midias: list[Path], legenda: str, titulo: str = "") -> ResultadoPublicacao:
        video = video_de(midias)
        if settings().modo_teste:
            log.info("[MODO TESTE] TikTok: %s", video.name)
            return ResultadoPublicacao(id_externo=f"teste-{int(time.time())}")
        token = self._acesso()
        criador = self._post("/post/publish/creator_info/query/", token, {})
        opcoes = criador.get("privacy_level_options") or ["SELF_ONLY"]
        privacidade = "PUBLIC_TO_EVERYONE" if "PUBLIC_TO_EVERYONE" in opcoes else opcoes[0]

        tamanho = video.stat().st_size
        pedaco = tamanho if tamanho <= MAX_PEDACO else PEDACO
        total = max(1, tamanho // pedaco)
        dados = self._post("/post/publish/video/init/", token, {
            "post_info": {"title": legenda[:2200], "privacy_level": privacidade, "disable_comment": False,
                          "disable_duet": False, "disable_stitch": False},
            "source_info": {"source": "FILE_UPLOAD", "video_size": tamanho, "chunk_size": pedaco,
                            "total_chunk_count": total},
        })
        publish_id, upload_url = dados["publish_id"], dados["upload_url"]
        with open(video, "rb") as f:
            for i in range(total):
                inicio = i * pedaco
                fim = tamanho - 1 if i == total - 1 else inicio + pedaco - 1  # o último leva o resto
                f.seek(inicio)
                parte = f.read(fim - inicio + 1)
                r = self.http.put(upload_url, content=parte, headers={
                    "Content-Type": "video/mp4", "Content-Length": str(len(parte)),
                    "Content-Range": f"bytes {inicio}-{fim}/{tamanho}"})
                if r.status_code >= 400:
                    raise ErroTikTok(f"Falha enviando o vídeo ao TikTok: {r.text[:300]}")

        for _ in range(60):  # até ~5 min processando
            st = self._post("/post/publish/status/fetch/", token, {"publish_id": publish_id})
            status = st.get("status")
            if status == "PUBLISH_COMPLETE":
                ids = st.get("publicaly_available_post_id") or st.get("publicly_available_post_id") or []
                link = f"https://www.tiktok.com/@{settings().tiktok_usuario}/video/{ids[0]}" if ids else ""
                aviso = "" if privacidade == "PUBLIC_TO_EVERYONE" else " (privado: aguardando auditoria do app)"
                return ResultadoPublicacao(id_externo=publish_id + aviso, link=link)
            if status == "FAILED":
                raise ErroTikTok(f"TikTok não publicou: {st.get('fail_reason')}")
            time.sleep(5)
        raise ErroTikTok("TikTok demorou demais processando o vídeo")
