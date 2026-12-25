"""Painel web (site) do E10 Post Automático.

/midia/... é público (a API do Instagram precisa baixar as imagens/vídeos).
Todo o resto pede usuário e senha (PAINEL_USUARIO / PAINEL_SENHA do .env).
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import unicodedata
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image

from . import agendador, config, db, progresso, uso
from .agents import banco_imagens, cacador, designer, diretor, estrategista, publicador
from .agents.redator import Slide
from .config import DIR_ASSETS_USUARIO, agenda, marca, pilares, settings
from .orquestrador import amanha, conteudo_do_post, gerar_dia, refazer_com_ia, renderizar, ultima_producao

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("apscheduler").setLevel(logging.WARNING)
log = logging.getLogger(__name__)
AQUI = Path(__file__).parent
seguranca = HTTPBasic()


def autenticar(cred: HTTPBasicCredentials = Depends(seguranca)) -> str:
    s = settings()
    if not s.painel_senha:
        raise HTTPException(500, "Defina PAINEL_SENHA no arquivo .env")
    ok = secrets.compare_digest(cred.username, s.painel_usuario) and secrets.compare_digest(cred.password, s.painel_senha)
    if not ok:
        raise HTTPException(401, "Usuário ou senha incorretos", headers={"WWW-Authenticate": "Basic"})
    return cred.username


@asynccontextmanager
async def ciclo(app: FastAPI):
    db.destravar_publicando()  # envio interrompido por reinício não é repetido sozinho
    db.sincronizar_copias()  # YouTube/TikTok de Reels já aprovados que ficaram esperando
    try:
        publicador.reels_recentes_sem_copia()  # Reel que saiu só no Instagram nos últimos 2 dias
    except Exception:
        log.exception("Falha mandando Reels recentes para o YouTube")
    sched = None if os.getenv("SEM_AGENDADOR") else agendador.iniciar()
    try:
        from .orquestrador import limpar_rejeitados
        limpar_rejeitados()  # rejeitado = apagado (limpa os antigos)
    except Exception:
        log.exception("Falha limpando os posts rejeitados")
    if not os.getenv("SEM_AGENDADOR"):
        from .agents import compositor  # trilhas originais: criadas uma vez, na primeira vez que o sistema sobe
        if len(list(compositor.pasta().glob("*.mp3"))) < len(compositor.CLIMAS) * 2:
            em_segundo_plano("Compositor criando as trilhas originais", compositor.criar_biblioteca, 2)
    yield
    if sched:
        sched.shutdown(wait=False)


app = FastAPI(title="E10 Post Automático", lifespan=ciclo)
app.mount("/midia", StaticFiles(directory=settings().dir_midia), name="midia")
app.mount("/static", StaticFiles(directory=AQUI / "static"), name="static")
tpl = Jinja2Templates(directory=AQUI / "templates")
tpl.env.globals["versao_css"] = int((AQUI / "static" / "painel.css").stat().st_mtime)  # navegador pega o CSS novo
tpl.env.globals["copias_de"] = lambda p: [c for c in db.listar(limite=500) if c.conteudo.get("copia_do_post") == p.id]
tpl.env.globals["videos_de"] = lambda p: [m for m in p.midias if m.endswith(".mp4")]
tpl.env.globals["imagens_de"] = lambda p: [m for m in p.midias if m.endswith(".jpg")]

# ---------- tarefas demoradas em segundo plano ----------
_tarefas: dict[str, str] = {}
_esperando: set[str] = set()
_criando = threading.Lock()  # criação de artes/vídeos: uma tarefa por vez (memória do servidor e barra de progresso)


def em_fila(nome: str, fn, *args) -> bool:
    """Como em_segundo_plano, mas espera a criação anterior terminar. Devolve True se vai ter que esperar."""
    esperar = _criando.locked()
    em_segundo_plano(nome, fn, *args, trava=_criando)
    return esperar


def em_segundo_plano(nome: str, fn, *args, trava=None) -> None:
    def rodar():
        if trava is None:
            return trabalhar()
        _esperando.add(nome)
        with trava:
            _esperando.discard(nome)
            trabalhar()

    def trabalhar():
        progresso.iniciar(nome, 1)
        progresso.etapa(nome)
        try:
            fn(*args)
            if progresso.ler().get("ativo"):
                progresso.terminar(f"✅ {nome}: pronto")
        except Exception as e:
            log.exception("Erro em %s", nome)
            progresso.terminar(f"❌ {nome}: {type(e).__name__}: {str(e)[:200]}")
        finally:
            _tarefas.pop(nome, None)
    if nome not in _tarefas:
        _tarefas[nome] = nome  # já marca aqui: clicar duas vezes não cria a mesma coisa duas vezes
        threading.Thread(target=rodar, daemon=True).start()


@app.get("/progresso")
def ver_progresso(_=Depends(autenticar)):
    return JSONResponse({**progresso.ler(), "fila": len(_esperando)})


def render(request: Request, nome: str, menu: str, titulo: str, **ctx) -> HTMLResponse:
    return tpl.TemplateResponse(request, nome, {
        "s": settings(), "menu": menu, "titulo": titulo, "tarefas": list(_tarefas),
        "msg": request.query_params.get("msg"), **ctx})


def voltar(url: str, msg: str = "") -> RedirectResponse:
    sep = "&" if "?" in url else "?"
    from urllib.parse import quote
    return RedirectResponse(f"{url}{sep}msg={quote(msg)}" if msg else url, status_code=303)


def _linhas(txt: str) -> list[str]:
    return [l.strip() for l in (txt or "").splitlines() if l.strip()]


# ======================================================================
# Início e fila
# ======================================================================
EXEMPLO_TEXTO = """Ex.:
SOBRE A E10: somos a E10 Educacional, treinamos equipes de provedores de internet em vendas, atendimento e parte técnica. Site e10educacional.com.br, @e10educacional.

FOTOS: quero fotos de pessoas reais, equipes de vendas e atendimento trabalhando, técnicos de fibra em campo, ambiente de escritório moderno. Nada de foto com cara de banco de imagem forçada.

VÍDEOS: reels curtos e dinâmicos, com texto grande na tela, cortes rápidos, clima motivador.

ESTILO: usar as cores do logo, visual moderno e limpo, letras grandes.

CONTEÚDO: dicas de vendas para vendedores de internet, frases motivacionais de vendas, o que a E10 faz e as vantagens, curiosidades de telecom e assuntos virais do setor.

NÃO QUERO: prometer resultado garantido, falar de concorrente, política.

QUANTIDADE: 1 post no feed, 1 reel e 4 stories por dia."""


@app.get("/comecar", response_class=HTMLResponse)
def comecar(request: Request, _=Depends(autenticar)):
    reg = diretor.briefing_salvo()
    v = marca().get("visual", {})
    hoje = datetime.now(settings().fuso).date()
    return render(request, "comecar.html", "comecar", "Meu texto e logo", registro=reg if reg.get("resumo") else None,
                  texto=reg.get("texto", ""), exemplo=EXEMPLO_TEXTO, v=v, ts=int(datetime.now().timestamp()),
                  tem_logo=config.caminho(v.get("logo", "assets/logo.png")).exists(),
                  grade=estrategista.montar_grade(hoje))


@app.post("/comecar")
async def comecar_salvar(texto: str = Form(...), automatico: str | None = Form(None),
                         logo: UploadFile | None = File(None), _=Depends(autenticar)):
    if logo is not None and logo.filename:
        try:
            _salvar_logo(Image.open(logo.file))
        except Exception:
            return voltar("/comecar", "O arquivo do logo não é uma imagem válida.")
    config.salvar_ajustes({"aprovacao_manual": automatico is None})
    if settings().tem_ia:
        em_segundo_plano("Diretor de Criação montando tudo a partir do seu texto", diretor.configurar, texto)
        return voltar("/comecar", "Recebido! O Diretor de Criação está trabalhando. Atualize a página em 1–3 minutos.")
    diretor.configurar(texto)
    return voltar("/comecar", "Logo e texto salvos ✅ (cores aplicadas pelo logo)")


@app.get("/logo")
def ver_logo(_=Depends(autenticar)):
    p = config.caminho(marca().get("visual", {}).get("logo", "assets/logo.png"))
    if not p.exists():
        _404()
    return Response(p.read_bytes(), media_type="image/png", headers={"Cache-Control": "no-store"})


def _salvar_logo(img: Image.Image) -> None:
    DIR_ASSETS_USUARIO.mkdir(parents=True, exist_ok=True)
    img.convert("RGBA").save(DIR_ASSETS_USUARIO / "logo.png")
    m = dict(marca())
    # segue o padrão de cor do logo novo
    m["visual"] = {**m.get("visual", {}), **diretor.cores_do_logo(DIR_ASSETS_USUARIO / "logo.png"), "logo": "assets/logo.png"}
    config.salvar_marca(m)


@app.get("/", response_class=HTMLResponse)
def inicio(request: Request, _=Depends(autenticar)):
    if not diretor.briefing_salvo():
        return RedirectResponse("/comecar", status_code=303)
    todos = db.listar(limite=1000)
    hoje = datetime.now(settings().fuso).date().isoformat()
    n = {
        "aguardando": sum(p.status == db.AGUARDANDO for p in todos),
        "aprovado": sum(p.status == db.APROVADO for p in todos),
        "publicado": sum(p.status == db.PUBLICADO for p in todos),
        "publicado_hoje": sum(p.status == db.PUBLICADO and p.publicado_em.startswith(hoje) for p in todos),
    }
    proximos = sorted((p for p in todos if p.status in (db.AGUARDANDO, db.APROVADO)), key=lambda p: p.agendado_para)[:8]
    return render(request, "inicio.html", "inicio", "Início", n=n, proximos=proximos, hoje=hoje, tem_musica=bool(_musicas() or _trilhas()),
                  gasto_mes=uso.total_mes(), producao=ultima_producao(),
                  amanha=amanha().isoformat(), execucoes=agendador.proximas_execucoes())


@app.get("/uso", response_class=HTMLResponse)
def tela_uso(request: Request, _=Depends(autenticar)):
    return render(request, "uso.html", "uso", "Uso e qualidade das IAs", u=uso.painel())


@app.get("/fila", response_class=HTMLResponse)
def fila(request: Request, status: str | None = None, _=Depends(autenticar)):
    posts = db.listar(status)
    if status is None:
        posts = sorted((p for p in posts if p.status != db.PUBLICADO), key=lambda p: p.agendado_para)
    titulos = {None: "📋 Fila de posts", "publicado": "✅ Publicados"}
    return render(request, "fila.html", "publicados" if status == "publicado" else "fila",
                  titulos.get(status, "📋 Fila de posts"), posts=posts, status=status)


def _copias_de(p: db.Post) -> list[db.Post]:
    return [c for c in db.listar(limite=2000) if c.conteudo.get("copia_do_post") == p.id]


def aprovar_copias(p: db.Post, agora: bool = False) -> None:
    """Aprovou o Reel: as cópias dele no YouTube/TikTok (mesmo vídeo) também ficam aprovadas."""
    for c in _copias_de(p):
        if c.status in (db.PUBLICADO, db.PUBLICANDO):
            continue
        c.status, c.tentativas, c.erro = db.APROVADO, 0, ""  # (c é cópia ainda não enviada)
        c.titulo, c.legenda = p.titulo, p.legenda
        c.conteudo["hashtags"] = p.conteudo.get("hashtags", [])
        if agora:
            c.agendado_para = datetime.now(settings().fuso).replace(microsecond=0).isoformat()
        db.salvar(c)


@app.post("/post/{pid}/rapido")
def acao_rapida(pid: int, acao: str = Form(...), _=Depends(autenticar)):
    p = db.buscar(pid) or _404()
    if acao == "refazer_midia":
        from .orquestrador import refazer_midia

        def refazer():  # na hora de começar, pega o post como está (pode ter sido rejeitado enquanto esperava)
            if (atual := db.buscar(pid)) and atual.status not in (db.PUBLICADO, db.PUBLICANDO):
                refazer_midia(atual)
        if em_fila(f"Criando de novo a mídia do post #{pid}", refazer):
            return voltar("/fila", "⏳ Entrou na fila: começa assim que o vídeo atual terminar (um por vez, para não faltar memória).")
        return voltar("/fila", "⏳ Criando de novo. Acompanhe na barra lá em cima.")
    if acao == "rejeitar":
        from .orquestrador import descartar
        n = descartar(p)
        return voltar("/fila", "🗑️ Post rejeitado e apagado" + (f" (com {n - 1} cópia(s) do vídeo)" if n > 1 else "") + ".")
    elif acao in ("aprovar", "agora"):
        if not db.aprovar(p.id):
            return voltar("/fila", "⏳ Esse post já está sendo publicado ou já saiu. Não precisa clicar de novo.")
        p = db.buscar(p.id) or p
        aprovar_copias(p, agora=acao == "agora")
        if acao == "agora":
            p = publicador.publicar_post(p)
            if p.status == db.PUBLICANDO:
                return voltar("/fila", "⏳ Ele já está sendo publicado agora (pelo horário agendado). Não precisa clicar de novo.")
            if p.status != db.PUBLICADO:
                return voltar("/fila", f"❌ Não publicou: {p.erro[:300]}")
            if p.id_externo.startswith("teste-"):
                return voltar("/fila", "🧪 MODO TESTE LIGADO: o post NÃO foi para o Instagram, foi só simulado. "
                                       "Desligue o modo teste em Configurações e clique em “Publicar de verdade”.")
            return voltar("/fila", "✅ Publicado!" + (" O YouTube/TikTok com o mesmo vídeo sai no próximo minuto."
                                                   if _copias_de(p) else ""))
        quando = datetime.fromisoformat(p.agendado_para)
        if quando <= datetime.now(settings().fuso):
            return voltar("/fila", "✅ Aprovado. O horário já passou, então ele vai ao ar no próximo minuto.")
        extra = " (🧪 modo teste ligado: vai ser só simulado)" if settings().modo_teste else ""
        return voltar("/fila", f"✅ Aprovado. Vai ao ar sozinho em {quando.strftime('%d/%m às %H:%M')}{extra}.")
    return voltar("/fila", "Feito ✅")


@app.get("/post/{pid}", response_class=HTMLResponse)
def editar_post(request: Request, pid: int, _=Depends(autenticar)):
    p = db.buscar(pid) or _404()
    slides = [Slide(**s) for s in p.conteudo.get("slides", [])]
    nome = pilares().get(p.pilar, {}).get("nome", p.pilar)
    return render(request, "post.html", "fila", f"Post #{p.id}", p=p, slides=slides, nome_pilar=nome)


@app.post("/post/{pid}")
async def salvar_post(request: Request, pid: int, _=Depends(autenticar)):
    p = db.buscar(pid) or _404()
    form = await request.form()
    acao = form.get("acao")
    if acao == "refazer_ia":
        em_fila(f"IA refazendo o post #{pid}", refazer_com_ia, p, form.get("instrucao", ""))
        return voltar(f"/post/{pid}", "A IA está criando uma nova versão. Atualize a página em ~1 minuto.")
    titulos, textos = form.getlist("slide_titulo"), form.getlist("slide_texto")
    falas = form.getlist("slide_fala") + [""] * len(titulos)
    antigos = p.conteudo.get("slides", [])
    slides = []
    for i, (t, x) in enumerate(zip(titulos, textos)):
        if t.strip():
            antigo = antigos[i] if i < len(antigos) else {}
            # mantém o que não aparece no formulário (busca de imagem, tipo da cena animada, números, itens...)
            slides.append({**antigo, "titulo": t.strip(), "texto": x.strip(), "fala": str(falas[i]).strip()})
    if not slides:
        return voltar(f"/post/{pid}", "Precisa ter pelo menos um texto.")
    p.conteudo["slides"] = slides
    p.conteudo["hashtags"] = str(form.get("hashtags", "")).split()
    p.legenda = str(form.get("legenda", ""))
    quando = str(form.get("quando", ""))
    if quando:
        p.agendado_para = datetime.fromisoformat(quando).replace(tzinfo=settings().fuso).isoformat()
    if p.pilar not in ("repost_autorizado", "meu_video"):  # vídeo seu não vira arte da IA
        c = conteudo_do_post(p)
        c.titulo = slides[0]["titulo"]
        p = await run_in_threadpool(renderizar, p, c)  # demora: o painel continua respondendo
    if acao == "salvar_aprovar":
        p.status, p.tentativas, p.erro = db.APROVADO, 0, ""
    db.salvar(p)
    if acao == "salvar_aprovar":
        aprovar_copias(p)
    return voltar(f"/post/{pid}", "Salvo e arte refeita ✅")


@app.post("/aprovar-todos")
def aprovar_todos(_=Depends(autenticar)):
    for p in db.listar(db.AGUARDANDO):
        if not p.revisao.startswith("REPROVADO") and p.pilar != "repost_autorizado":
            p.status = db.APROVADO
            db.salvar(p)
            aprovar_copias(p)
    return voltar("/fila", "Pendentes aprovados ✅")


@app.post("/refazer-fila")
def refazer_fila(com_ia: str | None = Form(None), _=Depends(autenticar)):
    from .orquestrador import refazer_fila as refazer
    em_fila("Refazendo os posts da fila com o visual atual", refazer, com_ia is not None)
    return voltar("/", "Refazendo a fila com o logo, as cores e a voz atuais. Atualize em alguns minutos.")


@app.post("/gerar")
def gerar(dia: str = Form(...), _=Depends(autenticar)):
    d = date.fromisoformat(dia)
    em_fila(f"Agentes produzindo o conteúdo de {d.strftime('%d/%m')}", gerar_dia, d)
    return voltar("/", "Os agentes começaram a trabalhar. Leva de 2 a 6 minutos (vídeos são a parte mais demorada). "
                       "Atualize a página: quando terminar, aparece o relatório “Última produção” aqui no Início.")


# ======================================================================
# Tendências
# ======================================================================
@app.get("/tendencias", response_class=HTMLResponse)
def tendencias(request: Request, _=Depends(autenticar)):
    from .agents import analista
    d = analista.dados()
    return render(request, "tendencias.html", "tendencias", "Tendências", itens=db.listar_tendencias(), agenda=agenda(),
                  campeoes=d["posts"][:9], analisado_em=d.get("atualizado_em", ""))


@app.post("/desempenho")
def atualizar_desempenho(_=Depends(autenticar)):
    from .agents import analista
    if not (settings().ig_user_id and settings().ig_token):
        return voltar("/tendencias", "Conecte o Instagram primeiro (Configurações).")
    em_segundo_plano("Analista lendo o desempenho dos posts do Instagram", analista.atualizar)
    return voltar("/tendencias", "Lendo likes e visualizações dos seus posts… atualize em 1 minuto.")


@app.post("/tendencias")
def cacar_agora(_=Depends(autenticar)):
    if not settings().tem_ia:
        return voltar("/tendencias", "O Caçador precisa de uma IA conectada: Claude ou Gemini (Configurações).")
    em_segundo_plano("Caçador pesquisando tendências na web", cacador.cacar)
    return voltar("/tendencias", "Pesquisando…")


# ======================================================================
# Marca e visual
# ======================================================================
@app.get("/marca", response_class=HTMLResponse)
def pagina_marca(request: Request, _=Depends(autenticar)):
    m = marca()
    v = m.get("visual", {})
    tem_logo = config.caminho(v.get("logo", "assets/logo.png")).exists()
    return render(request, "marca.html", "marca", "Marca", m=m, v=v, tem_logo=tem_logo)


@app.post("/marca")
async def salvar_marca(request: Request, _=Depends(autenticar)):
    f = await request.form()
    m = dict(marca())
    for campo in ("nome", "instagram", "site", "whatsapp", "descricao", "chamada_padrao", "tom_de_voz"):
        m[campo] = str(f.get(campo, "")).strip()
    for campo in ("publico_alvo", "servicos", "vantagens", "provas_sociais", "proibido"):
        m[campo] = _linhas(str(f.get(campo, "")))
    m["hashtags_base"] = [h if h.startswith("#") else f"#{h}" for h in str(f.get("hashtags_base", "")).split()]
    v = dict(m.get("visual", {}))
    for c in ("cor_primaria", "cor_secundaria", "cor_destaque", "cor_texto"):
        if re.fullmatch(r"#[0-9a-fA-F]{6}", str(f.get(c, ""))):
            v[c] = f.get(c)
    m["visual"] = v
    config.salvar_marca(m)
    return voltar("/marca", "Marca salva ✅ Os próximos posts já usam as novas informações.")


@app.post("/marca/logo")
async def enviar_logo(arquivo: UploadFile = File(...), _=Depends(autenticar)):
    try:
        _salvar_logo(Image.open(arquivo.file))
    except Exception:
        return voltar("/marca", "Arquivo de imagem inválido.")
    return voltar("/marca", "Logo atualizado ✅")


@app.post("/marca/logo/remover")
def remover_logo(_=Depends(autenticar)):
    (DIR_ASSETS_USUARIO / "logo.png").unlink(missing_ok=True)
    return voltar("/marca", "Logo removido.")


@app.get("/previa")
def previa(formato: str = "feed", titulo: str = "Quem pergunta mais, vende mais.", estilo: str = "",
           cor_primaria: str = "", cor_secundaria: str = "", cor_destaque: str = "", cor_texto: str = "",
           _=Depends(autenticar)):
    cores = {k: v for k, v in dict(cor_primaria=cor_primaria, cor_secundaria=cor_secundaria,
                                    cor_destaque=cor_destaque, cor_texto=cor_texto).items()
             if re.fullmatch(r"#[0-9a-fA-F]{6}", v)}
    formato = formato if formato in ("feed", "story", "carrossel") else "feed"
    estilo = estilo if estilo in designer.ESTILOS else ""
    foto = None
    if estilo == "foto":
        exemplos = sorted((settings().dir_dados / "banco").glob("*.jpg"))
        foto = exemplos[0] if exemplos else None
        if not foto and banco_imagens.disponivel():
            buscas = marca().get("visual", {}).get("buscas_padrao") or ["sales team"]
            foto = banco_imagens.buscar_foto(buscas[0])
    jpg = designer.previa(formato, titulo[:120], "Descubra a necessidade do cliente antes de falar de plano.", cores,
                          estilo, foto)
    return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# ======================================================================
# Agenda e tipos de conteúdo
# ======================================================================
@app.get("/agenda", response_class=HTMLResponse)
def pagina_agenda(request: Request, _=Depends(autenticar)):
    ag = {k: v for k, v in agenda().items() if k != "pilares"}
    ag["motion"] = config.config_motion()
    return render(request, "agenda.html", "agenda", "Agenda", agenda_json=json.dumps(ag, ensure_ascii=False),
                  pilares_json=json.dumps(pilares(), ensure_ascii=False), resumo=resumo_publicacoes())


def resumo_publicacoes() -> list[dict]:
    """Quantos posts saem por dia, semana e mês, por tipo (conta a agenda de verdade, dia a dia)."""
    from datetime import timedelta
    from .agents import estrategista
    inicio = datetime.now(settings().fuso).date()
    cont: dict[str, int] = {}
    for i in range(28):
        for p in estrategista.montar_grade(inicio + timedelta(days=i)):
            if p.plataforma != "instagram":
                chave = {"youtube": "▶️ YouTube Shorts", "tiktok": "🎵 TikTok"}[p.plataforma]
            elif p.formato == "reel":
                chave = "🎞️ Vídeo animado (motion)" if config.reel_animado(p.pilar, p.formato) else "🎬 Reels"
            else:
                chave = {"story": "📱 Stories", "carrossel": "🖼️ Feed (imagem/carrossel)",
                         "feed": "🖼️ Feed (imagem/carrossel)"}[p.formato]
            cont[chave] = cont.get(chave, 0) + 1
    ordem = ["🖼️ Feed (imagem/carrossel)", "📱 Stories", "🎬 Reels", "🎞️ Vídeo animado (motion)",
             "▶️ YouTube Shorts", "🎵 TikTok"]
    linhas = [{"tipo": k, "dia": round(cont[k] / 28, 1), "semana": round(cont[k] / 4, 1),
               "mes": round(cont[k] / 28 * 30)} for k in ordem if k in cont]
    linhas.append({"tipo": "Total", "dia": round(sum(cont.values()) / 28, 1), "semana": round(sum(cont.values()) / 4, 1),
                   "mes": round(sum(cont.values()) / 28 * 30)})
    return linhas


def _hora_ok(h: str) -> bool:
    return bool(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", h or ""))


@app.get("/meus-videos", response_class=HTMLResponse)
def pagina_meus_videos(request: Request, _=Depends(autenticar)):
    from . import meus_videos
    vaga = meus_videos.proxima_vaga()
    return render(request, "meus_videos.html", "meus_videos", "Meus vídeos", posts=meus_videos.meus_posts(),
                  vaga=datetime.fromisoformat(vaga).strftime("%d/%m às %H:%M") if vaga else "")


@app.post("/meus-videos")
def enviar_meu_video(arquivo: UploadFile = File(...), descricao: str = Form(""), modo: str = Form("vaga"),
                     quando: str = Form(""), _=Depends(autenticar)):
    from . import meus_videos
    try:
        origem = meus_videos.salvar_envio(arquivo.filename or "", arquivo.file)
    except ValueError as e:
        return voltar("/meus-videos", f"❌ {e}")
    if modo == "escolher":
        try:
            if datetime.fromisoformat(quando).replace(tzinfo=settings().fuso) < datetime.now(settings().fuso):
                origem.unlink(missing_ok=True)
                return voltar("/meus-videos", "❌ Esse dia e hora já passaram. Escolha um horário no futuro.")
        except ValueError:
            origem.unlink(missing_ok=True)
            return voltar("/meus-videos", "❌ Escolha o dia e a hora.")
    if modo not in ("vaga", "escolher", "agora"):
        modo = "vaga"
    em_segundo_plano(f"Preparando o seu vídeo ({arquivo.filename})", meus_videos.processar, origem, descricao,
                     modo, quando)
    return voltar("/meus-videos", "⏳ Recebido! A IA está assistindo e escrevendo a legenda. Acompanhe na barra lá em cima.")


@app.post("/agenda/recomendada")
def agenda_recomendada(_=Depends(autenticar)):
    """Aplica os dias/horários/quantidades recomendados (mantém os tipos que você criou e o resto da rotina)."""
    import copy
    rec = copy.deepcopy(config.AGENDA_RECOMENDADA)
    ag = dict(agenda())
    validos = set(pilares())
    for sec in rec["instagram"].values():
        for s in sec:
            if "pilares_rotativos" in s:
                s["pilares_rotativos"] = [x for x in s["pilares_rotativos"] if x in validos] or [next(iter(validos))]
            elif s.get("pilar") not in validos:
                s["pilar"] = next(iter(validos))
    ag["instagram"] = rec["instagram"]
    ag["motion"] = {**config.config_motion(), **rec["motion"]}
    for plat in ("youtube", "tiktok"):
        cfg = dict(ag.get(plat) or {})
        videos = [dict(v) for v in (cfg.get("videos") or [{"reaproveitar_reel": True}])][:1]
        videos[0]["horario"] = rec[plat]["horario"]
        cfg["videos"] = videos
        ag[plat] = cfg
    ag["hora_tendencias"], ag["hora_geracao"] = "12:00", "14:00"
    config.salvar_agenda(ag)
    agendador.reprogramar()
    return voltar("/agenda", "⭐ Agenda recomendada aplicada ✅ Veja abaixo quanto sai por dia, semana e mês.")


@app.post("/agenda")
def salvar_agenda(dados: str = Form(...), _=Depends(autenticar)):
    novo = json.loads(dados)
    ag = dict(agenda())
    for k in ("hora_tendencias", "hora_geracao", "horario_repost"):
        if _hora_ok(novo.get(k)):
            ag[k] = novo[k]
    if novo.get("frequencia_tendencias") in ("diaria", "semanal", "quinzenal", "mensal"):
        ag["frequencia_tendencias"] = novo["frequencia_tendencias"]
    validos = set(pilares())
    ig = novo.get("instagram", {})
    from .agents.estrategista import DIAS_SEMANA

    def dias(s):  # todos os dias marcados = vale todo dia (não guarda a lista)
        d = [x for x in DIAS_SEMANA if x in (s.get("dias") or DIAS_SEMANA)]
        return {} if len(d) == 7 else {"dias": d}
    ag["instagram"] = {
        "feed": [{"horario": s["horario"], **dias(s),
                  "pilares_rotativos": [x for x in s.get("pilares_rotativos", []) if x in validos]}
                 for s in ig.get("feed", []) if _hora_ok(s.get("horario")) and s.get("pilares_rotativos")],
        "reels": [{"horario": s["horario"], **dias(s),
                   "pilares_rotativos": [x for x in s.get("pilares_rotativos", []) if x in validos]}
                  for s in ig.get("reels", []) if _hora_ok(s.get("horario")) and s.get("pilares_rotativos")],
        "stories": [{"horario": s["horario"], **dias(s), "pilar": s["pilar"]}
                    for s in ig.get("stories", []) if _hora_ok(s.get("horario")) and s.get("pilar") in validos],
    }
    for sec in ag["instagram"].values():
        sec.sort(key=lambda s: s["horario"])
    mo = novo.get("motion")
    if isinstance(mo, dict):
        from .agents.estrategista import DIAS_SEMANA
        ag["motion"] = {"ativo": bool(mo.get("ativo")),
                        "todos_reels": bool(mo.get("todos_reels", True)), "legendas": bool(mo.get("legendas", True)),
                        "efeitos": bool(mo.get("efeitos", True)),
                        "ilustracoes": max(0, min(6, int(mo["ilustracoes"]))) if str(mo.get("ilustracoes", "")).isdigit()
                        else config.config_motion()["ilustracoes"],
                        "horario": mo["horario"] if _hora_ok(mo.get("horario")) else config.config_motion()["horario"],
                        "dias": [d for d in DIAS_SEMANA if d in (mo.get("dias") or [])],
                        "pilares_rotativos": [x for x in mo.get("pilares_rotativos", []) if x in validos]
                        or config.MOTION_PADRAO["pilares_rotativos"]}
    config.salvar_agenda(ag)
    agendador.reprogramar()
    return voltar("/agenda", "Agenda salva ✅")


def _chave(nome: str) -> str:
    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_") or "tipo"


def _pilares_em_uso() -> set[str]:
    ig = agenda().get("instagram", {})
    usados = {s.get("pilar") for s in ig.get("stories", [])}
    for sec in ("feed", "reels"):
        for s in ig.get(sec, []):
            usados.update(s.get("pilares_rotativos", []))
    return {u for u in usados if u}


@app.get("/tipos", response_class=HTMLResponse)
def pagina_tipos(request: Request, _=Depends(autenticar)):
    return render(request, "tipos.html", "tipos", "Tipos de conteúdo",
                  pilares_json=json.dumps(pilares(), ensure_ascii=False),
                  usados_json=json.dumps(sorted(_pilares_em_uso())))


@app.post("/tipos")
def salvar_tipos(dados: str = Form(...), _=Depends(autenticar)):
    novos: dict[str, dict] = {}
    for p in json.loads(dados):
        nome = str(p.get("nome", "")).strip()
        if not nome:
            continue
        chave = p.get("chave") or _chave(nome)
        while chave in novos:
            chave += "_2"
        novos[chave] = {"nome": nome, "carrossel": bool(p.get("carrossel")), "descricao": str(p.get("descricao", "")).strip()}
    for usado in _pilares_em_uso():  # não deixa apagar tipo que está na agenda
        novos.setdefault(usado, pilares().get(usado, {"nome": usado, "descricao": "", "carrossel": False}))
    ag = dict(agenda())
    ag["pilares"] = novos
    config.salvar_agenda(ag)
    return voltar("/tipos", "Tipos de conteúdo salvos ✅ Use-os na Agenda.")


# ======================================================================
# Configurações
# ======================================================================
def _vozes() -> dict:
    from .agents.locutor import VOZES_EDGE
    return VOZES_EDGE


def _musicas() -> list[str]:
    """Só as músicas que VOCÊ enviou (as trilhas originais aparecem separadas)."""
    return sorted(p.name for pasta in config.pastas_musicas()[:-1] for p in pasta.glob("*.mp3"))


def _trilhas() -> list[str]:
    return sorted(p.name for p in config.pastas_musicas()[-1].glob("*.mp3"))


@app.post("/ajustes/trilhas")
def criar_trilhas(refazer: str = Form(""), _=Depends(autenticar)):
    from .agents import compositor
    em_segundo_plano("Compositor criando as trilhas originais", compositor.criar_biblioteca, 2, bool(refazer))
    return voltar("/ajustes", "🎵 O Compositor começou a criar as trilhas (uns 2 minutos). Atualize a página depois.")


@app.get("/trilha/{nome}")
def ouvir_trilha(nome: str, _=Depends(autenticar)):
    from fastapi.responses import FileResponse
    arq = config.pastas_musicas()[-1] / Path(nome).name
    if not arq.exists():
        _404()
    return FileResponse(arq, media_type="audio/mpeg")


@app.get("/ajustes", response_class=HTMLResponse)
def pagina_ajustes(request: Request, teste: str = "", _=Depends(autenticar)):
    return render(request, "ajustes.html", "ajustes", "Configurações", musicas=_musicas(), trilhas=_trilhas(), vozes=_vozes(),
                  salvo_em=config.ajustes_salvos().get("_salvo_em", ""), teste=teste)


@app.post("/ajustes")
async def salvar_ajustes(request: Request, _=Depends(autenticar)):
    f = await request.form()
    novos = {k: str(f.get(k, "")).strip() for k in
             ("anthropic_api_key", "anthropic_model", "modo_ia", "ig_user_id", "ig_token", "ig_api_base", "url_publica",
              "fuso_horario", "pexels_api_key", "pixabay_api_key", "voz_provedor", "voz_nome", "voz_velocidade",
              "volume_musica", "elevenlabs_api_key", "elevenlabs_voz_id", "openai_api_key", "fonte_imagens", "imagens_ia_modo",
              "imagens_ia_modelo", "imagens_ia_qualidade", "imagens_ia_limite_dia", "gemini_api_key", "gemini_modelo",
              "ia_texto", "ia_pesquisa") if k in f}
    novos["modo_teste"] = "modo_teste" in f
    novos["aprovacao_manual"] = "aprovacao_manual" in f
    config.salvar_ajustes(novos)
    hora = datetime.now(settings().fuso).strftime("%H:%M")
    return voltar("/ajustes", f"✅ Configurações salvas às {hora}")


@app.get("/imagem-ia-teste")
def imagem_ia_teste(_=Depends(autenticar)):
    p = settings().dir_dados / "previa" / "imagem_ia_teste.jpg"
    if not p.exists():
        _404()
    return Response(p.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/voz/exemplo")
def voz_exemplo(_=Depends(autenticar)):
    from .agents import locutor
    if not locutor.ativo():
        return voltar("/ajustes", "❌ A voz está desligada ou falta a chave da ElevenLabs.")
    destino = settings().dir_dados / "previa" / "voz_exemplo.mp3"
    destino.unlink(missing_ok=True)
    nome = marca().get("nome", "E10 Educacional")
    feito = locutor.narrar(f"Seu time ainda vende megas? Então presta atenção nessa dica da {nome}. "
                           "Pare de falar de velocidade e mostre o que o cliente consegue fazer com a internet.", destino)
    if not feito:
        return voltar("/ajustes", "❌ Não consegui gerar a voz agora (veja os logs).")
    return Response(feito.read_bytes(), media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@app.post("/ajustes/testar", response_class=HTMLResponse)
def testar(request: Request, qual: str = Form(...), _=Depends(autenticar)):
    try:
        if qual == "claude":
            from .llm import HAIKU, _registrar_claude, cliente
            try:  # teste com o modelo mais barato
                r = cliente().messages.create(model=HAIKU, max_tokens=200,
                                              messages=[{"role": "user", "content": "Responda só: Conectado à E10!"}])
            except Exception as e:
                uso.registrar("claude", HAIKU, "teste", ok=False, erro=str(e))
                raise
            _registrar_claude(r, HAIKU, "teste")
            resultado = "✅ Claude respondeu: " + "".join(b.text for b in r.content if b.type == "text")
        elif qual == "gemini":
            from .llm import gemini
            if not settings().gemini_api_key:
                resultado = "❌ Falta a chave do Gemini"
            else:
                try:
                    resposta = gemini("Responda em uma linha.", "Diga só: Gemini conectado à E10!", tarefa="teste")
                except Exception as e:
                    uso.registrar("gemini", settings().gemini_modelo, "teste", ok=False, erro=str(e))
                    raise
                resultado = "✅ Gemini respondeu: " + resposta[:200]
        elif qual == "imagem_ia":
            from .agents import ilustrador
            ok, msg = ilustrador.testar()
            resultado = (f"✅ {msg} Veja: /imagem-ia-teste" if ok else f"❌ OpenAI: {msg}")
        elif qual == "pexels":
            from .agents import banco_imagens
            foto = banco_imagens.buscar_foto("sales team meeting")
            if not banco_imagens.disponivel():
                resultado = "❌ Nenhuma chave de banco de imagens configurada (Pixabay ou Pexels)"
            else:
                resultado = (f"✅ Banco de imagens funcionando ({', '.join(banco_imagens.fornecedores())}) — foto de teste baixada"
                             if foto else "❌ Não consegui buscar fotos (confira a chave)")
        else:
            from .platforms.instagram import Instagram
            ig = Instagram()
            conta = ig._req("GET", ig.user, fields="username,followers_count,media_count")
            resultado = f"✅ Instagram conectado: @{conta.get('username')} · {conta.get('followers_count')} seguidores"
    except Exception as e:  # noqa: BLE001
        resultado = f"❌ Falhou: {e}"
    return render(request, "ajustes.html", "ajustes", "Configurações", musicas=_musicas(), trilhas=_trilhas(), vozes=_vozes(),
                  salvo_em=config.ajustes_salvos().get("_salvo_em", ""), teste=resultado)


@app.post("/ajustes/instagram", response_class=HTMLResponse)
def conectar_instagram(request: Request, token: str = Form(""), meta_app_id: str = Form(""),
                       meta_app_secret: str = Form(""), ig_conta_id: str = Form(""), _=Depends(autenticar)):
    from .platforms.instagram import descobrir_conta
    if meta_app_id.strip() or meta_app_secret.strip():
        config.salvar_ajustes({"meta_app_id": meta_app_id.strip(), "meta_app_secret": meta_app_secret.strip()})
    if not token.strip():
        return voltar("/ajustes", "❌ O token chegou vazio. Cole o token no campo e clique em Conectar Instagram.")
    try:
        conta = descobrir_conta(token, ig_id=ig_conta_id) if ig_conta_id.strip() else descobrir_conta(token)
    except Exception as e:  # noqa: BLE001
        return render(request, "ajustes.html", "ajustes", "Configurações", musicas=_musicas(), trilhas=_trilhas(), vozes=_vozes(),
                  salvo_em=config.ajustes_salvos().get("_salvo_em", ""),
                      teste=f"❌ Não consegui conectar: {e}")
    permanente = conta.pop("permanente", True)
    config.salvar_ajustes({"ig_token": "".join(token.split()), **conta, "ig_token_renovado_em": datetime.now(settings().fuso).isoformat()})
    aviso = "" if permanente else (" ⚠️ Atenção: esse token (EAA) vence em cerca de 1 hora. Preencha o ID do app e a "
                                   "chave secreta do app e conecte de novo para ele ficar permanente.")
    return voltar("/ajustes", f"Instagram conectado: @{conta['ig_username']} ✅{aviso}")


@app.post("/ajustes/musica")
async def enviar_musica(arquivo: UploadFile = File(...), _=Depends(autenticar)):
    nome = _chave(Path(arquivo.filename or "musica").stem) + ".mp3"
    destino = DIR_ASSETS_USUARIO / "musicas" / nome
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(await arquivo.read())
    return voltar("/ajustes", "Música enviada ✅")


@app.post("/ajustes/musica/apagar")
def apagar_musica(nome: str = Form(...), _=Depends(autenticar)):
    (DIR_ASSETS_USUARIO / "musicas" / Path(nome).name).unlink(missing_ok=True)
    return voltar("/ajustes", "Música apagada.")


# ======================================================================
# YouTube e TikTok
# ======================================================================
_estados_oauth: dict[str, tuple[str, float]] = {}


def _novo_estado(plataforma: str) -> str:
    import time
    agora = time.time()
    for k, (_, t) in list(_estados_oauth.items()):
        if agora - t > 1800:
            _estados_oauth.pop(k, None)
    st = secrets.token_urlsafe(16)
    _estados_oauth[st] = (plataforma, agora)
    return st


def _estado_ok(st: str, plataforma: str) -> bool:
    v = _estados_oauth.pop(st or "", None)
    return bool(v and v[0] == plataforma)


def redirect_youtube() -> str:
    from urllib.parse import urlparse
    u = settings().url_publica
    if u.startswith("https://"):
        return f"{u}/youtube/callback"
    porta = urlparse(u).port or 80
    return f"http://localhost:{porta}/youtube/callback"  # o Google só aceita http em "localhost"


def redirect_tiktok() -> str:
    return f"{settings().url_publica}/tiktok/callback"


def _slot(plat: str) -> dict:
    cfg = agenda().get(plat, {}) or {}
    videos = cfg.get("videos") or cfg.get("shorts") or [{}]
    return {"ativo": bool(cfg.get("ativo")), "horario": videos[0].get("horario", "19:00")}


def _salvar_slot(plat: str, ativo: bool, horario: str) -> None:
    ag = dict(agenda())
    atual = _slot(plat)
    ag[plat] = {"ativo": ativo, "videos": [{"horario": horario if _hora_ok(horario) else atual["horario"],
                                            "reaproveitar_reel": True}]}
    config.salvar_agenda(ag)


@app.get("/canais", response_class=HTMLResponse)
def canais(request: Request, _=Depends(autenticar)):
    return render(request, "canais.html", "canais", "YouTube e TikTok", yt=_slot("youtube"), tt=_slot("tiktok"),
                  yt_redirect=redirect_youtube(), tt_redirect=redirect_tiktok())


@app.post("/canais/youtube")
async def canais_youtube(request: Request, _=Depends(autenticar)):
    from .platforms import youtube
    f = await request.form()
    acao = f.get("acao")
    if acao == "desconectar":
        config.apagar_ajustes("youtube_refresh_token", "youtube_canal")
        _salvar_slot("youtube", False, str(f.get("horario", "")))
        return voltar("/canais", "YouTube desconectado.")
    novos = {"youtube_privacidade": str(f.get("privacidade", "public"))}
    for campo in ("youtube_client_id", "youtube_client_secret"):  # só troca se colou algo (avançado)
        if str(f.get(campo, "")).strip():
            novos[campo] = str(f.get(campo)).strip()
    config.salvar_ajustes(novos)
    _salvar_slot("youtube", "ativo" in f, str(f.get("horario", "")))
    if acao in ("conectar", "conectar_web"):
        if not (settings().youtube_client_id and settings().youtube_client_secret):
            return voltar("/canais", "❌ Falta o app do Google (ID do cliente e chave secreta). Veja “Configuração do app do Google”.")
        if acao == "conectar_web":  # jeito antigo: app do tipo "Aplicativo da Web"
            return RedirectResponse(youtube.url_autorizacao(redirect_youtube(), _novo_estado("youtube")), status_code=303)
        try:
            _login_youtube.clear()
            _login_youtube.update(youtube.iniciar_codigo())
        except Exception as e:  # noqa: BLE001
            return voltar("/canais", f"❌ Não consegui começar a conexão: {e}")
        return RedirectResponse("/canais/youtube/conectar", status_code=303)
    return voltar("/canais", f"✅ YouTube salvo às {datetime.now(settings().fuso).strftime('%H:%M')}")


_login_youtube: dict = {}  # login por código em andamento


@app.get("/canais/youtube/conectar", response_class=HTMLResponse)
def youtube_conectar(request: Request, _=Depends(autenticar)):
    import time
    if not _login_youtube or time.time() > _login_youtube["expira"]:
        return voltar("/canais", "O código expirou. Clique em Conectar YouTube de novo.")
    return render(request, "youtube_codigo.html", "canais", "Conectar YouTube", login=_login_youtube)


@app.get("/canais/youtube/status")
def youtube_status(_=Depends(autenticar)):
    """O navegador pergunta a cada poucos segundos se a conexão terminou."""
    import time
    from .platforms import youtube
    if not _login_youtube:
        return {"estado": "erro", "msg": "Nenhuma conexão em andamento. Clique em Conectar YouTube."}
    if time.time() > _login_youtube["expira"]:
        _login_youtube.clear()
        return {"estado": "erro", "msg": "O código expirou. Clique em Conectar YouTube de novo."}
    try:
        r = youtube.verificar_codigo(_login_youtube["device_code"])
    except Exception as e:  # noqa: BLE001
        _login_youtube.clear()
        return {"estado": "erro", "msg": f"Não consegui conectar: {e}"}
    if r is None:
        return {"estado": "esperando"}
    _login_youtube.clear()
    return {"estado": "ok", "msg": f"✅ YouTube conectado: {r['canal']}"}


def _concluir(plat: str, code: str, state: str) -> RedirectResponse:
    from .platforms import tiktok, youtube
    if not code or not _estado_ok(state, plat):
        return voltar("/canais", "❌ Login expirado ou inválido. Clique em conectar de novo.")
    try:
        if plat == "youtube":
            r = youtube.trocar_codigo(code, redirect_youtube())
            return voltar("/canais", f"✅ YouTube conectado: {r['canal']}")
        r = tiktok.trocar_codigo(code, redirect_tiktok())
        return voltar("/canais", f"✅ TikTok conectado: @{r['usuario']}")
    except Exception as e:  # noqa: BLE001
        return voltar("/canais", f"❌ Não consegui conectar: {e}")


@app.get("/youtube/callback")
def youtube_callback(code: str = "", state: str = "", error: str = "", _=Depends(autenticar)):
    if error:
        return voltar("/canais", f"❌ Google: {error}")
    return _concluir("youtube", code, state)


@app.post("/canais/youtube/codigo")
def youtube_codigo_colado(endereco: str = Form(...), _=Depends(autenticar)):
    from urllib.parse import parse_qs, urlparse
    q = parse_qs(urlparse(endereco.strip()).query)
    return _concluir("youtube", q.get("code", [""])[0], q.get("state", [""])[0])


@app.post("/canais/tiktok")
async def canais_tiktok(request: Request, _=Depends(autenticar)):
    from .platforms import tiktok
    f = await request.form()
    acao = f.get("acao")
    if acao == "desconectar":
        config.apagar_ajustes("tiktok_refresh_token", "tiktok_usuario")
        _salvar_slot("tiktok", False, str(f.get("horario", "")))
        return voltar("/canais", "TikTok desconectado.")
    config.salvar_ajustes({"tiktok_client_key": str(f.get("tiktok_client_key", "")).strip(),
                           "tiktok_client_secret": str(f.get("tiktok_client_secret", "")).strip()})
    _salvar_slot("tiktok", "ativo" in f, str(f.get("horario", "")))
    if acao == "conectar":
        if not (settings().tiktok_client_key and settings().tiktok_client_secret):
            return voltar("/canais", "❌ Preencha o Client key e o Client secret antes de conectar.")
        return RedirectResponse(tiktok.url_autorizacao(redirect_tiktok(), _novo_estado("tiktok")), status_code=303)
    return voltar("/canais", f"✅ TikTok salvo às {datetime.now(settings().fuso).strftime('%H:%M')}")


@app.get("/tiktok/callback")
def tiktok_callback(code: str = "", state: str = "", error: str = "", error_description: str = "",
                    _=Depends(autenticar)):
    if error:
        return voltar("/canais", f"❌ TikTok: {error_description or error}")
    return _concluir("tiktok", code, state)


def _404():
    raise HTTPException(404, "Não encontrado")
