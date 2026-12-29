"""Procura gravações longas de Roblox no YouTube, baixa e manda para os cortes.

Só entra vídeo que PODE ser reaproveitado: licença Creative Commons (CC BY) ou canal que você cadastrou porque te
autorizou. Isso é conferido no YouTube na hora de baixar, não só na busca, e o crédito vai sozinho na descrição.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import db, midia, progresso, radar, roblox, youtube
from .config import DIR_DADOS, FOLGA_DISCO, salvar_ajustes, settings

log = logging.getLogger(__name__)
ENDERECO = "https://www.youtube.com/watch?v="
TAMANHO_MAXIMO = 8 * 1024 ** 3
ESTOQUE = 12   # com tantos cortes esperando, a busca automática descansa (não enche a VPS)
OPCOES = {"quantidade": 0, "tamanho": "medio", "layout": "auto", "legendas": True, "pular_parado": True}


# ---------- canais que autorizaram ----------
def canais() -> list[dict]:
    """[{id, nome}] guardados em Configurações, um por linha."""
    linhas = [x.split("|", 1) for x in settings().canais_autorizados.splitlines() if "|" in x]
    return [{"id": i, "nome": n} for i, n in linhas]


def _gravar(lista: list[dict]) -> None:
    salvar_ajustes({"canais_autorizados": "\n".join(f"{c['id']}|{c['nome']}" for c in lista)})


def autorizar(endereco: str) -> str:
    novo = youtube.YouTube().canal(endereco)
    _gravar([c for c in canais() if c["id"] != novo["id"]] + [novo])
    return novo["nome"]


def desautorizar(cid: str) -> None:
    _gravar([c for c in canais() if c["id"] != cid])


# ---------- busca ----------
def _arquivo() -> Path:
    return DIR_DADOS / "busca.json"


def dados() -> dict:
    try:
        return json.loads(_arquivo().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"quando": "", "palavras": "", "videos": []}


def pode_usar(x: dict) -> str:
    """Por que este vídeo pode ser usado ('' = não pode)."""
    if x["canal_id"] in {c["id"] for c in canais()}:
        return "canal autorizado"
    return "Creative Commons" if x["licenca"] == "creativeCommon" else ""


def procurar(palavras: str = "", dias: int = 90) -> dict:
    palavras = palavras.strip()[:80] or settings().busca_palavras
    yt, desde = youtube.YouTube(), datetime.now(timezone.utc) - timedelta(days=dias)
    achados = {x["id"]: x for x in yt.gravacoes_livres(palavras, desde)}
    for c in canais()[:15]:
        try:
            achados.update({x["id"]: x for x in yt.do_canal(c["id"])})
        except youtube.ErroYouTube as e:
            log.warning("Canal %s: %s", c["nome"], e)
    lista = []
    for x in achados.values():
        idade = max(1.0, (datetime.now(timezone.utc) - datetime.fromisoformat(x["publicado"].replace("Z", "+00:00"))).days)
        x["motivo"], x["por_dia"] = pode_usar(x), round(x["views"] / idade)
        x["jogo_nome"], x["jogo_link"] = _jogo(x)
        if x["motivo"] and 180 < x["segundos"] <= 4 * 3600:
            lista.append(x)
    r = {"quando": db.agora().isoformat(), "palavras": palavras, "videos": sorted(lista, key=lambda x: -x["por_dia"])[:40]}
    _arquivo().write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return r


def _jogo(x: dict) -> tuple[str, str]:
    """Link do jogo: o que o dono pôs na descrição ou, pelo nome no título, um jogo já conhecido."""
    if m := re.search(r"(?:https?://)?(?:www\.)?roblox\.com/(?:[a-z-]+/)?games/\d+[^\s<>\"')]*", x["descricao"]):
        try:
            link = roblox.limpar_link(m[0])
            return roblox.limpar_nome((re.search(r"/games/\d+/([^/?#]+)", link) or ["", ""])[1].replace("-", " ")), link
        except ValueError:
            pass
    conhecidos = db.jogos() + radar.dados()["jogos"]
    for j in sorted(conhecidos, key=lambda j: -len(j["nome"])):
        if len(j["nome"]) >= 4 and re.search(rf"(?<!\w){re.escape(j['nome'].lower())}(?!\w)", x["titulo"].lower()):
            return j["nome"], j["link"]
    return "", ""


# ---------- pedido ----------
def id_do_video(txt: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|/live/|/shorts/|/embed/|^)([\w-]{11})(?![\w-])", (txt or "").strip())
    if not m:
        raise ValueError("Não reconheci esse link de vídeo do YouTube.")
    return m[1]


def pedir(endereco: str) -> db.Video:
    """Confere se pode usar e põe na fila de download e corte."""
    if not settings().baixar_youtube:
        raise ValueError("Ligue primeiro o download em 🔎 Buscar vídeos.")
    vid = id_do_video(endereco)
    if any(v.opcoes.get("yt") == vid and v.status in (db.NA_FILA, db.ANALISANDO, db.CORTANDO) for v in db.videos()):
        raise ValueError("Esse vídeo já está na fila.")
    x = next(iter(youtube.YouTube().detalhes([vid])), None)
    if not x:
        raise ValueError("Esse vídeo não existe mais ou é privado.")
    motivo = pode_usar(x)
    if not motivo:
        raise ValueError(f"“{x['titulo'][:60]}”, de {x['canal']}, não é Creative Commons. Se o dono te autorizou, cadastre o "
                         "canal em Canais que me autorizaram e tente de novo.")
    if x["segundos"] > 4 * 3600:
        raise ValueError("Vídeo com mais de 4 horas é grande demais para a VPS.")
    nome, link = _jogo(x)
    credito = f"“{x['titulo'][:80]}”, de {x['canal'][:50]}: https://youtu.be/{vid}"
    if motivo == "Creative Commons":
        credito += " (licença Creative Commons CC BY, com cortes)"
    db.marcar_fonte(vid)
    return db.salvar(db.Video(nome=x["titulo"], duracao=x["segundos"], jogo_link=link, jogo_nome=roblox.nome_do_jogo(link) or nome,
                              credito=credito, opcoes={**OPCOES, "yt": vid, "origem": x["descricao"][:500]}))


def automatico() -> db.Video | None:
    """Uma vez por dia: acha, baixa e corta 1 vídeo novo, se o estoque de cortes estiver baixo."""
    s = settings()
    if not (s.baixar_youtube and s.busca_automatica and s.youtube_refresh_token):
        return None
    if len(db.cortes(db.AGUARDANDO, db.APROVADO)) >= ESTOQUE or db.na_espera():
        return None
    for x in procurar()["videos"]:
        if x["segundos"] <= 3600 and not db.fonte_usada(x["id"]):
            return pedir(x["id"])
    return None


# ---------- download ----------
def _explicar(erro: str) -> str:
    baixo = erro.lower()
    if "not a bot" in baixo or "sign in to confirm" in baixo or "http error 429" in baixo:
        return ("O YouTube bloqueou o download porque o pedido veio de um servidor (acontece com muita VPS). Baixe este vídeo no "
                "seu computador e mande em ✂️ Enviar vídeo: o resto funciona igual.")
    if any(x in baixo for x in ("private video", "video unavailable", "has been removed", "not available in your country")):
        return "Esse vídeo não está mais disponível no YouTube."
    if "larger than max-filesize" in baixo:
        return "O vídeo é grande demais para o espaço livre na VPS."
    return f"Não consegui baixar do YouTube: {erro[-300:]}"


def _rodar(vid: str, destino: Path, limite: int) -> str:
    """Baixa em até 1080p. Devolve '' ou o texto do erro."""
    p = subprocess.Popen(
        [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--no-warnings", "--newline", "--socket-timeout", "30",
         "-S", "res:1080,vcodec:h264,acodec:aac", "--merge-output-format", "mp4/mkv", "--max-filesize", str(limite),
         "--progress-template", "download:PCT %(progress._percent_str)s", "-o", str(destino / "original.%(ext)s"), "--",
         ENDERECO + vid], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    erros = []
    for linha in p.stdout:
        if m := re.search(r"PCT\s+([\d.]+)%", linha):
            progresso.detalhe(f"{float(m[1]):.0f}%", float(m[1]) / 100)
        elif "ERROR" in linha or "max-filesize" in linha:
            erros.append(linha.strip())
    codigo = p.wait()
    return " ".join(erros) or (f"código {codigo}" if codigo else "")


def baixar(v: db.Video, destino: Path) -> Path:
    livre = shutil.disk_usage(DIR_DADOS).free - FOLGA_DISCO
    if livre < 300 * 1024 ** 2:
        raise midia.ErroVideo("A VPS está quase sem espaço. Apague vídeos antigos em ✂️ Enviar vídeo.")
    progresso.iniciar(f"Baixando {v.nome}", 1)
    progresso.etapa("⬇️ Baixando do YouTube", 0)
    vid, limite = id_do_video(v.opcoes["yt"]), min(TAMANHO_MAXIMO, livre // 2)

    def pronto() -> Path | None:
        return next((f for f in destino.glob("original.*") if f.suffix in (".mp4", ".mkv", ".webm")), None)
    erro = _rodar(vid, destino, limite)
    if erro and _explicar(erro).startswith("Não consegui"):  # o YouTube muda sempre: atualiza o baixador e tenta mais uma vez
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "yt-dlp[default,deno]"], capture_output=True, timeout=300)
        erro = _rodar(vid, destino, limite)
    if erro or not pronto():
        for f in destino.glob("original*"):
            f.unlink(missing_ok=True)
        raise midia.ErroVideo(_explicar(erro or "o arquivo não chegou"))
    return pronto()
