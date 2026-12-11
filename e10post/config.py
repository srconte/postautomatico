"""Carrega .env, marca.yaml e agenda.yaml."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")


def _bool(nome: str, padrao: bool) -> bool:
    v = os.getenv(nome)
    if v is None or v == "":
        return padrao
    return v.strip().lower() in ("1", "true", "sim", "yes", "on")


@dataclass(frozen=True)
class Settings:
    anthropic_model: str = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
    tem_claude: bool = bool(os.getenv("ANTHROPIC_API_KEY"))
    fuso: ZoneInfo = field(default_factory=lambda: ZoneInfo(os.getenv("FUSO_HORARIO", "America/Sao_Paulo")))
    dir_dados: Path = Path(os.getenv("DIR_DADOS", str(RAIZ / "data")))
    url_publica: str = os.getenv("URL_PUBLICA", "http://localhost:8000").rstrip("/")
    aprovacao_manual: bool = _bool("APROVACAO_MANUAL", True)
    modo_teste: bool = _bool("MODO_TESTE", True)  # não publica de verdade
    painel_usuario: str = os.getenv("PAINEL_USUARIO", "admin")
    painel_senha: str = os.getenv("PAINEL_SENHA", "")
    # Instagram (Graph API)
    ig_user_id: str = os.getenv("IG_USER_ID", "")
    ig_token: str = os.getenv("IG_ACCESS_TOKEN", "")
    ig_api_base: str = os.getenv("IG_API_BASE", "https://graph.facebook.com/v23.0")
    # YouTube / TikTok (fases seguintes)
    youtube_client_secret: str = os.getenv("YOUTUBE_CLIENT_SECRET_FILE", "")
    tiktok_token: str = os.getenv("TIKTOK_ACCESS_TOKEN", "")

    @property
    def dir_midia(self) -> Path:
        return self.dir_dados / "midia"

    @property
    def db_path(self) -> Path:
        return self.dir_dados / "e10post.db"


@lru_cache
def settings() -> Settings:
    s = Settings()
    s.dir_midia.mkdir(parents=True, exist_ok=True)
    (s.dir_dados / "repost_autorizado").mkdir(parents=True, exist_ok=True)
    return s


@lru_cache
def marca() -> dict:
    with open(RAIZ / "config" / "marca.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


@lru_cache
def agenda() -> dict:
    with open(RAIZ / "config" / "agenda.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def caminho(rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else RAIZ / p
