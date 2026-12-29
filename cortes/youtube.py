"""YouTube: login do canal, envio dos Shorts, números e busca do que está em alta (YouTube Data API v3).

Login fácil (padrão): "Conectar com código". O painel mostra um código, você digita em google.com/device e clica em
Permitir. Precisa de um app do Google do tipo "TVs e dispositivos de entrada limitada". O jeito antigo (app do tipo
"Aplicativo da Web") continua funcionando.

Regras do Google que mandam aqui:
 - app em modo "Teste": o login vence em 7 dias (publique o app);
 - projeto criado depois de 28/07/2020 e sem auditoria: o YouTube trava o vídeo enviado em PRIVADO até o projeto passar
   pela auditoria gratuita ("YouTube API Services - Audit and Quota Extension Form").
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

import httpx

from .config import salvar_ajustes, settings
from .db import Corte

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
    # você acabou de escolher este canal no painel: está confirmado
    salvar_ajustes({"youtube_refresh_token": dados["refresh_token"], "youtube_canal": canal, "canal_confirmado": True})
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


def titulo_final(titulo: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[<>]", "", titulo)).strip()[:100] or "Roblox"


def descricao_final(c: Corte) -> str:
    """Texto + jogo e link + crédito + rodapé do canal + hashtags. O YouTube não aceita < e > nem mais de 5000 bytes."""
    partes = [c.descricao.strip()]
    if c.jogo_nome or c.jogo_link:
        partes.append("\n".join(x for x in (f"🎮 Jogo: {c.jogo_nome}" if c.jogo_nome else "🎮 Jogo:", c.jogo_link) if x))
    if c.credito.strip():
        partes.append(f"🎥 Gravação: {c.credito.strip()}")
    partes += [settings().rodape.strip(), " ".join(c.hashtags)]
    texto = "\n\n".join(p for p in partes if p).replace("<", "").replace(">", "")
    return texto.encode()[:4900].decode(errors="ignore")


def _tags(c: Corte) -> list[str]:
    """Etiquetas do vídeo: no máximo 500 letras somadas (o YouTube recusa o envio se passar)."""
    tags, total = [], 0
    for t in dict.fromkeys([c.jogo_nome.replace(",", " ").strip(), "roblox", *(h.lstrip("#") for h in c.hashtags)]):
        if t and total + len(t) + 3 <= 450:
            tags.append(t)
            total += len(t) + 3
    return tags


class YouTube:
    def __init__(self, http: httpx.Client | None = None) -> None:
        self.http = http or httpx.Client(timeout=300)
        self._acesso = ""

    def _token(self) -> str:
        if self._acesso:
            return self._acesso
        s = settings()
        if not (s.youtube_client_id and s.youtube_client_secret and s.youtube_refresh_token):
            raise ErroYouTube("o YouTube não está conectado (abra 📺 Canal do YouTube)")
        r = self.http.post(TOKEN_URL, data={"client_id": s.youtube_client_id, "client_secret": s.youtube_client_secret,
                                            "refresh_token": s.youtube_refresh_token, "grant_type": "refresh_token"})
        if r.status_code >= 400:
            raise ErroYouTube(_explicar_login(r))
        self._acesso = r.json()["access_token"]
        return self._acesso

    def _ler(self, recurso: str, **params) -> dict:
        r = self.http.get(f"{API}/{recurso}", params=params, headers={"Authorization": f"Bearer {self._token()}"})
        if r.status_code >= 400:
            raise ErroYouTube(_explicar_envio(r))
        return r.json()

    def publicar(self, c: Corte, video: Path) -> tuple[str, str]:
        """Envia o Short. Devolve (id, link)."""
        s = settings()
        if s.modo_teste:
            log.info("[MODO TESTE] Short: %s", video.name)
            return f"teste-{int(time.time())}", ""
        if falta := s.falta_para_publicar():
            raise ErroYouTube(f"antes de publicar, {falta} em 📺 Canal do YouTube")
        token = self._token()
        meta = {"snippet": {"title": titulo_final(c.titulo), "description": descricao_final(c), "tags": _tags(c),
                            "categoryId": "20", "defaultLanguage": "pt-BR", "defaultAudioLanguage": "pt-BR"},  # 20 = Jogos
                "status": {"privacyStatus": s.youtube_privacidade or "public",
                           "selfDeclaredMadeForKids": s.publico == "criancas"}}
        tamanho = video.stat().st_size
        r = self.http.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"}, json=meta,
                           headers={"Authorization": f"Bearer {token}", "X-Upload-Content-Type": "video/mp4",
                                    "X-Upload-Content-Length": str(tamanho)})
        if r.status_code >= 400 or "location" not in r.headers:
            raise ErroYouTube(_explicar_envio(r))
        with open(video, "rb") as f:  # em pedaços: não carrega o vídeo inteiro na memória
            r = self.http.put(r.headers["location"], content=iter(lambda: f.read(1 << 20), b""),
                              headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4",
                                       "Content-Length": str(tamanho)})
        if r.status_code >= 400:
            raise ErroYouTube(_explicar_envio(r))
        vid = r.json()["id"]
        return vid, f"https://youtube.com/shorts/{vid}"

    def numeros(self, ids: list[str]) -> dict[str, dict]:
        saida = {}
        for i in range(0, len(ids), 50):
            for v in self._ler("videos", part="statistics,status", id=",".join(ids[i:i + 50])).get("items", []):
                e = v.get("statistics", {})
                saida[v["id"]] = {"views": int(e.get("viewCount", 0)), "likes": int(e.get("likeCount", 0)),
                                  "comentarios": int(e.get("commentCount", 0)),
                                  "privacidade": v.get("status", {}).get("privacyStatus", ""),
                                  "situacao": v.get("status", {}).get("uploadStatus", "processed"),
                                  "recusa": v.get("status", {}).get("rejectionReason", "")}
        return saida

    def em_alta(self, busca: str, desde: datetime, quantos: int = 20) -> list[dict]:
        """Shorts mais vistos desde a data, em português/Brasil (1 busca: 100 das 10.000 unidades diárias)."""
        achados = self._ler("search", part="id", q=f"{busca} shorts", type="video", videoDuration="short", order="viewCount",
                            regionCode="BR", relevanceLanguage="pt", maxResults=40,
                            publishedAfter=desde.strftime("%Y-%m-%dT%H:%M:%SZ")).get("items", [])
        ids = [x["id"]["videoId"] for x in achados if x.get("id", {}).get("videoId")]
        if not ids:
            return []
        itens = []
        for v in self._ler("videos", part="snippet,statistics,contentDetails", id=",".join(ids)).get("items", []):
            seg = _segundos(v.get("contentDetails", {}).get("duration", ""))
            if 0 < seg <= 180:
                itens.append({"titulo": v["snippet"]["title"][:120], "canal": v["snippet"]["channelTitle"][:60],
                              "views": int(v.get("statistics", {}).get("viewCount", 0)), "segundos": seg,
                              "link": f"https://youtube.com/shorts/{v['id']}"})
        return sorted(itens, key=lambda x: -x["views"])[:quantos]

    # ---------- gravações longas para cortar ----------
    def detalhes(self, ids: list[str]) -> list[dict]:
        itens = []
        for i in range(0, len(ids), 50):
            for v in self._ler("videos", part="snippet,statistics,contentDetails,status", id=",".join(ids[i:i + 50])).get("items", []):
                s = v["snippet"]
                itens.append({"id": v["id"], "titulo": s["title"][:120], "canal": s["channelTitle"][:60], "canal_id": s["channelId"],
                              "descricao": s.get("description", "")[:3000], "publicado": s["publishedAt"],
                              "capa": s.get("thumbnails", {}).get("medium", {}).get("url", ""),
                              "views": int(v.get("statistics", {}).get("viewCount", 0)),
                              "likes": int(v.get("statistics", {}).get("likeCount", 0)),
                              "comentarios": int(v.get("statistics", {}).get("commentCount", 0)),
                              "idioma": s.get("defaultAudioLanguage") or s.get("defaultLanguage") or "", "ao_vivo": s.get("liveBroadcastContent", "none") != "none",
                              "segundos": _segundos(v.get("contentDetails", {}).get("duration", "")),
                              "licenca": v.get("status", {}).get("license", "")})
        return itens

    def sobre_canais(self, canais: list[str]) -> dict[str, dict]:
        """Tamanho e país (quando o dono informou) de cada canal."""
        saida = {}
        for i in range(0, len(canais), 50):
            for c in self._ler("channels", part="snippet,statistics", id=",".join(canais[i:i + 50])).get("items", []):
                saida[c["id"]] = {"inscritos": int(c.get("statistics", {}).get("subscriberCount", 0)),
                                  "pais": c.get("snippet", {}).get("country", "")}
        return saida

    def gravacoes(self, busca: str, desde: datetime, livres: bool = True) -> list[dict]:
        """Vídeos médios e longos mais vistos (2 buscas). livres = só licença Creative Commons."""
        ids: list[str] = []
        licenca = {"videoLicense": "creativeCommon"} if livres else {}
        for duracao in ("medium", "long"):
            ids += [x["id"]["videoId"] for x in self._ler(
                "search", part="id", q=busca, type="video", videoDuration=duracao, order="viewCount", relevanceLanguage="pt",
                regionCode="BR", maxResults=50, **licenca, publishedAfter=desde.strftime("%Y-%m-%dT%H:%M:%SZ")).get("items", [])
                if x.get("id", {}).get("videoId")]
        return self.detalhes(list(dict.fromkeys(ids)))

    def do_canal(self, cid: str) -> list[dict]:
        """Últimos envios de um canal (lista "UU..." do próprio YouTube: gasta quase nada)."""
        r = self._ler("playlistItems", part="contentDetails", playlistId="UU" + cid[2:], maxResults=30)
        return self.detalhes([x["contentDetails"]["videoId"] for x in r.get("items", [])])

    def canal(self, endereco: str) -> dict:
        """{id, nome} de um canal pelo link, @usuario ou ID."""
        txt = endereco.strip()
        if m := re.search(r"(?:^|/channel/)(UC[\w-]{22})(?![\w-])", txt):
            filtro = {"id": m[1]}
        elif m := re.search(r"@([\w.\-·]{3,40})", txt):
            filtro = {"forHandle": "@" + m[1]}
        else:
            raise ErroYouTube("escreva o canal como @nome ou cole o endereço dele (youtube.com/@nome)")
        itens = self._ler("channels", part="snippet", **filtro).get("items", [])
        if not itens:
            raise ErroYouTube("não achei esse canal")
        return {"id": itens[0]["id"], "nome": re.sub(r"[|\r\n]", " ", itens[0]["snippet"]["title"])[:60]}


def _segundos(iso: str) -> int:
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    return sum(int(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1))) if m else 0


def _explicar_login(r: httpx.Response) -> str:
    """O Google não renovou o login guardado: diz por quê e como resolver."""
    if "invalid_grant" in r.text:
        return ("YouTube: o login venceu. Conecte de novo em 📺 Canal do YouTube e clique em 'Publicar de novo'. "
                "Se vence toda semana, o app do Google está em modo 'Teste' (o login dura só 7 dias): em "
                "console.cloud.google.com → Tela de consentimento OAuth → Público-alvo, clique em 'Publicar aplicativo' "
                "e depois conecte mais uma vez.")
    return f"YouTube: o Google não aceitou o login ({r.text[:200]}). Conecte de novo em 📺 Canal do YouTube."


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
                "(no mesmo projeto onde você criou o login). Espere uns 5 minutos e clique em 'Publicar de novo'.")
    if "quotaExceeded" in motivo or "quota" in msg.lower():
        return ("YouTube: acabou a cota diária da API (cada envio gasta bastante). Ela volta sozinha à meia-noite "
                "do horário do Pacífico; clique em 'Publicar de novo' amanhã.")
    if "uploadLimitExceeded" in motivo:
        return "YouTube: o canal atingiu o limite de envios do dia. Tente de novo amanhã."
    if r.status_code == 401 or "invalid_grant" in r.text:
        return "YouTube: o login venceu. Em 📺 Canal do YouTube, clique em Conectar YouTube de novo."
    return f"YouTube recusou: {msg[:400]}"
