"""O narrador: comenta o corte com voz (Gemini) por cima da gravação, para o Short ter algo do canal e não só o vídeo do outro.

Todas as falas de um corte vão em um pedido só (o plano grátis dá poucas gravações por dia) e depois são separadas pelas pausas.
Sem chave, sem cota ou com gravação ruim, o comentário aparece escrito na tela e o Short sai do mesmo jeito.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import wave
from pathlib import Path

import httpx
import numpy as np

from . import llm, uso
from .config import settings
from .db import Corte

log = logging.getLogger(__name__)
MODELOS = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")   # cada um tem a sua cota: acabou uma, usa a outra
VOZES = {"Puck": "Animada, masculina", "Fenrir": "Empolgada, masculina", "Charon": "Séria, masculina",
         "Leda": "Jovem, feminina", "Kore": "Firme, feminina"}
ESTILO = "narrador brasileiro de Shorts de games: português do Brasil, animado, ritmo rápido, claro, com humor e sem gritar"
MAX_FALAS = 3
MAX_LETRAS = 140
_FORCA = 0.14   # volume médio da voz depois de acertado


def limpa(txt: str) -> str:
    """O modelo lê ao pé da letra e trata <...> como comando: fora os sinais."""
    return re.sub(r"\s+", " ", re.sub(r"[<>\[\]{}*_#]", " ", txt or "")).strip()[:MAX_LETRAS]


def _voz() -> str:
    v = settings().voz
    return v if v in VOZES else next(iter(VOZES))


def _nomes(falas: list[str], pasta: Path) -> list[Path]:
    marca = hashlib.sha1(json.dumps([_voz(), falas], ensure_ascii=False).encode()).hexdigest()[:16]
    return [pasta / f"voz_{marca}_{i}.wav" for i in range(len(falas))]


def gravadas(falas: list[str], pasta: Path) -> list[Path]:
    """As gravações já prontas destas falas ([] = falta gravar)."""
    lista = _nomes(falas, pasta)
    return lista if lista and all(f.exists() for f in lista) else []


def duracao(arq: Path) -> float:
    with wave.open(str(arq)) as w:
        return w.getnframes() / w.getframerate()


def gravar(falas: list[str], pasta: Path, http: httpx.Client | None = None) -> list[Path]:
    """Um .wav por fala. [] = não deu; o motivo aparece em Configurações."""
    if not falas or (prontas := gravadas(falas, pasta)):
        return prontas if falas else []
    if not settings().gemini_api_key:
        return []
    http, modelos, erro = http or httpx.Client(timeout=120), list(MODELOS), ""
    for modelo in modelos:
        try:
            som, sr = _pedir(modelo, falas, http)
            partes = _separar(som, sr, falas)
        except Exception as e:  # noqa: BLE001 - tenta o outro modelo; sem nenhum, o comentário sai escrito
            erro = f"{modelo}: {str(e)[:300]}"
            log.warning("Narrador: %s", erro)
            if modelo == MODELOS[-1] and re.search(r"not found|no longer available|not supported", erro, re.I):
                modelos += [m for m in _outros(http) if m not in modelos][:1]   # o Google aposentou os dois
            continue
        for arq, x in zip(_nomes(falas, pasta), partes):
            _escrever(arq, x, sr)
        uso.registrar("narrador", modelo, "voz")
        return gravadas(falas, pasta)
    uso.registrar("narrador", modelo, "voz", ok=False, erro=erro)
    return []


def _pedir(modelo: str, falas: list[str], http: httpx.Client) -> tuple[np.ndarray, int]:
    r = llm._postar_gemini(http, modelo, {
        "contents": [{"role": "user", "parts": [{"text": "\n<long pause> <long pause>\n".join(falas), "speechMetadata": {"style": ESTILO}}]}],
        "generationConfig": {"responseModalities": ["AUDIO"],
                             "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": _voz()}}}}})
    if r.status_code >= 400:
        raise RuntimeError(llm._msg_gemini(r))
    cand = (r.json().get("candidates") or [{}])[0]
    blocos = [p.get("inlineData") or p.get("inline_data") for p in cand.get("content", {}).get("parts", [])]
    blocos = [b for b in blocos if b and b.get("data")]
    if not blocos:
        raise RuntimeError(f"não veio áudio (motivo: {cand.get('finishReason')})")
    sons = [_abrir(base64.b64decode(b["data"]), b.get("mimeType") or b.get("mime_type") or "") for b in blocos]
    return np.concatenate([s for s, _ in sons]), sons[0][1]


def _abrir(dados: bytes, tipo: str) -> tuple[np.ndarray, int]:
    """A resposta pode vir como .wav completo ou como som cru de 16 bits, conforme o modelo."""
    sr, canais = int(m[1]) if (m := re.search(r"rate=(\d+)", tipo)) else 24000, 1
    if dados[:4] == b"RIFF":
        i = dados.find(b"fmt ")
        canais, sr = int.from_bytes(dados[i + 10:i + 12], "little"), int.from_bytes(dados[i + 12:i + 16], "little")
        if int.from_bytes(dados[i + 22:i + 24], "little") != 16:
            raise RuntimeError("o áudio veio num formato que não conheço")
        dados = dados[dados.find(b"data", i) + 8:]   # o tamanho do cabeçalho pode vir errado: vale até o fim
    x = np.frombuffer(dados[: len(dados) // (2 * canais) * 2 * canais], "<i2").astype(np.float32) / 32768
    return x.reshape(-1, canais).mean(axis=1), sr


def _separar(som: np.ndarray, sr: int, falas: list[str]) -> list[np.ndarray]:
    """Corta nas maiores pausas e confere se cada pedaço tem o tamanho da frase (pega quando a voz lê errado)."""
    passo = sr // 50
    n = len(som) // passo
    if n < 10:
        raise RuntimeError("o áudio veio vazio")
    e = np.sqrt((som[: n * passo].reshape(n, passo) ** 2).mean(axis=1))
    voz = np.flatnonzero(e > max(1e-3, float(np.percentile(e, 95)) * 0.06))
    if not len(voz):
        raise RuntimeError("o áudio veio mudo")
    pausas = sorted(((int(b - a), int(a) + 1, int(b)) for a, b in zip(voz, voz[1:]) if b - a > 15), reverse=True)[: len(falas) - 1]
    if len(pausas) < len(falas) - 1:
        raise RuntimeError("a voz juntou as frases")
    trechos, ini = [], int(voz[0])
    for _, a, b in sorted(pausas, key=lambda p: p[1]):
        trechos.append((ini, a))
        ini = b
    trechos.append((ini, int(voz[-1]) + 1))
    partes = []
    for (a, b), txt in zip(trechos, falas):
        if not 5 <= len(txt) / ((b - a) / 50) <= 34:   # letras por segundo: gente falando fica entre 10 e 22
            raise RuntimeError("a voz não leu a frase como estava escrita")
        x = som[max(0, a - 2) * passo: (b + 3) * passo]
        x = np.tanh(x * _FORCA / (float(np.sqrt((x ** 2).mean())) or 1))   # todas no mesmo volume, sem estourar
        rampa = np.minimum(1, np.minimum(np.arange(len(x)), np.arange(len(x))[::-1]) / (sr * 0.012))
        partes.append(x * rampa)
    return partes


def _escrever(arq: Path, x: np.ndarray, sr: int) -> None:
    tmp = arq.with_suffix(".tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    tmp.replace(arq)


def _outros(http: httpx.Client) -> list[str]:
    try:
        lista = http.get("https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": 200},
                         headers={"x-goog-api-key": settings().gemini_api_key}).json()
        return sorted((m["name"].removeprefix("models/") for m in lista.get("models", [])
                       if "tts" in m["name"] and "generateContent" in m.get("supportedGenerationMethods", [])), reverse=True)
    except Exception:  # noqa: BLE001
        return []


def do_corte(c: Corte, pasta: Path, http: httpx.Client | None = None) -> list[dict]:
    """As falas prontas para a montagem: {segundo, texto, pausa, duracao, arquivo}. Sem voz, 'arquivo' vem vazio."""
    falas = [{**f, "texto": t} for f in c.narracao if (t := limpa(f.get("texto", "")))][:MAX_FALAS]
    vozes = gravar([f["texto"] for f in falas], pasta, http) or [None] * len(falas)
    return [{"segundo": float(f.get("segundo", c.inicio)), "texto": f["texto"], "pausa": bool(f.get("pausa")), "arquivo": v,
             "duracao": duracao(v) if v else max(1.8, len(f["texto"]) / 17)} for f, v in zip(falas, vozes)]


def sem_voz(c: Corte, pasta: Path) -> bool:
    """O corte tem narração, mas a voz não foi gravada (saiu escrita)."""
    falas = [t for f in c.narracao if (t := limpa(f.get("texto", "")))][:MAX_FALAS]
    return bool(falas) and not gravadas(falas, pasta)
