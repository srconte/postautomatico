"""A oficina: um trabalhador só, uma tarefa por vez (memória da VPS), com a fila guardada no banco."""
from __future__ import annotations

import json
import logging
import shutil
import threading
import time
from datetime import timedelta
from pathlib import Path

import numpy as np

from . import busca, db, editor, midia, narrador, progresso, publicador, seletor, sinais, transcricao
from .config import DIAS_LIMPEZA, NOTA_MINIMA, settings

log = logging.getLogger(__name__)
_acordar = threading.Event()
_parar = threading.Event()


def pasta(vid: int) -> Path:
    p = settings().dir_cortes / f"{vid:05d}"
    p.mkdir(parents=True, exist_ok=True)
    return p


def rel(p: Path) -> str:
    return p.relative_to(settings().dir_cortes).as_posix()


def fonte(v: db.Video) -> Path | None:
    p = settings().dir_cortes / v.arquivo
    return p if v.arquivo and p.exists() else None


def ler_fala(v: db.Video) -> dict:
    p = pasta(v.id) / "transcricao.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"palavras": [], "exato": False, "aviso": ""}


def _ler_som(v: db.Video) -> np.ndarray:
    p = pasta(v.id) / "som.npy"
    return np.load(p) if p.exists() else np.zeros(0, np.float32)


# ---------- vídeo grande ----------
def analisar(v: db.Video) -> None:
    arq = fonte(v)
    if not arq and not v.opcoes.get("yt"):
        raise midia.ErroVideo("o vídeo original não está mais no servidor. Envie de novo.")
    if not arq:
        from . import ajudante
        if ajudante.visto():  # a VPS costuma ser bloqueada: quem baixa é o computador do dono
            v.status, v.erro = db.NO_PC, ""
            db.salvar(v)
            return
    v.status, v.erro = db.ANALISANDO, ""
    db.salvar(v)
    if not arq:
        arq = busca.baixar(v, pasta(v.id))
        v.arquivo, v.tamanho = rel(arq), arq.stat().st_size
        for campo, valor in midia.info(arq).items():
            setattr(v, campo, valor)
        db.salvar(v)
    progresso.iniciar(f"Achando os melhores momentos de {v.nome}", 5)
    progresso.etapa("🔊 Medindo o som", 0)
    p = pasta(v.id)
    if v.tem_audio and not (p / "som.npy").exists():
        np.save(p / "som.npy", sinais.energia(arq))
    progresso.etapa("📝 Transcrevendo a fala", 1)
    fala = transcricao.transcrever(v, arq, p / "transcricao.json")
    v.aviso = fala["aviso"]
    progresso.etapa("🎥 Procurando a câmera do jogador", 3)
    midia.quadro(arq, v.duracao * 0.4, p / "quadro.jpg")
    pedido = v.opcoes.get("layout", "auto")
    if not v.facecam and pedido in ("auto", "facecam") and v.largura > v.altura:
        try:
            v.facecam = seletor.achar_camera(p / "quadro.jpg")
        except Exception as e:  # noqa: BLE001 - dá para marcar a câmera à mão
            log.warning("Não achei a câmera: %s", e)
    progresso.etapa("🧠 Escolhendo os cortes", 4)
    lista = seletor.escolher(v, arq, fala, _ler_som(v))
    if not lista:
        raise RuntimeError("não achei nenhum trecho forte neste vídeo. Conte no campo de observações o que ele tem de "
                           "bom (ex.: 'aos 12 min eu quase morro') e tente de novo.")
    if v.opcoes.get("auto") and settings().piloto:  # ninguém vai olhar: nem gasta tempo montando os fracos
        if not (fortes := [c for c in lista if c.nota >= NOTA_MINIMA]):
            v.aviso = "Nenhum trecho forte o bastante para postar sozinho. O piloto vai procurar outro vídeo."
        lista = fortes
    for c in lista:
        c.jogo_nome, c.jogo_link, c.credito = v.jogo_nome, v.jogo_link, v.credito
        c.legendas, c.pular_parado = int(v.opcoes.get("legendas", True)), int(v.opcoes.get("pular_parado", True))
        if v.largura <= v.altura:
            c.layout = "cheio" if v.largura / v.altura <= 0.6 else "fundo"
        elif pedido in ("cheio", "fundo"):
            c.layout = pedido
        elif v.facecam:
            c.layout = "facecam"
        db.salvar(c)
    v.status, v.tentativas = db.CORTANDO, 0
    db.salvar(v)


# ---------- corte ----------
def criar(c: db.Corte) -> None:
    v = db.video(c.video_id)
    arq = fonte(v) if v else None
    if not arq:
        raise midia.ErroVideo("o vídeo original já foi apagado do servidor (sai quando os cortes são publicados). Envie de novo para refazer.")
    c.status, c.erro = db.CRIANDO, ""
    db.salvar(c)
    s = settings()
    falta = len(db.cortes(db.NA_FILA, video_id=v.id))
    progresso.iniciar(f"Montando: {c.titulo or c.gancho}", 1)
    progresso.etapa("🎬 Montando o Short" + (f" (depois deste, mais {falta} deste vídeo)" if falta else ""), 0)
    fala = ler_fala(v)
    vivos = sinais.pedacos_vivos(fala["palavras"], _ler_som(v), c.inicio, c.fim) if c.pular_parado else [(c.inicio, c.fim)]
    destino, falas = pasta(v.id) / f"corte_{c.id}.mp4", []
    if s.edicao == "narrador" and c.narracao:
        progresso.detalhe("gravando a voz do narrador", 0)
        falas = narrador.do_corte(c, pasta(v.id))
    duracao = editor.renderizar(v, c, arq, editor.pedacos(c, vivos), fala["palavras"], fala["exato"], destino,
                                  s.cor_destaque, s.efeitos, s.mostrar_jogo, lambda f: progresso.detalhe("", f), falas)
    atual = db.corte(c.id)
    if not atual:  # rejeitado enquanto era montado
        destino.unlink(missing_ok=True)
        destino.with_suffix(".jpg").unlink(missing_ok=True)
        return
    # grava em cima da versão atual: textos que você editou durante a montagem não se perdem
    atual.arquivo, atual.capa, atual.duracao = rel(destino), rel(destino.with_suffix(".jpg")), duracao
    depois, atual.status_depois, atual.tentativas = atual.status_depois, "", 0
    atual.status = db.AGUARDANDO
    db.salvar(atual)
    if depois == db.APROVADO:
        publicador.aprovar(atual)
    elif not depois and not s.aprovar_cortes:
        progresso.detalhe("conferindo antes de agendar", 0.99)
        if problema := seletor.conferir(atual, destino, fala["palavras"]):
            atual.erro = f"Não postei sozinho: {problema}. Você decide."
            db.salvar(atual)
        else:
            publicador.aprovar(atual)


def fechar_videos() -> None:
    """Vídeo com todos os cortes montados está pronto."""
    for v in db.videos(limite=1000):
        if v.status == db.CORTANDO and not db.cortes(db.NA_FILA, db.CRIANDO, video_id=v.id):
            v.status, v.pronto_em = db.PRONTO, db.agora().isoformat()
            db.salvar(v)


def trabalhar_uma_vez() -> bool:
    """Faz a próxima tarefa da fila. False = não havia nada."""
    if c := db.proximo_corte():
        tarefa, alvo = criar, c
    elif v := db.proximo_video():
        tarefa, alvo = analisar, v
    else:
        return False
    try:
        tarefa(alvo)
        progresso.terminar("✅ Pronto")
    except Exception as e:  # noqa: BLE001
        log.exception("Falha em %s #%s", tarefa.__name__, alvo.id)
        atual = (db.corte if isinstance(alvo, db.Corte) else db.video)(alvo.id)
        if atual:
            atual.status, atual.erro = db.ERRO, str(e)[:600]
            db.salvar(atual)
        progresso.terminar(f"❌ {str(e)[:250]}")
    fechar_videos()
    return True


def chamar() -> None:
    _acordar.set()


def _laco() -> None:
    while not _parar.is_set():
        try:
            if trabalhar_uma_vez():
                continue
        except Exception:
            log.exception("Oficina")
            time.sleep(5)
        _acordar.wait(10)
        _acordar.clear()


def iniciar() -> None:
    db.retomar()
    fechar_videos()
    _parar.clear()
    threading.Thread(target=_laco, daemon=True, name="oficina").start()


def parar() -> None:
    _parar.set()
    _acordar.set()


# ---------- disco ----------
def apagar_arquivos(c: db.Corte, capa: bool = True) -> None:
    for a in (c.arquivo, c.capa if capa else ""):
        if a:
            (settings().dir_cortes / a).unlink(missing_ok=True)


def apagar_video(v: db.Video) -> None:
    """Tira o vídeo e os cortes que ainda não foram publicados. Os publicados ficam no histórico."""
    restantes = [c for c in db.cortes(video_id=v.id, limite=1000) if not (c.status == db.PUBLICADO and not c.simulado)]
    for c in restantes:
        apagar_arquivos(c)
        db.apagar(c)
    if not db.cortes(video_id=v.id):
        shutil.rmtree(pasta(v.id), ignore_errors=True)
    elif arq := fonte(v):
        arq.unlink(missing_ok=True)
    db.apagar(v)


def limpar(dias: int = DIAS_LIMPEZA) -> int:
    """De hora em hora: tira da VPS o que não serve mais. Histórico, capa e link continuam."""
    limite, n = (db.agora() - timedelta(days=dias)).isoformat(), 0
    esperado = settings().youtube_privacidade
    no_tiktok = {t["corte_id"] for t in db.tiktok_lista("pendente")} if settings().tiktok_ligado else set()
    for c in db.cortes(db.PUBLICADO, limite=5000):
        # no ar, como você pediu: já pode sair. Travado em privado: fica os 3 dias, para você poder baixar e postar à mão
        no_ar = bool(c.privacidade) and (c.privacidade != "private" or esperado == "private")
        if c.arquivo and not c.simulado and ((no_ar and c.id not in no_tiktok) or c.publicado_em < limite):
            apagar_arquivos(c, capa=False)
            c.arquivo = ""
            db.salvar(c)
            n += 1
    for v in db.videos(limite=5000):
        if not v.arquivo or v.status != db.PRONTO or db.cortes(db.NA_FILA, db.CRIANDO, video_id=v.id):
            continue
        # todos os cortes já no ar ou apagados por você, ou passou do prazo
        resolvido = all(c.status == db.PUBLICADO and not c.arquivo for c in db.cortes(video_id=v.id))
        if resolvido or v.pronto_em < limite:
            if arq := fonte(v):
                arq.unlink(missing_ok=True)
            for voz in pasta(v.id).glob("voz_*"):
                voz.unlink(missing_ok=True)
            v.arquivo = ""
            db.salvar(v)
            n += 1
    for c in db.cortes(db.AGUARDANDO, limite=5000):  # o que o automático separou e ninguém quis em 1 semana
        v = db.video(c.video_id)
        if v and v.opcoes.get("auto") and c.criado_em < (db.agora() - timedelta(days=7)).isoformat():
            apagar_arquivos(c)
            db.apagar(c)
            n += 1
    for f in settings().dir_envios.glob("*.parcial"):  # envios abandonados no meio
        if time.time() - f.stat().st_mtime > 2 * 86400:
            f.unlink(missing_ok=True)
            n += 1
    log.info("Limpeza: %d arquivos/pastas liberados", n)
    return n
