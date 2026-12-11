"""Painel web: aprovar/editar posts, ver tendências e servir as mídias.

/midia/... é público (a API do Instagram precisa baixar as imagens/vídeos).
Todo o resto pede usuário e senha (PAINEL_USUARIO / PAINEL_SENHA).
"""
from __future__ import annotations

import html
import logging
import os
import secrets
import threading
from contextlib import asynccontextmanager
from datetime import date

from fastapi import Depends, FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles

from . import agendador, db
from .agents import cacador, publicador
from .config import settings
from .orquestrador import amanha, gerar_dia

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
seguranca = HTTPBasic()


def autenticar(cred: HTTPBasicCredentials = Depends(seguranca)) -> str:
    s = settings()
    if not s.painel_senha:
        raise HTTPException(500, "Defina PAINEL_SENHA no .env")
    ok = secrets.compare_digest(cred.username, s.painel_usuario) and secrets.compare_digest(cred.password, s.painel_senha)
    if not ok:
        raise HTTPException(401, "Não autorizado", headers={"WWW-Authenticate": "Basic"})
    return cred.username


@asynccontextmanager
async def ciclo(app: FastAPI):
    # SEM_AGENDADOR=1 sobe só o painel (útil em testes)
    sched = None if os.getenv("SEM_AGENDADOR") else agendador.iniciar()
    yield
    if sched:
        sched.shutdown(wait=False)


app = FastAPI(title="E10 Post Automático", lifespan=ciclo)
app.mount("/midia", StaticFiles(directory=settings().dir_midia), name="midia")

CSS = """
body{font-family:system-ui,sans-serif;margin:0;background:#f3f5f9;color:#1b2430}
header{background:#0B2D5B;color:#fff;padding:14px 24px;display:flex;gap:20px;align-items:center}
header a{color:#fff;text-decoration:none;font-weight:600}
main{padding:20px 24px;max-width:1300px;margin:auto}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:16px}
.card{background:#fff;border-radius:10px;padding:14px;box-shadow:0 1px 3px #0002}
.card img,.card video{width:100%;border-radius:6px;background:#000}
.thumbs{display:flex;gap:4px;overflow-x:auto}.thumbs img{width:70px}
.tag{display:inline-block;padding:2px 8px;border-radius:20px;font-size:12px;background:#e3e9f3;margin-right:4px}
.st-aguardando_aprovacao{background:#fff3cd}.st-aprovado{background:#d1ecf1}.st-publicado{background:#d4edda}
.st-erro,.st-rejeitado{background:#f8d7da}
textarea{width:100%;min-height:110px;font:inherit;font-size:13px}
button{border:0;border-radius:6px;padding:7px 12px;cursor:pointer;font-weight:600;margin:3px 2px}
.ok{background:#198754;color:#fff}.no{background:#dc3545;color:#fff}.neutro{background:#0B2D5B;color:#fff}
.aviso{font-size:12px;color:#8a4b00;white-space:pre-wrap}.erro{font-size:12px;color:#b00020}
"""


def pagina(titulo: str, corpo: str) -> HTMLResponse:
    s = settings()
    modo = " · <b style='color:#FFC107'>MODO TESTE (não publica de verdade)</b>" if s.modo_teste else ""
    return HTMLResponse(f"""<!doctype html><html lang=pt-br><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>{titulo}</title><style>{CSS}</style>
<header><b>E10 Post Automático</b><a href="/">Fila</a><a href="/?status=publicado">Publicados</a>
<a href="/tendencias">Tendências</a><span style="font-size:13px">{modo}</span></header><main>{corpo}</main></html>""")


def _card(p: db.Post) -> str:
    e = html.escape
    midias = [f"/midia/{m}" for m in p.midias]
    video = next((m for m in midias if m.endswith(".mp4")), None)
    imgs = [m for m in midias if m.endswith(".jpg")]
    if video:
        preview = f"<video src='{video}' controls preload=metadata></video>"
    elif imgs:
        preview = f"<img src='{imgs[0]}'>" + (
            "<div class=thumbs>" + "".join(f"<a href='{i}' target=_blank><img src='{i}'></a>" for i in imgs[1:]) + "</div>"
            if len(imgs) > 1 else "")
    else:
        preview = ""
    acoes = ""
    if p.status in (db.AGUARDANDO, db.ERRO, db.REJEITADO, db.APROVADO):
        acoes = f"""<form method=post action="/post/{p.id}">
<textarea name=legenda>{e(p.legenda)}</textarea>
<button class=ok name=acao value=aprovar>Aprovar</button>
<button class=neutro name=acao value=agora>Publicar agora</button>
<button class=no name=acao value=rejeitar>Rejeitar</button></form>"""
    link = f"<a href='{e(p.link)}' target=_blank>ver no Instagram</a>" if p.link else ""
    return f"""<div class=card><div><span class="tag st-{p.status}">{p.status.replace('_', ' ')}</span>
<span class=tag>{p.plataforma} · {p.formato}</span><span class=tag>{p.agendado_para[:16].replace('T', ' ')}</span></div>
<h4 style="margin:8px 0">#{p.id} {e(p.titulo)}</h4>{preview}
<div class=aviso>{e(p.revisao)}</div><div class=erro>{e(p.erro)}</div>{link}{acoes}</div>"""


@app.get("/", response_class=HTMLResponse)
def fila(status: str | None = None, _=Depends(autenticar)):
    posts = db.listar(status)
    if status is None:
        posts = [p for p in posts if p.status != db.PUBLICADO]
    botoes = f"""<form method=post action="/gerar" style="display:inline">
<button class=neutro name=dia value="{date.today().isoformat()}">Gerar conteúdo de hoje</button>
<button class=neutro name=dia value="{amanha().isoformat()}">Gerar conteúdo de amanhã</button></form>
<form method=post action="/aprovar-todos" style="display:inline"><button class=ok>Aprovar todos pendentes</button></form>"""
    return pagina("Fila", f"<h2>Posts</h2>{botoes}<p></p><div class=grid>{''.join(_card(p) for p in posts) or 'Nada por aqui.'}</div>")


@app.post("/post/{pid}")
def acao_post(pid: int, acao: str = Form(...), legenda: str = Form(""), _=Depends(autenticar)):
    p = db.buscar(pid)
    if not p:
        raise HTTPException(404)
    p.legenda = legenda
    if acao == "rejeitar":
        p.status = db.REJEITADO
        db.salvar(p)
    else:
        p.status, p.tentativas, p.erro = db.APROVADO, 0, ""
        db.salvar(p)
        if acao == "agora":
            publicador.publicar_post(p)
    return RedirectResponse("/", status_code=303)


@app.post("/aprovar-todos")
def aprovar_todos(_=Depends(autenticar)):
    for p in db.listar(db.AGUARDANDO):
        if not p.revisao.startswith("REPROVADO") and p.pilar != "repost_autorizado":
            p.status = db.APROVADO
            db.salvar(p)
    return RedirectResponse("/", status_code=303)


@app.post("/gerar")
def gerar(dia: str = Form(...), _=Depends(autenticar)):
    threading.Thread(target=gerar_dia, args=(date.fromisoformat(dia),), daemon=True).start()
    return pagina("Gerando", "<p>Os agentes estão produzindo o conteúdo (leva alguns minutos). "
                             "<a href='/'>Voltar para a fila</a> e atualize a página.</p>")


@app.get("/tendencias", response_class=HTMLResponse)
def tendencias(_=Depends(autenticar)):
    e = html.escape
    linhas = "".join(
        f"<div class=card><span class=tag>{e(t['plataforma'])}</span>{'<span class=tag>usada</span>' if t['usada'] else ''}"
        f"<h4><a href='{e(t['url'])}' target=_blank>{e(t['titulo'])}</a></h4><p><b>Por que viralizou:</b> {e(t['por_que_viralizou'])}</p>"
        f"<p><b>Ideia E10:</b> {e(t['ideia_e10'])}</p></div>" for t in db.listar_tendencias())
    return pagina("Tendências", f"""<h2>Tendências de telecom</h2><form method=post action="/tendencias">
<button class=neutro>Caçar tendências agora</button></form><p></p><div class=grid>{linhas or 'Nenhuma ainda.'}</div>""")


@app.post("/tendencias")
def cacar_agora(_=Depends(autenticar)):
    threading.Thread(target=cacador.cacar, daemon=True).start()
    return pagina("Caçando", "<p>Pesquisando na web... <a href='/tendencias'>voltar</a> em 1-2 minutos.</p>")
