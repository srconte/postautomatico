"""Ajudante no computador do dono: baixa pela internet de casa os vídeos que o YouTube não entrega para a VPS.

O computador é quem liga para o painel (não precisa abrir porta em casa) e só recebe o código do vídeo. A chave dele só serve
para isto: não abre o painel.
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import busca, db, midia, oficina
from .config import DIR_CONFIG, FOLGA_DISCO, settings

PARTES = ("video", "audio")
_trava = threading.Lock()


def _arquivo() -> Path:
    return DIR_CONFIG / "ajudante.json"


def _ler() -> dict:
    try:
        return json.loads(_arquivo().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _gravar(d: dict) -> None:
    DIR_CONFIG.mkdir(parents=True, exist_ok=True)
    tmp = _arquivo().with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(_arquivo())


def chave() -> str:
    with _trava:
        d = _ler()
        if not d.get("chave"):
            d = {"chave": secrets.token_urlsafe(24), "visto": ""}
            _gravar(d)
        return d["chave"]


def visto() -> str:
    """Última vez que o ajudante deu sinal ('' = nunca foi instalado)."""
    return _ler().get("visto", "")


def ligado() -> bool:
    return bool(visto()) and db.agora() - datetime.fromisoformat(visto()) < timedelta(minutes=10)


def confere(dada: str) -> bool:
    guardada = _ler().get("chave", "")
    return bool(guardada) and secrets.compare_digest(guardada.encode(), dada.encode())


def esquecer() -> None:
    """Troca a chave: o ajudante instalado para de funcionar."""
    _arquivo().unlink(missing_ok=True)
    for v in db.videos(200):
        if v.status == db.NO_PC:
            v.status, v.erro = db.ERRO, "O ajudante foi desconectado."
            db.salvar(v)


def sinal() -> None:
    primeira = not visto()
    with _trava:
        _gravar({**_ler(), "visto": db.agora().isoformat()})
    if primeira:  # acabou de instalar: retoma o que o YouTube tinha bloqueado
        limite = (db.agora() - timedelta(days=3)).isoformat()
        for v in db.videos(50):
            if v.status == db.ERRO and v.opcoes.get("yt") and busca.BLOQUEIO in v.erro and v.criado_em > limite \
                    and not (v.opcoes.get("auto") and busca.portugues(v.nome, v.opcoes.get("origem", "")) <= 0):
                v.status, v.erro = db.NO_PC, ""
                db.salvar(v)


def tarefa() -> dict:
    v = min((v for v in db.videos(200) if v.status == db.NO_PC), key=lambda v: v.id, default=None)
    return {"id": v.id, "yt": busca.id_do_video(v.opcoes["yt"])} if v else {}


def esperando(vid: int) -> db.Video:
    v = db.video(vid)
    if not v or v.status != db.NO_PC:
        raise LookupError("esse vídeo não está esperando o ajudante")
    return v


def parcial(vid: int, parte: str) -> Path:
    if parte not in PARTES:
        raise LookupError("parte desconhecida")
    return settings().dir_envios / f"ajudante_{int(vid)}_{parte}.parcial"


def cabe() -> bool:
    return shutil.disk_usage(settings().dir_envios).free > FOLGA_DISCO


def _largar(vid: int) -> None:
    for parte in PARTES:
        parcial(vid, parte).unlink(missing_ok=True)


def receber(vid: int, tamanhos: dict[str, int]) -> str:
    """Junta vídeo e som e põe na fila dos cortes. Devolve '' ou o problema."""
    v = esperando(vid)
    video, audio = parcial(vid, "video"), parcial(vid, "audio")
    for parte, arq in (("video", video), ("audio", audio)):
        if (arq.stat().st_size if arq.exists() else 0) != tamanhos[parte]:
            _largar(vid)
            return "o arquivo chegou incompleto"
    destino = oficina.pasta(vid) / "original.mkv"
    try:
        som = ["-i", audio, "-map", "0:v:0", "-map", "1:a:0"] if tamanhos["audio"] else ["-map", "0:v:0", "-map", "0:a:0?"]
        midia.ffmpeg("-i", video, *som, "-c", "copy", destino)
        dados = midia.info(destino)
        if v.duracao and abs(dados["duracao"] - v.duracao) > max(5, v.duracao * 0.03):
            raise midia.ErroVideo("a duração não bate com a do vídeo pedido")
    except midia.ErroVideo as e:
        destino.unlink(missing_ok=True)
        falhou(vid, str(e))
        return str(e)
    finally:
        _largar(vid)
    for campo, valor in dados.items():
        setattr(v, campo, valor)
    v.arquivo, v.tamanho, v.status, v.erro = oficina.rel(destino), destino.stat().st_size, db.NA_FILA, ""
    db.salvar(v)
    oficina.chamar()
    return ""


def falhou(vid: int, texto: str) -> None:
    v = esperando(vid)
    _largar(vid)
    texto = re.sub(r"[^\w\s.,:;()'’\-/%?!]", "", texto)[:300]
    v.status, v.erro = db.ERRO, busca.explicar(texto, no_pc=True)
    db.salvar(v)
