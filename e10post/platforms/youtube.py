"""YouTube Shorts (YouTube Data API v3 + login do Google).

JEITO FÁCIL (padrão): "Conectar com código". O cliente clica em Conectar, o painel mostra um código,
ele abre google.com/device, entra na conta do canal, digita o código e clica em Permitir. Pronto.
Funciona sem domínio e sem HTTPS. Precisa de UM app do Google do tipo
"TVs e dispositivos de entrada limitada", criado uma vez por quem vende/instala o sistema
(YOUTUBE_CLIENT_ID e YOUTUBE_CLIENT_SECRET no .env). Veja o README: "YouTube para vender".

Jeito antigo (ainda funciona, app próprio do tipo "Aplicativo da Web"):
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
DEVICE_URL = "https://oauth2.googleapis.com/device/code"
# No login por código o Google só libera o escopo geral do YouTube (inclui enviar vídeos)
ESCOPO_CODIGO = "https://www.googleapis.com/auth/youtube"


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
    return _salvar_login(dados, http)


def _salvar_login(dados: dict, http: httpx.Client) -> dict:
    canal = ""
    c = http.get(f"{API}/channels", params={"part": "snippet", "mine": "true"},
                 headers={"Authorization": f"Bearer {dados['access_token']}"})
    if c.status_code == 200 and c.json().get("items"):
        canal = c.json()["items"][0]["snippet"]["title"]
    elif c.status_code == 200:
        raise ErroYouTube("Essa conta Google não tem canal no YouTube. Entre com a conta que é dona do canal "
                          "(ou crie o canal em youtube.com) e conecte de novo.")
    salvar_ajustes({"youtube_refresh_token": dados["refresh_token"], "youtube_canal": canal})
    return {"canal": canal}


def _erro_google(dados: dict) -> str:
    erro = dados.get("error", "")
    if erro in ("invalid_client", "unauthorized_client"):
        return ("o app do Google não aceita login por código. O ID do cliente precisa ser do tipo "
                "“TVs e dispositivos de entrada limitada” (veja o guia).")
    if erro == "invalid_scope":
        return "o app do Google não tem a API do YouTube liberada (ative a YouTube Data API v3)."
    return dados.get("error_description") or erro or "erro desconhecido"


def iniciar_codigo(http: httpx.Client | None = None) -> dict:
    """Passo 1 do login por código: pede ao Google um código curto para o cliente digitar."""
    http = http or httpx.Client(timeout=30)
    s = settings()
    if not s.youtube_client_id:
        raise ErroYouTube("falta o app do Google (YOUTUBE_CLIENT_ID). Quem instalou o sistema configura isso uma vez.")
    r = http.post(DEVICE_URL, data={"client_id": s.youtube_client_id, "scope": ESCOPO_CODIGO})
    dados = r.json()
    if r.status_code >= 400:
        raise ErroYouTube(_erro_google(dados))
    return {"device_code": dados["device_code"], "codigo": dados["user_code"],
            "endereco": dados.get("verification_url") or dados.get("verification_uri") or "https://www.google.com/device",
            "intervalo": int(dados.get("interval", 5)), "expira": time.time() + int(dados.get("expires_in", 1800))}


def verificar_codigo(device_code: str, http: httpx.Client | None = None) -> dict | None:
    """Passo 2: pergunta ao Google se o cliente já clicou em Permitir. None = ainda esperando."""
    http = http or httpx.Client(timeout=30)
    s = settings()
    r = http.post(TOKEN_URL, data={"client_id": s.youtube_client_id, "client_secret": s.youtube_client_secret,
                                   "device_code": device_code,
                                   "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
    dados = r.json()
    erro = dados.get("error")
    if erro in ("authorization_pending", "slow_down"):
        return None
    if erro == "access_denied":
        raise ErroYouTube("você clicou em Cancelar/Negar no Google. Clique em Conectar de novo e escolha Permitir.")
    if erro == "expired_token":
        raise ErroYouTube("o código expirou. Clique em Conectar de novo.")
    if r.status_code >= 400 or "refresh_token" not in dados:
        raise ErroYouTube(_erro_google(dados))
    return _salvar_login(dados, http)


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
            raise ErroYouTube(_explicar_login(r))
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
            raise ErroYouTube(_explicar_envio(r))
        r = self.http.put(r.headers["location"], content=video.read_bytes(),
                          headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4"})
        if r.status_code >= 400:
            raise ErroYouTube(_explicar_envio(r))
        vid = r.json()["id"]
        return ResultadoPublicacao(id_externo=vid, link=f"https://youtube.com/shorts/{vid}")


def _explicar_login(r: httpx.Response) -> str:
    """O Google não renovou o login guardado: diz por quê e como resolver."""
    if "invalid_grant" in r.text:
        return ("YouTube: o login venceu. Conecte de novo em 📺 YouTube e TikTok e clique em 'Tentar publicar de novo'. "
                "Se vence toda semana, o app do Google está em modo 'Teste' (o login dura só 7 dias): em "
                "console.cloud.google.com → Tela de consentimento OAuth → Público-alvo, clique em 'Publicar aplicativo' "
                "e depois conecte mais uma vez.")
    return f"YouTube: o Google não aceitou o login ({r.text[:200]}). Conecte de novo em 📺 YouTube e TikTok."


def _explicar_envio(r: httpx.Response) -> str:
    """Erro do YouTube em português, com o que fazer."""
    try:
        erro = r.json().get("error", {})
    except ValueError:
        erro = {}
    msg = str(erro.get("message", r.text))
    motivo = " ".join(str(e.get("reason", "")) for e in erro.get("errors", []) if isinstance(e, dict))
    if "has not been used in project" in msg or "accessNotConfigured" in motivo or "SERVICE_DISABLED" in r.text:
        return ("YouTube: a 'YouTube Data API v3' está desligada no seu projeto do Google. Abra "
                "console.cloud.google.com → APIs e serviços → Biblioteca → procure 'YouTube Data API v3' → Ativar "
                "(no mesmo projeto onde você criou o login). Espere uns 5 minutos e clique em 'Tentar publicar de novo'.")
    if "quotaExceeded" in motivo or "quota" in msg.lower():
        return ("YouTube: acabou a cota diária da API (cada envio gasta bastante). Ela volta sozinha à meia-noite "
                "do horário do Pacífico; clique em 'Tentar publicar de novo' amanhã.")
    if "uploadLimitExceeded" in motivo:
        return "YouTube: o canal atingiu o limite de envios do dia. Tente de novo amanhã."
    if r.status_code == 401 or "invalid_grant" in r.text:
        return "YouTube: o login venceu. Em 📺 YouTube e TikTok, clique em Conectar YouTube de novo."
    return f"YouTube recusou o envio: {msg[:400]}"
