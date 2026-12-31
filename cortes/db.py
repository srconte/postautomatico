"""Banco SQLite: vídeos enviados, cortes e uso das IAs. A fila de trabalho também mora aqui (sobrevive a reinício)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Iterator

from .config import settings

# Status do vídeo grande
NA_FILA, ANALISANDO, CORTANDO, PRONTO, ERRO = "na_fila", "analisando", "cortando", "pronto", "erro"
NO_PC = "no_pc"   # esperando o ajudante, no computador do dono, baixar
# Status do corte (NA_FILA e ERRO também valem)
CRIANDO, AGUARDANDO, APROVADO, PUBLICANDO, PUBLICADO = "criando", "aguardando", "aprovado", "publicando", "publicado"

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL, arquivo TEXT DEFAULT '', tamanho INTEGER DEFAULT 0, duracao REAL DEFAULT 0,
    largura INTEGER DEFAULT 0, altura INTEGER DEFAULT 0, tem_audio INTEGER DEFAULT 1,
    jogo_nome TEXT DEFAULT '', jogo_link TEXT DEFAULT '', obs TEXT DEFAULT '', credito TEXT DEFAULT '',
    opcoes TEXT DEFAULT '{}', facecam TEXT DEFAULT '{}',
    status TEXT NOT NULL, aviso TEXT DEFAULT '', erro TEXT DEFAULT '', tentativas INTEGER DEFAULT 0,
    criado_em TEXT NOT NULL, pronto_em TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS cortes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL, inicio REAL NOT NULL, fim REAL NOT NULL, climax REAL DEFAULT 0,
    abrir_pelo_climax INTEGER DEFAULT 0, pular_parado INTEGER DEFAULT 1, legendas INTEGER DEFAULT 1,
    layout TEXT DEFAULT 'cheio', foco_x REAL DEFAULT 0.5, gancho TEXT DEFAULT '', textos TEXT DEFAULT '[]',
    titulo TEXT DEFAULT '', descricao TEXT DEFAULT '', hashtags TEXT DEFAULT '[]',
    jogo_nome TEXT DEFAULT '', jogo_link TEXT DEFAULT '', credito TEXT DEFAULT '',
    nota INTEGER DEFAULT 0, motivo TEXT DEFAULT '', duracao REAL DEFAULT 0, arquivo TEXT DEFAULT '', capa TEXT DEFAULT '',
    narracao TEXT DEFAULT '[]',
    status TEXT NOT NULL, status_depois TEXT DEFAULT '', agendado_para TEXT DEFAULT '', erro TEXT DEFAULT '',
    tentativas INTEGER DEFAULT 0, id_externo TEXT DEFAULT '', link TEXT DEFAULT '', privacidade TEXT DEFAULT '',
    views INTEGER DEFAULT 0, likes INTEGER DEFAULT 0, comentarios INTEGER DEFAULT 0,
    criado_em TEXT NOT NULL, publicado_em TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_cortes_status ON cortes(status, agendado_para);
CREATE INDEX IF NOT EXISTS idx_cortes_video ON cortes(video_id);
CREATE TABLE IF NOT EXISTS fontes (yt TEXT PRIMARY KEY, quando TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tiktok (
    corte_id INTEGER PRIMARY KEY, status TEXT NOT NULL, publish_id TEXT DEFAULT '', erro TEXT DEFAULT '',
    tentativas INTEGER DEFAULT 0, quando TEXT NOT NULL, proxima TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS uso_ia (
    id INTEGER PRIMARY KEY AUTOINCREMENT, quando TEXT NOT NULL, provedor TEXT NOT NULL, modelo TEXT DEFAULT '',
    tarefa TEXT DEFAULT '', entrada INTEGER DEFAULT 0, saida INTEGER DEFAULT 0, custo_usd REAL DEFAULT 0,
    ok INTEGER DEFAULT 1, erro TEXT DEFAULT ''
);
"""


@dataclass
class Video:
    nome: str
    arquivo: str = ""             # caminho dentro de data/cortes; '' = já apagado
    tamanho: int = 0
    duracao: float = 0
    largura: int = 0
    altura: int = 0
    tem_audio: int = 1
    jogo_nome: str = ""
    jogo_link: str = ""
    obs: str = ""
    credito: str = ""
    opcoes: dict = field(default_factory=dict)
    facecam: dict = field(default_factory=dict)   # {x, y, w, h} de 0 a 1; vazio = sem câmera
    status: str = NA_FILA
    aviso: str = ""
    erro: str = ""
    tentativas: int = 0
    criado_em: str = ""
    pronto_em: str = ""
    id: int | None = None


@dataclass
class Corte:
    video_id: int
    inicio: float
    fim: float
    climax: float = 0
    abrir_pelo_climax: int = 0
    pular_parado: int = 1
    legendas: int = 1
    layout: str = "cheio"
    foco_x: float = 0.5
    gancho: str = ""
    textos: list = field(default_factory=list)    # textos extras na tela: [{segundo, texto}] (segundo do vídeo grande)
    narracao: list = field(default_factory=list)  # falas do narrador: [{segundo, texto, pausa}] (segundo do vídeo grande)
    titulo: str = ""
    descricao: str = ""
    hashtags: list = field(default_factory=list)
    jogo_nome: str = ""
    jogo_link: str = ""
    credito: str = ""
    nota: int = 0
    motivo: str = ""
    duracao: float = 0
    arquivo: str = ""
    capa: str = ""
    status: str = NA_FILA
    status_depois: str = ""       # para onde volta quando terminar de refazer
    agendado_para: str = ""
    erro: str = ""
    tentativas: int = 0
    id_externo: str = ""
    link: str = ""
    privacidade: str = ""
    views: int = 0
    likes: int = 0
    comentarios: int = 0
    criado_em: str = ""
    publicado_em: str = ""
    id: int | None = None

    @property
    def simulado(self) -> bool:
        return self.id_externo.startswith("teste-")


_TABELA = {Video: "videos", Corte: "cortes"}
_JSON = {"opcoes", "facecam", "textos", "hashtags", "narracao"}


def agora() -> datetime:
    return datetime.now(settings().fuso).replace(microsecond=0)


@contextmanager
def conexao() -> Iterator[sqlite3.Connection]:
    con = sqlite3.connect(settings().db_path, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(SCHEMA)
        if "narracao" not in {r["name"] for r in con.execute("PRAGMA table_info(cortes)")}:   # banco de antes do narrador
            with suppress(sqlite3.OperationalError):   # outra tarefa pode ter criado a coluna neste instante
                con.execute("ALTER TABLE cortes ADD COLUMN narracao TEXT DEFAULT '[]'")
        yield con
        con.commit()
    finally:
        con.close()


def _de_linha(tipo, r):
    d = {k: (json.loads(v) if k in _JSON else v) for k, v in dict(r).items()}
    return tipo(**d)


def salvar(o):
    """Insere ou atualiza (um Video ou um Corte)."""
    o.criado_em = o.criado_em or agora().isoformat()
    d = {k: (json.dumps(v, ensure_ascii=False) if k in _JSON else v) for k, v in asdict(o).items()}
    pid, tabela = d.pop("id"), _TABELA[type(o)]
    with conexao() as con:
        if pid is None:
            o.id = con.execute(f"INSERT INTO {tabela} ({','.join(d)}) VALUES ({','.join('?' * len(d))})",
                               list(d.values())).lastrowid
        else:
            con.execute(f"UPDATE {tabela} SET {','.join(f'{k}=?' for k in d)} WHERE id=?", [*d.values(), pid])
    return o


def _buscar(tipo, onde: str, args: tuple = ()) -> list:
    with conexao() as con:
        return [_de_linha(tipo, r) for r in con.execute(f"SELECT * FROM {_TABELA[tipo]} {onde}", args)]


def video(vid: int) -> Video | None:
    return next(iter(_buscar(Video, "WHERE id=?", (vid,))), None)


def corte(cid: int) -> Corte | None:
    return next(iter(_buscar(Corte, "WHERE id=?", (cid,))), None)


def videos(limite: int = 100) -> list[Video]:
    return _buscar(Video, "ORDER BY id DESC LIMIT ?", (limite,))


def cortes(*status: str, video_id: int | None = None, limite: int = 500) -> list[Corte]:
    filtros, args = [], []
    if status:
        filtros.append(f"status IN ({','.join('?' * len(status))})")
        args += status
    if video_id is not None:
        filtros.append("video_id=?")
        args.append(video_id)
    onde = f"WHERE {' AND '.join(filtros)} " if filtros else ""
    return _buscar(Corte, onde + "ORDER BY nota DESC, id LIMIT ?", (*args, limite))


def apagar(o) -> None:
    with conexao() as con:
        con.execute(f"DELETE FROM {_TABELA[type(o)]} WHERE id=?", (o.id,))
        if isinstance(o, Corte):
            con.execute("DELETE FROM tiktok WHERE corte_id=?", (o.id,))


# ---------- fila de criação ----------
def proximo_corte() -> Corte | None:
    return next(iter(_buscar(Corte, "WHERE status=? ORDER BY status_depois='' , nota DESC, id LIMIT 1", (NA_FILA,))), None)


def esperando_pc() -> Video | None:
    """O próximo que o ajudante, no computador do dono, vai baixar."""
    return next(iter(_buscar(Video, "WHERE status=? ORDER BY id LIMIT 1", (NO_PC,))), None)


def proximo_video() -> Video | None:
    return next(iter(_buscar(Video, "WHERE status=? ORDER BY id LIMIT 1", (NA_FILA,))), None)


def na_espera() -> int:
    with conexao() as con:
        return con.execute("SELECT (SELECT COUNT(*) FROM videos WHERE status=?) + "
                           "(SELECT COUNT(*) FROM cortes WHERE status=?)", (NA_FILA, NA_FILA)).fetchone()[0]


def retomar() -> None:
    """Ao subir: o que estava no meio volta para a fila; um envio interrompido vira erro (pode ter saído)."""
    with conexao() as con:
        for tabela, no_meio in (("videos", ANALISANDO), ("cortes", CRIANDO)):
            con.execute(f"UPDATE {tabela} SET status=?, erro=? WHERE status=? AND tentativas>=2",
                        (ERRO, "O servidor reiniciou 3 vezes durante este trabalho. Clique em Tentar de novo.", no_meio))
            con.execute(f"UPDATE {tabela} SET status=?, tentativas=tentativas+1 WHERE status=?", (NA_FILA, no_meio))
        con.execute("UPDATE cortes SET status=?, erro=? WHERE status=?",
                    (ERRO, "O envio foi interrompido (o sistema reiniciou). Confira no canal se o Short saiu antes de "
                           "publicar de novo.", PUBLICANDO))


# ---------- publicação ----------
def reservar_para_publicar(cid: int) -> bool:
    """Marca como 'publicando' só se estiver aprovado: quem conseguir, publica (nunca sai duas vezes)."""
    with conexao() as con:
        return con.execute("UPDATE cortes SET status=? WHERE id=? AND status=?",
                           (PUBLICANDO, cid, APROVADO)).rowcount == 1


def vencidos(agora_iso: str) -> list[Corte]:
    return _buscar(Corte, "WHERE status=? AND agendado_para<=? AND tentativas<3 ORDER BY agendado_para, id",
                   (APROVADO, agora_iso))


def agenda() -> list[tuple[int, str, str]]:
    """O que já saiu ou vai sair: (corte, horário, pessoa que gravou)."""
    with conexao() as con:
        linhas = con.execute("SELECT c.id, c.agendado_para, v.opcoes FROM cortes c LEFT JOIN videos v ON v.id=c.video_id "
                             "WHERE c.status IN (?,?,?) OR c.status_depois=?", (APROVADO, PUBLICANDO, PUBLICADO, APROVADO)).fetchall()
    return [(r[0], r[1], pessoa(json.loads(r[2] or "{}"))) for r in linhas]


def pessoa(opcoes: dict) -> str:
    """Canal de quem gravou. Vazio = vídeo enviado por você, que não entra no limite de variedade."""
    return opcoes.get("canal") or opcoes.get("yt") or ""


# ---------- TikTok (tabela à parte: o envio dele não mexe no do YouTube) ----------
def tiktok_pedir(cid: int, de_novo: bool = False) -> None:
    """Põe o corte na fila do TikTok, uma vez só."""
    with conexao() as con:
        if de_novo:   # mantém o publish_id: antes de reenviar, confere se a tentativa anterior chegou
            con.execute("UPDATE tiktok SET status='pendente', erro='', tentativas=0, proxima='' WHERE corte_id=? AND status='erro'", (cid,))
        con.execute("INSERT OR IGNORE INTO tiktok (corte_id, status, quando) VALUES (?, 'pendente', ?)", (cid, agora().isoformat()))


def tiktok_mudar(cid: int, **campos) -> None:
    with conexao() as con:
        con.execute(f"UPDATE tiktok SET {','.join(f'{k}=?' for k in campos)} WHERE corte_id=?", [*campos.values(), cid])


def tiktok_lista(*status: str) -> list[dict]:
    with conexao() as con:
        return [dict(r) for r in con.execute(f"SELECT * FROM tiktok WHERE status IN ({','.join('?' * len(status))}) "
                                             "ORDER BY quando, corte_id", status)]


def tiktok_acordar() -> None:
    with conexao() as con:
        con.execute("UPDATE tiktok SET proxima='' WHERE status='pendente'")


def marcar_fonte(yt: str) -> None:
    """Lembra quais vídeos do YouTube já foram usados (mesmo depois de apagados)."""
    with conexao() as con:
        con.execute("INSERT OR IGNORE INTO fontes (yt, quando) VALUES (?,?)", (yt, agora().isoformat()))


def fonte_usada(yt: str) -> bool:
    with conexao() as con:
        return con.execute("SELECT 1 FROM fontes WHERE yt=?", (yt,)).fetchone() is not None


def fontes_desde(iso: str) -> int:
    with conexao() as con:
        return con.execute("SELECT COUNT(*) FROM fontes WHERE quando>=?", (iso,)).fetchone()[0]


def jogos() -> list[dict]:
    """Jogos já usados (para preencher o formulário com um clique)."""
    with conexao() as con:
        return [dict(r) for r in con.execute("SELECT jogo_nome AS nome, jogo_link AS link, MAX(id) AS u FROM videos "
                                             "WHERE jogo_link!='' GROUP BY jogo_link ORDER BY u DESC LIMIT 20")]
