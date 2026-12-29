"""Transcrição da fala com o tempo de cada palavra (para achar os momentos e fazer a legenda).

1. OpenAI (whisper-1): devolve o segundo exato de cada palavra. ~US$ 0,36 por hora de vídeo.
   A OpenAI avisou que desliga esse modelo em 26/02/2027.
2. Gemini (grátis): entra sozinho se a OpenAI falhar ou não tiver chave. Devolve o tempo por frase curta,
   então a legenda aparece por frase, sem acender palavra por palavra.
Sem nenhuma das duas, os cortes são escolhidos pelo som e pela imagem.
"""
from __future__ import annotations

import base64
import json
import logging
import tempfile
from pathlib import Path

import httpx
from pydantic import BaseModel, Field

from . import llm, midia, progresso, uso
from .config import settings
from .db import Video

log = logging.getLogger(__name__)
URL = "https://api.openai.com/v1/audio/transcriptions"
PEDACO = {"openai": 600, "gemini": 240}  # segundos por envio


class Frase(BaseModel):
    inicio: float = Field(description="segundo em que a frase começa, contado do início DESTE áudio (ex.: 73.4)")
    fim: float = Field(description="segundo em que a frase termina")
    texto: str


class Frases(BaseModel):
    frases: list[Frase]


def _openai(audio: Path, dur: float, http: httpx.Client) -> list[dict]:
    s = settings()
    with open(audio, "rb") as f:
        r = http.post(URL, headers={"Authorization": f"Bearer {s.openai_api_key}"},
                      data={"model": s.transcricao_modelo, "language": "pt", "response_format": "verbose_json",
                            "timestamp_granularities[]": ["word", "segment"],
                            "prompt": "Gameplay de Roblox em português do Brasil."},
                      files={"file": ("audio.mp3", f, "audio/mpeg")})
    if r.status_code >= 400:
        try:
            msg = r.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            msg = r.text[:200]
        raise RuntimeError(f"OpenAI {r.status_code}: {msg}")
    d = r.json()
    uso.registrar("openai", s.transcricao_modelo, "transcricao", custo=dur / 60 * uso.PRECO_TRANSCRICAO_MINUTO)
    # música/barulho do jogo às vezes vira texto inventado: fora os trechos que o próprio modelo diz não serem fala
    falsos = [(x["start"], x["end"]) for x in d.get("segments") or []
              if x.get("no_speech_prob", 0) > 0.6 and x.get("avg_logprob", 0) < -0.7 or x.get("compression_ratio", 1) > 2.6]
    return [{"inicio": w["start"], "fim": max(w["end"], w["start"] + 0.05), "texto": w["word"].strip()}
            for w in d.get("words") or []
            if w["word"].strip() and not any(a <= (w["start"] + w["end"]) / 2 <= b for a, b in falsos)]


def _gemini(audio: Path, dur: float) -> list[dict]:
    dado = base64.b64encode(audio.read_bytes()).decode()
    r = llm._gemini_estruturado(
        "Você transcreve gameplays de Roblox em português do Brasil. Transcreva SÓ o que as pessoas falam, em frases "
        "curtas de até 6 palavras, com o segundo de início e fim de cada uma. Ignore música e sons do jogo. "
        "Se ninguém fala, devolva a lista vazia. Não invente.",
        [{"type": "text", "text": f"Áudio de {dur:.0f} segundos."},
         {"type": "audio", "media_type": "audio/mp3", "data": dado}], Frases, "transcricao")
    palavras = []
    for f in r.frases:  # reparte o tempo da frase entre as palavras, pelo tamanho de cada uma
        ps = f.texto.split()
        if not ps or not 0 <= f.inicio < dur or f.fim <= f.inicio:
            continue
        fim, total, t = min(f.fim, dur, f.inicio + 8), sum(len(p) + 1 for p in ps), f.inicio
        for p in ps:
            passo = (fim - f.inicio) * (len(p) + 1) / total
            palavras.append({"inicio": round(t, 2), "fim": round(t + passo, 2), "texto": p})
            t += passo
    return palavras


def transcrever(v: Video, arquivo: Path, guardar_em: Path, http: httpx.Client | None = None) -> dict:
    """{'palavras': [{inicio, fim, texto}], 'exato': bool, 'aviso': str}. O resultado fica guardado (não paga 2 vezes)."""
    if guardar_em.exists():
        return json.loads(guardar_em.read_text(encoding="utf-8"))
    s = settings()
    opcoes = [p for p, ok in (("openai", s.openai_api_key and s.transcricao in ("auto", "openai")),
                              ("gemini", s.gemini_api_key and s.transcricao in ("auto", "gemini"))) if ok]
    if not v.tem_audio or not opcoes:
        aviso = "" if not v.tem_audio or s.transcricao == "nao" else \
            "Sem chave da OpenAI ou do Gemini, não deu para transcrever: os cortes saíram sem legenda."
        return {"palavras": [], "exato": False, "aviso": aviso}
    http = http or httpx.Client(timeout=600)
    erros = []
    for prov in opcoes:
        try:
            palavras = _por_pedacos(v, arquivo, prov, http)
        except Exception as e:  # noqa: BLE001 - tenta a próxima IA
            uso.registrar(prov, s.transcricao_modelo if prov == "openai" else s.gemini_modelo, "transcricao", ok=False,
                          erro=str(e))
            log.warning("Transcrição por %s falhou: %s", prov, e)
            erros.append(f"{prov}: {str(e)[:160]}")
            continue
        aviso = f"A transcrição da OpenAI falhou e o Gemini assumiu ({erros[0]})." if erros else ""
        r = {"palavras": palavras, "exato": prov == "openai", "aviso": aviso}
        guardar_em.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        return r
    return {"palavras": [], "exato": False,
            "aviso": "Não consegui transcrever a fala; os cortes saíram pelo som e sem legenda. " + " | ".join(erros)}


def _por_pedacos(v: Video, arquivo: Path, prov: str, http: httpx.Client) -> list[dict]:
    tam, palavras = PEDACO[prov], []
    total = max(1, int(-(-v.duracao // tam)))
    with tempfile.TemporaryDirectory(dir=arquivo.parent) as tmp:
        for i in range(total):
            progresso.detalhe(f"parte {i + 1} de {total}", i / total)
            ini, dur = i * tam, min(tam, v.duracao - i * tam)
            if dur < 0.5:
                break
            mp3 = midia.pedaco_audio(arquivo, ini, dur, Path(tmp) / f"{i}.mp3")
            novas = _openai(mp3, dur, http) if prov == "openai" else _gemini(mp3, dur)
            palavras += [{**p, "inicio": round(p["inicio"] + ini, 2), "fim": round(p["fim"] + ini, 2)} for p in novas]
            mp3.unlink(missing_ok=True)
    return sorted(palavras, key=lambda p: p["inicio"])


def em_linhas(palavras: list[dict]) -> str:
    """Texto com o tempo de cada fala, do jeito que a IA lê melhor: [12.4-15.0] nossa que isso"""
    linhas, atual = [], []
    for p in palavras:
        if atual and (p["inicio"] - atual[-1]["fim"] > 0.8 or p["fim"] - atual[0]["inicio"] > 7
                      or atual[-1]["texto"][-1:] in ".!?"):
            linhas.append(atual)
            atual = []
        atual.append(p)
    if atual:
        linhas.append(atual)
    return "\n".join(f"[{a[0]['inicio']:.1f}-{a[-1]['fim']:.1f}] {' '.join(p['texto'] for p in a)}" for a in linhas)
