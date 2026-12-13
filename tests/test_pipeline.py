import dataclasses
import json
import subprocess
from datetime import date

import httpx

from e10post import db
from e10post.agents import estrategista, publicador
from e10post.config import settings
from e10post.orquestrador import gerar_dia, importar_reposts
from e10post.platforms.instagram import Instagram


def test_grade_do_dia_segue_agenda():
    g = estrategista.montar_grade(date(2026, 12, 16))  # quarta
    formatos = [p.formato for p in g]
    assert formatos.count("story") == 3
    assert formatos.count("reel") == 1
    assert sum(f in ("feed", "carrossel") for f in formatos) == 1


def test_gera_dia_completo_com_midias():
    posts = gerar_dia(date(2030, 1, 9), incluir_passados=True)
    assert len(posts) == 5
    for p in posts:
        assert p.status == db.AGUARDANDO  # aprovação manual ligada
        for m in p.midias:
            assert (settings().dir_midia / m).exists()
    reel = next(p for p in posts if p.formato == "reel")
    mp4 = settings().dir_midia / next(m for m in reel.midias if m.endswith(".mp4"))
    dur = float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)]))
    assert dur > 5
    # rodar de novo não duplica
    assert gerar_dia(date(2030, 1, 9), incluir_passados=True) == []


def test_publicacao_modo_teste():
    p = gerar_dia(date(2030, 1, 8), incluir_passados=True)[0]
    p.status = db.APROVADO
    db.salvar(p)
    p = publicador.publicar_post(p)
    assert p.status == db.PUBLICADO and p.id_externo.startswith("teste-")


def test_repost_exige_credito():
    pasta = settings().dir_dados / "repost_autorizado"
    (pasta / "sem_credito.mp4").write_bytes(b"x")
    (pasta / "ok.mp4").write_bytes(b"x")
    (pasta / "ok.txt").write_text("@criador\nVídeo incrível", encoding="utf-8")
    criados = importar_reposts(date(2030, 1, 9))
    assert len(criados) == 1
    assert "@criador" in criados[0].legenda and criados[0].status == db.AGUARDANDO
    assert (pasta / "sem_credito.mp4").exists()


def test_instagram_carrossel_fluxo_api(monkeypatch):
    """Simula a Graph API e confere a sequência de chamadas do carrossel."""
    chamadas = []

    def responder(req: httpx.Request):
        q = dict(req.url.params)
        chamadas.append((req.method, req.url.path, q))
        if req.url.path.endswith("/media") and req.method == "POST":
            return httpx.Response(200, json={"id": f"c{len(chamadas)}"})
        if req.url.path.endswith("/media_publish"):
            return httpx.Response(200, json={"id": "M1"})
        if q.get("fields") == "permalink":
            return httpx.Response(200, json={"permalink": "https://instagram.com/p/x"})
        return httpx.Response(200, json={"status_code": "FINISHED"})

    ig = Instagram()
    ig.user, ig.token = "123", "tok"
    ig.http = httpx.Client(transport=httpx.MockTransport(responder))
    pasta = settings().dir_midia / "teste"
    pasta.mkdir(parents=True, exist_ok=True)
    arquivos = []
    for i in range(3):
        f = pasta / f"{i}.jpg"
        f.write_bytes(b"x")
        arquivos.append(f)

    real = dataclasses.replace(settings(), modo_teste=False)
    monkeypatch.setattr("e10post.platforms.instagram.settings", lambda: real)
    r = ig.publicar("carrossel", arquivos, "legenda")

    assert r.id_externo == "M1" and r.link.endswith("/p/x")
    criacoes = [q for m, path, q in chamadas if m == "POST" and path.endswith("/media")]
    assert [c.get("is_carousel_item") for c in criacoes[:3]] == ["true"] * 3
    assert criacoes[0]["image_url"] == "https://exemplo.com/midia/teste/0.jpg"
    assert criacoes[3]["media_type"] == "CAROUSEL" and criacoes[3]["children"].count(",") == 2


def test_painel_protegido_e_midia_publica():
    from fastapi.testclient import TestClient
    from e10post.web import app

    A = ("admin", "teste")
    with TestClient(app) as c:
        assert c.get("/").status_code == 401
        for url in ("/", "/fila", "/fila?status=publicado", "/tendencias", "/marca", "/agenda", "/tipos", "/ajustes"):
            r = c.get(url, auth=A)
            assert r.status_code == 200, url
        p = db.listar()[0]
        assert c.get(f"/midia/{p.midias[0]}").status_code == 200  # sem senha (Meta baixa daqui)
        r = c.post(f"/post/{p.id}/rapido", data={"acao": "aprovar"}, auth=A, follow_redirects=False)
        assert r.status_code == 303 and db.buscar(p.id).status == db.APROVADO
        assert c.get(f"/post/{p.id}", auth=A).status_code == 200
        assert c.get("/previa?formato=story&cor_primaria=%23ff0000", auth=A).headers["content-type"] == "image/jpeg"


def test_editar_post_refaz_arte():
    from fastapi.testclient import TestClient
    from e10post.web import app

    p = next(x for x in db.listar() if x.formato == "feed")
    antes = (settings().dir_midia / p.midias[0]).stat().st_mtime_ns
    with TestClient(app) as c:
        r = c.post(f"/post/{p.id}", auth=("admin", "teste"), follow_redirects=False, data={
            "acao": "salvar_aprovar", "slide_titulo": ["Título novo"], "slide_texto": ["apoio"],
            "legenda": "Legenda nova", "hashtags": "#a #b", "quando": "2030-02-01T10:15"})
    assert r.status_code == 303
    p = db.buscar(p.id)
    assert p.titulo == "Título novo" and p.legenda == "Legenda nova" and p.status == db.APROVADO
    assert p.agendado_para.startswith("2030-02-01T10:15") and p.conteudo["hashtags"] == ["#a", "#b"]
    assert (settings().dir_midia / p.midias[0]).stat().st_mtime_ns != antes


def test_personalizacao_pelo_painel():
    from fastapi.testclient import TestClient
    from e10post.config import agenda, marca, pilares
    from e10post.web import app

    A = ("admin", "teste")
    with TestClient(app) as c:
        r = c.post("/marca", auth=A, follow_redirects=False, data={
            "nome": "E10 Teste", "servicos": "Curso A\nCurso B\n", "hashtags_base": "e10 #vendas",
            "cor_primaria": "#112233", "cor_secundaria": "#445566", "cor_destaque": "#778899", "cor_texto": "#ffffff"})
        assert r.status_code == 303
        assert marca()["nome"] == "E10 Teste" and marca()["servicos"] == ["Curso A", "Curso B"]
        assert marca()["hashtags_base"] == ["#e10", "#vendas"] and marca()["visual"]["cor_primaria"] == "#112233"

        tipos = [{"chave": k, **v} for k, v in pilares().items()] + [{"nome": "Depoimento de cliente", "descricao": "x"}]
        c.post("/tipos", auth=A, data={"dados": json.dumps(tipos)})
        assert "depoimento_de_cliente" in pilares()

        ag = {"hora_tendencias": "18:00", "hora_geracao": "21:30", "horario_repost": "22:00", "instagram": {
            "feed": [{"horario": "09:00", "pilares_rotativos": ["depoimento_de_cliente", "inexistente"]}],
            "reels": [], "stories": [{"horario": "25:00", "pilar": "frase_vendas"}, {"horario": "10:00", "pilar": "frase_vendas"}]}}
        c.post("/agenda", auth=A, data={"dados": json.dumps(ag)})
        a = agenda()
        assert a["hora_geracao"] == "21:30"
        assert a["instagram"]["feed"] == [{"horario": "09:00", "pilares_rotativos": ["depoimento_de_cliente"]}]
        assert a["instagram"]["stories"] == [{"horario": "10:00", "pilar": "frase_vendas"}]
        assert len(estrategista.montar_grade(date(2031, 1, 1))) == 2

        c.post("/ajustes", auth=A, data={"modo_teste": "on", "ig_user_id": "999"})
        assert settings().ig_user_id == "999" and settings().modo_teste and not settings().aprovacao_manual


def test_estrategista_usa_radar_de_tendencias(monkeypatch):
    import dataclasses
    from e10post import db
    from e10post.agents import estrategista, redator
    from e10post.config import settings
    db.salvar_tendencia({"titulo": "Técnico mostra erro na instalação", "url": "https://ex.com/viral1",
                         "plataforma": "tiktok", "por_que_viralizou": "humor", "ideia_e10": "erros na venda",
                         "formato_viral": "POV + lista de 3 erros"})
    tid = next(t["id"] for t in db.tendencias_recentes() if t["url"] == "https://ex.com/viral1")
    real = dataclasses.replace(settings(), anthropic_api_key="x")
    monkeypatch.setattr(estrategista, "settings", lambda: real)
    pedidos = []

    def falso(sistema, pedido, formato, esforco="medium", **k):
        pedidos.append(pedido)
        return estrategista.PlanoDoDia(itens=[estrategista.TemaEscolhido(indice=0, tema="3 erros", angulo="POV",
                                                                         tendencia_id=tid)])
    monkeypatch.setattr(estrategista, "gerar_estruturado", falso)
    grade = estrategista.planejar(date(2030, 4, 2))
    assert "POV + lista de 3 erros" in pedidos[0] and f"[id {tid}]" in pedidos[0]
    alvo = [p for p in grade if not p.reaproveitar][0]
    assert "POV + lista de 3 erros" in alvo.inspiracao and alvo.referencia == "https://ex.com/viral1"

    capturado = []
    monkeypatch.setattr(redator, "settings", lambda: real)
    monkeypatch.setattr(redator, "gerar_estruturado", lambda s, p, f, **k: capturado.append(p) or
                        redator.Conteudo(titulo="t", slides=[redator.Slide(titulo="a")], legenda="l", hashtags=[]))
    redator.escrever(alvo)
    assert "ESTRUTURA" in capturado[0] and "POV + lista de 3 erros" in capturado[0]


def test_editar_reel_mantem_fala():
    from fastapi.testclient import TestClient
    from e10post.web import app
    p = next(x for x in gerar_dia(date(2030, 4, 3), incluir_passados=True) if x.formato == "reel")
    with TestClient(app) as c:
        n = len(p.conteudo["slides"])
        c.post(f"/post/{p.id}", auth=("admin", "teste"), data={
            "acao": "salvar", "slide_titulo": [f"T{i}" for i in range(n)], "slide_texto": ["x"] * n,
            "slide_fala": [f"fala {i}" for i in range(n)], "legenda": "l", "hashtags": ""})
    from e10post import db
    novo = db.buscar(p.id)
    assert [s["fala"] for s in novo.conteudo["slides"]] == [f"fala {i}" for i in range(n)]


def test_analista_ranqueia_e_estrategista_remodela_campeao(monkeypatch):
    from e10post import config as cfg
    from e10post.agents import analista
    cfg.salvar_ajustes({"ig_user_id": "1784", "ig_token": "tok", "ig_api_base": "https://graph.facebook.com/v23.0"})

    def r(req):
        if req.url.path.endswith("/1784/media"):
            return httpx.Response(200, json={"data": [
                {"id": "m1", "caption": "Dica fraca", "media_type": "IMAGE", "like_count": 3, "comments_count": 0},
                {"id": "m2", "caption": "3 erros que matam a venda de fibra", "media_type": "VIDEO",
                 "media_product_type": "REELS", "like_count": 400, "comments_count": 35, "permalink": "https://ig/m2"}]})
        if req.url.path.endswith("/m2/insights"):
            return httpx.Response(200, json={"data": [{"name": "views", "values": [{"value": 52000}]}]})
        return httpx.Response(400, json={"error": {"message": "sem insights"}})
    itens = analista.atualizar(httpx.Client(transport=httpx.MockTransport(r)))
    assert [i["id"] for i in itens] == ["m2", "m1"] and itens[0]["views"] == 52000
    assert analista.campeoes()[0]["legenda"].startswith("3 erros")

    real = dataclasses.replace(settings(), anthropic_api_key="x")
    monkeypatch.setattr(estrategista, "settings", lambda: real)
    pedidos = []

    def falso(sistema, pedido, formato, esforco="medium", **k):
        pedidos.append(pedido)
        return estrategista.PlanoDoDia(itens=[estrategista.TemaEscolhido(indice=0, tema="t", angulo="a", campeao="c1")])
    monkeypatch.setattr(estrategista, "gerar_estruturado", falso)
    grade = estrategista.planejar(date(2030, 4, 9))
    assert "CAMPEÕES DA E10" in pedidos[0] and "52000 views" in pedidos[0] and "PRIORIDADE" in pedidos[0]
    alvo = [p for p in grade if not p.reaproveitar][0]
    assert alvo.inspiracao.startswith("REMODELAR") and "3 erros" in alvo.inspiracao
