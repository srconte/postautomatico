"""Vídeo animado com ilustrações do GPT, direção do Claude e efeitos sonoros."""
import base64
import io
import json

import httpx
import numpy as np
import pytest
from PIL import Image, ImageDraw

from e10post import config, orquestrador
from e10post.agents import animador, editor_video, ilustrador, redator, sonoplasta


def _png(transparente=False):
    img = Image.new("RGBA", (256, 384), (0, 0, 0, 0) if transparente else (200, 90, 40, 255))
    ImageDraw.Draw(img).ellipse((60, 100, 200, 300), fill=(20, 160, 220, 255))
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


@pytest.fixture
def openai(monkeypatch):
    """API de imagens simulada; guarda os pedidos."""
    config.salvar_ajustes({"openai_api_key": "sk-x", "fonte_imagens": "ia", "imagens_ia_limite_dia": "50"})
    pedidos = []

    def responder(r):
        corpo = r.content.decode("latin-1")
        pedidos.append((r.url.path, corpo))
        if any(falha in corpo for falha in responder.recusar):
            return httpx.Response(400, json={"error": {"message": "não suportado"}})
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(_png("transparent" in corpo)).decode()}]})
    responder.recusar = []
    original = httpx.Client
    monkeypatch.setattr(ilustrador.httpx, "Client", lambda **k: original(transport=httpx.MockTransport(responder)))
    monkeypatch.setattr(ilustrador.uso, "registrar", lambda *a, **k: None)
    return pedidos, responder


def _roteiro(marca_unica):
    S = redator.Slide
    return redator.Conteudo(titulo="t", legenda="l", hashtags=[], estilo_visual=f"claymation {marca_unica}", slides=[
        S(titulo="Ele cancelou", tipo_cena="gancho", cena_imagem="man hugging a router", imagem_modo="recorte"),
        S(titulo="Conversa", tipo_cena="chat", itens=["C: Oi", "V: Olá"], cena_imagem="não usa"),
        S(titulo="Terça", tipo_cena="historia", cena_imagem="seller under papers"),
        S(titulo="Vem", tipo_cena="cta", cena_imagem="team celebrating")])


def test_ajustar_motion_so_ilustra_cenas_certas():
    c = redator.ajustar_motion(_roteiro("a"))
    assert [s.imagem_modo for s in c.slides] == ["recorte", "", "fundo", "fundo"]
    assert c.slides[1].cena_imagem == ""


def test_gpt_desenha_cenas_com_o_mesmo_estilo_e_personagens(openai):
    pedidos, _ = openai
    c = redator.ajustar_motion(_roteiro("b"))
    prontas = orquestrador.ilustrar_cenas(c, 4)
    assert {i: m for i, (_, m) in prontas.items()} == {0: "recorte", 2: "fundo", 3: "fundo"}
    assert [p.rsplit("/", 1)[1] for p, _ in pedidos] == ["generations", "edits", "edits"]  # 1ª vira referência
    assert json.loads(pedidos[0][1])["background"] == "transparent"
    assert all("claymation b" in corpo for _, corpo in pedidos)
    assert "BOTTOM 45%" in pedidos[1][1]  # espaço livre para o texto
    orquestrador.ilustrar_cenas(c, 4)
    assert len(pedidos) == 3  # refazer o vídeo reaproveita as imagens
    assert orquestrador.ilustrar_cenas(c, 0) == {}


def test_video_respeita_o_limite_diario_de_imagens(openai, monkeypatch):
    pedidos, _ = openai
    config.salvar_ajustes({"imagens_ia_limite_dia": "1"})
    monkeypatch.setattr(ilustrador, "_usadas_hoje", lambda: len(pedidos))
    assert list(orquestrador.ilustrar_cenas(redator.ajustar_motion(_roteiro("limite")), 4)) == [0] and len(pedidos) == 1


def test_sem_transparencia_ou_sem_edicao_o_video_ainda_ganha_ilustracao(openai):
    pedidos, responder = openai
    responder.recusar = ['"background"', "image[]"]
    prontas = orquestrador.ilustrar_cenas(redator.ajustar_motion(_roteiro("c")), 2)
    assert [m for _, m in prontas.values()] == ["fundo", "fundo"]


def test_gpt_fora_do_ar_nao_insiste_nem_derruba(openai):
    pedidos, responder = openai
    responder.recusar = [""]
    assert orquestrador.ilustrar_cenas(redator.ajustar_motion(_roteiro("d")), 4) == {}
    assert len(pedidos) <= 4


def test_cenas_ilustradas_renderizam(tmp_path):
    (tmp_path / "f.png").write_bytes(_png())
    (tmp_path / "r.png").write_bytes(_png(True))
    for i, (tipo, foto, modo, esperado) in enumerate([("gancho", "f", "fundo", "fundo"), ("gancho", "r", "recorte", "recorte"),
                                                      ("frase", "f", "recorte", "fundo"), ("historia", "f", "fundo", "fundo"),
                                                      ("cta", "f", "fundo", "fundo"), ("quiz", "f", "fundo", "")]):
        cena = {"tipo": tipo, "titulo": "O cliente cancelou de novo", "texto": "e agora?", "itens": ["A) x", "B) y"]}
        arq = tmp_path / f"{foto}.png"
        assert animador._preparar(cena, i, arq, modo, arq)[0]["_img"] == esperado
        assert animador.renderizar_cena(cena, 0.4, tmp_path / f"{i}.mp4", foto=arq, modo=modo, fundo=arq,
                                        semente=i).stat().st_size > 1000
    assert animador.capa({"tipo": "gancho", "titulo": "x"}, tmp_path / "c.jpg", tmp_path / "r.png", "recorte").exists()


def test_efeitos_sonoros_no_tempo_da_animacao(tmp_path):
    ev = animador.efeitos_da_cena({"tipo": "quiz", "itens": ["A) x", "B) y", "C) z"]}, 6)
    assert [n for _, n in ev] == ["pop"] * 3 + ["tique"] * 3 + ["ding"]
    for nome in sonoplasta.EFEITOS:
        x = sonoplasta.som(nome)
        assert np.isfinite(x).all() and 0.05 < np.abs(x).max() < 0.7
    assert sonoplasta.criar_faixa([], 3, tmp_path / "n.wav") is None
    # no vídeo: silêncio total sem efeitos; com efeitos, tem som
    Image.new("RGB", (1080, 1920), (0, 40, 90)).save(tmp_path / "a.jpg")
    from e10post.agents.editor_video import Cena

    def volume(efeitos):
        v = editor_video._montar([Cena(imagem=tmp_path / "a.jpg", efeitos=efeitos) for _ in range(2)], tmp_path / "v.mp4", None)
        import subprocess
        r = subprocess.run(["ffmpeg", "-i", str(v), "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True)
        return float(r.stderr.split("max_volume:")[1].split("dB")[0])
    assert volume(None) < -80 and volume([(0.0, "impacto")]) > -20


def test_painel_salva_efeitos_e_quantidade_de_ilustracoes():
    from fastapi.testclient import TestClient
    from e10post import web
    with TestClient(web.app) as c:
        html = c.get("/agenda", auth=("admin", "teste")).text
        assert "Cenas desenhadas pelo GPT" in html
        ag = json.loads(html.split("const AG = ")[1].split(";\n")[0])
        ag["motion"].update(ilustracoes="2", efeitos=False)
        c.post("/agenda", auth=("admin", "teste"), data={"dados": json.dumps(ag)})
    assert config.config_motion()["ilustracoes"] == 2 and config.config_motion()["efeitos"] is False
