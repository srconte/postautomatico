"""Link do jogo de Roblox: confere, limpa e descobre o nome sozinho."""
from __future__ import annotations

import logging
import re
from urllib.parse import unquote, urlparse

import httpx

log = logging.getLogger(__name__)
HOSTS = ("roblox.com", "ro.blox.com")


def limpar_link(txt: str) -> str:
    """Devolve o link pronto para a descrição. ValueError se não for do Roblox."""
    txt = (txt or "").strip()
    if not txt:
        return ""
    if re.fullmatch(r"\d{4,}", txt):
        return f"https://www.roblox.com/games/{txt}"
    u = urlparse(txt if "://" in txt else f"https://{txt}")
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not any(host == h or host.endswith("." + h) for h in HOSTS):
        raise ValueError("Esse link não é do Roblox. Abra o jogo no roblox.com e copie o endereço (…roblox.com/games/…).")
    if re.search(r"[\s<>\"']", txt):
        raise ValueError("O link do jogo tem caracteres estranhos. Copie de novo do navegador.")
    if m := re.search(r"/games/(\d+)(/[^/?#]+)?", u.path):  # tira rastreamento e servidor privado
        return f"https://www.roblox.com/games/{m[1]}{m[2] or ''}"
    return f"https://{host}{u.path}" + (f"?{u.query}" if u.query else "")


def nome_do_jogo(link: str, http: httpx.Client | None = None) -> str:
    """Nome oficial pela API pública do Roblox; se não responder, tira do próprio link."""
    m = re.search(r"/games/(\d+)(?:/([^/?#]+))?", link or "")
    if not m:
        return ""
    try:
        http = http or httpx.Client(timeout=8)
        universo = http.get(f"https://apis.roblox.com/universes/v1/places/{m[1]}/universe").json()["universeId"]
        nome = http.get("https://games.roblox.com/v1/games", params={"universeIds": universo}).json()["data"][0]["name"]
        if limpo := limpar_nome(nome):
            return limpo
    except Exception as e:  # noqa: BLE001
        log.info("Nome do jogo pelo Roblox não veio (%s); usando o do link", e)
    return limpar_nome(unquote(m[2] or "").replace("-", " "))


def limpar_nome(nome: str) -> str:
    """'[🎃 UPD 24] Blox Fruits 🍎' -> 'Blox Fruits'"""
    sem = re.sub(r"[\[(【][^\])】]*[\])】]", " ", nome or "")
    sem = re.sub(r"[^\w\s&'!:.\-+]", " ", sem)
    sem = re.sub(r"\s+", " ", sem).strip(" -:.")
    return (sem or re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", nome or "")).strip())[:60]


def em_alta(http: httpx.Client | None = None, limite: int = 12) -> list[dict]:
    """Jogos com mais gente agora. O Roblox não documenta esta consulta: se mudar, a lista vem vazia."""
    http = http or httpx.Client(timeout=15)
    r = http.get("https://apis.roblox.com/explore-api/v1/get-sort-content",
                 params={"sessionId": "cortes", "sortId": "top-playing-now", "device": "computer", "country": "all"})
    r.raise_for_status()
    jogos = []
    for j in r.json().get("games") or []:
        if j.get("name") and j.get("rootPlaceId"):
            jogos.append({"nome": limpar_nome(j["name"]), "jogando": int(j.get("playerCount") or 0),
                          "link": f"https://www.roblox.com/games/{int(j['rootPlaceId'])}"})
    return sorted(jogos, key=lambda j: -j["jogando"])[:limite]
