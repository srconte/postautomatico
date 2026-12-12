"""Agente Locutor: transforma a fala de cada cena em áudio (voz neural em português).

Provedores:
  - "edge"       : vozes neurais da Microsoft (grátis, sem chave). Padrão.
  - "elevenlabs" : voz mais natural do mercado (pago, precisa de chave).
  - "desligado"  : vídeos só com música.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import subprocess
from pathlib import Path

import httpx

from .. import uso
from ..config import settings

log = logging.getLogger(__name__)

VOZES_EDGE = {
    "pt-BR-AntonioNeural": "Antônio (masculina, firme)",
    "pt-BR-FranciscaNeural": "Francisca (feminina, calorosa)",
    "pt-BR-ThalitaMultilingualNeural": "Thalita (feminina, jovem)",
    "pt-BR-MacerioMultilingualNeural": "Macério (masculino, jovem)",
}


def ativo() -> bool:
    s = settings()
    if s.voz_provedor == "elevenlabs":
        return bool(s.elevenlabs_api_key)
    return s.voz_provedor == "edge"


def _limpar(texto: str) -> str:
    # tira emojis, hashtags e símbolos que a voz leria de forma estranha
    texto = re.sub(r"#\w+", "", texto)
    texto = re.sub(r"[^\w\s.,!?;:%$()'\"\-–—À-ÿ]", "", texto)
    texto = texto.replace("E10", "É dez").replace("e10", "É dez")
    return re.sub(r"\s+", " ", texto).strip()


def duracao(arquivo: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(arquivo)],
                       capture_output=True, text=True, check=True)
    return float(json.loads(r.stdout)["format"]["duration"])


def _edge(texto: str, destino: Path) -> None:
    import edge_tts
    s = settings()
    vel = s.voz_velocidade if re.fullmatch(r"[+-]\d{1,2}%", s.voz_velocidade or "") else "+8%"
    asyncio.run(edge_tts.Communicate(texto, s.voz_nome or "pt-BR-AntonioNeural", rate=vel).save(str(destino)))


def _elevenlabs(texto: str, destino: Path) -> None:
    s = settings()
    voz = s.elevenlabs_voz_id or "pNInz6obpgDQGcFmaJgB"
    r = httpx.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voz}", timeout=120,
                   headers={"xi-api-key": s.elevenlabs_api_key, "accept": "audio/mpeg"},
                   json={"text": texto, "model_id": "eleven_multilingual_v2",
                         "voice_settings": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.3}})
    if r.status_code >= 400:
        raise RuntimeError(f"ElevenLabs recusou: {r.text[:300]}")
    destino.write_bytes(r.content)


def narrar(texto: str, destino: Path) -> Path | None:
    """Gera o MP3 da fala. Devolve None se a voz estiver desligada ou falhar (o vídeo sai só com música)."""
    texto = _limpar(texto)
    if not texto or not ativo():
        return None
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        if settings().voz_provedor == "elevenlabs":
            _elevenlabs(texto, destino)
        else:
            _edge(texto, destino)
        if destino.exists() and destino.stat().st_size > 1000:
            uso.registrar("voz", settings().voz_provedor, "locucao", entrada=len(texto))
            return destino
        uso.registrar("voz", settings().voz_provedor, "locucao", ok=False, erro="áudio vazio")
    except Exception as e:  # noqa: BLE001
        log.warning("Locutor falhou (%s): %s", settings().voz_provedor, e)
        uso.registrar("voz", settings().voz_provedor, "locucao", ok=False, erro=str(e))
    return None
