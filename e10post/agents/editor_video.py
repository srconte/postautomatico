"""Agente Editor de Vídeo: monta o Reel/Short (MP4 9:16, 30fps, H.264 + AAC).

Cada cena é:
  - um vídeo de banco (Pexels) com o texto por cima (PNG transparente), ou
  - a arte estática da cena com zoom lento (quando não há vídeo).
"""
from __future__ import annotations

import random
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..config import pastas_musicas

FPS = 30
DUR_CENA = 3.5      # segundos por cena
TRANSICAO = 0.5     # segundos de transição


@dataclass
class Cena:
    imagem: Path                 # arte completa (usada se não houver vídeo)
    video: Path | None = None    # vídeo de fundo
    texto: Path | None = None    # PNG transparente com o texto (sobre o vídeo)


def montar_video(imagens: list[Path], destino: Path, musica: Path | None = None) -> Path:
    return montar_cenas([Cena(imagem=i) for i in imagens], destino, musica)


def montar_cenas(cenas: list[Cena], destino: Path, musica: Path | None = None) -> Path:
    if not cenas:
        raise ValueError("Nenhuma cena para o vídeo")
    if musica is None:
        musicas = [m for pasta in pastas_musicas() for m in pasta.glob("*.mp3")]
        musica = random.choice(musicas) if musicas else None

    entradas: list[str] = []
    filtros: list[str] = []
    idx = 0
    quadros = int(DUR_CENA * FPS)
    for i, c in enumerate(cenas):
        if c.video and c.texto:
            entradas += ["-stream_loop", "-1", "-t", f"{DUR_CENA}", "-i", str(c.video)]
            entradas += ["-loop", "1", "-t", f"{DUR_CENA}", "-i", str(c.texto)]
            filtros.append(
                f"[{idx}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps={FPS},setsar=1,"
                f"trim=duration={DUR_CENA},setpts=PTS-STARTPTS[b{i}];"
                f"[{idx + 1}:v]format=rgba[t{i}];"
                f"[b{i}][t{i}]overlay=0:0:shortest=1,format=yuv420p[v{i}]")
            idx += 2
        else:
            entradas += ["-loop", "1", "-t", f"{DUR_CENA}", "-i", str(c.imagem)]
            # zoom lento ("Ken Burns") para dar movimento à arte
            filtros.append(
                f"[{idx}:v]scale=1188:2112,zoompan=z='min(zoom+0.0009,1.08)':d={quadros}:"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps={FPS},setsar=1,format=yuv420p[v{i}]")
            idx += 1

    n = len(cenas)
    atual = "v0"
    for i in range(1, n):
        offset = i * (DUR_CENA - TRANSICAO)
        filtros.append(f"[{atual}][v{i}]xfade=transition=slideleft:duration={TRANSICAO}:offset={offset:.2f}[x{i}]")
        atual = f"x{i}"
    duracao = n * DUR_CENA - (n - 1) * TRANSICAO

    if musica:
        entradas += ["-stream_loop", "-1", "-i", str(musica)]
        filtros.append(f"[{idx}:a]volume=0.6,afade=t=out:st={duracao - 1.5:.2f}:d=1.5[a]")
    else:
        entradas += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
        filtros.append(f"[{idx}:a]anull[a]")

    destino.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", *entradas,
        "-filter_complex", ";".join(filtros),
        "-map", f"[{atual}]", "-map", "[a]", "-t", f"{duracao:.2f}",
        "-threads", "2", "-c:v", "libx264", "-preset", "medium", "-profile:v", "high", "-crf", "21",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-movflags", "+faststart",
        str(destino),
    ]
    subprocess.run(cmd, check=True)
    return destino
