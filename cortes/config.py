"""Configuração: o que você salva no painel fica em data/config/ajustes.json e vale mais que o .env.

O arquivo é relido sozinho quando muda (não precisa reiniciar). As chaves de IA e o app do Google que já
estavam salvos na versão anterior do sistema continuam valendo.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

DIR_DADOS = Path(os.getenv("DIR_DADOS", str(RAIZ / "data")))
DIR_CONFIG = DIR_DADOS / "config"
DIR_FONTES = RAIZ / "assets" / "fonts"
FONTE = DIR_FONTES / "CortesBlack.ttf"

# campo -> (variável do .env, padrão)
CAMPOS = {
    # IAs
    "anthropic_api_key": ("ANTHROPIC_API_KEY", ""),
    "anthropic_model": ("ANTHROPIC_MODEL", "claude-opus-5-5"),
    "modo_ia": ("MODO_IA", "economico"),
    "openai_api_key": ("OPENAI_API_KEY", ""),
    "gemini_api_key": ("GEMINI_API_KEY", ""),
    "gemini_modelo": ("GEMINI_MODELO", "gemini-3.5-flash-lite"),
    "transcricao": ("TRANSCRICAO", "auto"),           # auto | openai | gemini | nao
    "transcricao_modelo": ("TRANSCRICAO_MODELO", "whisper-1"),
    # sistema
    "fuso_horario": ("FUSO_HORARIO", "America/Sao_Paulo"),
    "url_publica": ("URL_PUBLICA", "http://localhost:8000"),
    "aprovar_cortes": ("", True),                     # chave nova: não herda o "automático" do sistema antigo
    "modo_teste": ("MODO_TESTE", True),
    # YouTube
    "youtube_client_id": ("YOUTUBE_CLIENT_ID", ""),
    "youtube_client_secret": ("YOUTUBE_CLIENT_SECRET", ""),
    "youtube_refresh_token": ("YOUTUBE_REFRESH_TOKEN", ""),
    "youtube_canal": ("YOUTUBE_CANAL", ""),
    "youtube_privacidade": ("YOUTUBE_PRIVACIDADE", "public"),
    "canal_confirmado": ("", False),                  # nada é publicado antes de você confirmar o canal
    "publico": ("", ""),                              # "geral" ou "criancas": o YouTube exige essa resposta
    # TikTok (rascunho na caixa de entrada). "ativo" é chave nova: a conta do sistema antigo não vale aqui
    "tiktok_client_key": ("", ""),
    "tiktok_client_secret": ("", ""),
    "tiktok_refresh_token": ("", ""),
    "tiktok_nome": ("", ""),
    "tiktok_ativo": ("", False),
    # canal e cortes
    "horarios": ("", "12:00, 17:00, 20:00"),
    "hashtags_base": ("", "#roblox #robloxbrasil #shorts"),
    "rodape": ("", ""),
    "cor_destaque": ("", "#FFE600"),
    "legendas": ("", True),
    "edicao": ("", "narrador"),                       # narrador (com efeitos) | efeitos | limpo
    "voz": ("", "Puck"),                              # voz do narrador
    "mostrar_jogo": ("", True),
    # busca de vídeos no YouTube
    "baixar_youtube": ("", False),                    # você liga no painel depois de ler os riscos
    "busca_automatica": ("", False),
    "busca_palavras": ("", ""),                       # vazio = os jogos que estão em alta
    "canais_autorizados": ("", ""),                   # "id|nome", um por linha
}
SEGREDOS = {"anthropic_api_key", "openai_api_key", "gemini_api_key", "youtube_client_secret", "youtube_refresh_token",
            "tiktok_client_secret", "tiktok_refresh_token"}
NOTA_MINIMA = 65   # abaixo disso o piloto automático não posta sozinho
POR_PESSOA = 2     # variedade: máximo por dia da mesma pessoa, tanto de vídeos baixados quanto de Shorts postados
DIAS_LIMPEZA = 3   # prazo máximo na VPS depois de pronto/publicado (sai antes se o YouTube já confirmou)
FOLGA_DISCO = 3 * 1024 ** 3   # sempre sobra isso livre na VPS (os outros projetos precisam)


@dataclass
class Settings:
    anthropic_api_key: str
    anthropic_model: str
    modo_ia: str
    openai_api_key: str
    gemini_api_key: str
    gemini_modelo: str
    transcricao: str
    transcricao_modelo: str
    fuso_horario: str
    url_publica: str
    aprovar_cortes: bool
    modo_teste: bool
    youtube_client_id: str
    youtube_client_secret: str
    youtube_refresh_token: str
    youtube_canal: str
    youtube_privacidade: str
    canal_confirmado: bool
    publico: str
    tiktok_client_key: str
    tiktok_client_secret: str
    tiktok_refresh_token: str
    tiktok_nome: str
    tiktok_ativo: bool
    horarios: str
    hashtags_base: str
    rodape: str
    cor_destaque: str
    legendas: bool
    edicao: str
    voz: str
    mostrar_jogo: bool
    baixar_youtube: bool
    busca_automatica: bool
    busca_palavras: str
    canais_autorizados: str

    @property
    def efeitos(self) -> bool:
        """Zoom, efeitos sonoros e abertura com o melhor momento."""
        return self.edicao != "limpo"

    @property
    def piloto(self) -> bool:
        """Faz tudo e posta sozinho."""
        return self.baixar_youtube and self.busca_automatica and not self.aprovar_cortes

    @property
    def tiktok_ligado(self) -> bool:
        return self.tiktok_ativo and bool(self.tiktok_refresh_token)

    @property
    def tem_ia(self) -> bool:
        return bool(self.anthropic_api_key or self.gemini_api_key)

    @property
    def fuso(self) -> ZoneInfo:
        return ZoneInfo(self.fuso_horario)

    @property
    def lista_horarios(self) -> list[str]:
        return horarios_validos(self.horarios) or ["18:00"]

    @property
    def dir_cortes(self) -> Path:
        return DIR_DADOS / "cortes"

    @property
    def dir_envios(self) -> Path:
        return DIR_DADOS / "cortes_envios"

    @property
    def db_path(self) -> Path:
        return DIR_DADOS / "cortes.db"

    @property
    def painel_usuario(self) -> str:
        return os.getenv("PAINEL_USUARIO", "admin")

    @property
    def painel_senha(self) -> str:
        return os.getenv("PAINEL_SENHA", "")

    def falta_para_publicar(self) -> str:
        """Motivo de ainda não poder publicar ('' = pode)."""
        if self.modo_teste:
            return ""
        if not self.youtube_refresh_token:
            return "conecte o canal do YouTube"
        if not self.canal_confirmado:
            return "confirme se o canal conectado é o do Roblox"
        if self.publico not in ("geral", "criancas"):
            return "responda se os vídeos são feitos para crianças"
        return ""


def horarios_validos(txt: str) -> list[str]:
    achados = re.findall(r"\b([01]?\d|2[0-3])[:h]([0-5]\d)\b", txt or "")
    return sorted({f"{int(h):02d}:{m}" for h, m in achados})


def _bool(v, padrao: bool) -> bool:
    if v is None or v == "":
        return padrao
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "sim", "yes", "on")


_ARQ = DIR_CONFIG / "ajustes.json"
_cache: tuple[int, Settings] | None = None


def ajustes_salvos() -> dict:
    return json.loads(_ARQ.read_text(encoding="utf-8")) if _ARQ.exists() else {}


def settings() -> Settings:
    global _cache
    marca = _ARQ.stat().st_mtime_ns if _ARQ.exists() else -1
    if _cache and _cache[0] == marca:
        return _cache[1]
    salvos, valores = ajustes_salvos(), {}
    for campo, (env, padrao) in CAMPOS.items():
        v = salvos.get(campo)
        if (v is None or v == "") and env:
            v = os.getenv(env)
        if v is None or v == "":
            v = padrao
        valores[campo] = _bool(v, padrao) if isinstance(padrao, bool) else str(v)
    valores["url_publica"] = valores["url_publica"].rstrip("/")
    s = Settings(**valores)
    for d in (DIR_CONFIG, s.dir_cortes, s.dir_envios):
        d.mkdir(parents=True, exist_ok=True)
    _cache = (marca, s)
    return s


def _gravar(dados: dict) -> None:
    DIR_CONFIG.mkdir(parents=True, exist_ok=True)
    tmp = _ARQ.with_suffix(".tmp")  # troca de uma vez: uma queda no meio não perde as chaves
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(_ARQ)


def salvar_ajustes(novos: dict) -> None:
    atuais = ajustes_salvos()
    for k, v in novos.items():
        if k in CAMPOS and not (k in SEGREDOS and not v):  # segredo em branco = manter o atual
            atuais[k] = v
    atuais["_salvo_em"] = datetime.now(ZoneInfo(atuais.get("fuso_horario") or "America/Sao_Paulo")).isoformat()
    _gravar(atuais)


def apagar_ajustes(*campos: str) -> None:
    atuais = ajustes_salvos()
    atuais.update({c: "" for c in campos})
    _gravar(atuais)
