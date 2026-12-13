"""Vídeos gravados pelo dono: ele sobe o vídeo pronto e o sistema faz o resto.

1. Converte o vídeo para o formato que Instagram/YouTube/TikTok aceitam (H.264 + AAC) e tira a capa.
2. A IA assiste ao vídeo (algumas imagens + o áudio, quando é o Gemini) e escreve título, legenda e hashtags.
3. Coloca na próxima vaga de Reel da agenda (ou no dia/hora escolhido, ou publica na hora).
   Vai sempre para o Reel e para o YouTube Shorts (com a conta conectada); TikTok se estiver ligado.
"""
from __future__ import annotations

import base64
import logging
import shutil
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, Field

from . import db, progresso
from .config import agenda, marca, settings

log = logging.getLogger(__name__)

PILAR = "meu_video"
FORMATOS_ACEITOS = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".3gp")


class TextoDoVideo(BaseModel):
    titulo: str = Field(description="Título curto e chamativo (até 70 caracteres), serve de título no YouTube")
    legenda: str = Field(description="Legenda do Instagram SEM hashtags: gancho na 1ª linha, 2 a 5 frases curtas, "
                                     "fecha com uma chamada para ação")
    hashtags: list[str] = Field(description="8 a 15 hashtags, com #")


def pasta_envios() -> Path:
    p = settings().dir_dados / "envios"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _rodar(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        fim = "\n".join((r.stderr or "").strip().splitlines()[-4:])
        raise RuntimeError(f"ffmpeg não conseguiu ler o vídeo: {fim}")


def duracao(video: Path) -> float:
    try:
        return float(subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
            text=True).strip())
    except (subprocess.CalledProcessError, ValueError):
        return 0.0


def converter(origem: Path, destino: Path) -> Path:
    """Formato que as redes aceitam: H.264, AAC, até 1080 de largura, começa rápido no celular."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    _rodar(["ffmpeg", "-y", "-loglevel", "error", "-i", str(origem),
            "-vf", "scale='min(1080,iw)':-2,fps=30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            "-movflags", "+faststart", "-threads", "2", str(destino)])
    return destino


def capa(video: Path, destino: Path, segundo: float = 1.0) -> Path:
    _rodar(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{segundo:.2f}", "-i", str(video), "-frames:v", "1",
            "-q:v", "3", str(destino)])
    return destino


def _quadros(video: Path, pasta: Path) -> list[dict]:
    """4 imagens do vídeo (para a IA ver do que se trata)."""
    d = duracao(video) or 4
    blocos = []
    for i, f in enumerate((0.1, 0.35, 0.6, 0.85)):
        img = pasta / f"_quadro_{i}.jpg"
        try:
            _rodar(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{d * f:.2f}", "-i", str(video), "-frames:v", "1",
                    "-vf", "scale=512:-2", "-q:v", "5", str(img)])
            blocos.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                       "data": base64.b64encode(img.read_bytes()).decode()}})
        except RuntimeError:
            pass
        finally:
            img.unlink(missing_ok=True)
    return blocos


def _audio(video: Path, pasta: Path) -> dict | None:
    """Áudio leve (até 3 min) para o Gemini ouvir o que é falado. O Claude não ouve áudio: ele vê só as imagens."""
    arq = pasta / "_audio.mp3"
    try:
        _rodar(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-t", "180", "-vn", "-ac", "1", "-ar", "16000",
                "-b:a", "32k", str(arq)])
        dado = base64.b64encode(arq.read_bytes()).decode()
    except (RuntimeError, FileNotFoundError):
        return None
    finally:
        arq.unlink(missing_ok=True)
    return {"type": "audio", "media_type": "audio/mp3", "data": dado}


def escrever_texto(video: Path, descricao: str) -> TextoDoVideo:
    """A IA escreve título, legenda e hashtags olhando o vídeo e o que o dono contou."""
    if not settings().tem_ia:
        base = descricao.strip() or "Vídeo novo da E10"
        return TextoDoVideo(titulo=base[:70], legenda=base, hashtags=list(marca().get("hashtags_base", []))[:10])
    from .agents.base import contexto_marca
    from .llm import gerar_estruturado
    m = marca()
    sistema = ("Você é o social media da marca. O dono gravou este vídeo e quer postar no Instagram (Reel), "
               "YouTube Shorts e TikTok. Escreva em português do Brasil, no tom de voz da marca.\n"
               "- Fale do que REALMENTE aparece/é dito no vídeo e do que o dono contou. Não invente fatos, números "
               "ou promessas.\n- Sobre a empresa, afirme só o que está na ficha da marca.\n"
               "- As 'diretrizes_do_dono' da ficha são ordens: siga sempre.\n\n" + contexto_marca()
               + f"\nChamada padrão da marca: {m.get('chamada_padrao', '')}")
    pasta = video.parent
    pedido: list[dict] = [{"type": "text", "text": (
        "Imagens do vídeo (início, meio e fim) e, se houver, o áudio com o que é falado.\n"
        f"O que o dono contou sobre o vídeo: {descricao.strip() or '(não contou nada; descubra pelo vídeo)'}\n"
        f"Duração: {duracao(video):.0f} segundos.")}]
    pedido += _quadros(video, pasta)
    if (a := _audio(video, pasta)):
        pedido.append(a)
    return gerar_estruturado(sistema, pedido, TextoDoVideo, tarefa="texto")


def _ocupado(quando: str) -> bool:
    return db.buscar_no_dia("instagram", "reel", quando) is not None


def proxima_vaga(depois: datetime | None = None, dias: int = 30) -> str | None:
    """Próximo horário de Reel da agenda que ainda não tem vídeo marcado."""
    from .agents import estrategista
    agora = depois or (datetime.now(settings().fuso) + timedelta(minutes=20))
    for i in range(dias):
        dia = agora.date() + timedelta(days=i)
        for p in sorted(estrategista.montar_grade(dia), key=lambda p: p.horario):
            if p.plataforma != "instagram" or p.formato != "reel":
                continue
            quando = estrategista.horario_para_iso(dia, p.horario)
            if datetime.fromisoformat(quando) > agora and not _ocupado(quando):
                return quando
    return None


def _copias(reel: db.Post, agora: bool) -> list[db.Post]:
    """YouTube Shorts / TikTok ligados: o mesmo vídeo, no horário da plataforma naquele dia."""
    from .agents import estrategista
    from .orquestrador import _clonar_video
    dia = datetime.fromisoformat(reel.agendado_para).date()
    feitas = []
    for plat in estrategista.PLATAFORMAS_VIDEO:
        cfg = agenda().get(plat, {}) or {}
        # seus vídeos vão SEMPRE para o YouTube (se a conta estiver conectada), mesmo com a agenda dele desligada
        sempre = plat == "youtube" and bool(settings().youtube_refresh_token)
        if not cfg.get("ativo") and not sempre:
            continue
        slot = (cfg.get("videos") or [{}])[0]
        quando = reel.agendado_para if agora else estrategista.horario_para_iso(dia, slot.get("horario") or "19:00")
        if datetime.fromisoformat(quando) < datetime.fromisoformat(reel.agendado_para):
            quando = reel.agendado_para
        if db.existe_no_dia(plat, "reel", quando):
            continue
        pauta = estrategista.Pauta(plataforma=plat, formato="reel", pilar=PILAR, horario=quando[11:16],
                                   reaproveitar=True)
        feitas.append(_clonar_video(reel, pauta, quando))
    return feitas


def processar(origem: Path, descricao: str = "", modo: str = "vaga", quando: str = "") -> db.Post:
    """modo: 'vaga' (próxima vaga de Reel), 'escolher' (quando = 'AAAA-MM-DDTHH:MM') ou 'agora'."""
    fuso = settings().fuso
    progresso.iniciar("Preparando o seu vídeo", 4)
    progresso.etapa("🎬 Convertendo o vídeo para as redes", 0)
    if modo == "agora":
        alvo = datetime.now(fuso).replace(second=0, microsecond=0).isoformat()
    elif modo == "escolher" and quando:
        alvo = datetime.fromisoformat(quando).replace(tzinfo=fuso).isoformat()
    else:
        alvo = proxima_vaga() or (datetime.now(fuso) + timedelta(days=1)).replace(
            hour=18, minute=30, second=0, microsecond=0).isoformat()
    dia: date = datetime.fromisoformat(alvo).date()
    post = db.salvar(db.Post(plataforma="instagram", formato="reel", pilar=PILAR, agendado_para=alvo,
                             titulo="Meu vídeo", conteudo={"origem": "meu_video", "descricao": descricao,
                                                           "hashtags": []}, status=db.RASCUNHO))
    from .orquestrador import _pasta
    pasta = _pasta(dia, f"{post.id:05d}_meu_video")
    pasta.mkdir(parents=True, exist_ok=True)
    try:
        video = converter(origem, pasta / "video.mp4")
        progresso.etapa("🖼️ Tirando a capa", 1)
        img = capa(video, pasta / "capa.jpg", min(1.0, duracao(video) / 3))
        progresso.etapa("✍️ A IA está assistindo e escrevendo a legenda", 2)
        try:
            texto = escrever_texto(video, descricao)
        except Exception as e:  # noqa: BLE001 - sem IA, usa o que o dono escreveu
            log.warning("IA não escreveu a legenda do vídeo: %s", e)
            texto = TextoDoVideo(titulo=(descricao or "Vídeo novo")[:70], legenda=descricao or "",
                                 hashtags=list(marca().get("hashtags_base", []))[:10])
            post.revisao = f"A IA não conseguiu escrever a legenda ({str(e)[:150]}). Confira e edite antes de sair."
        post.titulo, post.legenda = texto.titulo[:100], texto.legenda
        post.conteudo["hashtags"] = [h if h.startswith("#") else f"#{h}" for h in texto.hashtags]
        post.midias = [m.relative_to(settings().dir_midia).as_posix() for m in (img, video)]
        post.status = db.APROVADO  # foi você que mandou: já fica agendado (dá para editar até o horário)
        post = db.salvar(post)
    except Exception as e:
        post.status, post.erro = db.ERRO, f"Não consegui preparar o vídeo: {str(e)[:300]}"
        db.salvar(post)
        progresso.terminar(f"❌ {post.erro}")
        raise
    finally:
        origem.unlink(missing_ok=True)
    progresso.etapa("📅 Agendando", 3)
    _copias(post, modo == "agora")
    if modo == "agora":
        from .agents import publicador
        progresso.detalhe("📤 publicando agora")
        post = publicador.publicar_post(post)
        for c in [p for p in db.listar(limite=200) if p.conteudo.get("copia_do_post") == post.id]:
            publicador.publicar_post(c)
        progresso.terminar("✅ Publicado!" if post.status == db.PUBLICADO else f"❌ Não publicou: {post.erro[:200]}")
    else:
        q = datetime.fromisoformat(post.agendado_para)
        progresso.terminar(f"✅ Seu vídeo vai ao ar em {q.strftime('%d/%m às %H:%M')}")
    return post


def salvar_envio(nome: str, arquivo) -> Path:
    """Guarda o arquivo enviado pelo navegador (em pedaços, sem encher a memória)."""
    ext = Path(nome or "video.mp4").suffix.lower()
    if ext not in FORMATOS_ACEITOS:
        raise ValueError(f"Formato {ext or '?'} não aceito. Envie MP4 ou MOV.")
    destino = pasta_envios() / f"envio_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}{ext}"
    with open(destino, "wb") as f:
        shutil.copyfileobj(arquivo, f, length=1024 * 1024)
    return destino


def meus_posts(limite: int = 30) -> list[db.Post]:
    return [p for p in db.listar(limite=500) if p.pilar == PILAR and p.plataforma == "instagram"][:limite]
