"""Sinais, legenda e montagem do Short."""
import numpy as np

from cortes import editor, legendas, midia, seletor, sinais
from cortes.db import Corte


def fala(texto, inicio, passo=0.5):
    return [{"inicio": inicio + i * passo, "fim": inicio + i * passo + passo * 0.8, "texto": p} for i, p in enumerate(texto.split())]


def test_acha_os_gritos(gameplay):
    picos = sinais.picos(sinais.energia(gameplay))
    assert sorted(round(t) for t, _ in picos[:2]) in ([20, 45], [21, 46], [20, 46], [21, 45])


def test_pula_so_o_que_esta_parado():
    e = np.full(400, -40, np.float32)
    e[4 * 30: 4 * 32] = -10  # grito sem fala aos 30 s
    palavras = fala("um dois tres quatro", 10) + fala("cinco seis sete oito", 20) + fala("nove dez onze doze", 35)
    vivos = sinais.pedacos_vivos(palavras, e, 10, 37)
    assert any(b < 13 for _, b in vivos)                     # cortou o silêncio de 12 a 20 s
    assert any(a <= 30 and b >= 32 for a, b in vivos)        # mas o grito ficou
    assert sinais.pedacos_vivos([], e, 10, 37) == [(10, 37)]  # sem fala, não mexe


def test_monta_nos_tres_formatos(video, tmp_path):
    palavras = fala("mano olha isso ele tá vindo atrás de mim corre", 14)
    video.facecam = {"x": 0.75, "y": 0.02, "w": 0.24, "h": 0.3}
    fonte = editor.Path(__import__("cortes").config.settings().dir_cortes / video.arquivo)
    for layout in ("cheio", "fundo", "facecam"):
        c = Corte(video_id=video.id, inicio=14, fim=22, climax=20.5, layout=layout, gancho="Ele não me viu 😱", jogo_nome="Blox Fruits")
        partes = editor.pedacos(c, [(14, 17), (18, 22)])
        d = editor.renderizar(video, c, fonte, partes, palavras, True, tmp_path / f"{layout}.mp4", efeitos=False)
        i = midia.info(tmp_path / f"{layout}.mp4")
        assert (i["largura"], i["altura"], i["tem_audio"]) == (1080, 1920, 1)
        assert d == 7 and abs(i["duracao"] - 7) < 0.1 and (tmp_path / f"{layout}.jpg").exists()


def test_edicao_extra_e_opcional(video, tmp_path):
    c = Corte(video_id=video.id, inicio=12, fim=22, climax=20.5, abrir_pelo_climax=1)
    partes = editor.pedacos(c, [(12, 22)])
    assert partes == [(19.8, 21.4), (12, 22)]
    fonte = __import__("cortes").config.settings().dir_cortes / video.arquivo
    assert editor.renderizar(video, c, fonte, partes, [], True, tmp_path / "x.mp4", efeitos=True) == 11.6


def test_recortes_ficam_dentro_do_quadro():
    for larg, alt in ((1920, 1080), (640, 360), (1080, 1920), (2560, 1080)):
        for foco in (0, 0.5, 1):
            w, h, x, y = map(int, editor.recorte(larg, alt, 9 / 16, foco)[5:].split(":"))
            assert x + w <= larg and y + h <= alt and abs(w / h - 9 / 16) < 0.01
        w, h, x, y = map(int, editor.recorte_camera(larg, alt, {"x": 0.8, "y": 0.8, "w": 0.2, "h": 0.2})[5:].split(":"))
        assert x + w <= larg and y + h <= alt and x >= 0 and y >= 0


def test_legenda_acende_a_palavra_e_nao_quebra_com_simbolos():
    ev = legendas.eventos(fala("olha {isso} aqui\\N mano", 0), True, "Gancho {\\b1} aqui", [], "Jogo", "cheio", "#00FF00", 5)
    textos = [e[4] for e in ev]
    assert "GANCHO B1 AQUI" in textos and sum("&H00FF00&" in t for t in textos) == 4
    # frase sem tempo por palavra (Gemini): aparece inteira, sem acender
    assert all("\\c" not in e[4] for e in legendas.eventos(fala("olha isso aqui", 0), False, "", [], "", "cheio", "#00FF00", 5))


def test_corte_nao_parte_palavra_e_respeita_o_tamanho():
    palavras = fala("um dois tres quatro cinco seis", 10, 1.0)
    a, b, c = seletor.acertar(10.4, 13.5, 13, palavras, 100, 2, 30)
    assert a < 10 and b > 13.8 and a <= c <= b
    a, b, c = seletor.acertar(10, 90, 60, [], 100, 18, 45)
    assert b - a <= 45 and a <= 60 <= b      # longo demais: guarda o ponto alto
    a, b, _ = seletor.acertar(50, 52, 51, [], 100, 18, 45)
    assert b - a >= 18
