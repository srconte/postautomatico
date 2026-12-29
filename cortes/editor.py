"""Monta o Short: corte limpo em 1080x1920, com legenda, frase de abertura e volume padronizado.

Zoom, efeitos sonoros e abertura com o melhor momento são opcionais (desligados de fábrica).

Um pedaço por vez (nunca o vídeo inteiro aberto): cabe no limite de memória da VPS, dividida com outros projetos.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from . import legendas, sonoplasta
from .config import DIR_FONTES
from .db import Corte, Video
from .midia import ErroVideo, ffmpeg, quadro

FPS = 30
SR = 44100
LAYOUTS = {"cheio": "Tela cheia", "fundo": "Jogo no meio, fundo desfocado", "facecam": "Câmera em cima, jogo embaixo"}
_CODEC = ["-threads", "2", "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-crf", "20", "-maxrate", "14M",
          "-bufsize", "20M", "-x264-params", "rc-lookahead=20", "-pix_fmt", "yuv420p", "-r", str(FPS),
          "-video_track_timescale", "15360"]
ALT_CAM = 680  # altura da câmera no layout "facecam"


def _par(v: float) -> int:
    return max(2, int(v) // 2 * 2)


def recorte(larg: int, alt: int, proporcao: float, foco_x: float = 0.5) -> str:
    """crop=... da maior área com essa proporção (largura/altura) dentro do quadro."""
    w, h = (alt * proporcao, alt) if larg / alt > proporcao else (larg, larg / proporcao)
    w, h = _par(w), _par(h)
    return f"crop={w}:{h}:{_par((larg - w) * min(1, max(0, foco_x)) + 0.01) if larg > w else 0}:{(alt - h) // 2}"


def recorte_camera(larg: int, alt: int, cam: dict) -> str:
    """A caixa da câmera, esticada até a proporção do espaço dela no Short (sem deformar o rosto)."""
    prop = legendas.LARG / ALT_CAM
    x, y, w, h = cam["x"] * larg, cam["y"] * alt, cam["w"] * larg, cam["h"] * alt
    cx, cy = x + w / 2, y + h / 2
    if w / h > prop:  # larga demais: corta dos lados, senão pega jogo em volta
        w = h * prop
    else:
        h = w / prop
    w, h = min(w, larg), min(h, alt)
    x, y = min(max(0, cx - w / 2), larg - w), min(max(0, cy - h / 2), alt - h)
    return f"crop={_par(w)}:{_par(h)}:{int(x)}:{int(y)}"


def _filtro(v: Video, layout: str, foco_x: float) -> str:
    L, A = v.largura, v.altura
    entrada = f"[0:v]fps={FPS},setsar=1,format=yuv420p"
    if layout == "facecam" and v.facecam:
        alt_jogo = legendas.ALT - ALT_CAM
        return (f"{entrada},split=2[a][b];[a]{recorte_camera(L, A, v.facecam)},scale={legendas.LARG}:{ALT_CAM},setsar=1[c];"
                f"[b]{recorte(L, A, legendas.LARG / alt_jogo, foco_x)},scale={legendas.LARG}:{alt_jogo},setsar=1[j];"
                "[c][j]vstack=inputs=2")
    if layout == "fundo":
        alt_jogo = 1216 if L > A else 1440
        return (f"{entrada},split=2[a][b];[a]{recorte(L, A, 9 / 16)},scale=270:480,gblur=sigma=9,eq=brightness=-0.12,"
                f"scale={legendas.LARG}:{legendas.ALT},setsar=1[f];"
                f"[b]{recorte(L, A, legendas.LARG / alt_jogo, foco_x)},scale={legendas.LARG}:{alt_jogo},setsar=1[j];"
                "[f][j]overlay=0:(H-h)/2:format=yuv420")
    return f"{entrada},{recorte(L, A, 9 / 16, foco_x)},scale={legendas.LARG}:{legendas.ALT}:flags=bicubic,setsar=1"


def pedacos(c: Corte, vivos: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Ordem dos trechos: se for abrir pelo clímax, 1,6 s do melhor momento vêm antes de tudo."""
    lista = [(a, b) for a, b in vivos if b - a > 0.2] or [(c.inicio, c.fim)]
    if c.abrir_pelo_climax and c.inicio + 6 < c.climax <= c.fim:
        ini = max(c.inicio, c.climax - 0.7)
        lista = [(round(ini, 2), round(min(c.fim, ini + 1.6), 2)), *lista]
    return lista


def _no_short(t: float, partes: list[tuple[float, float]], quadros: list[int]) -> float | None:
    """Segundo do vídeo grande -> segundo do Short (ignora a abertura, que é repetição)."""
    pos, achado = 0.0, None
    for (a, b), n in zip(partes, quadros):
        if a <= t < b:
            achado = pos + t - a  # fica com o último: a abertura vem primeiro
        pos += n / FPS
    return achado


def renderizar(v: Video, c: Corte, fonte: Path, partes: list[tuple[float, float]], palavras: list[dict], exato: bool,
               destino: Path, cor: str = "#FFE600", efeitos: bool = True, mostrar_jogo: bool = True,
               avisar=lambda fracao: None) -> float:
    """Cria o MP4 em 'destino' e a capa .jpg ao lado. Devolve a duração."""
    layout = c.layout if c.layout in LAYOUTS else "cheio"
    if layout == "facecam" and not v.facecam:
        layout = "cheio"
    quadros = [round((b - a) * FPS) for a, b in partes]
    if sum(quadros) < FPS:
        raise ErroVideo("o corte ficou com menos de 1 segundo")
    duracao = sum(quadros) / FPS
    faladas = []
    if c.legendas:
        pos = 0.0
        for (a, b), n in zip(partes, quadros):
            faladas += [{"inicio": max(pos, pos + p["inicio"] - a), "fim": min(pos + n / FPS, pos + p["fim"] - a),
                         "texto": p["texto"]} for p in palavras if a <= (p["inicio"] + p["fim"]) / 2 < b]
            pos += n / FPS
    extras = [{"segundo": t, "texto": x["texto"]} for x in c.textos
              if (t := _no_short(float(x.get("segundo", -1)), partes, quadros)) is not None]
    ev = legendas.eventos(faladas, exato, c.gancho, extras, c.jogo_nome if mostrar_jogo else "", layout, cor, duracao)
    climax = _no_short(c.climax, partes, quadros)

    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="_montagem_", dir=destino.parent) as tmp:
        pasta, pos = Path(tmp), 0.0
        for i, ((a, _), n) in enumerate(zip(partes, quadros)):
            avisar(0.9 * pos / duracao)
            dur = n / FPS
            legendas.escrever(ev, pos, pos + dur, pasta / f"t{i}.ass")
            filtro = _filtro(v, layout, c.foco_x) + f",tpad=stop=-1:stop_mode=clone,trim=end_frame={n},setpts=PTS-STARTPTS,fps={FPS}"
            if efeitos and climax is not None and pos <= climax < pos + dur and climax > 1:  # soco de zoom no melhor momento
                q = max(0, round((climax - pos) * FPS) - 3)
                filtro += (f",zoompan=z='if(between(on,{q},{q + 21}),1+0.12*sin(PI*(on-{q})/21),1)':d=1:"
                           f"x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':s={legendas.LARG}x{legendas.ALT}:fps={FPS},setsar=1")
            filtro += f",ass=t{i}.ass:fontsdir='{DIR_FONTES}'[v]"
            ffmpeg("-ss", f"{a:.3f}", "-t", f"{dur + 0.5:.3f}", "-threads", "2", "-i", fonte.resolve(), "-filter_complex", filtro,
                   "-map", "[v]", "-an", "-frames:v", n, *_CODEC, f"v{i}.mp4", cwd=pasta)
            _audio(v, fonte, a, dur, pasta / f"a{i}.wav")
            pos += dur
        for tipo, ext in (("v", "mp4"), ("a", "wav")):
            (pasta / f"{tipo}.txt").write_text("".join(f"file '{tipo}{i}.{ext}'\n" for i in range(len(partes))))
        avisar(0.92)
        entradas = ["-f", "concat", "-safe", "0", "-i", "v.txt", "-f", "concat", "-safe", "0", "-i", "a.txt"]
        faixa = sonoplasta.criar_faixa(_efeitos(c, partes, quadros, climax), duracao, pasta / "efeitos.wav") if efeitos else None
        mix = "[1:a]anull[m]"
        if faixa:
            entradas += ["-i", "efeitos.wav"]
            mix = "[1:a][2:a]amix=inputs=2:normalize=0:duration=first[m]"
        mudo = not v.tem_audio and not faixa
        som = f"{mix};[m]{'anull' if mudo else 'loudnorm=I=-14:TP=-1.5:LRA=11'},aresample={SR},afade=t=out:st={duracao - 0.12:.2f}:d=0.12[s]"
        pronto = pasta / "pronto.mp4"
        ffmpeg(*entradas, "-filter_complex", som, "-map", "0:v", "-map", "[s]", "-t", f"{duracao:.3f}", "-c:v", "copy",
               "-c:a", "aac", "-b:a", "192k", "-ar", SR, "-ac", "2", "-movflags", "+faststart", pronto.name, cwd=pasta)
        quadro(pronto, min(duracao - 0.2, climax if climax is not None else 1.0), pasta / "capa.jpg", 540)
        (pasta / "capa.jpg").replace(destino.with_suffix(".jpg"))
        pronto.replace(destino)  # só troca o arquivo quando o novo ficou pronto
    avisar(1.0)
    return round(duracao, 2)


def _efeitos(c: Corte, partes, quadros, climax: float | None) -> list[tuple[float, str]]:
    ev = [(0.0, "pop")] if c.gancho else []
    if len(partes) > 1 and partes[1][0] < partes[0][0]:  # abertura -> começo da história
        ev.append((max(0.0, quadros[0] / FPS - 0.2), "whoosh"))
    if climax is not None and climax > 1:
        ev.append((max(0.0, climax - 0.05), "impacto"))
    return ev


def _audio(v: Video, fonte: Path, inicio: float, dur: float, destino: Path) -> None:
    amostras = round(dur * SR)
    if v.tem_audio:
        ffmpeg("-ss", f"{inicio:.3f}", "-t", f"{dur + 0.2:.3f}", "-i", fonte, "-map", "0:a:0", "-vn", "-af",
               f"aresample={SR}:async=1:first_pts=0,aformat=channel_layouts=stereo,apad,atrim=end_sample={amostras},"
               f"afade=t=in:d=0.01,afade=t=out:st={max(0, dur - 0.01):.3f}:d=0.01", "-c:a", "pcm_s16le", destino)
    else:
        ffmpeg("-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate={SR}", "-af", f"atrim=end_sample={amostras}",
               "-c:a", "pcm_s16le", destino)
