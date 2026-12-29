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
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import busca, db, midia, oficina
from .config import DIR_CONFIG, FOLGA_DISCO, settings

PARTES = ("video", "audio")
VERSAO = 2   # a do ajudante.js: quem tem uma mais velha é avisado no painel
ETAPAS = {"video": "Baixando o vídeo", "audio": "Baixando o som", "entregando": "Entregando na VPS"}
_andamento: dict = {}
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


def desatualizado() -> bool:
    return bool(visto()) and _ler().get("versao", 1) < VERSAO


def andou(vid: int, etapa: str, pct: int) -> None:
    esperando(vid)
    if etapa not in ETAPAS:
        raise LookupError("etapa desconhecida")
    _andamento.update(id=vid, etapa=etapa, pct=max(0, min(100, pct)), quando=time.time())


def andamento() -> dict | None:
    """Para a barra do painel: o que o computador está baixando, ou por que ainda não começou."""
    v = db.esperando_pc()
    if not v:
        return None
    r = {"id": v.id, "nome": v.nome, "porcentagem": None}
    a = dict(_andamento)   # outra tarefa pode limpar no meio
    if a.get("id") == v.id and time.time() - a["quando"] < 60:
        return {**r, "etapa": ETAPAS[a["etapa"]], "porcentagem": a["pct"]}
    if not ligado():
        return {**r, "etapa": "O ajudante não está conectado. Ligue o computador em que ele foi instalado."}
    if desatualizado():
        return {**r, "etapa": "O computador está cuidando disso. Para ver a porcentagem, atualize o ajudante em Buscar vídeos."}
    return {**r, "etapa": "O computador está conectado e começa em até 1 minuto."}


def sinal(versao: int | None = None) -> None:
    primeira = not visto()
    with _trava:
        d = _ler()
        _gravar({**d, "visto": db.agora().isoformat(), "versao": versao or d.get("versao", 1)})
    if primeira:  # acabou de instalar: retoma o que o YouTube tinha bloqueado
        limite = (db.agora() - timedelta(days=3)).isoformat()
        for v in db.videos(50):
            if v.status == db.ERRO and v.opcoes.get("yt") and busca.BLOQUEIO in v.erro and v.criado_em > limite \
                    and not (v.opcoes.get("auto") and busca.portugues(v.nome, v.opcoes.get("origem", "")) <= 0):
                v.status, v.erro = db.NO_PC, ""
                db.salvar(v)


def tarefa() -> dict:
    v = db.esperando_pc()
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
    if _andamento.get("id") == vid:
        _andamento.clear()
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
