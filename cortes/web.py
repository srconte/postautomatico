"""Painel web. Tudo pede usuário e senha (PAINEL_USUARIO / PAINEL_SENHA do .env).

As prévias (vídeo e capa) usam links assinados em /m/...: o Safari não manda a senha quando toca um vídeo.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
import shutil
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Form, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import agendador, ajudante, busca, config, db, desempenho, editor, midia, narrador, oficina, progresso, publicador, radar, roblox, seletor, tiktok, uso, \
    youtube
from .config import DIR_DADOS, FOLGA_DISCO, settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("apscheduler").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger(__name__)
AQUI = Path(__file__).parent
FORMATOS = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".ts", ".flv")
seguranca = HTTPBasic()


def autenticar(cred: HTTPBasicCredentials = Depends(seguranca)) -> str:
    s = settings()
    if not s.painel_senha:
        raise HTTPException(500, "Defina PAINEL_SENHA no arquivo .env")
    ok = secrets.compare_digest(cred.username.encode(), s.painel_usuario.encode()) and \
        secrets.compare_digest(cred.password.encode(), s.painel_senha.encode())
    if not ok:
        raise HTTPException(401, "Usuário ou senha incorretos", headers={"WWW-Authenticate": "Basic"})
    return cred.username


@asynccontextmanager
async def ciclo(app: FastAPI):
    sched = None
    if not os.getenv("SEM_AGENDADOR"):
        oficina.iniciar()
        sched = agendador.iniciar()
    yield
    if sched:
        sched.shutdown(wait=False)
        oficina.parar()


app = FastAPI(title="Cortes Roblox", lifespan=ciclo, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=AQUI / "static"), name="static")
tpl = Jinja2Templates(directory=AQUI / "templates")


@app.middleware("http")
async def so_do_painel(request: Request, seguir):
    """Outro site não pode mandar comandos usando a sua senha salva no navegador."""
    if request.method not in ("GET", "HEAD") and request.headers.get("sec-fetch-site") == "cross-site":
        return PlainTextResponse("Pedido de outro site bloqueado", status_code=403)
    return await seguir(request)


# ---------- prévias com link assinado ----------
def _segredo() -> bytes:
    arq = config.DIR_CONFIG / "segredo_previas"
    if not arq.exists():
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_text(secrets.token_hex(32))
        arq.chmod(0o600)
    return arq.read_bytes()


def _assinar(rel: str) -> str:
    return hmac.new(_segredo(), rel.encode(), hashlib.sha256).hexdigest()[:32]


def previa(rel: str) -> str:
    """Endereço de um arquivo de data/cortes para mostrar no painel (muda quando o arquivo muda)."""
    arq = settings().dir_cortes / rel
    return f"/m/{_assinar(rel)}/{quote(rel)}?v={int(arq.stat().st_mtime) if arq.exists() else 0}"


@app.get("/m/{assinatura}/{rel:path}")
def arquivo(assinatura: str, rel: str):
    raiz = settings().dir_cortes.resolve()
    arq = (raiz / rel).resolve()
    if not hmac.compare_digest(assinatura.encode(), _assinar(rel).encode()) or not arq.is_relative_to(raiz) or not arq.is_file():
        raise HTTPException(404, "Não encontrado")
    return FileResponse(arq)


# ---------- modelos de página ----------
def _data(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%d/%m às %H:%M") if iso else ""


def _mmss(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


tpl.env.filters.update(data=_data, mmss=_mmss, milhar=lambda n: f"{int(n):,}".replace(",", "."),
                       gb=lambda n: f"{n / 1024 ** 3:.1f} GB" if n >= 1024 ** 3 else f"{n / 1024 ** 2:.0f} MB")
tpl.env.globals.update(previa=previa, LAYOUTS=editor.LAYOUTS, versao_css=int((AQUI / "static" / "painel.css").stat().st_mtime))


def render(request: Request, nome: str, menu: str, titulo: str, **ctx) -> HTMLResponse:
    s = settings()
    return tpl.TemplateResponse(request, nome, {"s": s, "menu": menu, "titulo": titulo, "falta": s.falta_para_publicar(),
                                                "msg": request.query_params.get("msg", ""), **ctx})


def voltar(url: str, msg: str = "") -> RedirectResponse:
    return RedirectResponse(f"{url}{'&' if '?' in url else '?'}msg={quote(msg)}" if msg else url, status_code=303)


def _achar(x):
    if x is None:
        raise HTTPException(404, "Não encontrado")
    return x


@app.get("/progresso")
def ver_progresso(_=Depends(autenticar)):
    return JSONResponse({**progresso.ler(), "fila": db.na_espera(), "pc": ajudante.andamento()})


# ======================================================================
# Início
# ======================================================================
@app.get("/", response_class=HTMLResponse)
def inicio(request: Request, _=Depends(autenticar)):
    s = settings()
    todos = db.cortes(limite=5000)
    conta = {k: sum(c.status == k for c in todos) for k in (db.AGUARDANDO, db.APROVADO, db.PUBLICADO, db.ERRO)}
    passos = [
        (s.tem_ia, "Conectar o Claude ou o Gemini (escolhe os cortes e escreve os textos)", "/ajustes"),
        (bool(s.openai_api_key or s.gemini_api_key), "Conectar a OpenAI ou o Gemini (transcreve a fala para a legenda)", "/ajustes"),
        (bool(s.youtube_refresh_token) and s.canal_confirmado, "Conectar e confirmar o canal do Roblox", "/canal"),
        (s.publico in ("geral", "criancas"), "Responder se os vídeos são feitos para crianças", "/canal"),
        (not s.modo_teste, "Desligar o modo teste quando quiser publicar de verdade", "/ajustes"),
    ]
    return render(request, "inicio.html", "inicio", "Início", no_tiktok=len(db.tiktok_lista(tiktok.NA_CAIXA)) if s.tiktok_ligado else 0, conta=conta, passos=passos, videos=db.videos(6),
                  proximos=sorted((c for c in todos if c.status == db.APROVADO), key=lambda c: c.agendado_para)[:8],
                  views=sum(c.views for c in todos), presos=desempenho.presos_no_privado(),
                  piloto=busca.situacao(), falta_piloto=busca.falta_para_ligar())


# ======================================================================
# Enviar vídeo grande (em pedaços: aguenta arquivo de vários GB e continua se a internet cair)
# ======================================================================
def _parcial(chave: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{8,64}", chave or ""):
        raise HTTPException(400, "Envio inválido")
    return settings().dir_envios / f"{chave}.parcial"


@app.get("/enviar", response_class=HTMLResponse)
def pagina_enviar(request: Request, _=Depends(autenticar)):
    livre = shutil.disk_usage(DIR_DADOS).free
    return render(request, "enviar.html", "enviar", "Enviar vídeo", jogos=db.jogos(), videos=db.videos(30),
                  livre=max(0, livre - FOLGA_DISCO), formatos=",".join(FORMATOS))


@app.post("/envio/inicio")
def envio_inicio(nome: str = Form(...), tamanho: int = Form(...), chave: str = Form(...), _=Depends(autenticar)):
    arq = _parcial(chave)
    if Path(nome).suffix.lower() not in FORMATOS:
        return JSONResponse({"erro": "Formato não aceito. Envie MP4, MOV ou MKV."})
    ja = arq.stat().st_size if arq.exists() else 0
    if ja > tamanho:
        arq.unlink()
        ja = 0
    if shutil.disk_usage(DIR_DADOS).free - (tamanho - ja) < FOLGA_DISCO:
        return JSONResponse({"erro": "Não cabe na VPS agora. Apague vídeos antigos na lista abaixo ou envie um arquivo menor."})
    arq.touch()
    return JSONResponse({"pos": ja})


@app.put("/envio/{chave}")
async def envio_pedaco(chave: str, pos: int, request: Request, _=Depends(autenticar)):
    arq = _parcial(chave)
    if not arq.exists():
        raise HTTPException(404, "Envio não iniciado")
    return await _anexar(arq, pos, request)


async def _anexar(arq: Path, pos: int, request: Request) -> JSONResponse:
    """Um pedaço do arquivo, na posição certa. Repetido ou fora de ordem não estraga nada."""
    if arq.stat().st_size != pos:  # o navegador e o servidor discordam: o servidor diz de onde continuar
        return JSONResponse({"pos": arq.stat().st_size}, status_code=409)
    try:
        with open(arq, "ab") as f:
            async for bloco in request.stream():
                await run_in_threadpool(f.write, bloco)
    except Exception:
        with open(arq, "ab") as f:  # pedaço pela metade: volta para o ponto anterior
            f.truncate(pos)
        raise
    return JSONResponse({"pos": arq.stat().st_size})


@app.post("/envio/{chave}/fim")
def envio_fim(chave: str, nome: str = Form(...), tamanho: int = Form(...), jogo_link: str = Form(""), jogo_nome: str = Form(""),
              obs: str = Form(""), credito: str = Form(""), quantidade: str = Form("0"), tamanho_corte: str = Form("medio"),
              layout: str = Form("auto"), legendas: str = Form(""), pular_parado: str = Form(""), narrar: str = Form(""),
              _=Depends(autenticar)):
    arq = _parcial(chave)
    if not arq.exists() or arq.stat().st_size != tamanho:
        return JSONResponse({"erro": "O envio não terminou. Clique em Enviar de novo: ele continua de onde parou."})
    try:
        link = roblox.limpar_link(jogo_link)
    except ValueError as e:
        return JSONResponse({"erro": str(e)})
    try:
        dados = midia.info(arq)
    except midia.ErroVideo as e:
        arq.unlink()
        return JSONResponse({"erro": f"Não consegui ler o vídeo: {e}."})
    v = db.salvar(db.Video(
        nome=Path(nome).name[:120], tamanho=tamanho, jogo_link=link, jogo_nome=jogo_nome.strip()[:60] or roblox.nome_do_jogo(link),
        obs=obs.strip()[:2000], credito=credito.strip()[:200], status=db.ANALISANDO,
        opcoes={"quantidade": int(quantidade) if quantidade.isdigit() else 0, "layout": layout, "legendas": legendas == "1",
                "tamanho": tamanho_corte if tamanho_corte in seletor.DURACOES else "medio", "pular_parado": pular_parado == "1",
                "narrador": narrar == "1"},
        **dados))
    destino = oficina.pasta(v.id) / f"original{Path(nome).suffix.lower()}"
    arq.replace(destino)
    v.arquivo, v.status = oficina.rel(destino), db.NA_FILA  # só entra na fila com o arquivo no lugar
    db.salvar(v)
    oficina.chamar()
    return JSONResponse({"ir": f"/video/{v.id}?msg=" + quote("✅ Recebido! Pode fechar a página: os cortes vão aparecendo aqui.")})


@app.get("/jogo")
def descobrir_jogo(link: str = "", _=Depends(autenticar)):
    try:
        limpo = roblox.limpar_link(link)
    except ValueError as e:
        return JSONResponse({"erro": str(e)})
    return JSONResponse({"link": limpo, "nome": roblox.nome_do_jogo(limpo)})


# ======================================================================
# Buscar vídeos no YouTube
# ======================================================================
@app.get("/buscar", response_class=HTMLResponse)
def pagina_buscar(request: Request, _=Depends(autenticar)):
    r = busca.dados()
    for x in r["videos"]:
        x["usado"] = db.fonte_usada(x["id"])
    return render(request, "buscar.html", "buscar", "Buscar vídeos", r=r, canais=busca.canais(), piloto=busca.situacao(), falta_piloto=busca.falta_para_ligar(),
                  ajudante={"visto": ajudante.visto(), "ligado": ajudante.ligado(), "velho": ajudante.desatualizado(), "chave": ajudante.chave()},
                  painel=f"{request.headers.get('x-forwarded-proto', request.url.scheme)}://{request.url.netloc}", windows="Windows" in request.headers.get("user-agent", ""))


def _procurar_agora() -> None:
    if not radar.dados()["jogos"]:
        radar.atualizar()
    if busca.automatico():
        oficina.chamar()


def _ligar_automatico(modo: str, palavras: str, tarefas: BackgroundTasks) -> RedirectResponse:
    """desligado | aprovo (acha e corta, você aprova) | tudo (piloto automático)"""
    if modo not in ("desligado", "aprovo", "tudo"):
        raise HTTPException(400, "Modo desconhecido")
    novos = {"busca_palavras": palavras, "busca_automatica": modo != "desligado", "aprovar_cortes": modo != "tudo"}
    if modo != "desligado":
        novos["baixar_youtube"] = True
    if modo == "tudo":
        novos["modo_teste"] = False
    config.salvar_ajustes(novos)
    if modo == "desligado":
        return voltar("/buscar", "Automático desligado. O que já estava agendado continua agendado.")
    if falta := busca.falta_para_ligar():
        return voltar("/buscar", f"⚠️ Ligado, mas ainda não começa: {falta}.")
    tarefas.add_task(_procurar_agora)
    r = voltar("/buscar", "✅ Ligado! Já estou procurando o primeiro vídeo.")
    r.background = tarefas
    return r


@app.post("/buscar")
def acao_buscar(tarefas: BackgroundTasks, acao: str = Form(...), palavras: str = Form(""), dias: int = Form(30), video: str = Form(""),
                canal: str = Form(""), modo: str = Form(""), _=Depends(autenticar)):
    try:
        if acao == "ligar":
            config.salvar_ajustes({"baixar_youtube": True})
            return voltar("/buscar", "✅ Download ligado.")
        if acao == "desligar":
            config.salvar_ajustes({"baixar_youtube": False, "busca_automatica": False})
            return voltar("/buscar", "Download do YouTube desligado.")
        if acao == "esquecer_ajudante":
            ajudante.esquecer()
            return voltar("/buscar", "Ajudante desconectado. Para usar de novo, copie o comando novo.")
        if acao == "automatico":
            return _ligar_automatico(modo, palavras.strip()[:80], tarefas)
        if acao == "procurar":
            r = busca.procurar(palavras, min(3650, max(1, dias)))
            return voltar("/buscar", f"✅ {len(r['videos'])} vídeo(s) que podem ser usados." if r["videos"]
                          else "⚠️ Nada liberado com essas palavras. Tente outras, um período maior ou cadastre canais que te autorizaram.")
        if acao == "baixar":
            v = busca.pedir(video)
            oficina.chamar()
            return voltar(f"/video/{v.id}", "✅ Na fila: vou baixar e cortar. Pode fechar a página.")
        if acao == "autorizar":
            return voltar("/buscar", f"✅ Canal cadastrado: {busca.autorizar(canal)}")
        if acao == "desautorizar":
            busca.desautorizar(canal)
            return voltar("/buscar", "Canal removido.")
    except (ValueError, youtube.ErroYouTube) as e:
        return voltar("/buscar", f"❌ {str(e)[:400]}")
    raise HTTPException(400, "Ação desconhecida")


# ---------- ajudante no computador do dono (chave própria, que não abre o painel) ----------
def so_ajudante(x_ajudante: str = Header("")) -> None:
    if not ajudante.confere(x_ajudante):
        raise HTTPException(401, "Chave do ajudante incorreta")


@app.get("/ajudante/tarefa")
def ajudante_tarefa(x_versao: int = Header(1), _=Depends(so_ajudante)):
    ajudante.sinal(x_versao)
    return ajudante.tarefa()


@app.put("/ajudante/{vid}/{parte}")
async def ajudante_pedaco(vid: int, parte: str, pos: int, request: Request, _=Depends(so_ajudante)):
    try:
        ajudante.esperando(vid)
        arq = ajudante.parcial(vid, parte)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    await run_in_threadpool(ajudante.sinal)
    if not ajudante.cabe():
        raise HTTPException(507, "Sem espaço na VPS")
    arq.touch()
    return await _anexar(arq, pos, request)


@app.post("/ajudante/{vid}/progresso")
def ajudante_progresso(vid: int, etapa: str, pct: int, x_versao: int = Header(1), _=Depends(so_ajudante)):
    try:
        ajudante.andou(vid, etapa, pct)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    ajudante.sinal(x_versao)
    return {"ok": True}


@app.post("/ajudante/{vid}/fim")
def ajudante_fim(vid: int, video: int = Form(...), audio: int = Form(0), _=Depends(so_ajudante)):
    try:
        return {"erro": ajudante.receber(vid, {"video": video, "audio": audio})}
    except LookupError as e:
        raise HTTPException(404, str(e)) from None


@app.post("/ajudante/{vid}/erro")
def ajudante_erro(vid: int, texto: str = Form(""), _=Depends(so_ajudante)):
    try:
        ajudante.falhou(vid, texto)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    return {"ok": True}


# ======================================================================
# Vídeo grande e seus cortes
# ======================================================================
@app.get("/video/{vid}", response_class=HTMLResponse)
def pagina_video(request: Request, vid: int, _=Depends(autenticar)):
    v = _achar(db.video(vid))
    quadro = oficina.pasta(vid) / "quadro.jpg"
    return render(request, "video.html", "enviar", v.nome, v=v, cortes=db.cortes(video_id=vid),
                  quadro=oficina.rel(quadro) if quadro.exists() else "", tem_original=bool(oficina.fonte(v)))


@app.post("/video/{vid}/camera")
def salvar_camera(vid: int, x: float = Form(0), y: float = Form(0), w: float = Form(0), h: float = Form(0),
                  acao: str = Form("salvar"), _=Depends(autenticar)):
    v = _achar(db.video(vid))
    if not oficina.fonte(v):
        return voltar(f"/video/{vid}", "❌ O vídeo original já foi apagado do servidor. Envie de novo para refazer os cortes.")
    v.facecam = {} if acao == "sem" else seletor.caixa_valida(x, y, w, h)
    if acao != "sem" and not v.facecam:
        return voltar(f"/video/{vid}", "❌ Arraste um quadrado em volta do seu rosto na imagem antes de salvar.")
    db.salvar(v)
    n = 0
    for c in db.cortes(db.AGUARDANDO, db.APROVADO, db.NA_FILA, db.ERRO, video_id=vid):
        if not c.id_externo:
            c.layout = "facecam" if v.facecam else ("cheio" if c.layout == "facecam" else c.layout)
            _refazer(c)
            n += 1
    return voltar(f"/video/{vid}", f"⏳ Câmera salva. Refazendo {n} corte(s).")


@app.post("/video/{vid}/jogo")
def salvar_jogo(vid: int, jogo_link: str = Form(""), jogo_nome: str = Form(""), _=Depends(autenticar)):
    """Troca o jogo do vídeo e de todos os cortes que ainda não saíram."""
    v = _achar(db.video(vid))
    try:
        v.jogo_link = roblox.limpar_link(jogo_link)
    except ValueError as e:
        return voltar(f"/video/{vid}", f"❌ {e}")
    v.jogo_nome = jogo_nome.strip()[:60] or roblox.nome_do_jogo(v.jogo_link)
    db.salvar(v)
    for c in db.cortes(db.AGUARDANDO, db.APROVADO, db.NA_FILA, db.ERRO, video_id=vid):
        mudou, c.jogo_link, c.jogo_nome = c.jogo_nome != v.jogo_nome, v.jogo_link, v.jogo_nome
        db.salvar(c)
        if mudou and settings().mostrar_jogo and oficina.fonte(v):  # o nome aparece na tela
            _refazer(c)
    return voltar(f"/video/{vid}", "✅ Jogo salvo em todos os cortes deste vídeo.")


@app.post("/video/{vid}/acao")
def acao_video(vid: int, acao: str = Form(...), _=Depends(autenticar)):
    v = _achar(db.video(vid))
    if acao == "aprovar_todos":
        lista = db.cortes(db.AGUARDANDO, video_id=vid)
        for c in lista:  # já vem do mais forte para o mais fraco
            publicador.aprovar(c)
        return voltar(f"/video/{vid}", f"✅ {len(lista)} corte(s) aprovados e agendados.")
    if acao == "tentar":
        if v.status == db.ERRO:
            v.status, v.tentativas = db.NA_FILA, 0
            db.salvar(v)
            oficina.chamar()
        return voltar(f"/video/{vid}", "⏳ Voltou para a fila.")
    if acao == "apagar":
        if v.status == db.ANALISANDO:
            return voltar(f"/video/{vid}", "❌ Espere a análise terminar para apagar.")
        oficina.apagar_video(v)
        return voltar("/enviar", "🗑️ Vídeo apagado, junto com os cortes que não tinham sido publicados.")
    raise HTTPException(400, "Ação desconhecida")


# ======================================================================
# Cortes
# ======================================================================
ABAS = {"aprovar": ("Para aprovar", (db.AGUARDANDO,)), "agendados": ("Agendados", (db.APROVADO, db.PUBLICANDO)),
        "criando": ("Sendo criados", (db.NA_FILA, db.CRIANDO)), "erro": ("Com erro", (db.ERRO,)),
        "publicados": ("Publicados", (db.PUBLICADO,))}


@app.get("/cortes", response_class=HTMLResponse)
def pagina_cortes(request: Request, aba: str = "aprovar", _=Depends(autenticar)):
    aba = aba if aba in ABAS else "aprovar"
    lista = db.cortes(*ABAS[aba][1])
    if aba == "agendados":
        lista.sort(key=lambda c: c.agendado_para)
    elif aba == "publicados":
        lista.sort(key=lambda c: c.publicado_em, reverse=True)
    return render(request, "cortes.html", "cortes", "Cortes", cortes=lista, aba=aba,
                  abas=[(k, n, len(db.cortes(*st))) for k, (n, st) in ABAS.items()])


def _refazer(c: db.Corte) -> None:
    """Volta para a oficina e, quando ficar pronto, retorna para o estado em que estava."""
    if not c.status_depois:
        c.status_depois = c.status if c.status in (db.AGUARDANDO, db.APROVADO) else db.AGUARDANDO
    c.status, c.erro, c.tentativas = db.NA_FILA, "", 0
    db.salvar(c)
    oficina.chamar()


@app.post("/corte/{cid}/acao")
def acao_corte(request: Request, cid: int, acao: str = Form(...), volta: str = Form("/cortes"), _=Depends(autenticar)):
    c = _achar(db.corte(cid))
    volta = volta if re.fullmatch(r"/(cortes(\?aba=\w+)?|video/\d+|corte/\d+)", volta) else "/cortes"
    if c.status == db.PUBLICANDO:
        return voltar(volta, "⏳ Este corte está sendo enviado agora. Espere um minuto.")
    if acao == "rejeitar":
        if c.status == db.PUBLICADO and not c.simulado:
            return voltar(volta, "❌ Este já está no YouTube. Para tirar do ar, apague pelo YouTube Studio.")
        oficina.apagar_arquivos(c)
        db.apagar(c)
        return voltar("/cortes" if volta.startswith("/corte/") else volta, "🗑️ Corte apagado.")
    if acao == "refazer" and c.status != db.PUBLICADO:
        _refazer(c)
        return voltar(volta, "⏳ Entrou na fila para montar de novo.")
    if acao == "narrar" and c.status in (db.AGUARDANDO, db.APROVADO, db.ERRO):
        return _narrar(c, volta)
    pode = c.status in (db.AGUARDANDO, db.APROVADO, db.ERRO) or (c.status == db.PUBLICADO and c.simulado)
    if not pode or not c.arquivo:
        return voltar(volta, "❌ Este corte ainda não pode ser publicado.")
    if acao == "aprovar":
        c = publicador.aprovar(c)
        return voltar(volta, f"✅ Aprovado. Vai ao ar em {_data(c.agendado_para)}.")
    if acao == "agora":
        if falta := settings().falta_para_publicar():
            return voltar(volta, f"❌ Antes de publicar, {falta} em 📺 Canal do YouTube.")
        c.status, c.tentativas, c.erro, c.agendado_para = db.APROVADO, 0, "", db.agora().isoformat()
        c = publicador.publicar(db.salvar(c))
        if c.status != db.PUBLICADO:
            return voltar(volta, f"❌ Não publicou: {c.erro[:300]}")
        return voltar(volta, "🧪 Modo teste: foi só uma simulação, nada saiu no YouTube." if c.simulado else "✅ Publicado no YouTube!")
    raise HTTPException(400, "Ação desconhecida")


def _narrar(c: db.Corte, volta: str) -> RedirectResponse:
    """A IA escreve (ou reescreve) a narração deste corte e ele é montado de novo."""
    v = db.video(c.video_id)
    if not (v and (arq := oficina.fonte(v))):
        return voltar(volta, "❌ O vídeo original já saiu do servidor: não dá mais para montar de novo.")
    if settings().edicao != "narrador":
        return voltar(volta, "❌ Ligue o narrador em ⚙️ Configurações, em Edição dos cortes.")
    try:
        falas = seletor.narrar(v, c, arq, oficina.ler_fala(v)["palavras"])
    except Exception as e:  # noqa: BLE001
        return voltar(volta, f"❌ Não consegui escrever a narração: {str(e)[:250]}")
    if not falas:
        return voltar(volta, "⚠️ A IA achou que este corte não precisa de narrador. Você pode escrever as falas aqui embaixo.")
    c.narracao, c.textos = falas, []
    _refazer(c)
    return voltar(volta, "🎙️ Narração escrita! O corte está sendo montado de novo.")


@app.get("/corte/{cid}", response_class=HTMLResponse)
def pagina_corte(request: Request, cid: int, _=Depends(autenticar)):
    c = _achar(db.corte(cid))
    v = db.video(c.video_id)
    falas = [*c.narracao, *[None] * narrador.MAX_FALAS][:narrador.MAX_FALAS]
    return render(request, "corte.html", "cortes", c.titulo or "Corte", c=c, v=v, falas=falas,
                  sem_voz=bool(c.arquivo and v and oficina.fonte(v)) and narrador.sem_voz(c, oficina.pasta(c.video_id)), tem_original=bool(v and oficina.fonte(v)),
                  descricao_final=youtube.descricao_final(c), quando=c.agendado_para[:16])


def _segundos(txt: str) -> float:
    """'1:02:03.5', '12:40' ou '75.2' -> segundos"""
    partes = (txt or "").replace(",", ".").strip().split(":")
    if not 1 <= len(partes) <= 3 or not all(re.fullmatch(r"\d+(\.\d+)?", p) for p in partes):
        raise ValueError("Escreva o tempo como 12:40 ou 1:02:03.")
    return sum(float(p) * 60 ** i for i, p in enumerate(reversed(partes)))


@app.post("/corte/{cid}")
async def salvar_corte(request: Request, cid: int, _=Depends(autenticar)):
    f = {k: str(x) for k, x in (await request.form()).items()}
    return await run_in_threadpool(_salvar_corte, cid, f)


def _salvar_corte(cid: int, f: dict) -> RedirectResponse:
    c = _achar(db.corte(cid))
    aqui = f"/corte/{cid}"
    if c.status in (db.PUBLICANDO, db.PUBLICADO) and not c.simulado:
        return voltar(aqui, "❌ Este corte já foi para o YouTube. Mude os textos pelo YouTube Studio.")
    try:
        link = roblox.limpar_link(f.get("jogo_link", ""))
        inicio, fim = _segundos(f.get("inicio", "")), _segundos(f.get("fim", ""))
        quando = datetime.fromisoformat(f["quando"]).replace(tzinfo=settings().fuso) if f.get("quando") else None
    except ValueError as e:
        return voltar(aqui, f"❌ {e}")
    v = db.video(c.video_id)
    if fim - inicio < 3 or fim - inicio > 175:
        return voltar(aqui, "❌ O corte precisa ter entre 3 segundos e 2 min 55 s (limite dos Shorts).")
    if v and fim > v.duracao + 1:
        return voltar(aqui, f"❌ O vídeo original só vai até {_mmss(v.duracao)}.")
    if quando and quando <= db.agora():
        return voltar(aqui, "❌ Essa data já passou. Escolha um horário no futuro ou deixe em branco.")
    c.titulo = f.get("titulo", "").strip()[:100] or c.titulo
    c.descricao, c.jogo_link = f.get("descricao", "").strip()[:3000], link
    # vídeo baixado de outra pessoa nunca fica sem crédito: apagou o campo, volta o original
    c.credito = f.get("credito", "").strip()[:400] or (v.credito if v and v.opcoes.get("yt") else "")
    c.hashtags = [h if h.startswith("#") else f"#{h}" for h in f.get("hashtags", "").split()][:15]
    if quando:
        c.agendado_para = quando.isoformat()

    layout = f.get("layout") if f.get("layout") in editor.LAYOUTS else c.layout
    novo = {"gancho": f.get("gancho", "").strip()[:60], "layout": layout, "jogo_nome": f.get("jogo_nome", "").strip()[:60],
            "foco_x": min(1.0, max(0.0, float(f.get("foco_x") or 0.5))), "legendas": int(f.get("legendas") == "1"),
            "abrir_pelo_climax": int(f.get("abrir_pelo_climax") == "1"), "pular_parado": int(f.get("pular_parado") == "1")}
    if "fala_0" in f:   # quem escreve numa linha vazia fala no começo, antes do ponto alto ou no fim
        vagas, falas = (inicio, (inicio + max(c.climax, inicio)) / 2, fim), []
        for i, vaga in enumerate(vagas):
            antes = c.narracao[i] if i < len(c.narracao) else {"segundo": round(vaga, 2), "pausa": False}
            if txt := narrador.limpa(f.get(f"fala_{i}", "")):
                falas.append({"segundo": antes["segundo"], "texto": txt, "pausa": i > 0 and f.get("pausa") == str(i)})
        novo["narracao"] = falas
    # o formulário mostra o tempo com 1 casa: só conta como mudança se você mexeu mesmo
    if abs(inicio - c.inicio) > 0.06 or abs(fim - c.fim) > 0.06:
        novo.update(inicio=round(inicio, 2), fim=round(fim, 2), climax=min(max(c.climax, inicio), fim))
    refazer = any(getattr(c, k) != x for k, x in novo.items())
    if refazer and not (v and oficina.fonte(v)):
        db.salvar(c)
        return voltar(aqui, "⚠️ Textos salvos. O tempo, o gancho e o formato não mudaram porque o vídeo original já foi apagado do servidor.")
    if refazer:
        for k, x in novo.items():
            setattr(c, k, x)
        if f.get("acao") == "aprovar":
            c.status_depois = db.APROVADO
        _refazer(c)
        return voltar(aqui, "⏳ Salvo. O corte está sendo montado de novo.")
    db.salvar(c)
    if f.get("acao") == "aprovar" and c.arquivo and c.status in (db.AGUARDANDO, db.APROVADO, db.ERRO):
        c = publicador.aprovar(c)
        return voltar(aqui, f"✅ Salvo e aprovado. Vai ao ar em {_data(c.agendado_para)}.")
    return voltar(aqui, "✅ Salvo.")


# ======================================================================
# Em alta e resultados
# ======================================================================
@app.get("/em-alta", response_class=HTMLResponse)
def pagina_em_alta(request: Request, _=Depends(autenticar)):
    return render(request, "em_alta.html", "em_alta", "Em alta no Roblox", r=radar.dados())


@app.post("/em-alta")
def atualizar_em_alta(_=Depends(autenticar)):
    r = radar.atualizar()
    return voltar("/em-alta", "✅ Lista atualizada." if r["shorts"] else "⚠️ Atualizei o que deu; veja os avisos abaixo.")


@app.get("/resultados", response_class=HTMLResponse)
def pagina_resultados(request: Request, _=Depends(autenticar)):
    return render(request, "resultados.html", "resultados", "Resultados", horarios=desempenho.por_horario(),
                  cortes=sorted(desempenho.publicados(), key=lambda c: -c.views)[:100], presos=desempenho.presos_no_privado())


@app.post("/resultados")
def atualizar_resultados(_=Depends(autenticar)):
    try:
        n = desempenho.atualizar()
    except Exception as e:  # noqa: BLE001
        return voltar("/resultados", f"❌ {str(e)[:300]}")
    return voltar("/resultados", f"✅ Números de {n} Short(s) atualizados.")


# ======================================================================
# Canal do YouTube
# ======================================================================
_login: dict = {}            # login por código em andamento
_estados: dict[str, float] = {}


def _redirect() -> str:
    u = settings().url_publica
    # o Google só aceita http em "localhost"
    return f"{u}/youtube/callback" if u.startswith("https://") else f"http://localhost:{urlparse(u).port or 80}/youtube/callback"


@app.get("/canal", response_class=HTMLResponse)
def pagina_canal(request: Request, _=Depends(autenticar)):
    return render(request, "canal.html", "canal", "Canal do YouTube", presos=desempenho.presos_no_privado(),
                  vaga=_data(publicador.proximas_vagas()[0]))


@app.post("/canal")
async def salvar_canal(request: Request, _=Depends(autenticar)):
    f = {k: str(v).strip() for k, v in (await request.form()).items()}
    horarios = config.horarios_validos(f.get("horarios", ""))
    if not horarios:
        return voltar("/canal", "❌ Escreva os horários assim: 12:00, 17:00, 20:00")
    novos = {"horarios": ", ".join(horarios), "rodape": f.get("rodape", "")[:1500], "hashtags_base": f.get("hashtags_base", "")[:300]}
    if f.get("publico") in ("geral", "criancas"):
        novos["publico"] = f["publico"]
    if f.get("privacidade") in ("public", "unlisted", "private"):
        novos["youtube_privacidade"] = f["privacidade"]
    config.salvar_ajustes(novos)
    return voltar("/canal", "✅ Salvo.")


@app.post("/canal/conexao")
async def conexao(request: Request, _=Depends(autenticar)):
    f = {k: str(v).strip() for k, v in (await request.form()).items()}
    acao = f.get("acao")
    if acao == "confirmar":
        config.salvar_ajustes({"canal_confirmado": True})
        return voltar("/canal", "✅ Canal confirmado.")
    if acao == "desconectar":
        config.apagar_ajustes("youtube_refresh_token", "youtube_canal")
        config.salvar_ajustes({"canal_confirmado": False})
        return voltar("/canal", "Canal desconectado.")
    config.salvar_ajustes({k: f[k] for k in ("youtube_client_id", "youtube_client_secret") if f.get(k)})
    s = settings()
    if not (s.youtube_client_id and s.youtube_client_secret):
        return voltar("/canal", "❌ Falta o app do Google (ID do cliente e chave secreta), no fim da página.")
    if acao == "conectar_web":
        estado = secrets.token_urlsafe(16)
        _estados.update({estado: time.time() + 1800})
        return RedirectResponse(youtube.url_autorizacao(_redirect(), estado), status_code=303)
    try:
        novo = await run_in_threadpool(youtube.iniciar_codigo)
    except Exception as e:  # noqa: BLE001
        return voltar("/canal", f"❌ Não consegui começar a conexão: {e}")
    _login.clear()
    _login.update(novo)
    return RedirectResponse("/canal/conectar", status_code=303)


@app.get("/canal/conectar", response_class=HTMLResponse)
def pagina_codigo(request: Request, _=Depends(autenticar)):
    if not _login or time.time() > _login["expira"]:
        return voltar("/canal", "O código expirou. Clique em Conectar de novo.")
    return render(request, "youtube_codigo.html", "canal", "Conectar YouTube", login=_login)


@app.get("/canal/status")
def status_codigo(_=Depends(autenticar)):
    if not _login or time.time() > _login["expira"]:
        _login.clear()
        return {"estado": "erro", "msg": "❌ O código expirou. Clique em Conectar de novo."}
    try:
        r = youtube.verificar_codigo(_login["device_code"])
    except Exception as e:  # noqa: BLE001
        _login.clear()
        return {"estado": "erro", "msg": f"❌ Não consegui conectar: {e}"}
    if r is None:
        return {"estado": "esperando"}
    _login.clear()
    return {"estado": "ok", "msg": f"✅ Canal conectado: {r['canal']}"}


def _concluir_web(codigo: str, estado: str) -> RedirectResponse:
    if not codigo or _estados.pop(estado, 0) < time.time():
        return voltar("/canal", "❌ Login expirado. Clique em conectar de novo.")
    try:
        return voltar("/canal", f"✅ Canal conectado: {youtube.trocar_codigo(codigo, _redirect())['canal']}")
    except Exception as e:  # noqa: BLE001
        return voltar("/canal", f"❌ Não consegui conectar: {e}")


@app.get("/youtube/callback")
def callback(code: str = "", state: str = "", error: str = "", _=Depends(autenticar)):
    return voltar("/canal", f"❌ Google: {error}") if error else _concluir_web(code, state)


@app.post("/canal/codigo")
def codigo_colado(endereco: str = Form(...), _=Depends(autenticar)):
    q = parse_qs(urlparse(endereco.strip()).query)
    return _concluir_web(q.get("code", [""])[0], q.get("state", [""])[0])


# ======================================================================
# TikTok
# ======================================================================
@app.get("/tiktok", response_class=HTMLResponse)
def pagina_tiktok(request: Request, _=Depends(autenticar)):
    lista = [(t, c) for t in db.tiktok_lista(tiktok.NA_CAIXA, tiktok.PENDENTE, tiktok.CONFERINDO, tiktok.ERRO, tiktok.PUBLICADO)
             if (c := db.corte(t["corte_id"]))]
    ja = {t["corte_id"] for t, _c in lista}
    sobra = [c for c in db.cortes(db.PUBLICADO) if c.arquivo and not c.simulado and c.id not in ja]
    return render(request, "tiktok.html", "tiktok", "TikTok", legenda=tiktok.legenda, sobra=sobra[:20], retorno=tiktok.RETORNO,
                  caixa=[x for x in lista if x[0]["status"] == tiktok.NA_CAIXA],
                  andando=[x for x in lista if x[0]["status"] in (tiktok.PENDENTE, tiktok.CONFERINDO, tiktok.ERRO)],
                  postados=sum(t["status"] == tiktok.PUBLICADO for t, _c in lista))


@app.post("/tiktok")
def acao_tiktok(acao: str = Form(...), corte: int = Form(0), tiktok_client_key: str = Form(""), tiktok_client_secret: str = Form(""),
                _=Depends(autenticar)):
    if acao == "conectar":
        config.salvar_ajustes({k: v.strip() for k, v in (("tiktok_client_key", tiktok_client_key),
                                                         ("tiktok_client_secret", tiktok_client_secret)) if v.strip()})
        if not (settings().tiktok_client_key and settings().tiktok_client_secret):
            return voltar("/tiktok", "❌ Falta o Client key ou o Client secret do app do TikTok.")
        return RedirectResponse("/tiktok/entrar", status_code=303)
    if acao == "desconectar":
        tiktok.desconectar()
        return voltar("/tiktok", "TikTok desconectado.")
    c = _achar(db.corte(corte))
    if acao == "postei":
        db.tiktok_mudar(c.id, status=tiktok.PUBLICADO, erro="")
        return voltar("/tiktok", "✅ Marcado como postado.")
    if acao == "mandar":
        if not settings().tiktok_ligado or settings().modo_teste:
            return voltar("/tiktok", "❌ Para mandar, conecte o TikTok e desligue o modo teste.")
        if c.status != db.PUBLICADO or c.simulado or not c.arquivo:
            return voltar("/tiktok", "❌ Este corte não está mais na VPS ou ainda não foi publicado.")
        db.tiktok_pedir(c.id, de_novo=True)
        return voltar("/tiktok", "✅ Entrou na fila. Chega no seu TikTok em alguns minutos.")
    raise HTTPException(400, "Ação desconhecida")


@app.get("/tiktok/entrar", response_class=HTMLResponse)
def entrar_tiktok(request: Request, _=Depends(autenticar)):
    if not (settings().tiktok_client_key and settings().tiktok_client_secret):
        return voltar("/tiktok", "❌ Falta o Client key ou o Client secret do app do TikTok.")
    return render(request, "tiktok_entrar.html", "tiktok", "Conectar TikTok", endereco=tiktok.iniciar_login())


@app.post("/tiktok/entrar")
def concluir_tiktok(endereco: str = Form(...), _=Depends(autenticar)):
    try:
        return voltar("/tiktok", f"✅ TikTok conectado: {tiktok.concluir_login(endereco)}. Os próximos Shorts chegam lá também.")
    except (ValueError, tiktok.ErroTikTok) as e:
        return voltar("/tiktok/entrar", f"❌ {e}")
    except httpx.HTTPError:
        return voltar("/tiktok/entrar", "❌ Não consegui falar com o TikTok agora. Tente de novo.")


# ======================================================================
# Configurações
# ======================================================================
# pastas que só o sistema antigo (posts da E10) usava
PASTAS_ANTIGAS = ("midia", "banco", "ia_imagens", "envios", "musicas_geradas", "previa")


def _tamanho(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.exists() else 0


@app.get("/ajustes", response_class=HTMLResponse)
def pagina_ajustes(request: Request, _=Depends(autenticar)):
    disco = shutil.disk_usage(DIR_DADOS)
    return render(request, "ajustes.html", "ajustes", "Configurações", vozes=narrador.VOZES,
                  ouvir=int(_amostra().stat().st_mtime) if _amostra().exists() else 0, uso=uso.resumo(), livre=disco.free, total=disco.total,
                  usado=_tamanho(settings().dir_cortes) + _tamanho(settings().dir_envios),
                  antigos=sum(_tamanho(DIR_DADOS / n) for n in PASTAS_ANTIGAS))


@app.post("/ajustes")
async def salvar_ajustes(request: Request, _=Depends(autenticar)):
    f = {k: str(v).strip() for k, v in (await request.form()).items()}
    opcoes = {"edicao": ("narrador", "efeitos", "limpo"), "voz": tuple(narrador.VOZES),
              "modo_ia": ("economico", "equilibrado", "maximo"), "transcricao": ("auto", "openai", "gemini", "nao")}
    novos: dict = {k: f[k] for k in ("anthropic_api_key", "openai_api_key", "gemini_api_key") if f.get(k)}
    novos.update({k: f[k] for k, validos in opcoes.items() if f.get(k) in validos})
    if re.fullmatch(r"#[0-9a-fA-F]{6}", f.get("cor_destaque", "")):
        novos["cor_destaque"] = f["cor_destaque"]
    novos.update({k: f.get(k) == "1" for k in ("modo_teste", "aprovar_cortes", "legendas", "mostrar_jogo")})
    config.salvar_ajustes(novos)
    return voltar("/ajustes", "✅ Configurações salvas.")


@app.post("/ajustes/limpar-antigos")
def limpar_antigos(_=Depends(autenticar)):
    """Só quando você clica: tira as artes e vídeos do sistema antigo. O banco e as chaves ficam."""
    antes = sum(_tamanho(DIR_DADOS / n) for n in PASTAS_ANTIGAS)
    for n in PASTAS_ANTIGAS:
        shutil.rmtree(DIR_DADOS / n, ignore_errors=True)
    return voltar("/ajustes", f"🧹 {antes / 1024 ** 2:.0f} MB do sistema antigo apagados.")


@app.post("/ajustes/testar")
def testar(qual: str = Form(...), _=Depends(autenticar)):
    from . import llm
    s = settings()
    try:
        if qual == "claude":
            r = llm.cliente().messages.create(model=llm.HAIKU, max_tokens=200,
                                              messages=[{"role": "user", "content": "Responda só: conectado"}])
            uso.registrar("claude", llm.HAIKU, "teste", r.usage.input_tokens, r.usage.output_tokens,
                          uso.custo_claude(llm.HAIKU, r.usage.input_tokens, r.usage.output_tokens))
            msg = "✅ Claude funcionando."
        elif qual == "gemini":
            llm.gemini("Responda em uma palavra.", "Diga: conectado", tarefa="teste")
            msg = "✅ Gemini funcionando."
        elif qual == "narrador":
            msg = _testar_voz(s)
        elif qual == "openai":
            msg = _testar_transcricao(s)
        else:
            raise HTTPException(400, "Teste desconhecido")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        uso.registrar(qual, "", "teste", ok=False, erro=str(e))
        msg = f"❌ {qual.capitalize()} falhou: {str(e)[:300]}"
    return voltar("/ajustes", msg)


AMOSTRA = "Ele achou que tava seguro. Spoiler: não tava!"


def _amostra() -> Path:
    return narrador._nomes([AMOSTRA], settings().dir_envios)[0]


def _testar_voz(s) -> str:
    """Grava uma frase com a voz escolhida (uma vez só por voz) para você ouvir na página."""
    if not s.gemini_api_key:
        return "❌ O narrador usa a voz do Gemini: falta a chave dele. Enquanto isso, os comentários saem escritos na tela."
    if narrador.gravar([AMOSTRA], s.dir_envios):
        return "✅ Narrador funcionando. Aperte o play para ouvir."
    motivo = next((i["erro"] for i in uso.resumo()["ias"] if i["nome"] == uso.NOMES["narrador"]), "")
    return f"❌ A voz falhou: {motivo[:300]}"


@app.get("/ajustes/voz.wav")
def ouvir_voz(_=Depends(autenticar)):
    if not _amostra().exists():
        raise HTTPException(404, "Teste a voz primeiro")
    return FileResponse(_amostra(), media_type="audio/wav")


def _testar_transcricao(s) -> str:
    """Manda 2 segundos de áudio: confere a chave E o acesso ao modelo que devolve o tempo das palavras."""
    import httpx

    from . import transcricao
    if not s.openai_api_key:
        return "❌ Falta a chave da OpenAI."
    mp3 = settings().dir_envios / "teste.mp3"
    midia.ffmpeg("-f", "lavfi", "-i", "sine=f=440:d=2", "-ac", "1", "-ar", "16000", "-b:a", "48k", mp3)
    try:
        transcricao._openai(mp3, 2, httpx.Client(timeout=60))
    finally:
        mp3.unlink(missing_ok=True)
    return "✅ Transcrição da OpenAI funcionando."
