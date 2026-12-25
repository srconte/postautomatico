"""Barra de progresso, Gemini lotado, repescagem e arte completa feita pelo GPT."""
import base64
import io
import json
from datetime import date

import httpx
from PIL import Image

from e10post import agendador, config, llm, progresso
from e10post.agents import ilustrador


def _png(cor=(200, 40, 40)) -> str:
    b = io.BytesIO()
    Image.new("RGB", (1024, 1536), cor).save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


def test_progresso_conta_etapas():
    progresso.iniciar("Teste", 4)
    progresso.etapa("item 1", 0)
    progresso.detalhe("animando", 0.5)
    e = progresso.ler()
    assert e["ativo"] and e["porcentagem"] == 12 and e["detalhe"] == "animando"
    progresso.etapa("item 3", 2)
    assert progresso.ler()["porcentagem"] == 50
    progresso.terminar("✅ pronto")
    e = progresso.ler()
    assert not e["ativo"] and e["porcentagem"] == 100 and e["etapa"] == "✅ pronto"


def test_gerar_dia_atualiza_progresso_e_rota():
    from e10post.orquestrador import gerar_dia
    gerar_dia(date(2030, 6, 4), incluir_passados=True)
    e = progresso.ler()
    assert not e["ativo"] and e["porcentagem"] == 100 and "posts criados" in e["etapa"]
    from fastapi.testclient import TestClient
    from e10post.web import app
    r = TestClient(app).get("/progresso", auth=("admin", "teste"))
    assert r.status_code == 200 and r.json()["porcentagem"] == 100


def test_gemini_lotado_tenta_de_novo(monkeypatch):
    config.salvar_ajustes({"gemini_api_key": "g", "gemini_modelo": "gemini-x"})
    monkeypatch.setattr(llm, "ESPERAS_GEMINI", (0.01, 0.01, 0.01))
    vezes = []

    def r(req):
        vezes.append(1)
        if len(vezes) < 3:
            return httpx.Response(503, json={"error": {"message": "This model is currently experiencing high demand."}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
    cliente = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(llm.httpx, "Client", lambda *a, **k: cliente)
    assert llm.gemini("s", "p") == "ok" and len(vezes) == 3


def test_repescagem_so_quando_faltou(monkeypatch):
    chamadas = []
    monkeypatch.setattr(agendador, "gerar_dia", lambda d: chamadas.append(d) or [])
    alvo = agendador.amanha()
    from e10post import orquestrador
    monkeypatch.setattr(orquestrador, "ultima_producao",
                        lambda: {"dia": alvo.isoformat(), "itens": [{"situacao": "criado"}]})
    agendador.repescar()
    assert chamadas == []
    monkeypatch.setattr(orquestrador, "ultima_producao",
                        lambda: {"dia": alvo.isoformat(), "itens": [{"situacao": "erro"}]})
    agendador.repescar()
    assert chamadas == [alvo]


def test_direcao_de_arte_varia_na_semana():
    nomes = {ilustrador.escolher_direcao(date(2031, 1, 6 + i), "feed")[0] for i in range(7)}
    assert len(nomes) == 7
    d = date(2031, 1, 6)
    assert len({ilustrador.escolher_direcao(d, f)[0] for f in ("feed", "story", "carrossel")}) == 3


def test_arte_completa_pelo_gpt_so_com_logo(monkeypatch):
    config.salvar_ajustes({"openai_api_key": "sk", "fonte_imagens": "ia", "imagens_ia_limite_dia": "20",
                           "imagens_ia_qualidade": "low", "imagens_ia_modo": "arte"})
    pedidos = []

    def r(req):
        pedidos.append(json.loads(req.content))
        return httpx.Response(200, json={"data": [{"b64_json": _png()}]})
    cliente = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(ilustrador.httpx, "Client", lambda *a, **k: cliente)
    from e10post.orquestrador import gerar_dia
    posts = [p for p in gerar_dia(date(2030, 6, 5), incluir_passados=True)
             if p.formato in ("feed", "story", "carrossel")]
    assert posts and pedidos
    assert all(p.conteudo["estilo_arte"].startswith("Arte completa") for p in posts)
    video = [p for p in pedidos if p["prompt"].startswith("Key frame of an animated")]  # desenhos do Reel do dia
    artes = [p for p in pedidos if p not in video]
    assert video and len(artes) == len(posts)
    assert all("NO text" in p["prompt"] for p in video) and all(p["quality"] == "medium" for p in pedidos)
    assert all('EXACTLY as given' in p["prompt"] and "internet" in p["prompt"] for p in artes)
    feed = next((p for p in posts if p.formato == "feed"), posts[0])
    img = Image.open(config.settings().dir_midia / feed.midias[0])
    assert img.size in ((1080, 1350), (1080, 1920))
    # o meio da arte é da IA (vermelho), não um fundo do designer
    assert img.getpixel((img.width // 2, img.height // 2))[0] > 150


def test_post_sem_midia_vira_erro_e_pode_refazer(monkeypatch):
    from e10post import db, orquestrador
    real = orquestrador.renderizar

    def quebra(post, conteudo):
        raise RuntimeError("ffmpeg caiu")
    monkeypatch.setattr(orquestrador, "renderizar", quebra)
    orquestrador.gerar_dia(date(2030, 6, 11), incluir_passados=True)
    falhos = [p for p in db.listar(limite=500) if p.agendado_para.startswith("2030-06-11") and not p.midias
              and p.plataforma == "instagram"]
    assert falhos and all(p.status == db.ERRO and "ffmpeg caiu" in p.erro for p in falhos)
    from fastapi.testclient import TestClient
    from e10post.web import app
    html = TestClient(app).get("/fila", auth=("admin", "teste")).text
    assert "Tentar criar de novo" in html
    # na repescagem, o post sem mídia é refeito (sem duplicar)
    monkeypatch.setattr(orquestrador, "renderizar", real)
    orquestrador.gerar_dia(date(2030, 6, 11), incluir_passados=True)
    depois = [db.buscar(p.id) for p in falhos]
    assert all(p.midias and p.status != db.ERRO for p in depois)
    assert len([p for p in db.listar(limite=500) if p.agendado_para.startswith("2030-06-11")
                and p.plataforma == "instagram"]) == len({p.agendado_para + p.formato for p in db.listar(limite=500)
                                                          if p.agendado_para.startswith("2030-06-11")
                                                          and p.plataforma == "instagram"})


def test_agenda_por_dia_e_recomendada():
    from datetime import timedelta
    from fastapi.testclient import TestClient
    from e10post.agents import estrategista
    from e10post.web import app
    c = TestClient(app)
    r = c.post("/agenda/recomendada", auth=("admin", "teste"), follow_redirects=False)
    assert r.status_code == 303
    ag = config.agenda()
    assert ag["instagram"]["feed"][0]["dias"] == ["seg", "ter", "qua", "qui"]
    config.salvar_agenda({**ag, "youtube": {**ag["youtube"], "ativo": True}})
    seg = date(2031, 3, 3)
    semana = [estrategista.montar_grade(seg + timedelta(i)) for i in range(7)]
    feed = [sum(p.formato in ("feed", "carrossel") for p in g) for g in semana]
    yt = [sum(p.plataforma == "youtube" for p in g) for g in semana]
    assert feed == [1, 1, 1, 1, 0, 0, 0]
    assert yt == [0, 1, 1, 1, 1, 0, 0]  # YouTube só nos dias que têm Reel
    assert sum(p.formato == "story" for p in semana[6]) == 0 and sum(p.formato == "story" for p in semana[5]) == 1
    # salvar pela tela mantém os dias
    dados = json.dumps({**ag, "instagram": {**ag["instagram"], "feed": [
        {"horario": "12:00", "dias": ["seg", "qua"], "pilares_rotativos": ["frase_vendas"]}]}})
    c.post("/agenda", auth=("admin", "teste"), data={"dados": dados})
    assert config.agenda()["instagram"]["feed"][0]["dias"] == ["seg", "qua"]
    assert "Usar a agenda recomendada" in c.get("/agenda", auth=("admin", "teste")).text


def test_refazer_post_que_nunca_teve_roteiro():
    from e10post import db, orquestrador
    p = db.salvar(db.Post(plataforma="instagram", formato="reel", pilar="dica_vendas_video",
                          agendado_para="2030-07-03T18:30:00-03:00", titulo="Reel – recontato",
                          conteudo={"tema": "recontato"}, status=db.ERRO, erro="Nenhuma cena para o vídeo"))
    novo = orquestrador.refazer_midia(p)
    assert novo.conteudo.get("slides") and any(m.endswith(".mp4") for m in novo.midias)
    assert novo.status != db.ERRO and not novo.erro


def test_rejeitar_apaga_post_e_copias():
    from fastapi.testclient import TestClient
    from e10post import db
    from e10post.orquestrador import gerar_dia
    from e10post.web import app
    ag = config.agenda()
    config.salvar_agenda({**ag, "youtube": {"ativo": True, "videos": [{"horario": "19:00", "reaproveitar_reel": True}]}})
    posts = gerar_dia(date(2030, 8, 7), incluir_passados=True)
    reel = next(p for p in posts if p.plataforma == "instagram" and p.formato == "reel")
    copia = next(p for p in posts if p.plataforma == "youtube")
    arq = config.settings().dir_midia / reel.midias[0]
    assert arq.exists()
    r = TestClient(app).post(f"/post/{reel.id}/rapido", auth=("admin", "teste"), data={"acao": "rejeitar"},
                             follow_redirects=False)
    assert r.status_code == 303
    assert db.buscar(reel.id) is None and db.buscar(copia.id) is None and not arq.exists()
    config.salvar_agenda(ag)


def test_publica_uma_vez_so_e_copia_vai_junto(monkeypatch):
    import threading
    import time
    from fastapi.testclient import TestClient
    from e10post import db
    from e10post.agents import publicador
    from e10post.orquestrador import gerar_dia
    from e10post.platforms import ResultadoPublicacao
    from e10post.web import app
    ag = config.agenda()
    config.salvar_agenda({**ag, "youtube": {"ativo": True, "videos": [{"horario": "19:00", "reaproveitar_reel": True}]}})
    posts = gerar_dia(date(2030, 9, 4), incluir_passados=True)
    reel = next(p for p in posts if p.plataforma == "instagram" and p.formato == "reel")
    copia = next(p for p in posts if p.plataforma == "youtube")
    assert copia.status == db.AGUARDANDO
    envios = []

    class Lento:
        def publicar(self, *a, **k):
            envios.append(1)
            time.sleep(0.3)
            return ResultadoPublicacao(id_externo="x1", link="")
    monkeypatch.setattr(publicador, "obter", lambda plat: Lento())
    c = TestClient(app)
    c.post(f"/post/{reel.id}/rapido", auth=("admin", "teste"), data={"acao": "aprovar"})
    assert db.buscar(copia.id).status == db.APROVADO  # aprovar o Reel aprova o YouTube
    # agendador e botão ao mesmo tempo: só um envia
    p1, p2 = db.buscar(reel.id), db.buscar(reel.id)
    t = threading.Thread(target=publicador.publicar_post, args=(p1,))
    t.start()
    time.sleep(0.05)
    publicador.publicar_post(p2)
    t.join()
    assert len(envios) == 1 and db.buscar(reel.id).status == db.PUBLICADO
    r = c.post(f"/post/{reel.id}/rapido", auth=("admin", "teste"), data={"acao": "agora"}, follow_redirects=False)
    assert "j%C3%A1" in r.headers["location"] and len(envios) == 1
    config.salvar_agenda(ag)


def test_reel_publicado_vai_para_o_youtube(monkeypatch):
    from e10post import db
    from e10post.agents import publicador
    from e10post.platforms import ResultadoPublicacao
    config.salvar_ajustes({"youtube_refresh_token": "r"})
    ag = config.agenda()
    config.salvar_agenda({**ag, "youtube": {"ativo": False, "videos": [{"horario": "23:59", "reaproveitar_reel": True}]}})
    from e10post.orquestrador import gerar_dia
    reel = next(p for p in gerar_dia(date(2030, 10, 2), incluir_passados=True)
                if p.plataforma == "instagram" and p.formato == "reel")
    assert not [p for p in db.listar(limite=500) if p.conteudo.get("copia_do_post") == reel.id]
    plats = []

    class Ok:
        def __init__(self, plat): self.plat = plat
        def publicar(self, *a, **k):
            plats.append(self.plat)
            return ResultadoPublicacao(id_externo=f"{self.plat}1", link="")
    monkeypatch.setattr(publicador, "obter", lambda plat: Ok(plat))
    assert db.aprovar(reel.id)
    publicador.publicar_post(db.buscar(reel.id))
    publicador.publicar_pendentes()
    assert plats[0] == "instagram" and "youtube" in plats
    copias = [p for p in db.listar(limite=500) if p.conteudo.get("copia_do_post") == reel.id]
    assert [(c.plataforma, c.status) for c in copias] == [("youtube", db.PUBLICADO)]
    from fastapi.testclient import TestClient
    from e10post.web import app
    html = TestClient(app).get("/fila?status=publicado", auth=("admin", "teste")).text
    assert "▶️ YouTube:" in html and "✅ publicado" in html
    config.salvar_agenda(ag)
