"""Agente Compositor: cria trilhas instrumentais ORIGINAIS para os vídeos.

Por que gerar em vez de baixar? Músicas "livres" de bibliotecas (Pixabay, YouTube Audio Library...)
podem ser registradas por terceiros no Content ID e gerar reclamação/silenciamento no YouTube e no
Instagram. Estas trilhas são criadas aqui, nota por nota (sintetizador próprio, sem amostras de ninguém),
então são 100% da marca: nenhum direito autoral de terceiros, nenhum risco de bloqueio.

Um "clima" por arquivo (o Editor de Vídeo escolhe pelo nome): corporativa, motivacional, animada,
calma, tensa, divertida. Cada uma ~80 s com introdução, parte principal, variação e final.
"""
from __future__ import annotations

import logging
import random
import zlib
import subprocess
from pathlib import Path

import numpy as np

from ..config import settings

log = logging.getLogger(__name__)
SR = 44100

# graus da escala -> semitons
MAIOR = [0, 2, 4, 5, 7, 9, 11]
MENOR = [0, 2, 3, 5, 7, 8, 10]

CLIMAS = {
    # bpm, tônica (MIDI), escala, progressão (graus 0..6), sétima?, bateria, instrumento principal
    "corporativa": dict(bpm=108, raiz=57, escala=MAIOR, prog=[0, 4, 5, 3], setima=False, bateria="leve", lead="pluck"),
    "motivacional": dict(bpm=120, raiz=55, escala=MAIOR, prog=[5, 3, 0, 4], setima=False, bateria="forte", lead="piano"),
    "animada": dict(bpm=124, raiz=60, escala=MAIOR, prog=[0, 5, 3, 4], setima=False, bateria="dance", lead="pluck"),
    "calma": dict(bpm=78, raiz=53, escala=MAIOR, prog=[0, 5, 3, 4], setima=True, bateria="nenhuma", lead="piano"),
    "tensa": dict(bpm=96, raiz=50, escala=MENOR, prog=[0, 5, 2, 6], setima=False, bateria="pulso", lead="pluck"),
    "divertida": dict(bpm=116, raiz=60, escala=MAIOR, prog=[0, 3, 4, 3], setima=False, bateria="palmas", lead="marimba"),
}


def pasta() -> Path:
    return settings().dir_dados / "musicas_geradas"


def _hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _env(n: int, ataque: float, decaimento: float) -> np.ndarray:
    t = np.arange(n) / SR
    a = np.minimum(1.0, t / max(ataque, 1e-4))
    return a * np.exp(-t / max(decaimento, 1e-4))


def _passa_baixa(x: np.ndarray, corte: float) -> np.ndarray:
    f = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1 / SR)
    f *= 1 / np.sqrt(1 + (freqs / corte) ** 4)
    return np.fft.irfft(f, len(x))


def _passa_alta(x: np.ndarray, corte: float) -> np.ndarray:
    f = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1 / SR)
    f *= 1 / np.sqrt(1 + (corte / np.maximum(freqs, 1)) ** 4)
    return np.fft.irfft(f, len(x))


# ---------------------------------------------------------------- instrumentos
def piano(freq: float, dur: float) -> np.ndarray:
    n = int(SR * (dur + 1.2))
    t = np.arange(n) / SR
    som = sum((0.6 / k) * np.sin(2 * np.pi * freq * k * t) * np.exp(-t * (1.6 + 1.3 * k)) for k in range(1, 6))
    return som * _env(n, 0.004, 3.0)


def pluck(freq: float, dur: float) -> np.ndarray:
    n = int(SR * (dur + 0.5))
    t = np.arange(n) / SR
    som = sum((0.5 / k) * np.sin(2 * np.pi * freq * k * t + k) * np.exp(-t * (5 + 4 * k)) for k in range(1, 7))
    return som


def marimba(freq: float, dur: float) -> np.ndarray:
    n = int(SR * (dur + 0.4))
    t = np.arange(n) / SR
    return (np.sin(2 * np.pi * freq * t) * np.exp(-t * 7) + 0.3 * np.sin(2 * np.pi * freq * 4 * t) * np.exp(-t * 25))


def pad(freqs: list[float], dur: float) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    som = np.zeros(n)
    for f in freqs:
        for det in (-0.12, 0.0, 0.12):  # vozes levemente desafinadas = som "largo"
            fase = 2 * np.pi * f * (2 ** (det / 12)) * t
            som += (np.sin(fase) + 0.35 * np.sin(2 * fase) + 0.15 * np.sin(3 * fase)) / 3
    env = np.minimum(1, t / 0.6) * np.minimum(1, (dur - t) / 0.5).clip(0, 1)
    return som * env / max(1, len(freqs))


def baixo(freq: float, dur: float) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    som = np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(4 * np.pi * freq * t)
    return som * _env(n, 0.01, dur * 0.9) * np.minimum(1, (dur - t) / 0.03).clip(0, 1)


def bumbo() -> np.ndarray:
    n = int(SR * 0.45)
    t = np.arange(n) / SR
    freq = 45 + 110 * np.exp(-t * 28)
    return np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t * 9)


def caixa(rnd: np.random.Generator) -> np.ndarray:
    n = int(SR * 0.3)
    t = np.arange(n) / SR
    ruido = _passa_alta(rnd.standard_normal(n), 900) * np.exp(-t * 18)
    return 0.6 * ruido + 0.4 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 25)


def palma(rnd: np.random.Generator) -> np.ndarray:
    n = int(SR * 0.25)
    t = np.arange(n) / SR
    env = sum(np.exp(-np.maximum(0, t - d) * 60) * (t >= d) for d in (0, 0.011, 0.022)) + np.exp(-t * 14) * 0.5
    return _passa_alta(rnd.standard_normal(n), 1200) * env * 0.5


def chimbal(rnd: np.random.Generator, aberto: bool = False) -> np.ndarray:
    n = int(SR * (0.25 if aberto else 0.06))
    t = np.arange(n) / SR
    return _passa_alta(rnd.standard_normal(n), 7000) * np.exp(-t * (14 if aberto else 70)) * 0.35


# ---------------------------------------------------------------- composição
def _colocar(faixa: np.ndarray, som: np.ndarray, inicio: float, vol: float) -> None:
    i = int(inicio * SR)
    if i >= len(faixa):
        return
    fim = min(len(faixa), i + len(som))
    faixa[i:fim] += som[: fim - i] * vol


def _acorde(cfg: dict, grau: int, oitava: int = 0) -> list[int]:
    esc, raiz = cfg["escala"], cfg["raiz"] + 12 * oitava
    notas = []
    for passo in (0, 2, 4) + ((6,) if cfg["setima"] else ()):
        g = grau + passo
        notas.append(raiz + esc[g % 7] + 12 * (g // 7))
    return notas


def _reverb(x: np.ndarray, rnd: np.random.Generator, mistura: float = 0.22, tamanho: float = 1.6) -> np.ndarray:
    n = int(SR * tamanho)
    ir = rnd.standard_normal(n) * np.exp(-np.arange(n) / SR * (6.9 / tamanho))
    ir = _passa_baixa(ir, 5000)
    ir /= np.sqrt(np.sum(ir ** 2))
    m = len(x) + n
    tam = 1 << (m - 1).bit_length()
    molhado = np.fft.irfft(np.fft.rfft(x, tam) * np.fft.rfft(ir, tam), tam)[: len(x)]
    return x * (1 - mistura) + molhado * mistura * 1.5


def compor(clima: str, variacao: int = 1, segundos: float = 80) -> np.ndarray:
    """Devolve áudio estéreo (n, 2) em float, já mixado."""
    cfg = CLIMAS[clima]
    rnd = random.Random(f"{clima}-{variacao}")
    nrnd = np.random.default_rng(zlib.crc32(f"{clima}-{variacao}".encode()))
    bpm = cfg["bpm"] + rnd.choice([-4, 0, 3])
    batida = 60 / bpm
    compasso = 4 * batida
    n_compassos = int(segundos / compasso)
    n = int(SR * (n_compassos * compasso + 2))
    trilhas = {k: np.zeros(n) for k in ("pad", "baixo", "lead", "bateria")}
    prog = list(cfg["prog"])
    if variacao % 2 == 0:
        prog = prog[1:] + prog[:1]
    ritmo_lead = rnd.choice([[0, 1, 2, 3, 4, 5, 6, 7], [0, 2, 3, 5, 6, 7], [0, 1.5, 3, 4, 5.5, 7]])
    instrumento = {"piano": piano, "pluck": pluck, "marimba": marimba}[cfg["lead"]]

    for b in range(n_compassos):
        t0 = b * compasso
        grau = prog[b % len(prog)]
        acorde = _acorde(cfg, grau)
        intro, final = b < 4, b >= n_compassos - 2
        parte_b = (n_compassos // 2) <= b < (n_compassos // 2) + 4  # respiro no meio
        # pad
        _colocar(trilhas["pad"], pad([_hz(x) for x in acorde], compasso + 0.3), t0, 0.5)
        # baixo
        if not intro:
            fb = _hz(acorde[0] - 24)
            if cfg["bateria"] in ("dance", "forte"):
                for k in range(8):
                    _colocar(trilhas["baixo"], baixo(fb, batida / 2 * 0.9), t0 + k * batida / 2, 0.55 if k % 2 else 0.7)
            else:
                for k in (0, 2.5) if cfg["bateria"] != "nenhuma" else (0,):
                    _colocar(trilhas["baixo"], baixo(fb, batida * (2.4 if k == 0 else 1.4)), t0 + k * batida, 0.7)
        # melodia/arpejo
        if not parte_b:
            notas = acorde + [acorde[0] + 12]
            for k, pos in enumerate(ritmo_lead):
                nota = notas[(k * (2 if variacao % 2 else 1) + b) % len(notas)] + 12
                _colocar(trilhas["lead"], instrumento(_hz(nota), batida / 2), t0 + pos * batida / 2,
                         0.28 * (0.6 if intro else 1.0))
        # bateria
        estilo = cfg["bateria"]
        if estilo == "nenhuma" or intro and estilo != "pulso" or final:
            continue
        for k in range(4):
            tb = t0 + k * batida
            if estilo in ("dance", "forte") or (estilo == "leve" and k in (0, 2)) or (estilo == "pulso"):
                _colocar(trilhas["bateria"], bumbo(), tb, 0.9 if estilo != "leve" else 0.6)
            if k in (1, 3) and estilo in ("forte", "leve", "dance") and not parte_b:
                _colocar(trilhas["bateria"], caixa(nrnd) if estilo != "dance" else palma(nrnd), tb,
                         0.55 if estilo == "forte" else 0.35)
            if k in (1, 3) and estilo == "palmas":
                _colocar(trilhas["bateria"], palma(nrnd), tb, 0.6)
            if estilo != "pulso":
                _colocar(trilhas["bateria"], chimbal(nrnd, aberto=(estilo == "dance")), tb + batida / 2, 0.45)
                if estilo in ("forte", "palmas"):
                    _colocar(trilhas["bateria"], chimbal(nrnd), tb, 0.25)

    mono_pad = _passa_baixa(trilhas["pad"], 2600 if clima != "tensa" else 1400)
    lead = _reverb(trilhas["lead"], nrnd, 0.25)
    pad_r = _reverb(mono_pad, nrnd, 0.35, 2.2)
    graves = _passa_baixa(trilhas["baixo"], 900)
    bateria = trilhas["bateria"]
    # estéreo: pad e lead abertos, baixo e bumbo no centro
    atraso = int(SR * 0.012)
    esq = 0.55 * pad_r + 0.45 * lead + 0.6 * graves + 0.7 * bateria
    dir_ = 0.55 * np.roll(pad_r, atraso) + 0.45 * np.roll(lead, atraso // 2) + 0.6 * graves + 0.7 * bateria
    audio = np.stack([esq, dir_], axis=1)
    # fade in/out e normalização (deixa espaço para a voz)
    fi, fo = int(SR * 1.5), int(SR * 3)
    audio[:fi] *= np.linspace(0, 1, fi)[:, None]
    audio[-fo:] *= np.linspace(1, 0, fo)[:, None]
    pico = np.max(np.abs(audio)) or 1.0
    return (audio / pico * 0.89).astype(np.float32)


def salvar(audio: np.ndarray, destino: Path) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
                    "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "libmp3lame", "-b:a", "192k", str(destino)],
                   input=audio.tobytes(), check=True)
    return destino


def criar_biblioteca(por_clima: int = 2, refazer: bool = False) -> list[Path]:
    """Cria as trilhas que faltam (ex.: corporativa-1.mp3, corporativa-2.mp3...)."""
    feitas = []
    base = random.randint(100, 10_000) if refazer else 0  # refazer = músicas novas, diferentes das anteriores
    for clima in CLIMAS:
        for v in range(1, por_clima + 1):
            destino = pasta() / f"{clima}-original-{v}.mp3"
            if destino.exists() and not refazer:
                continue
            try:
                feitas.append(salvar(compor(clima, v + base), destino))
                log.info("Compositor: trilha %s criada", destino.name)
            except Exception as e:  # noqa: BLE001
                log.warning("Compositor falhou em %s: %s", destino.name, e)
    return feitas
