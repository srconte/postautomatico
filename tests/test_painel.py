"""Painel: envio em pedaços, senha, edição."""
import re

import pytest
from fastapi.testclient import TestClient

from cortes import config, db, oficina, roblox
from cortes.web import app


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(roblox, "nome_do_jogo", lambda link, http=None: "Blox Fruits" if link else "")
    with TestClient(app) as c:
        c.auth = ("admin", "teste")
        yield c


def enviar(web, arq, chave="ab12cd34", **form):
    dados = arq.read_bytes()
    pos = web.post("/envio/inicio", data={"nome": arq.name, "tamanho": len(dados), "chave": chave}).json()["pos"]
    while pos < len(dados):
        pos = web.put(f"/envio/{chave}?pos={pos}", content=dados[pos:pos + 300_000]).json()["pos"]
    return web.post(f"/envio/{chave}/fim", data={"nome": arq.name, "tamanho": len(dados), "legendas": "1", **form}).json()


def test_tudo_pede_senha():
    with TestClient(app) as c:
        for url in ("/", "/enviar", "/cortes", "/canal", "/ajustes", "/em-alta", "/resultados", "/buscar", "/progresso", "/video/1", "/corte/1"):
            assert c.get(url).status_code == 401, url
        assert c.post("/envio/inicio", data={}).status_code == 401 and c.put("/envio/ab12cd34?pos=0").status_code == 401


def test_envio_retoma_de_onde_parou(web, gameplay):
    dados = gameplay.read_bytes()
    base = {"nome": "g.mp4", "tamanho": len(dados), "chave": "ab12cd34"}
    assert web.post("/envio/inicio", data=base).json() == {"pos": 0}
    assert web.put("/envio/ab12cd34?pos=0", content=dados[:1000]).json() == {"pos": 1000}
    r = web.put("/envio/ab12cd34?pos=0", content=dados[:1000])         # pedaço repetido não duplica
    assert r.status_code == 409 and r.json() == {"pos": 1000}
    assert web.post("/envio/inicio", data=base).json() == {"pos": 1000}  # voltou depois de cair
    assert "não terminou" in web.post("/envio/ab12cd34/fim", data=base).json()["erro"]
    assert "ir" in enviar(web, gameplay, jogo_link="https://www.roblox.com/games/2753915549/x?a=1", quantidade="5")
    v = db.videos()[0]
    assert v.status == db.NA_FILA and v.jogo_nome == "Blox Fruits" and v.jogo_link.endswith("/x") and v.opcoes["quantidade"] == 5
    assert oficina.fonte(v).read_bytes() == dados


def test_envio_recusa_o_que_nao_serve(web, gameplay, tmp_path, monkeypatch):
    assert "Formato" in web.post("/envio/inicio", data={"nome": "x.exe", "tamanho": 1, "chave": "ab12cd34"}).json()["erro"]
    assert web.post("/envio/inicio", data={"nome": "x.mp4", "tamanho": 1, "chave": "../../etc"}).status_code == 400
    falso = tmp_path / "falso.mp4"
    falso.write_bytes(b"nao sou video" * 50)
    assert "Não consegui ler" in enviar(web, falso, "ff12cd34")["erro"]
    assert "não é do Roblox" in enviar(web, gameplay, "aa12cd34", jogo_link="https://golpe.com/games/1")["erro"]
    monkeypatch.setattr("cortes.web.shutil.disk_usage", lambda p: type("D", (), {"free": 10 ** 9, "total": 1})())
    assert "Não cabe" in web.post("/envio/inicio", data={"nome": "x.mp4", "tamanho": 9, "chave": "bb12cd34"}).json()["erro"]
    assert not db.videos()


def test_outro_site_nao_manda_no_painel(web):
    r = web.post("/ajustes", data={}, headers={"sec-fetch-site": "cross-site"})
    assert r.status_code == 403


def pronto(video, **k):
    p = oficina.pasta(video.id) / "corte_1.mp4"
    p.write_bytes(b"0123456789")
    return db.salvar(db.Corte(**{**dict(video_id=video.id, inicio=10, fim=30, climax=20, titulo="<b>Oi</b>", gancho="Olha",
                                        arquivo=oficina.rel(p), status=db.AGUARDANDO, nota=80, duracao=20), **k}))


def formulario(c, **k):
    return {"titulo": c.titulo, "descricao": c.descricao, "jogo_nome": c.jogo_nome, "jogo_link": c.jogo_link, "hashtags": "",
            "inicio": "0:10.0", "fim": "0:30.0", "layout": c.layout, "foco_x": "0.5", "gancho": c.gancho, "legendas": "1",
            "pular_parado": "1", "acao": "salvar", **k}


def test_paginas_abrem_com_conteudo(web, video):
    c = pronto(video)
    feito = pronto(video, titulo="Publicado", status=db.PUBLICADO, id_externo="abc", link="https://youtube.com/shorts/abc",
                   publicado_em=db.agora().isoformat(), views=12345)
    pronto(video, titulo="Quebrou", status=db.ERRO, arquivo="", erro="motivo do erro")
    for url in ("/", "/enviar", "/cortes", "/cortes?aba=publicados", "/cortes?aba=erro", "/cortes?aba=nada", "/canal", "/ajustes",
                "/em-alta", "/resultados", "/buscar", f"/video/{video.id}", f"/corte/{c.id}", f"/corte/{feito.id}"):
        r = web.get(url)
        assert r.status_code == 200, url
        assert "<b>Oi</b>" not in r.text, url    # título vindo da IA não vira código na página
    assert "12.345" in web.get("/resultados").text and "motivo do erro" in web.get("/cortes?aba=erro").text


def test_previa_toca_sem_senha_so_com_link_assinado(web, video):
    pronto(video)
    link = re.search(r'src="(/m/[^"?]+)', web.get("/cortes").text)[1]
    with TestClient(app) as anonimo:
        r = anonimo.get(link, headers={"range": "bytes=2-4"})
        assert r.status_code == 206 and r.content == b"234"
        assinatura = link.split("/")[2]
        assert anonimo.get(f"/m/{assinatura}/{video.id:05d}/original.mp4").status_code == 404
        assert anonimo.get(f"/m/{'0' * 32}/{video.id:05d}/corte_1.mp4").status_code == 404


def test_editar_texto_nao_remonta_e_mudar_tempo_remonta(web, video):
    c = pronto(video)
    web.post(f"/corte/{c.id}", data=formulario(c, titulo="Novo título"))
    c = db.corte(c.id)
    assert c.titulo == "Novo título" and c.status == db.AGUARDANDO
    r = web.post(f"/corte/{c.id}", data=formulario(c, fim="0:25.0", acao="aprovar"))
    c = db.corte(c.id)
    assert "montado de novo" in r.text and (c.fim, c.status, c.status_depois) == (25, db.NA_FILA, db.APROVADO)
    assert "limite dos Shorts" in web.post(f"/corte/{c.id}", data=formulario(c, fim="9:00")).text


def test_original_apagado_ainda_edita_os_textos(web, video):
    c = pronto(video)
    oficina.fonte(video).unlink()
    r = web.post(f"/corte/{c.id}", data=formulario(c, titulo="Só texto", fim="0:20.0"))
    c = db.corte(c.id)
    assert "já foi apagado" in r.text and c.titulo == "Só texto" and c.fim == 30 and c.status == db.AGUARDANDO


def test_aprovar_rejeitar_e_publicar_em_modo_teste(web, video):
    a, b = pronto(video), pronto(video, titulo="outro")
    web.post(f"/corte/{a.id}/acao", data={"acao": "aprovar"})
    assert db.corte(a.id).status == db.APROVADO and db.corte(a.id).agendado_para
    assert "simulação" in web.post(f"/corte/{a.id}/acao", data={"acao": "agora"}).text
    assert db.corte(a.id).simulado
    web.post(f"/corte/{b.id}/acao", data={"acao": "rejeitar"})
    assert db.corte(b.id) is None
    config.salvar_ajustes({"modo_teste": False})
    assert "conecte o canal" in web.post(f"/corte/{a.id}/acao", data={"acao": "agora"}).text


def test_marcar_camera_refaz_os_cortes(web, video):
    c = pronto(video)
    web.post(f"/video/{video.id}/camera", data={"x": 0.7, "y": 0, "w": 0.3, "h": 0.3})
    assert db.corte(c.id).layout == "facecam" and db.corte(c.id).status == db.NA_FILA
    web.post(f"/video/{video.id}/camera", data={"acao": "sem"})
    assert db.corte(c.id).layout == "cheio" and db.video(video.id).facecam == {}


def test_herda_as_chaves_mas_pede_para_confirmar_o_canal_antigo(web):
    config.salvar_ajustes({"youtube_refresh_token": "velho", "youtube_canal": "E10 Educacional", "modo_teste": False})
    r = web.get("/canal").text
    assert "E10 Educacional" in r and "Conectar o canal de Roblox" in r and "Nada está sendo publicado" in r
    web.post("/canal/conexao", data={"acao": "confirmar"})
    assert config.settings().canal_confirmado


def test_segredos_nao_aparecem_na_tela(web):
    config.salvar_ajustes({"anthropic_api_key": "sk-ant-segredo-9876"})
    t = web.get("/ajustes").text
    assert "segredo" not in t and "9876" in t


def test_arquivos_antigos_so_saem_quando_voce_clica(web):
    antigo = config.DIR_DADOS / "midia" / "x.mp4"
    antigo.parent.mkdir(parents=True)
    antigo.write_bytes(b"0" * 2_000_000)
    oficina.limpar()
    assert antigo.exists() and "Apagar arquivos da E10" in web.get("/ajustes").text
    web.post("/ajustes/limpar-antigos")
    assert not antigo.exists() and config.settings().db_path.exists()


def test_automatico_do_sistema_antigo_nao_vale_para_os_cortes():
    config.salvar_ajustes({"modo_teste": False})
    arq = config.DIR_CONFIG / "ajustes.json"
    arq.write_text('{"aprovacao_manual": false, "modo_teste": false}')
    config._cache = None
    assert config.settings().aprovar_cortes
