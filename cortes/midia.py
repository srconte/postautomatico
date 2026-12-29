"""Ferramentas de vídeo (ffmpeg/ffprobe). Tudo lê a gravação aos poucos: vídeo de horas não enche a memória."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path


class ErroVideo(RuntimeError):
    pass


def ffmpeg(*args, cwd: Path | None = None) -> None:
    """Roda o ffmpeg e, se falhar, mostra o MOTIVO (as últimas linhas do erro)."""
    r = subprocess.run(["ffmpeg", "-nostdin", "-y", "-hide_banner", "-loglevel", "error", *map(str, args)],
                       capture_output=True, text=True, errors="replace", cwd=cwd)
    if r.returncode:
        motivo = " | ".join((r.stderr or "").strip().splitlines()[-4:]) or f"código {r.returncode}"
        if r.returncode in (-9, 137):
            motivo = f"o servidor ficou sem memória ({motivo})"
        raise ErroVideo(f"ffmpeg falhou: {motivo}"[:600])


def info(video: Path) -> dict:
    """{duracao, largura, altura, tem_audio} já considerando vídeo gravado de lado no celular."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "format=duration:stream=codec_type,width,height,duration:stream_side_data=rotation",
                        "-of", "json", str(video)], capture_output=True, text=True, errors="replace")
    try:
        d = json.loads(r.stdout or "{}")
        v = next(s for s in d.get("streams", []) if s.get("codec_type") == "video" and s.get("width"))
        duracao = float(d.get("format", {}).get("duration") or v.get("duration") or 0)
    except (StopIteration, ValueError):
        raise ErroVideo("esse arquivo não tem vídeo que eu consiga ler") from None
    if duracao <= 0:
        raise ErroVideo("não consegui descobrir a duração (o arquivo pode estar incompleto)")
    giro = next((int(float(x["rotation"])) for x in v.get("side_data_list", []) if "rotation" in x), 0)
    larg, alt = (v["height"], v["width"]) if abs(giro) % 180 == 90 else (v["width"], v["height"])
    return {"duracao": round(duracao, 2), "largura": larg, "altura": alt,
            "tem_audio": int(any(s.get("codec_type") == "audio" for s in d["streams"]))}


def quadro(video: Path, segundo: float, destino: Path, largura: int = 1280) -> Path:
    ffmpeg("-ss", f"{max(0, segundo):.2f}", "-i", video, "-frames:v", "1", "-vf", f"scale={largura}:-2",
           "-q:v", "4", destino)
    if not destino.exists():
        raise ErroVideo("não consegui tirar uma imagem do vídeo")
    return destino


def pedaco_audio(video: Path, inicio: float, dur: float, destino: Path) -> Path:
    """Áudio leve (mono, 16 kHz) para mandar transcrever."""
    ffmpeg("-ss", f"{inicio:.2f}", "-t", f"{dur:.2f}", "-i", video, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000",
           "-b:a", "48k", destino)
    return destino
