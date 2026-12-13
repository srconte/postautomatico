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
            msg = f"{erro.get('message', r.text)} (código {erro.get('code')})"
            raise ErroInstagram(msg + explicar(erro))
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
    def publicar(self, formato: str, midias: list[Path], legenda: str, titulo: str = "") -> ResultadoPublicacao:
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


# ----------------------------------------------------------------------
# Conexão simplificada: você cola SÓ o token; o resto o sistema descobre.
# ----------------------------------------------------------------------
BASE_INSTAGRAM = "https://graph.instagram.com/v23.0"   # "Login do Instagram" (sem Página do Facebook)
BASE_FACEBOOK = "https://graph.facebook.com/v23.0"     # "Login do Facebook" (conta ligada a uma Página)


def descobrir_conta(token: str, http: httpx.Client | None = None, ig_id: str = "") -> dict:
    """Descobre ID, @ e tipo de API a partir do token. Devolve {ig_user_id, ig_username, ig_api_base}."""
    http = http or httpx.Client(timeout=30)
    token = "".join(token.split())  # tira espaços e quebras de linha coladas sem querer
    # 1) Token do "Login do Instagram" (o jeito mais fácil, gerado no painel do app da Meta)
    r = http.get(f"{BASE_INSTAGRAM}/me", params={"fields": "user_id,username,account_type", "access_token": token})
    if r.status_code == 200 and "error" not in r.json():
        d = r.json()
        return {"ig_user_id": str(d.get("user_id") or d["id"]), "ig_username": d.get("username", ""),
                "ig_api_base": BASE_INSTAGRAM, "ig_token": token, "permanente": True}
    # 2) Token do "Login do Facebook" (EAA..., conta Instagram ligada a uma Página)
    permanente = False
    s = settings()
    if s.meta_app_id and s.meta_app_secret:
        # troca o token de ~1 hora por um de 60 dias; o token da Página gerado dele NÃO expira
        t = http.get(f"{BASE_FACEBOOK}/oauth/access_token", params={
            "grant_type": "fb_exchange_token", "client_id": s.meta_app_id, "client_secret": s.meta_app_secret,
            "fb_exchange_token": token})
        if t.status_code == 200 and t.json().get("access_token"):
            token, permanente = t.json()["access_token"], True
        else:
            log.warning("Não consegui trocar por token longo: %s", t.text[:300])
    # 2a) "API do Instagram (login unificado)": o token já é da conta do Instagram
    ig_id = "".join(ch for ch in (ig_id or "") if ch.isdigit())
    tentativas = [(BASE_FACEBOOK, ig_id), (BASE_INSTAGRAM, ig_id)] if ig_id else []
    tentativas.append((BASE_FACEBOOK, "me"))
    for base, alvo in tentativas:
        u = http.get(f"{base}/{alvo}", params={"fields": "id,username", "access_token": token})
        if u.status_code == 200 and u.json().get("username"):
            return {"ig_user_id": str(ig_id or u.json()["id"]), "ig_username": u.json()["username"], "ig_api_base": base,
                    "ig_token": token, "permanente": permanente}
    r = http.get(f"{BASE_FACEBOOK}/me/accounts",
                 params={"fields": "name,access_token,instagram_business_account{id,username}", "access_token": token})
    if r.status_code == 200:
        for pagina in r.json().get("data", []):
            ig = pagina.get("instagram_business_account")
            if ig:
                return {"ig_user_id": str(ig["id"]), "ig_username": ig.get("username", ""),
                        "ig_api_base": BASE_FACEBOOK, "ig_token": pagina.get("access_token") or token,
                        "permanente": permanente}
        # Login do Facebook para Empresas: o Instagram pode ter sido liberado direto, sem Página
        for ig_id in _instagrams_liberados(token, http):
            u = http.get(f"{BASE_FACEBOOK}/{ig_id}", params={"fields": "id,username", "access_token": token})
            if u.status_code == 200 and "username" in u.json():
                return {"ig_user_id": str(ig_id), "ig_username": u.json()["username"], "ig_api_base": BASE_FACEBOOK,
                        "ig_token": token, "permanente": permanente}
        nomes = ", ".join(p.get("name", "?") for p in r.json().get("data", [])) or "nenhuma"
        if _diagnostico:
            nomes += f"; tipo do token: {_diagnostico.get('tipo')}; permissões: {_diagnostico.get('permissões')}"
        raise ErroInstagram("Token aceito, mas nenhuma Página do Facebook liberada tem um Instagram Profissional ligado "
                            f"(Páginas liberadas: {nomes}). Ligue o Instagram da E10 à Página da E10 "
                            "(Página → Configurações → Contas vinculadas → Instagram) e gere o token de novo.")
    try:
        msg = r.json().get("error", {}).get("message", r.text)
    except Exception:
        msg = r.text
    raise ErroInstagram(f"Token não aceito pela Meta: {msg}")


_diagnostico: dict = {}


def _instagrams_liberados(token: str, http: httpx.Client) -> list[str]:
    """IDs de Instagram que o token pode usar, segundo a própria Meta (debug_token e portfólios)."""
    ids: list[str] = []
    s = settings()
    chave_app = f"{s.meta_app_id}|{s.meta_app_secret}" if s.meta_app_id and s.meta_app_secret else token
    d = http.get(f"{BASE_FACEBOOK}/debug_token", params={"input_token": token, "access_token": chave_app})
    _diagnostico.clear()
    if d.status_code == 200:
        dados = d.json().get("data", {})
        _diagnostico["permissões"] = ", ".join(dados.get("scopes", [])) or "nenhuma"
        _diagnostico["tipo"] = dados.get("type", "?")
        for esc in dados.get("granular_scopes", []):
            if esc.get("scope", "").startswith("instagram"):
                ids += [str(i) for i in esc.get("target_ids", []) if str(i) not in ids]
    b = http.get(f"{BASE_FACEBOOK}/me/businesses",
                 params={"fields": "instagram_business_accounts{id,username}", "access_token": token})
    if b.status_code == 200:
        for neg in b.json().get("data", []):
            for ig in neg.get("instagram_business_accounts", {}).get("data", []):
                if str(ig["id"]) not in ids:
                    ids.append(str(ig["id"]))
    return ids


def renovar_token(token: str, http: httpx.Client | None = None) -> str | None:
    """Renova o token do Login do Instagram por mais 60 dias. None se não for desse tipo."""
    http = http or httpx.Client(timeout=30)
    r = http.get("https://graph.instagram.com/refresh_access_token",
                 params={"grant_type": "ig_refresh_token", "access_token": token})
    if r.status_code == 200 and r.json().get("access_token"):
        return r.json()["access_token"]
    log.warning("Renovação do token do Instagram falhou: %s", r.text[:300])
    return None


def manter_token_em_dia() -> None:
    """Rodado pelo agendador 1x por dia: renova o token se tiver mais de 7 dias."""
    from datetime import datetime, timedelta

    from ..config import salvar_ajustes

    s = settings()
    if not s.ig_token:
        return
    agora = datetime.now(s.fuso)
    if s.ig_token_renovado_em:
        try:
            if agora - datetime.fromisoformat(s.ig_token_renovado_em) < timedelta(days=7):
                return
        except ValueError:
            pass
    if "graph.instagram.com" in s.ig_api_base:
        novo = renovar_token(s.ig_token)
    elif s.meta_app_id and s.meta_app_secret:  # token EAA: estende por mais 60 dias
        try:
            r = httpx.get(f"{BASE_FACEBOOK}/oauth/access_token", timeout=30, params={
                "grant_type": "fb_exchange_token", "client_id": s.meta_app_id,
                "client_secret": s.meta_app_secret, "fb_exchange_token": s.ig_token})
            novo = r.json().get("access_token") if r.status_code == 200 else None
        except httpx.HTTPError:
            novo = None
    else:
        return
    if novo:
        salvar_ajustes({"ig_token": novo, "ig_token_renovado_em": agora.isoformat()})
        log.info("Token do Instagram renovado por mais 60 dias")


def explicar(erro: dict) -> str:
    """Traduz os erros mais comuns da Meta para o que fazer."""
    msg, cod = str(erro.get("message", "")).lower(), erro.get("code")
    if "api access blocked" in msg or (cod == 200 and "blocked" in msg):
        return (" → A Meta bloqueou o acesso do seu APP (não é o post). Entre em developers.facebook.com → seu app e "
                "veja o aviso no topo: costuma ser a 'Verificação de uso de dados' anual pendente, o app restrito por "
                "política, ou o app em modo Desenvolvimento sem a sua conta como administrador. Depois de resolver, "
                "clique em 'Tentar publicar de novo'.")
    if cod == 190 or "access token" in msg or "session has expired" in msg:
        return " → O token do Instagram venceu ou foi trocado. Gere um novo e cole em Configurações."
    if cod == 10 or cod == 200 and "permission" in msg:
        return (" → Falta permissão no token (instagram_content_publish / instagram_basic / pages_show_list). "
                "Gere o token de novo marcando essas permissões.")
    if cod == 9004 or "media" in msg and ("url" in msg or "download" in msg):
        return (" → O Instagram não conseguiu baixar a imagem/vídeo do seu servidor. Confira em Configurações se o "
                "'Endereço público do painel' abre de fora (no celular, com o Wi-Fi desligado).")
    if cod == 4 or cod == 17 or cod == 32 or "rate limit" in msg or "request limit" in msg:
        return " → Limite de chamadas da Meta. Espere 1 hora e tente de novo."
    return ""
