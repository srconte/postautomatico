"""Busca no YouTube: só entra o que pode ser usado, com crédito, link do jogo e download de verdade (servidor local)."""
import functools
import http.server
import json
import threading
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from cortes import busca, config, db, midia, oficina, publicador, radar, seletor, youtube
from cortes.web import app

LIVRE, FECHADO, PARCEIRO = "livre000001", "fechado0001", "parceiro001"
CANAL = "UC" + "p" * 22
PAIS = {"UC" + "e" * 22: "US", "UC" + "n" * 22: ""}


def item(vid, licenca="youtube", canal="UC" + "x" * 22, duracao="PT25M", views=9000, descricao=""):
    return {"id": vid, "snippet": {"title": f"Blox Fruits insano {vid}", "channelTitle": "Canal do Zé", "channelId": canal,
                                   "description": descricao, "publishedAt": "2026-12-20T10:00:00Z",
                                   "thumbnails": {"medium": {"url": "https://i.ytimg.com/x.jpg"}}},
            "statistics": {"viewCount": str(views)}, "contentDetails": {"duration": duracao},
            "status": {"license": licenca, "privacyStatus": "public"}}


ITENS = {LIVRE: item(LIVRE, "creativeCommon", descricao="Jogue: https://www.roblox.com/pt/games/2753915549/Blox-Fruits?x=1, valeu"),
         FECHADO: item(FECHADO, views=999999), PARCEIRO: item(PARCEIRO, canal=CANAL),
         "curtinho001": item("curtinho001", "creativeCommon", duracao="PT40S"),
         "ingles00001": item("ingles00001", "creativeCommon")}
ITENS["ingles00001"]["snippet"]["defaultAudioLanguage"] = "en"
ITENS["deforaduvid"] = item("deforaduvid", "creativeCommon", canal="UC" + "e" * 22)     # canal dos EUA, título só com o nome do jogo
ITENS["semprovas01"] = item("semprovas01", "creativeCommon", canal="UC" + "n" * 22)     # nada diz que é brasileiro: fica de fora


@pytest.fixture(autouse=True)
def yt(monkeypatch):
    pedidos = []

    def r(req):
        u, q = str(req.url), req.url.params
        pedidos.append(req)
        if "oauth2" in u:
            return httpx.Response(200, json={"access_token": "t"})
        if "/search" in u:
            ids = (LIVRE, "curtinho001", "ingles00001", "deforaduvid", "semprovas01") if q.get("videoLicense") == "creativeCommon" else (FECHADO, LIVRE)
            return httpx.Response(200, json={"items": [{"id": {"videoId": i}} for i in ids]})
        if "/playlistItems" in u:
            assert q["playlistId"] == "UU" + CANAL[2:]
            return httpx.Response(200, json={"items": [{"contentDetails": {"videoId": PARCEIRO}}]})
        if "/channels" in u and q["part"] == "snippet,statistics":
            return httpx.Response(200, json={"items": [{"id": i, "snippet": {"country": PAIS.get(i, "BR")}, "statistics": {"subscriberCount": "2000"}} for i in q["id"].split(",")]})
        if "/channels" in u:
            return httpx.Response(200, json={"items": [{"id": CANAL, "snippet": {"title": "Parceiro|BR"}}] if q.get("forHandle") == "@parceiro" else []})
        return httpx.Response(200, json={"items": [ITENS[i] for i in q["id"].split(",") if i in ITENS]})
    original = httpx.Client
    monkeypatch.setattr(youtube.httpx, "Client", lambda **k: original(transport=httpx.MockTransport(r)))
    monkeypatch.setattr(busca.roblox, "nome_do_jogo", lambda link, http=None: "Blox Fruits" if link else "")
    config.salvar_ajustes({"youtube_client_id": "i", "youtube_client_secret": "s", "youtube_refresh_token": "r", "baixar_youtube": True})
    return pedidos


def test_so_aparece_o_que_pode_ser_usado():
    r = busca.procurar("blox")
    assert [x["id"] for x in r["videos"]] == [LIVRE]
    assert [x["id"] for x in r["pedir"]] == [FECHADO]       # estourando, mas depende de autorização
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


def test_busca_pelos_jogos_em_alta_e_ordena_pela_forca():
    assert busca.termos() == ["roblox gameplay"]
    radar._arquivo().write_text('{"quando": "", "shorts": [], "jogos": [{"nome": "Blox Fruits", "link": "L"}, {"nome": "Brookhaven", "link": "X"}]}')
    config.salvar_ajustes({"busca_palavras": "roblox terror"})
    assert busca.termos() == ["roblox terror", "roblox Blox Fruits", "roblox Brookhaven"]
    base = {"views": 10_000, "por_dia": 1000, "inscritos": 1_000_000, "likes": 100, "comentarios": 0, "jogo_nome": ""}
    normal = busca.forca(base, {"Blox Fruits"})
    assert busca.forca({**base, "inscritos": 1000}, set()) > normal                    # canal pequeno com vídeo que estourou
    assert busca.forca({**base, "por_dia": 90_000}, set()) > normal
    assert busca.forca({**base, "jogo_nome": "Blox Fruits"}, {"Blox Fruits"}) == pytest.approx(normal + 10, abs=0.11)
    maximo = busca.forca({"views": 10**8, "por_dia": 10**7, "inscritos": 10, "likes": 10**8, "comentarios": 0, "jogo_nome": "a"}, {"a"})
    assert maximo == 100


@pytest.fixture
def ia(monkeypatch):
    """IA de mentira para o piloto. Mude resposta[...] para testar as recusas."""
    config.salvar_ajustes({"anthropic_api_key": "a"})
    resposta = {"ordem": [0], "nota": 90, "publicar": True, "chamadas": []}

    def falso(sistema, pedido, formato, tarefa="leve"):
        resposta["chamadas"].append(formato.__name__)
        if formato is busca.Preferidos:
            return formato(ordem=resposta["ordem"])
        if formato is seletor.Conferencia:
            return formato(pode_publicar=resposta["publicar"], problema="" if resposta["publicar"] else "aparece um telefone")
        if formato is seletor.Escolha:
            return formato(cortes=[seletor.Escolhido(
                candidato=0, inicio=a, fim=a + 14, climax=a + 12, abrir_pelo_climax=False, layout="cheio", foco_x=0.5, gancho="Olha isso",
                titulo=f"Corte {a}", descricao="Quase.", hashtags=[], textos_na_tela=[], narracao=[], nota=n)
                for a, n in ((8, resposta["nota"]), (33, 40))])
        return seletor.Camera(tem_camera=False, x=0, y=0, w=0, h=0)
    for m in (busca, seletor):
        monkeypatch.setattr(m, "gerar_estruturado", falso)
    return resposta


PILOTO = {"busca_automatica": True, "aprovar_cortes": False, "modo_teste": False, "canal_confirmado": True, "publico": "geral"}


def test_piloto_espera_o_que_falta(ia, yt):
    assert busca.automatico() is None                       # desligado de fábrica
    for falta, texto in (({"canal_confirmado": False}, "canal"), ({"publico": ""}, "crianças"), ({"modo_teste": True}, "modo teste")):
        config.salvar_ajustes({**PILOTO, **falta})
        assert texto in busca.falta_para_ligar() and busca.automatico() is None
    assert not [p for p in yt if "/search" in str(p.url)]   # nem gastou cota
    config.salvar_ajustes(PILOTO)
    assert busca.falta_para_ligar() == "" and busca.automatico().opcoes["auto"]


def test_piloto_descansa_com_agenda_cheia_bloqueio_ou_limite(ia, yt):
    config.salvar_ajustes(PILOTO)
    cheio = [db.salvar(db.Corte(video_id=9, inicio=0, fim=20, status=db.APROVADO, agendado_para=q)) for q in publicador.proximas_vagas(6)]
    assert busca.automatico() is None
    for c in cheio:
        db.apagar(c)
    v = db.salvar(db.Video(nome="x", status=db.ERRO, erro="O YouTube bloqueou o download porque", opcoes={"auto": True}))
    assert busca.automatico() is None and "Instale o ajudante" in busca.situacao()["texto"]
    db.apagar(v)
    for i in range(busca.MAX_POR_DIA):
        db.marcar_fonte(f"x{i}")
    assert busca.automatico() is None
    assert not [p for p in yt if "/search" in str(p.url)]


def test_piloto_varia_as_pessoas(ia):
    config.salvar_ajustes(PILOTO)

    def x(n, canal, jogo="Blox Fruits"):
        return {"id": f"video{n:06d}", "canal_id": canal, "segundos": 900, "licenca": "creativeCommon", "titulo": "t", "descricao": "",
                "canal": canal, "por_dia": 1, "forca": 100 - n, "jogo_nome": jogo}

    def ja_peguei(canal, dias=0, jogo="Blox Fruits"):
        db.salvar(db.Video(nome="v", status=db.PRONTO, jogo_nome=jogo, opcoes={"yt": "y", "canal": canal},
                           criado_em=(db.agora() - timedelta(days=dias, minutes=5)).isoformat()))
    lista = [x(0, "A"), x(1, "A"), x(2, "B"), x(3, "C", "Doors")]
    ia["ordem"] = [0, 1, 2, 3]

    def escolhe():
        return busca._melhor([dict(v) for v in lista])["canal_id"]
    assert escolhe() == "A"                                 # ninguém apareceu ainda: vai o melhor
    ja_peguei("A")
    assert escolhe() == "C"                                 # B e C nunca apareceram, e o jogo de C também não
    ja_peguei("B", dias=3), ja_peguei("C", dias=2), ja_peguei("C", dias=3), ja_peguei("A")
    lista.pop()
    assert escolhe() == "B"
    lista.pop()
    assert busca._melhor(lista) is None         # só sobrou A, que já teve 2 hoje
    assert [v["canal_id"] for v in busca._misturar([x(i, "A") for i in range(6)] + [x(9, "B")])] == list("AAAABAA")


def test_piloto_nao_insiste_no_que_a_ia_recusou(ia, yt):
    config.salvar_ajustes(PILOTO)
    ia["ordem"] = []
    assert busca.automatico() is None and "Continuo procurando" in busca.situacao()["texto"] and len(ia["chamadas"]) == 1
    for _ in range(30):
        assert busca.automatico() is None
    assert len(ia["chamadas"]) == 1 and "limite" in busca.situacao()["texto"]
    assert len([p for p in yt if "/search" in str(p.url)]) == busca.BUSCAS_POR_DIA


def test_piloto_insiste_com_outras_palavras_ate_achar(ia, monkeypatch):
    config.salvar_ajustes(PILOTO)
    radar._arquivo().write_text('{"quando": "", "shorts": [], "jogos": [{"nome": "Doors", "link": "L"}, {"nome": "Brookhaven", "link": "X"}]}')
    pedidos, achar, original = [], [], youtube.YouTube.detalhes

    def gravacoes(self, palavras, desde, livres=True):
        pedidos.append((palavras, (datetime.now(timezone.utc) - desde).days))
        return original(self, [LIVRE]) if len(pedidos) in achar else []
    monkeypatch.setattr(youtube.YouTube, "gravacoes", gravacoes)
    achar.append(8)
    assert busca.automatico() is None and len(pedidos) == busca.TENTATIVAS_POR_HORA
    v = busca.automatico()                                  # na hora seguinte, continua e acha
    assert v.opcoes["yt"] == LIVRE and len(pedidos) == 8 and len(set(pedidos)) == 8
    assert pedidos[:2] == [("roblox Doors", 30), ("roblox Brookhaven", 30)] and "Canal do Zé" in busca.situacao()["texto"]
    db.apagar(v)
    todas = busca._consultas()
    assert len(todas) == len(set(todas)) == 3 * 12 and {d for _, d in todas} == {30, 365, 1500}
    g = {**busca._garimpo(), "dia": "2020-01-01", "buscas": 60}   # virou o dia: volta aos jogos do momento e segue de onde parou
    (config.DIR_DADOS / "garimpo.json").write_text(json.dumps(g))
    busca.automatico()
    assert pedidos[8:10] == pedidos[:2] and pedidos[10] == todas[6]


def test_piloto_pula_video_que_saiu_do_ar(ia, monkeypatch):
    config.salvar_ajustes(PILOTO)
    chamadas = []

    def pedir(vid, auto=False):
        chamadas.append(vid)
        raise ValueError("privado")
    monkeypatch.setattr(busca, "pedir", pedir)
    assert busca.automatico() is None and chamadas == [LIVRE] and db.fonte_usada(LIVRE)


def test_piloto_no_modo_eu_aprovo_nao_agenda(ia):
    config.salvar_ajustes({**PILOTO, "aprovar_cortes": True, "publico": "", "canal_confirmado": False})
    assert busca.automatico() is not None
    for i in range(busca.ESTOQUE):
        db.salvar(db.Corte(video_id=9, inicio=0, fim=20, status=db.AGUARDANDO))
    db.apagar(db.videos()[0])
    assert busca.automatico() is None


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


def rodar_piloto(servidor, monkeypatch):
    monkeypatch.setattr(busca, "ENDERECO", servidor + "gameplay.mp4?v=")
    config.salvar_ajustes({**PILOTO, "transcricao": "nao"})
    v = busca.automatico()
    while oficina.trabalhar_uma_vez():
        pass
    assert db.video(v.id).status == db.PRONTO, db.video(v.id).erro
    return db.cortes(video_id=v.id)


def test_piloto_do_video_em_alta_ao_agendamento(servidor, monkeypatch, ia):
    lista = rodar_piloto(servidor, monkeypatch)
    assert [c.nota for c in lista] == [90]                  # o de nota 40 nem foi montado
    c = lista[0]
    assert c.status == db.APROVADO and c.agendado_para > db.agora().isoformat()
    assert "Canal do Zé" in c.credito and c.jogo_link.endswith("Blox-Fruits") and "Conferencia" in ia["chamadas"]


def test_piloto_segura_o_que_a_conferencia_reprova(servidor, monkeypatch, ia):
    ia["publicar"] = False
    c = rodar_piloto(servidor, monkeypatch)[0]
    assert c.status == db.AGUARDANDO and "aparece um telefone" in c.erro and not c.agendado_para


def test_na_duvida_nao_posta(monkeypatch, tmp_path):
    c = db.Corte(video_id=1, inicio=0, fim=20, duracao=20, nota=90)
    assert "sem IA" in seletor.conferir(c, tmp_path / "x.mp4", [])
    config.salvar_ajustes({"anthropic_api_key": "a"})
    assert "não respondeu" in seletor.conferir(c, tmp_path / "nao_existe.mp4", [])
    c.nota = 50
    assert "abaixo" in seletor.conferir(c, tmp_path / "x.mp4", [])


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
        assert "esperando você" in web.post("/buscar", data={"acao": "automatico", "modo": "tudo"}).text
        assert config.settings().piloto and not config.settings().modo_teste
        assert "Piloto automático" in web.get("/").text
        web.post("/buscar", data={"acao": "automatico", "modo": "desligado"})
        assert not config.settings().piloto and config.settings().aprovar_cortes
        v = db.videos()[0]
        c = db.salvar(db.Corte(video_id=v.id, inicio=0, fim=20, status=db.AGUARDANDO, jogo_nome="Errado"))
        web.post(f"/video/{v.id}/jogo", data={"jogo_link": "https://www.roblox.com/games/123456/Outro", "jogo_nome": "Outro"})
        assert (db.corte(c.id).jogo_nome, db.corte(c.id).jogo_link) == ("Outro", "https://www.roblox.com/games/123456/Outro")
