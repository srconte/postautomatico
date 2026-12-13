"""Trilhas originais (Compositor) e escolha da música pelo clima."""
import subprocess

import numpy as np

from e10post import config
from e10post.agents import compositor, editor_video


def test_compoe_trilha_original():
    a = compositor.compor("motivacional", 1, segundos=12)
    assert a.ndim == 2 and a.shape[1] == 2 and a.shape[0] > compositor.SR * 10
    assert np.max(np.abs(a)) <= 0.9 and np.std(a) > 0.01  # tem som e não estoura
    b = compositor.compor("motivacional", 2, segundos=12)
    assert not np.array_equal(a[: len(b)], b[: len(a)])  # variações diferentes


def test_biblioteca_e_prioridade_das_suas_musicas(monkeypatch):
    monkeypatch.setattr(compositor, "CLIMAS", {k: compositor.CLIMAS[k] for k in ("calma", "corporativa")})
    original = compositor.compor
    monkeypatch.setattr(compositor, "compor", lambda c, v, segundos=80: original(c, v, segundos=6))
    feitas = compositor.criar_biblioteca(1)
    assert {f.name for f in feitas} == {"calma-original-1.mp3", "corporativa-original-1.mp3"}
    dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(feitas[0])], capture_output=True, text=True).stdout
    assert float(dur) > 4
    assert compositor.criar_biblioteca(1) == []  # não refaz o que já existe
    assert editor_video.escolher_musica("calma").name == "calma-original-1.mp3"
    # música enviada por você tem prioridade no mesmo clima
    minha = config.DIR_ASSETS_USUARIO / "musicas" / "calma-minha.mp3"
    minha.parent.mkdir(parents=True, exist_ok=True)
    minha.write_bytes(feitas[0].read_bytes())
    assert editor_video.escolher_musica("calma") == minha
    assert editor_video.escolher_musica("corporativa").name == "corporativa-original-1.mp3"
