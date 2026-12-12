"""YouTube Shorts (YouTube Data API v3 + login do Google).

Configuração (uma vez):
 1. console.cloud.google.com -> criar projeto -> ativar "YouTube Data API v3"
 2. Tela de consentimento OAuth: tipo Externo, e PUBLICAR o app (em "Teste" o login expira em 7 dias)
 3. Credenciais -> ID do cliente OAuth -> "Aplicativo da Web", URI de redirecionamento:
       https://SEU_DOMINIO/youtube/callback   (ou http://localhost:8010/youtube/callback)
 4. Cole o ID e a chave secreta no painel e clique em "Conectar YouTube"

Atenção: projetos novos começam com os envios em modo PRIVADO até passar pela auditoria
gratuita do Google ("YouTube API Services - Audit and Quota Extension Form").
Cota padrão: 10.000 unidades/dia; cada envio gasta ~1.600 (≈ 6 vídeos por dia).
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from ..config import salvar_ajustes, settings
from .base import Plataforma, ResultadoPublicacao, video_de

log = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
API = "https://www.googleapis.com/youtube/v3"
ESCOPOS = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"


class ErroYouTube(RuntimeError):
    pass


def url_autorizacao(redirect_uri: str, state: str) -> str:
    return AUTH_URL + "?" + urlencode({
        "client_id": settings().youtube_client_id, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": ESCOPOS, "access_type": "offline", "prompt": "consent", "state": state})


def trocar_codigo(codigo: str, redirect_uri: str, http: httpx.Client | None = None) -> dict:
    """Troca o código do login pelo token permanente e descobre o nome do canal."""
    http = http or httpx.Client(timeout=30)
    s = settings()
    r = http.post(TOKEN_URL, data={"code": codigo, "client_id": s.youtube_client_id,
                                   "client_secret": s.youtube_client_secret, "redirect_uri": redirect_uri,
                                   "grant_type": "authorization_code"})
    dados = r.json()
    if r.status_code >= 400 or "refresh_token" not in dados:
        raise ErroYouTube(f"Google recusou o login: {dados.get('error_description') or dados.get('error') or r.text}")
    canal = ""
    c = http.get(f"{API}/channels", params={"part": "snippet", "mine": "true"},
                 headers={"Authorization": f"Bearer {dados['access_token']}"})
    if c.status_code == 200 and c.json().get("items"):
        canal = c.json()["items"][0]["snippet"]["title"]
    salvar_ajustes({"youtube_refresh_token": dados["refresh_token"], "youtube_canal": canal})
    return {"canal": canal}


def titulo_short(titulo: str) -> str:
    t = re.sub(r"[<>]", "", titulo).strip() or "Dica E10"
    return (t[:90] + " #Shorts").strip()


class YouTube(Plataforma):
    nome = "youtube"
    formatos = ("reel",)

    def __init__(self, http: httpx.Client | None = None) -> None:
        self.http = http or httpx.Client(timeout=300)

    def _token(self) -> str:
        s = settings()
        if not (s.youtube_client_id and s.youtube_client_secret and s.youtube_refresh_token):
            raise ErroYouTube("YouTube não conectado (painel → YouTube e TikTok)")
        r = self.http.post(TOKEN_URL, data={"client_id": s.youtube_client_id, "client_secret": s.youtube_client_secret,
                                            "refresh_token": s.youtube_refresh_token, "grant_type": "refresh_token"})
        if r.status_code >= 400:
            raise ErroYouTube(f"Login do YouTube expirou ou foi revogado: {r.text[:300]} — conecte de novo no painel")
        return r.json()["access_token"]

    def publicar(self, formato: str, midias: list[Path], legenda: str, titulo: str = "") -> ResultadoPublicacao:
        video = video_de(midias)
        if settings().modo_teste:
            log.info("[MODO TESTE] YouTube Short: %s", video.name)
            return ResultadoPublicacao(id_externo=f"teste-{int(time.time())}")
        token = self._token()
        tags = [t.lstrip("#") for t in re.findall(r"#\w+", legenda)][:15]
        meta = {
            "snippet": {"title": titulo_short(titulo), "description": f"{legenda}\n\n#Shorts"[:4900],
                        "tags": tags, "categoryId": "27", "defaultLanguage": "pt-BR"},  # 27 = Educação
            "status": {"privacyStatus": settings().youtube_privacidade or "public", "selfDeclaredMadeForKids": False},
        }
        tamanho = video.stat().st_size
        r = self.http.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"}, json=meta,
                           headers={"Authorization": f"Bearer {token}", "X-Upload-Content-Type": "video/mp4",
                                    "X-Upload-Content-Length": str(tamanho)})
        if r.status_code >= 400 or "location" not in r.headers:
            raise ErroYouTube(f"YouTube recusou o envio: {r.text[:500]}")
        r = self.http.put(r.headers["location"], content=video.read_bytes(),
                          headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4"})
        if r.status_code >= 400:
            raise ErroYouTube(f"Falha enviando o vídeo: {r.text[:500]}")
        vid = r.json()["id"]
        return ResultadoPublicacao(id_externo=vid, link=f"https://youtube.com/shorts/{vid}")
