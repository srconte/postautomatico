"""Busca no YouTube: só entra o que pode ser usado, com crédito, link do jogo e download de verdade (servidor local)."""
import functools
import http.server
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from cortes import busca, config, db, midia, oficina, radar, seletor, youtube
from cortes.web import app

LIVRE, FECHADO, PARCEIRO = "livre000001", "fechado0001", "parceiro001"
CANAL = "UC" + "p" * 22


def item(vid, licenca="youtube", canal="UC" + "x" * 22, duracao="PT25M", views=9000, descricao=""):
    return {"id": vid, "snippet": {"title": f"Blox Fruits insano {vid}", "channelTitle": "Canal do Zé", "channelId": canal,
                                   "description": descricao, "publishedAt": "2026-12-20T10:00:00Z",
                                   "thumbnails": {"medium": {"url": "https://i.ytimg.com/x.jpg"}}},
            "statistics": {"viewCount": str(views)}, "contentDetails": {"duration": duracao},
            "status": {"license": licenca, "privacyStatus": "public"}}


ITENS = {LIVRE: item(LIVRE, "creativeCommon", descricao="Jogue: https://www.roblox.com/pt/games/2753915549/Blox-Fruits?x=1, valeu"),
         FECHADO: item(FECHADO, views=999999), PARCEIRO: item(PARCEIRO, canal=CANAL),
         "curtinho001": item("curtinho001", "creativeCommon", duracao="PT40S")}


@pytest.fixture(autouse=True)
def yt(monkeypatch):
    pedidos = []

    def r(req):
        u, q = str(req.url), req.url.params
        pedidos.append(req)
        if "oauth2" in u:
            return httpx.Response(200, json={"access_token": "t"})
        if "/search" in u:
            assert q["videoLicense"] == "creativeCommon"
            return httpx.Response(200, json={"items": [{"id": {"videoId": i}} for i in (LIVRE, FECHADO, "curtinho001")]})
        if "/playlistItems" in u:
            assert q["playlistId"] == "UU" + CANAL[2:]
            return httpx.Response(200, json={"items": [{"contentDetails": {"videoId": PARCEIRO}}]})
        if "/channels" in u:
            return httpx.Response(200, json={"items": [{"id": CANAL, "snippet": {"title": "Parceiro|BR"}}] if q.get("forHandle") == "@parceiro" else []})
        return httpx.Response(200, json={"items": [ITENS[i] for i in q["id"].split(",") if i in ITENS]})
    original = httpx.Client
    monkeypatch.setattr(youtube.httpx, "Client", lambda **k: original(transport=httpx.MockTransport(r)))
    monkeypatch.setattr(busca.roblox, "nome_do_jogo", lambda link, http=None: "Blox Fruits" if link else "")
    config.salvar_ajustes({"youtube_client_id": "i", "youtube_client_secret": "s", "youtube_refresh_token": "r", "baixar_youtube": True})
    return pedidos


def test_so_aparece_o_que_pode_ser_usado():
    assert [x["id"] for x in busca.procurar("blox")["videos"]] == [LIVRE]
    busca.autorizar("https://www.youtube.com/@parceiro")
    assert busca.canais() == [{"id": CANAL, "nome": "Parceiro BR"}]
    assert {x["id"]: x["motivo"] for x in busca.procurar("blox")["videos"]} == {LIVRE: "Creative Commons", PARCEIRO: "canal autorizado"}


def test_a_licenca_e_conferida_de_novo_na_hora_de_baixar():
    with pytest.raises(ValueError, match="não é Creative Commons"):
        busca.pedir(f"https://www.youtube.com/watch?v={FECHADO}&t=10")
    with pytest.raises(ValueError, match="não é Creative Commons"):
        busca.pedir(PARCEIRO)
    v = busca.pedir(f"https://youtu.be/{LIVRE}")
    assert v.jogo_nome == "Blox Fruits" and v.jogo_link == "https://www.roblox.com/games/2753915549/Blox-Fruits"
    assert "Canal do Zé" in v.credito and f"youtu.be/{LIVRE}" in v.credito and "CC BY" in v.credito
    with pytest.raises(ValueError, match="já está na fila"):
        busca.pedir(LIVRE)
    config.salvar_ajustes({"baixar_youtube": False})
    with pytest.raises(ValueError, match="Ligue primeiro"):
        busca.pedir(LIVRE)


def test_link_do_jogo_pelo_nome_no_titulo():
    radar._arquivo().write_text('{"quando": "", "jogos": [{"nome": "Blox Fruits", "link": "L"}, {"nome": "Blox", "link": "X"}], "shorts": []}')
    assert busca._jogo({"descricao": "", "titulo": "BLOX FRUITS insano"}) == ("Blox Fruits", "L")
    assert busca._jogo({"descricao": "", "titulo": "outra coisa"}) == ("", "")


def test_ids_de_video():
    for ok in (LIVRE, f"https://youtu.be/{LIVRE}?t=3", f"https://m.youtube.com/watch?app=x&v={LIVRE}", f"youtube.com/live/{LIVRE}"):
        assert busca.id_do_video(ok) == LIVRE
    for ruim in ("", "--exec=rm", "https://youtube.com/@canal", "https://golpe.com/x"):
        with pytest.raises(ValueError):
            busca.id_do_video(ruim)


def test_automatico_faz_um_por_dia_e_nao_repete():
    assert busca.automatico() is None                       # desligado de fábrica
    config.salvar_ajustes({"busca_automatica": True})
    assert busca.automatico().opcoes["yt"] == LIVRE
    db.apagar(db.videos()[0])
    assert busca.automatico() is None                       # já usado
    busca.autorizar("@parceiro")
    for i in range(busca.ESTOQUE):
        db.salvar(db.Corte(video_id=9, inicio=0, fim=20, status=db.AGUARDANDO))
    assert busca.automatico() is None                       # estoque cheio


@pytest.fixture
def servidor(gameplay):
    class Quieto(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quieto, directory=gameplay.parent))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}/"
    s.shutdown()


def test_baixa_corta_e_poe_o_credito(servidor, monkeypatch):
    monkeypatch.setattr(busca, "ENDERECO", servidor + "gameplay.mp4?v=")
    monkeypatch.setattr(seletor, "quantidade", lambda v: 1)
    v = busca.pedir(LIVRE)
    while oficina.trabalhar_uma_vez():
        pass
    v = db.video(v.id)
    assert v.status == db.PRONTO, v.erro
    assert v.largura == 640 and oficina.fonte(v).name == "original.mp4" and v.tamanho > 0
    c = db.cortes(video_id=v.id)[0]
    texto = youtube.descricao_final(c)
    assert "🎥 Gravação: “Blox Fruits insano" in texto and "roblox.com/games/2753915549" in texto


def test_bloqueio_do_youtube_vira_aviso_e_da_para_tentar_de_novo(monkeypatch):
    chamadas = []
    monkeypatch.setattr(busca, "_rodar", lambda *a: chamadas.append(a) or "ERROR: Sign in to confirm you’re not a bot")
    v = busca.pedir(LIVRE)
    oficina.trabalhar_uma_vez()
    v = db.video(v.id)
    assert v.status == db.ERRO and "bloqueou o download" in v.erro and len(chamadas) == 1   # não insiste contra o bloqueio
    with TestClient(app) as web:
        web.auth = ("admin", "teste")
        assert "Tentar de novo" in web.get(f"/video/{v.id}").text


def test_sem_espaco_nao_baixa(monkeypatch):
    monkeypatch.setattr(busca.shutil, "disk_usage", lambda p: type("D", (), {"free": config.FOLGA_DISCO + 1})())
    with pytest.raises(midia.ErroVideo, match="sem espaço"):
        busca.baixar(db.Video(nome="x", opcoes={"yt": LIVRE}), config.DIR_DADOS)


def test_painel_da_busca():
    config.salvar_ajustes({"baixar_youtube": False})
    with TestClient(app) as web:
        web.auth = ("admin", "teste")
        assert "Antes de ligar" in web.get("/buscar").text
        web.post("/buscar", data={"acao": "ligar"})
        assert "Baixar e cortar" in web.post("/buscar", data={"acao": "procurar", "palavras": "blox"}).text
        assert "não é Creative Commons" in web.post("/buscar", data={"acao": "baixar", "video": FECHADO}).text
        assert "Na fila" in web.post("/buscar", data={"acao": "baixar", "video": LIVRE}).text
        v = db.videos()[0]
        c = db.salvar(db.Corte(video_id=v.id, inicio=0, fim=20, status=db.AGUARDANDO, jogo_nome="Errado"))
        web.post(f"/video/{v.id}/jogo", data={"jogo_link": "https://www.roblox.com/games/123456/Outro", "jogo_nome": "Outro"})
        assert (db.corte(c.id).jogo_nome, db.corte(c.id).jogo_link) == ("Outro", "https://www.roblox.com/games/123456/Outro")
