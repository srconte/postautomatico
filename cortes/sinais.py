"""Sinais da gravação: onde o som 'explode' (grito, risada, susto, vitória) e onde não acontece nada.

É barato (não usa IA) e funciona até em gravação sem fala.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

PASSO = 0.25  # segundos por medida
_SR = 8000


def energia(video: Path) -> np.ndarray:
    """Volume (dB) a cada 0,25 s. Lê o áudio em pedaços: memória constante."""
    n = int(_SR * PASSO)
    p = subprocess.Popen(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(video), "-map", "0:a:0", "-vn", "-ac", "1",
                          "-ar", str(_SR), "-f", "f32le", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    medidas, resto = [], b""
    try:
        while bloco := p.stdout.read(n * 4 * 400):
            bloco = resto + bloco
            inteiro = len(bloco) // (n * 4) * (n * 4)
            resto = bloco[inteiro:]
            x = np.frombuffer(bloco[:inteiro], dtype=np.float32).reshape(-1, n)
            medidas.append(10 * np.log10(np.mean(x.astype(np.float64) ** 2, axis=1) + 1e-8))
    finally:
        p.stdout.close()
        p.wait()
    return np.concatenate(medidas).astype(np.float32) if medidas else np.zeros(0, np.float32)


def destaque(e: np.ndarray) -> np.ndarray:
    """Quanto cada momento está acima do normal daquele trecho (mediana de 1 minuto em volta)."""
    if not len(e):
        return e
    suave = np.convolve(np.pad(e, 2, mode="edge"), np.ones(5) / 5, "valid")
    meia = int(30 / PASSO)
    base = np.array([np.median(suave[max(0, i - meia): i + meia]) for i in range(0, len(suave), 20)])
    return suave - np.interp(np.arange(len(suave)), np.arange(0, len(suave), 20), base)


def picos(e: np.ndarray, quantos: int = 40, distancia: float = 8.0) -> list[tuple[float, float]]:
    """Os momentos mais fortes: [(segundo, força em dB)], do mais forte para o mais fraco."""
    d = destaque(e).copy()
    achados: list[tuple[float, float]] = []
    vao = int(distancia / PASSO)
    while len(achados) < quantos and len(d):
        i = int(np.argmax(d))
        if d[i] < 3:
            break
        achados.append((round(i * PASSO, 1), round(float(d[i]), 1)))
        d[max(0, i - vao): i + vao] = -99
    return achados


def pedacos_vivos(palavras: list[dict], e: np.ndarray, inicio: float, fim: float, minimo: float = 1.6) -> list[tuple[float, float]]:
    """Tira os trechos mortos do corte: sem fala E sem som acima do normal por mais de 'minimo' segundos."""
    if not palavras or not len(e):
        return [(inicio, fim)]
    d = destaque(e)
    marcas = [(p["inicio"], p["fim"]) for p in palavras if p["fim"] > inicio and p["inicio"] < fim]
    limites = [inicio, *[x for m in marcas for x in m], fim]
    vivos, comeco = [], inicio
    for a, b in zip(limites[::2], limites[1::2]):  # vãos entre uma palavra e a próxima
        if b - a < minimo:
            continue
        trecho = d[int(a / PASSO): max(int(a / PASSO) + 1, int(b / PASSO))]
        if len(trecho) and trecho.max() >= 2:  # tem ação/grito aí: não corta
            continue
        corta_de, corta_ate = a + (0.3 if a > inicio else 0), b - (0.3 if b < fim else 0)
        if corta_de - comeco > 0.8:
            vivos.append((round(comeco, 2), round(corta_de, 2)))
        comeco = corta_ate
    if fim - comeco > 0.4:
        vivos.append((round(comeco, 2), round(fim, 2)))
    return vivos if vivos and len(vivos) <= 12 and sum(b - a for a, b in vivos) >= 8 else [(inicio, fim)]
