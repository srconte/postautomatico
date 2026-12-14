"""Fila de posts em SQLite (simples e sem servidor extra)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Iterator

from .config import settings

# Status possíveis de um post
RASCUNHO = "rascunho"
AGUARDANDO = "aguardando_aprovacao"
APROVADO = "aprovado"
PUBLICADO = "publicado"
REJEITADO = "rejeitado"
ERRO = "erro"
PUBLICANDO = "publicando"  # reservado por quem está enviando (evita postar 2 vezes)

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plataforma TEXT NOT NULL,          -- instagram | youtube | tiktok
    formato TEXT NOT NULL,             -- feed | carrossel | story | reel | short
    pilar TEXT NOT NULL,
    titulo TEXT DEFAULT '',
    legenda TEXT DEFAULT '',
    midias TEXT DEFAULT '[]',          -- JSON: caminhos relativos a data/midia
    conteudo TEXT DEFAULT '{}',        -- JSON: texto estruturado gerado pelo Redator
    agendado_para TEXT NOT NULL,       -- ISO 8601 com fuso
    status TEXT NOT NULL DEFAULT 'rascunho',
    revisao TEXT DEFAULT '',
    id_externo TEXT DEFAULT '',
    link TEXT DEFAULT '',
    erro TEXT DEFAULT '',
    tentativas INTEGER DEFAULT 0,
    criado_em TEXT NOT NULL,
    publicado_em TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_posts_status ON posts(status, agendado_para);

CREATE TABLE IF NOT EXISTS tendencias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    plataforma TEXT DEFAULT '',
    autor TEXT DEFAULT '',
    por_que_viralizou TEXT DEFAULT '',
    ideia_e10 TEXT DEFAULT '',
    usada INTEGER DEFAULT 0,
    encontrada_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS uso_ia (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quando TEXT NOT NULL,
    provedor TEXT NOT NULL,            -- gemini | claude | openai | voz
    modelo TEXT DEFAULT '',
    tarefa TEXT DEFAULT '',
    entrada INTEGER DEFAULT 0,
    saida INTEGER DEFAULT 0,
    cache_leitura INTEGER DEFAULT 0,
    cache_escrita INTEGER DEFAULT 0,
    buscas INTEGER DEFAULT 0,
    custo_usd REAL DEFAULT 0,
    ok INTEGER DEFAULT 1,
    erro TEXT DEFAULT '',
    reserva INTEGER DEFAULT 0          -- 1 = o Claude cobriu uma falha do Gemini
);
CREATE INDEX IF NOT EXISTS idx_uso_quando ON uso_ia(quando);
"""


@dataclass
class Post:
    plataforma: str
    formato: str
    pilar: str
    agendado_para: str
    titulo: str = ""
    legenda: str = ""
    midias: list[str] = field(default_factory=list)
    conteudo: dict = field(default_factory=dict)
    status: str = RASCUNHO
    revisao: str = ""
    id_externo: str = ""
    link: str = ""
    erro: str = ""
    tentativas: int = 0
    criado_em: str = ""
    publicado_em: str = ""
    id: int | None = None

    @classmethod
    def de_linha(cls, r: sqlite3.Row) -> "Post":
        d = dict(r)
        d["midias"] = json.loads(d["midias"] or "[]")
        d["conteudo"] = json.loads(d["conteudo"] or "{}")
        return cls(**d)


@contextmanager
def conexao() -> Iterator[sqlite3.Connection]:
    con = sqlite3.connect(settings().db_path)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(SCHEMA)
        colunas = {r[1] for r in con.execute("PRAGMA table_info(tendencias)")}
        for col, tipo in (("formato_viral", "TEXT DEFAULT ''"), ("engajamento", "TEXT DEFAULT ''"),
                          ("views", "INTEGER DEFAULT 0")):
            if col not in colunas:  # bancos antigos
                con.execute(f"ALTER TABLE tendencias ADD COLUMN {col} {tipo}")
        yield con
        con.commit()
    finally:
        con.close()


def salvar(p: Post) -> Post:
    d = asdict(p)
    d["midias"] = json.dumps(p.midias, ensure_ascii=False)
    d["conteudo"] = json.dumps(p.conteudo, ensure_ascii=False)
    if not d["criado_em"]:
        d["criado_em"] = p.criado_em = datetime.now(settings().fuso).isoformat()
    with conexao() as con:
        if p.id is None:
            d.pop("id")
            cols = ",".join(d)
            cur = con.execute(f"INSERT INTO posts ({cols}) VALUES ({','.join('?' * len(d))})", list(d.values()))
            p.id = cur.lastrowid
        else:
            pid = d.pop("id")
            sets = ",".join(f"{k}=?" for k in d)
            con.execute(f"UPDATE posts SET {sets} WHERE id=?", [*d.values(), pid])
    return p


def buscar(pid: int) -> Post | None:
    with conexao() as con:
        r = con.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
    return Post.de_linha(r) if r else None


def listar(status: str | None = None, limite: int = 200) -> list[Post]:
    with conexao() as con:
        if status:
            rs = con.execute("SELECT * FROM posts WHERE status=? ORDER BY agendado_para DESC LIMIT ?", (status, limite))
        else:
            rs = con.execute("SELECT * FROM posts ORDER BY agendado_para DESC LIMIT ?", (limite,))
        return [Post.de_linha(r) for r in rs.fetchall()]


def prontos_para_publicar(agora_iso: str) -> list[Post]:
    with conexao() as con:
        rs = con.execute(
            "SELECT * FROM posts WHERE status=? AND agendado_para<=? AND tentativas<3 ORDER BY agendado_para",
            (APROVADO, agora_iso),
        )
        return [Post.de_linha(r) for r in rs.fetchall()]


def buscar_no_dia(plataforma: str, formato: str, agendado_para: str) -> Post | None:
    with conexao() as con:
        r = con.execute(
            "SELECT * FROM posts WHERE plataforma=? AND formato=? AND agendado_para=? AND status!=? ORDER BY id DESC",
            (plataforma, formato, agendado_para, REJEITADO),
        ).fetchone()
    return Post.de_linha(r) if r else None


def existe_no_dia(plataforma: str, formato: str, agendado_para: str) -> bool:
    with conexao() as con:
        r = con.execute(
            "SELECT 1 FROM posts WHERE plataforma=? AND formato=? AND agendado_para=? AND status!=?",
            (plataforma, formato, agendado_para, REJEITADO),
        ).fetchone()
    return r is not None


def historico_titulos(limite: int = 60) -> list[str]:
    """Títulos recentes, para os agentes não repetirem assunto."""
    with conexao() as con:
        rs = con.execute("SELECT titulo FROM posts WHERE titulo!='' ORDER BY id DESC LIMIT ?", (limite,))
        return [r[0] for r in rs.fetchall()]


# ---------- tendências ----------
def salvar_tendencia(t: dict) -> bool:
    with conexao() as con:
        try:
            con.execute(
                "INSERT INTO tendencias (titulo,url,plataforma,autor,por_que_viralizou,ideia_e10,formato_viral,"
                "engajamento,views,encontrada_em) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (t["titulo"], t["url"], t.get("plataforma", ""), t.get("autor", ""), t.get("por_que_viralizou", ""),
                 t.get("ideia_e10", ""), t.get("formato_viral", ""), t.get("engajamento", ""), int(t.get("views") or 0),
                 datetime.now(settings().fuso).isoformat()),
            )
            return True
        except sqlite3.IntegrityError:
            return False


def proxima_tendencia() -> dict | None:
    with conexao() as con:
        r = con.execute("SELECT * FROM tendencias WHERE usada=0 ORDER BY id DESC LIMIT 1").fetchone()
        if r:
            con.execute("UPDATE tendencias SET usada=1 WHERE id=?", (r["id"],))
        return dict(r) if r else None


def tendencias_recentes(dias: int = 14, limite: int = 10) -> list[dict]:
    """Radar: o que viralizou nos últimos dias (referência para todos os posts)."""
    from datetime import timedelta
    corte = (datetime.now(settings().fuso) - timedelta(days=dias)).isoformat()
    with conexao() as con:
        return [dict(r) for r in con.execute(
            "SELECT * FROM tendencias WHERE encontrada_em >= ? ORDER BY views DESC, usada ASC, id DESC LIMIT ?", (corte, limite))]


def marcar_tendencia_usada(tid: int) -> None:
    with conexao() as con:
        con.execute("UPDATE tendencias SET usada=1 WHERE id=?", (tid,))


def listar_tendencias(limite: int = 50) -> list[dict]:
    with conexao() as con:
        return [dict(r) for r in con.execute("SELECT * FROM tendencias ORDER BY id DESC LIMIT ?", (limite,))]


def apagar(pid: int) -> None:
    with conexao() as con:
        con.execute("DELETE FROM posts WHERE id=?", (pid,))


def reservar_para_publicar(pid: int) -> bool:
    """Marca o post como 'publicando' só se ele estiver aprovado. Quem conseguir, publica; os outros desistem."""
    with conexao() as con:
        cur = con.execute("UPDATE posts SET status=? WHERE id=? AND status=?", (PUBLICANDO, pid, APROVADO))
        return cur.rowcount == 1


def destravar_publicando() -> int:
    """Depois de reiniciar: um envio que ficou pela metade vira erro (pode ter saído; confira antes de repetir)."""
    with conexao() as con:
        cur = con.execute("UPDATE posts SET status=?, erro=? WHERE status=?",
                          (ERRO, "O envio foi interrompido (o sistema reiniciou). Confira na rede se o post saiu "
                                 "antes de clicar em 'Tentar publicar de novo'.", PUBLICANDO))
        return cur.rowcount


def aprovar(pid: int) -> bool:
    """Aprova sem atropelar um envio em andamento ou um post já publicado de verdade."""
    with conexao() as con:
        cur = con.execute(
            "UPDATE posts SET status=?, tentativas=0, erro='' WHERE id=? AND status!=? "
            "AND NOT (status=? AND id_externo NOT LIKE 'teste-%')", (APROVADO, pid, PUBLICANDO, PUBLICADO))
        return cur.rowcount == 1


def sincronizar_copias() -> int:
    """Cópias (YouTube/TikTok) esperando aprovação de um Reel que você já aprovou/publicou: aprova também."""
    n = 0
    for c in listar(AGUARDANDO, limite=2000):
        origem = buscar(c.conteudo.get("copia_do_post") or 0)
        if origem and origem.status in (APROVADO, PUBLICANDO, PUBLICADO):
            n += aprovar(c.id)
    return n
