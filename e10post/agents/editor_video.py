"""Agente Editor de Vídeo: monta o Reel/Short (MP4 9:16, 30fps, H.264 + AAC).

Cada cena é:
  - um vídeo de banco com o texto por cima (PNG transparente), ou
  - a arte estática da cena com zoom lento (quando não há vídeo).

Áudio (mixagem de estúdio):
  - locução de cada cena entra no tempo certo; a cena dura o necessário para a fala caber;
  - voz tratada (corte de graves, compressor, brilho);
  - música de fundo abaixa sozinha quando a voz fala ("ducking") e sobe nas pausas;
  - volume final padronizado para redes sociais (-14 LUFS), com fade no fim.
"""
from __future__ import annotations

import random
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..config import pastas_musicas, settings

FPS = 30
DUR_CENA = 3.5      # duração mínima de cada cena (segundos)
TRANSICAO = 0.5     # segundos de transição
ENTRADA_VOZ = 0.25  # a voz começa logo depois da transição
FOLGA_VOZ = 0.35    # respiro depois da fala, antes da próxima cena


@dataclass
class Cena:
    imagem: Path                 # arte completa (usada se não houver vídeo)
    video: Path | None = None    # vídeo de fundo
    texto: Path | None = None    # PNG transparente com o texto (sobre o vídeo)
    voz: Path | None = None      # locução desta cena (mp3)


def montar_video(imagens: list[Path], destino: Path, musica: Path | None = None) -> Path:
    return montar_cenas([Cena(imagem=i) for i in imagens], destino, musica)


def _duracao_audio(arquivo: Path) -> float:
    from .locutor import duracao
    return duracao(arquivo)


def tempos(cenas: list[Cena]) -> tuple[list[float], list[float], list[float]]:
    """Duração de cada cena, início de cada cena e momento em que a voz da cena começa."""
    duracoes, inicios, vozes = [], [], []
    t = 0.0
    for i, c in enumerate(cenas):
        entrada = ENTRADA_VOZ + (TRANSICAO if i else 0)
        d = DUR_CENA
        if c.voz:
            d = max(DUR_CENA, entrada + _duracao_audio(c.voz) + FOLGA_VOZ + (TRANSICAO if i < len(cenas) - 1 else 0.4))
        duracoes.append(round(d, 2))
        inicios.append(t)
        vozes.append(t + entrada)
        t += d - TRANSICAO
    return duracoes, inicios, vozes


SINONIMOS_CLIMA = {
    "animada": ["animada", "animado", "upbeat", "energetic", "happy", "pop"],
    "motivacional": ["motivacional", "motivational", "inspiring", "epic", "inspiradora"],
    "corporativa": ["corporativa", "corporate", "business", "tech", "corporativo"],
    "calma": ["calma", "calm", "chill", "lofi", "ambient", "suave"],
    "tensa": ["tensa", "tense", "suspense", "dramatic", "dramatica"],
    "divertida": ["divertida", "funny", "comedy", "playful", "engracada"],
}


def escolher_musica(clima: str = "") -> Path | None:
    """Trilha que combina com o clima pedido pelo roteiro (pelo nome do arquivo); senão, sorteia."""
    import unicodedata
    pastas = pastas_musicas()
    enviadas = [m for pasta in pastas[:-1] for m in pasta.glob("*.mp3")]
    geradas = list(pastas[-1].glob("*.mp3"))
    if not (enviadas or geradas):
        return None
    clima = unicodedata.normalize("NFKD", (clima or "").lower()).encode("ascii", "ignore").decode()
    termos = SINONIMOS_CLIMA.get(clima, [clima] if clima else [])

    def combina(lista):
        return [m for m in lista if any(t in m.stem.lower() for t in termos)]
    # prioridade: a sua música do clima certo > trilha original do clima certo > qualquer uma sua > qualquer original
    return random.choice(combina(enviadas) or combina(geradas) or enviadas or geradas)


class ErroVideo(RuntimeError):
    pass


def _ffmpeg(cmd: list[str]) -> None:
    """Roda o ffmpeg e, se falhar, mostra o MOTIVO (as últimas linhas do erro), não o comando."""
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        motivo = " | ".join((r.stderr or "").strip().splitlines()[-4:]) or f"código {r.returncode}"
        if r.returncode in (-9, 137):
            motivo = "o servidor ficou sem memória montando o vídeo (" + motivo + ")"
        raise ErroVideo(f"ffmpeg falhou: {motivo}"[:600])


def _preparar_cena(c: Cena, d: float, destino: Path) -> bool:
    """Converte o vídeo do banco (que pode vir em 4K, deitado, longo...) num clipe leve 1080x1920 já com o texto.

    Um de cada vez: usa pouca memória, e se um vídeo vier com defeito só essa cena troca pela arte.
    """
    try:
        _ffmpeg(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-t", f"{d}", "-i", str(c.video),
                 "-loop", "1", "-t", f"{d}", "-i", str(c.texto), "-filter_complex",
                 f"[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps={FPS},setsar=1[b];"
                 "[1:v]format=rgba[t];[b][t]overlay=0:0:shortest=1,format=yuv420p[v]",
                 "-map", "[v]", "-an", "-t", f"{d}", "-threads", "2", "-c:v", "libx264", "-preset", "veryfast",
                 "-crf", "18", str(destino)])
        return destino.exists() and destino.stat().st_size > 1000
    except ErroVideo as e:
        import logging
        logging.getLogger(__name__).warning("Vídeo do banco com problema (%s); a cena usa a arte: %s", c.video, e)
        return False


def montar_cenas(cenas: list[Cena], destino: Path, musica: Path | None = None) -> Path:
    if not cenas:
        raise ValueError("Nenhuma cena para o vídeo")
    if musica is None:
        musica = escolher_musica()
    duracoes, _, _ = tempos(cenas)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporarios = []
    for i, c in enumerate(cenas):
        if c.video and c.texto:
            clipe = destino.parent / f"_cena_{i + 1:02d}.mp4"
            temporarios.append(clipe)
            if _preparar_cena(c, duracoes[i], clipe):
                c.video, c.texto = clipe, None
            else:
                c.video, c.texto = None, None  # usa a arte estática com zoom
    try:
        try:
            return _montar(cenas, destino, musica)
        except ErroVideo:
            if not any(c.video for c in cenas):
                raise
            # última tentativa: tudo com as artes estáticas (o Reel sai de qualquer jeito)
            for c in cenas:
                c.video, c.texto = None, None
            return _montar(cenas, destino, musica)
    finally:
        for f in temporarios:
            f.unlink(missing_ok=True)


def _montar(cenas: list[Cena], destino: Path, musica: Path | None) -> Path:
    duracoes, inicios, inicio_voz = tempos(cenas)
    entradas: list[str] = []
    filtros: list[str] = []
    idx = 0
    for i, c in enumerate(cenas):
        d = duracoes[i]
        if c.video and not c.texto:  # vídeo já pronto (animação): só encaixa no tamanho
            entradas += ["-stream_loop", "-1", "-t", f"{d}", "-i", str(c.video)]
            filtros.append(
                f"[{idx}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps={FPS},setsar=1,"
                f"trim=duration={d},setpts=PTS-STARTPTS,format=yuv420p[v{i}]")
            idx += 1
        elif c.video and c.texto:
            entradas += ["-stream_loop", "-1", "-t", f"{d}", "-i", str(c.video)]
            entradas += ["-loop", "1", "-t", f"{d}", "-i", str(c.texto)]
            filtros.append(
                f"[{idx}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps={FPS},setsar=1,"
                f"trim=duration={d},setpts=PTS-STARTPTS[b{i}];"
                f"[{idx + 1}:v]format=rgba[t{i}];"
                f"[b{i}][t{i}]overlay=0:0:shortest=1,format=yuv420p[v{i}]")
            idx += 2
        else:
            entradas += ["-loop", "1", "-t", f"{d}", "-i", str(c.imagem)]
            # zoom lento ("Ken Burns") para dar movimento à arte
            filtros.append(
                f"[{idx}:v]scale=1188:2112,zoompan=z='min(zoom+0.0009,1.10)':d={int(d * FPS)}:"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps={FPS},setsar=1,format=yuv420p[v{i}]")
            idx += 1

    atual = "v0"
    for i in range(1, len(cenas)):
        filtros.append(f"[{atual}][v{i}]xfade=transition=slideleft:duration={TRANSICAO}:offset={inicios[i]:.2f}[x{i}]")
        atual = f"x{i}"
    duracao = inicios[-1] + duracoes[-1]

    # ---- locução: cada fala no seu tempo, tratada como voz de estúdio ----
    falas = []
    for i, c in enumerate(cenas):
        if c.voz:
            entradas += ["-i", str(c.voz)]
            ms = int(inicio_voz[i] * 1000)
            filtros.append(f"[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,adelay={ms}|{ms}[f{i}]")
            falas.append(f"[f{i}]")
            idx += 1
    if falas:
        filtros.append(
            f"{''.join(falas)}amix=inputs={len(falas)}:normalize=0,"
            "highpass=f=80,acompressor=threshold=-20dB:ratio=3:attack=5:release=120:makeup=2,"
            f"equalizer=f=3500:t=q:w=1:g=2,apad=whole_dur={duracao:.2f}[voz]")

    # ---- música: abaixa sozinha quando a voz fala ----
    try:
        vol = float(settings().volume_musica)
    except (TypeError, ValueError):
        vol = 0.35
    if musica:
        entradas += ["-stream_loop", "-1", "-i", str(musica)]
        filtros.append(f"[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,atrim=duration={duracao:.2f},"
                       f"volume={vol if falas else max(vol, 0.6)}[mus]")
        idx += 1
        if falas:
            filtros.append("[voz]asplit=2[voz1][chave]")
            filtros.append("[mus][chave]sidechaincompress=threshold=0.02:ratio=10:attack=15:release=350[musd]")
            filtros.append("[voz1][musd]amix=inputs=2:normalize=0:duration=first[mix]")
        else:
            filtros.append("[mus]anull[mix]")
    elif falas:
        filtros.append("[voz]anull[mix]")
    else:
        entradas += ["-f", "lavfi", "-t", f"{duracao:.2f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
        filtros.append(f"[{idx}:a]anull[mix]")
        idx += 1
    final = "[mix]" if not (musica or falas) else (
        f"[mix]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100,"
        f"afade=t=in:d=0.3,afade=t=out:st={max(0.0, duracao - 1.2):.2f}:d=1.2[a]")
    if final == "[mix]":
        filtros.append("[mix]anull[a]")
    else:
        filtros.append(final)

    destino.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error", *entradas,
        "-filter_complex", ";".join(filtros),
        "-map", f"[{atual}]", "-map", "[a]", "-t", f"{duracao:.2f}",
        "-threads", "2", "-c:v", "libx264", "-preset", "medium", "-profile:v", "high", "-crf", "21",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-movflags", "+faststart",
        str(destino),
    ]
    _ffmpeg(cmd)
    return destino
