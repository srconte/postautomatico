"""Agente Editor de Vídeo: transforma as cenas do roteiro em um Reel/Short (MP4 9:16)."""
from __future__ import annotations

import random
import subprocess
from pathlib import Path

from ..config import pastas_musicas

FPS = 30
DUR_CENA = 3.5      # segundos por cena
TRANSICAO = 0.5     # segundos de transição


def montar_video(imagens: list[Path], destino: Path, musica: Path | None = None) -> Path:
    if not imagens:
        raise ValueError("Nenhuma imagem para o vídeo")
    if musica is None:
        musicas = [m for pasta in pastas_musicas() for m in pasta.glob("*.mp3")]
        musica = random.choice(musicas) if musicas else None

    n = len(imagens)
    quadros = int(DUR_CENA * FPS)
    entradas: list[str] = []
    for img in imagens:
        entradas += ["-loop", "1", "-t", f"{DUR_CENA}", "-i", str(img)]

    filtros = []
    for i in range(n):
        # zoom lento (efeito "Ken Burns") para dar movimento às artes
        filtros.append(
            f"[{i}:v]scale=1188:2112,zoompan=z='min(zoom+0.0009,1.08)':d={quadros}:"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps={FPS},setsar=1,format=yuv420p[v{i}]"
        )
    atual = "v0"
    for i in range(1, n):
        offset = i * (DUR_CENA - TRANSICAO)
        saida = f"x{i}"
        filtros.append(f"[{atual}][v{i}]xfade=transition=slideleft:duration={TRANSICAO}:offset={offset:.2f}[{saida}]")
        atual = saida
    duracao = n * DUR_CENA - (n - 1) * TRANSICAO

    if musica:
        entradas += ["-stream_loop", "-1", "-i", str(musica)]
        filtros.append(f"[{n}:a]volume=0.6,afade=t=out:st={duracao - 1.5:.2f}:d=1.5[a]")
    else:
        entradas += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
        filtros.append(f"[{n}:a]anull[a]")

    destino.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", *entradas,
        "-filter_complex", ";".join(filtros),
        "-map", f"[{atual}]", "-map", "[a]",
        "-t", f"{duracao:.2f}",
        "-c:v", "libx264", "-preset", "medium", "-profile:v", "high", "-crf", "21",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
        "-movflags", "+faststart",
        str(destino),
    ]
    subprocess.run(cmd, check=True)
    return destino
