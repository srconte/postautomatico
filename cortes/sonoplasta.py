"""Agente Sonoplasta: efeitos sonoros dos vídeos animados, no tempo exato de cada animação.

Whoosh na troca de cena, impacto no gancho, "pop" quando a mensagem chega, tique da contagem do quiz,
"ding" na resposta certa... É o que faz um vídeo simples parecer editado por profissional.
Tudo sintetizado aqui (como as trilhas do Compositor): nenhum som de terceiros, nenhum direito autoral.
"""
from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np

SR = 44100


def _t(dur: float) -> np.ndarray:
    return np.arange(int(SR * dur)) / SR


def _ruido(n: int, baixa: float, alta: float, semente: int) -> np.ndarray:
    f = np.fft.rfft(np.random.default_rng(semente).standard_normal(n))
    freqs = np.fft.rfftfreq(n, 1 / SR)
    f *= np.exp(-((np.log2(np.maximum(freqs, 1)) - np.log2((baixa * alta) ** 0.5))
                  / (0.5 * np.log2(alta / baixa))) ** 2)
    x = np.fft.irfft(f, n)
    return x / (np.max(np.abs(x)) or 1)


def _whoosh() -> np.ndarray:
    t = _t(0.55)
    p = t / t[-1]
    grave, agudo = _ruido(len(t), 180, 900, 1), _ruido(len(t), 900, 5000, 2)
    return (grave * (1 - p) + agudo * p) * np.sin(np.pi * p) ** 2


def _impacto() -> np.ndarray:
    t = _t(0.9)
    corpo = np.sin(2 * np.pi * np.cumsum(38 + 90 * np.exp(-t * 16)) / SR) * np.exp(-t * 5)
    return corpo + 0.35 * _ruido(len(t), 700, 5000, 3) * np.exp(-t * 45)


def _pop() -> np.ndarray:
    t = _t(0.12)
    return np.sin(2 * np.pi * np.cumsum(420 + 900 * t / t[-1]) / SR) * np.exp(-t * 32) * np.minimum(1, t / 0.002)


def _ding() -> np.ndarray:
    t = _t(1.0)
    nota = sum(a * np.sin(2 * np.pi * f * t) * np.exp(-t * d)
               for f, a, d in ((1318.5, 1, 5), (2637, .4, 8), (3951, .15, 12)))
    segunda = np.concatenate([np.zeros(int(SR * 0.09)), nota])[: len(t)] * 0.9
    return nota * 0.6 + np.interp(np.arange(len(t)) * 1.335, np.arange(len(t)), segunda, right=0)


def _tique() -> np.ndarray:
    t = _t(0.06)
    return (np.sin(2 * np.pi * 1900 * t) + 0.5 * np.sin(2 * np.pi * 2900 * t)) * np.exp(-t * 90)


def _erro() -> np.ndarray:
    t = _t(0.36)
    onda = np.tanh(3 * np.sin(2 * np.pi * np.where(t < 0.16, 196.0, 147.0) * t))
    return onda * np.minimum(1, t / 0.005) * np.minimum(1, (t[-1] - t) / 0.08) * ((t < 0.15) | (t > 0.18)) * 0.6


def _toque() -> np.ndarray:
    t = _t(0.7)
    liga = ((t % 0.12) < 0.07) & (t < 0.62)
    x = (np.sin(2 * np.pi * 1050 * t) + np.sin(2 * np.pi * 1320 * t)) * 0.5
    return x * np.convolve(liga.astype(float), np.ones(200) / 200, "same")


def _subida() -> np.ndarray:
    t = _t(0.9)
    p = t / t[-1]
    return (0.5 * np.sin(2 * np.pi * np.cumsum(220 + 700 * p ** 2) / SR) + _ruido(len(t), 1500, 8000, 5)) * p ** 3 * 0.7


# nome -> (som, volume). O volume fica abaixo da voz: efeito é tempero.
EFEITOS = {"whoosh": (_whoosh, 0.34), "impacto": (_impacto, 0.60), "pop": (_pop, 0.30), "ding": (_ding, 0.26),
           "tique": (_tique, 0.22), "erro": (_erro, 0.20), "toque": (_toque, 0.20), "subida": (_subida, 0.20)}


@lru_cache(maxsize=None)
def som(nome: str) -> np.ndarray:
    fn, vol = EFEITOS[nome]
    x = fn()
    return (x / (np.max(np.abs(x)) or 1) * vol).astype(np.float32)


def criar_faixa(eventos: list[tuple[float, str]], duracao: float, destino: Path) -> Path | None:
    """Uma faixa só, do tamanho do vídeo, com cada efeito no seu segundo. None se não houver efeito."""
    eventos = [(t, n) for t, n in eventos if n in EFEITOS and 0 <= t < duracao]
    if not eventos:
        return None
    faixa = np.zeros(int(SR * duracao) + 1, dtype=np.float32)
    for t, nome in eventos:
        i, x = int(t * SR), som(nome)
        fim = min(len(faixa), i + len(x))
        faixa[i:fim] += x[: fim - i]
    destino.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                    "-ac", "2", "-c:a", "pcm_s16le", str(destino)],
                   input=np.clip(faixa, -0.98, 0.98).tobytes(), check=True)
    return destino
