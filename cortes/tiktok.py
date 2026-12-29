"""TikTok: cada corte publicado vai também para a caixa de entrada da sua conta, como rascunho (Content Posting API oficial).

Por que rascunho e não post direto: com app sem auditoria o TikTok só aceita post direto em conta privada, e as regras deles
recusam auditar ferramenta feita só para as contas de quem a usa. No rascunho, quem publica é você, pelo celular.

O login é o de "app de computador" (Login Kit for Desktop): volta para 127.0.0.1, então o painel não precisa de domínio nem HTTPS.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from . import config, db
from .config import settings

log = logging.getLogger(__name__)

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com/v2"
ESCOPOS = "user.info.basic,video.upload"
RETORNO = "http://127.0.0.1:3455/callback/"
PEDACO, MAX_INTEIRO = 10_000_000, 64_000_000   # o TikTok aceita pedaços de 5 a 64 MB; o último leva o resto
MAX_TENTATIVAS = 5

PENDENTE, CONFERINDO, NA_CAIXA, PUBLICADO, ERRO = "pendente", "conferindo", "na_caixa", "publicado", "erro"

RECUSAS = {
    "spam_risk_too_many_pending_share": "O TikTok só guarda 5 rascunhos por dia sem publicar. Publique ou apague os que estão "
                                        "esperando no aplicativo: este vai sozinho depois.",
    "spam_risk_user_banned_from_posting": "O TikTok bloqueou esta conta para postar. Veja os avisos no aplicativo.",
    "scope_not_authorized": "Falta permissão para enviar vídeos. Conecte de novo e deixe todas as permissões marcadas.",
    "access_token_invalid": "A conexão com o TikTok caiu. Conecte de novo.",
    "invalid_grant": "A conexão com o TikTok venceu. Conecte de novo.",
    "invalid_client": "O TikTok não reconheceu o Client key ou o Client secret. Confira se são os do Sandbox.",
    "auth_removed": "Você removeu o acesso do app no TikTok. Conecte de novo.",
    "file_format_check_failed": "O TikTok não aceitou o formato do vídeo.",
    "duration_check_failed": "O TikTok não aceitou a duração do vídeo.",
    "frame_rate_check_failed": "O TikTok não aceitou os quadros por segundo do vídeo.",
    "picture_size_check_failed": "O TikTok não aceitou o tamanho da imagem do vídeo.",
}
RECONECTAR = {"scope_not_authorized", "access_token_invalid", "invalid_grant", "invalid_client", "auth_removed"}

_trava = threading.Lock()
_acesso = {"de": "", "token": "", "vence": 0.0}
_logins: dict[str, tuple[str, float]] = {}   # estado -> (segredo do login, quando vence)


class ErroTikTok(RuntimeError):
    def __init__(self, codigo: str, texto: str = "") -> None:
        super().__init__(RECUSAS.get(codigo) or f"O TikTok recusou: {texto or 'sem explicação'} ({codigo or 'sem código'})")
        self.codigo = codigo


def _http() -> httpx.Client:
    return httpx.Client(timeout=120)


# ---------- login ----------
def iniciar_login() -> str:
    """Endereço da página do TikTok onde você autoriza."""
    for velho in [k for k, (_, vence) in _logins.items() if vence < time.time()]:
        _logins.pop(velho)
    estado, segredo = secrets.token_urlsafe(16), secrets.token_urlsafe(48)
    _logins[estado] = (segredo, time.time() + 1800)
    return AUTH_URL + "?" + urlencode({
        "client_key": settings().tiktok_client_key, "scope": ESCOPOS, "response_type": "code", "redirect_uri": RETORNO, "state": estado,
        # o TikTok pede o SHA-256 em hexadecimal, diferente do padrão (base64)
        "code_challenge": hashlib.sha256(segredo.encode()).hexdigest(), "code_challenge_method": "S256"})


def concluir_login(endereco: str) -> str:
    """Recebe o endereço em que o navegador parou depois de autorizar. Devolve o nome da conta."""
    q = {k: v[0] for k, v in parse_qs(urlparse(endereco.strip()).query).items()}
    if q.get("error"):
        raise ErroTikTok(q["error"], q.get("error_description", ""))
    if not q.get("code") or not q.get("state"):
        raise ValueError("Copie o endereço inteiro da página de erro. Ele começa com 127.0.0.1:3455 e é bem comprido.")
    segredo, vence = _logins.pop(q["state"], ("", 0))
    if vence < time.time():
        raise ValueError("Esse login já venceu. Abra o TikTok pelo botão de novo e cole o endereço novo.")
    with _http() as http:
        j = _pedir_token(http, {"grant_type": "authorization_code", "code": q["code"], "redirect_uri": RETORNO, "code_verifier": segredo})
        if "video.upload" not in j.get("scope", ESCOPOS):
            raise ErroTikTok("scope_not_authorized")
        r = http.get(f"{API}/user/info/", params={"fields": "open_id,display_name"}, headers={"Authorization": f"Bearer {j['access_token']}"})
    nome = (r.json().get("data", {}).get("user", {}).get("display_name", "") if r.status_code == 200 else "") or "sua conta"
    config.salvar_ajustes({"tiktok_refresh_token": j["refresh_token"], "tiktok_nome": nome, "tiktok_ativo": True})
    db.tiktok_acordar()   # o que estava esperando a conexão sai no próximo minuto
    return nome


def _pedir_token(http: httpx.Client, dados: dict) -> dict:
    s = settings()
    r = http.post(f"{API}/oauth/token/", data={"client_key": s.tiktok_client_key, "client_secret": s.tiktok_client_secret, **dados})
    j = _json(r)
    if r.status_code >= 400 or not j.get("access_token"):
        raise ErroTikTok(str(j.get("error") or r.status_code), j.get("error_description", ""))
    return j


def _token(http: httpx.Client) -> str:
    with _trava:
        atual = settings().tiktok_refresh_token
        if _acesso["de"] == atual and time.time() < _acesso["vence"]:
            return _acesso["token"]
        j = _pedir_token(http, {"grant_type": "refresh_token", "refresh_token": atual})
        novo = j.get("refresh_token") or atual
        if novo != atual:   # o TikTok pode trocar o token a cada uso: o antigo deixa de valer
            config.salvar_ajustes({"tiktok_refresh_token": novo})
        _acesso.update(de=novo, token=j["access_token"], vence=time.time() + float(j.get("expires_in", 3600)) - 600)
        return _acesso["token"]


def desconectar() -> None:
    s = settings()
    if s.tiktok_refresh_token:
        try:
            with _http() as http:
                http.post(f"{API}/oauth/revoke/", data={"client_key": s.tiktok_client_key, "client_secret": s.tiktok_client_secret,
                                                        "token": _token(http)})
        except (httpx.HTTPError, ErroTikTok) as e:
            log.info("TikTok: não deu para avisar que desconectou: %s", e)
    config.apagar_ajustes("tiktok_refresh_token", "tiktok_nome")
    config.salvar_ajustes({"tiktok_ativo": False})


# ---------- envio ----------
def _json(r: httpx.Response) -> dict:
    try:
        return r.json()
    except ValueError:
        return {}


def _api(http: httpx.Client, caminho: str, corpo: dict) -> dict:
    r = http.post(f"{API}{caminho}", json=corpo, headers={"Authorization": f"Bearer {_token(http)}"})
    j = _json(r)
    erro = j.get("error") or {}
    if r.status_code >= 400 or erro.get("code") not in (None, "", "ok"):
        raise ErroTikTok(erro.get("code") or str(r.status_code), erro.get("message", ""))
    return j.get("data") or {}


def _enviar(http: httpx.Client, t: dict, video: Path) -> None:
    tamanho = video.stat().st_size
    pedaco = tamanho if tamanho <= MAX_INTEIRO else PEDACO
    total = max(1, tamanho // pedaco)
    dados = _api(http, "/post/publish/inbox/video/init/", {"source_info": {
        "source": "FILE_UPLOAD", "video_size": tamanho, "chunk_size": pedaco, "total_chunk_count": total}})
    db.tiktok_mudar(t["corte_id"], publish_id=dados["publish_id"])   # se cair no meio, dá para conferir se chegou
    with video.open("rb") as f:
        for i in range(total):
            inicio = i * pedaco
            fim = tamanho if i == total - 1 else inicio + pedaco
            f.seek(inicio)
            parte = f.read(fim - inicio)
            for vez in range(3):
                r = http.put(dados["upload_url"], content=parte, headers={
                    "Content-Type": "video/mp4", "Content-Range": f"bytes {inicio}-{fim - 1}/{tamanho}"})
                if r.status_code < 500:
                    break
                time.sleep(2 * vez)
            if r.status_code >= 400:
                raise ErroTikTok(str(r.status_code), "o arquivo não terminou de subir")


def _situacao(http: httpx.Client, publish_id: str) -> dict:
    return _api(http, "/post/publish/status/fetch/", {"publish_id": publish_id})


def _conferir(http: httpx.Client, t: dict) -> None:
    """Chegou na caixa? Você já publicou?"""
    agora, cid = db.agora(), t["corte_id"]
    st = _situacao(http, t["publish_id"])
    if st.get("status") == "PUBLISH_COMPLETE":
        db.tiktok_mudar(cid, status=PUBLICADO, erro="")
    elif st.get("status") == "SEND_TO_USER_INBOX":
        db.tiktok_mudar(cid, status=NA_CAIXA, erro="", proxima=(agora + timedelta(hours=1)).isoformat())
    elif st.get("status") == "FAILED":
        motivo = st.get("fail_reason", "")
        db.tiktok_mudar(cid, status=ERRO, erro=str(ErroTikTok(motivo, "não conseguiu preparar o vídeo")))
    elif t["status"] == CONFERINDO and agora - datetime.fromisoformat(t["quando"]) > timedelta(hours=2):
        db.tiktok_mudar(cid, status=ERRO, erro="O TikTok demorou demais para preparar o vídeo. Veja no aplicativo se ele chegou antes de mandar de novo.")


def _tratar_pendente(http: httpx.Client, t: dict) -> None:
    cid, c = t["corte_id"], db.corte(t["corte_id"])
    video = settings().dir_cortes / c.arquivo if c and c.arquivo else None
    if t["publish_id"] and _situacao(http, t["publish_id"]).get("status") in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
        pass   # a tentativa anterior chegou, só a resposta se perdeu: não manda duas vezes
    elif not video or not video.exists():
        db.tiktok_mudar(cid, status=ERRO, erro="O arquivo deste corte já saiu da VPS.")
        return
    else:
        _enviar(http, t, video)
        log.info("TikTok: corte #%s enviado", cid)
    db.tiktok_mudar(cid, status=CONFERINDO, erro="", quando=db.agora().isoformat(), proxima="")


def trabalhar() -> None:
    """A cada minuto: confere os que já foram e manda um dos que esperam."""
    if not settings().tiktok_ligado or settings().modo_teste:
        return
    agora, mandou = db.agora(), False
    with _http() as http:
        for t in db.tiktok_lista(PENDENTE, CONFERINDO, NA_CAIXA):
            if t["proxima"] > agora.isoformat() or (t["status"] == PENDENTE and mandou):
                continue
            try:
                if t["status"] == PENDENTE:
                    mandou = True
                    _tratar_pendente(http, t)
                elif agora - datetime.fromisoformat(t["quando"]) < timedelta(days=7):
                    _conferir(http, t)
            except (ErroTikTok, httpx.HTTPError) as e:
                _adiar(t, e, agora)
                if getattr(e, "codigo", "") in RECONECTAR:
                    return


def _adiar(t: dict, e: Exception, agora: datetime) -> None:
    log.warning("TikTok: corte #%s: %s", t["corte_id"], e)
    codigo = getattr(e, "codigo", "")
    texto = str(e) if codigo else "Não consegui falar com o TikTok. Tento de novo em alguns minutos."
    if t["status"] == NA_CAIXA:   # já chegou: falha ao conferir não muda nada para você
        db.tiktok_mudar(t["corte_id"], proxima=(agora + timedelta(hours=1)).isoformat())
        return
    if codigo in RECONECTAR or codigo == "spam_risk_too_many_pending_share":   # depende de você, não conta como tentativa
        db.tiktok_mudar(t["corte_id"], erro=texto, proxima=(agora + timedelta(hours=1)).isoformat())
        return
    n = t["tentativas"] + 1
    db.tiktok_mudar(t["corte_id"], tentativas=n, erro=texto, status=ERRO if n >= MAX_TENTATIVAS else t["status"],
                    proxima=(agora + timedelta(minutes=5 * n)).isoformat())


def legenda(c: db.Corte) -> str:
    """O TikTok não recebe a legenda junto com o rascunho: ela aparece no painel para você copiar."""
    tags = [h for h in c.hashtags if h.lower() not in ("#shorts", "#short", "#youtubeshorts")][:5]
    partes = [c.titulo.strip(), f"🎮 Jogo: {c.jogo_nome}" if c.jogo_nome else "", f"🎥 Gravação: {c.credito.strip()}" if c.credito.strip() else "",
              " ".join(tags)]
    return "\n".join(p for p in partes if p)[:2000]
