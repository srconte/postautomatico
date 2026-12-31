"""Narrador: a gravação da voz, o encaixe no tempo do Short e o painel."""
import base64
import io
import sqlite3
import wave

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from cortes import config, db, editor, legendas, midia, narrador, oficina, seletor, uso
from cortes.web import app

SR = 24000
FALAS = ["Ele nem imagina o que vem aí.", "Olha a vida dele, isso vai dar ruim demais.", "Você teria pulado?"]


def fala(txt, por_letra=1 / 15):
    """'Voz' de mentira: uma sílaba por batida, com respiros curtos no meio."""
    t = np.arange(int(SR * len(txt) * por_letra)) / SR
    return 0.4 * np.sin(2 * np.pi * 180 * t) * (0.55 + 0.45 * np.sin(2 * np.pi * 5 * t))


def gravacao(falas, pausa=1.2, **k):
    pedacos = [np.zeros(int(SR * 0.3))]
    for f in falas:
        pedacos += [fala(f, **k), np.random.default_rng(1).normal(0, 0.0005, int(SR * pausa))]
    return (np.concatenate(pedacos) * 32767).astype("<i2").tobytes()


def resposta(pcm, wav=False):
    if wav:
        b = io.BytesIO()
        with wave.open(b, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR), w.writeframes(pcm)
        pcm = b.getvalue()
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"inlineData": {
        "mimeType": "audio/wav" if wav else "audio/L16;codec=pcm;rate=24000", "data": base64.b64encode(pcm).decode()}}]}}]})


def google(*respostas):
    pedidos, fila = [], list(respostas)

    def r(req):
        pedidos.append(req)
        return fila.pop(0)
    return httpx.Client(transport=httpx.MockTransport(r)), pedidos


@pytest.mark.parametrize("wav", [False, True])
def test_um_pedido_so_e_uma_gravacao_por_fala(tmp_path, wav):
    config.salvar_ajustes({"gemini_api_key": "g", "voz": "Kore"})
    http, pedidos = google(resposta(gravacao(FALAS), wav))
    lista = narrador.gravar(FALAS, tmp_path, http)
    assert len(lista) == 3 and len(pedidos) == 1
    for arq, txt in zip(lista, FALAS):
        assert abs(narrador.duracao(arq) - len(txt) / 15) < 0.25
    corpo = pedidos[0].content.decode()
    assert "Kore" in corpo and "speechMetadata" in corpo and pedidos[0].headers["x-goog-api-key"] == "g"
    assert "narrador" not in __import__("json").loads(corpo)["contents"][0]["parts"][0]["text"]   # a voz lê o texto ao pé da letra
    assert narrador.gravar(FALAS, tmp_path, http) == lista and len(pedidos) == 1                 # guardado: não gasta a cota de novo


def test_sem_cota_usa_o_outro_modelo_e_leitura_errada_nao_passa(tmp_path):
    config.salvar_ajustes({"gemini_api_key": "g"})
    cota = httpx.Response(429, json={"error": {"message": "quota", "details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel"}]}})
    http, pedidos = google(cota, resposta(gravacao(FALAS)))
    assert len(narrador.gravar(FALAS, tmp_path, http)) == 3
    assert [narrador.MODELOS[i] in str(p.url) for i, p in enumerate(pedidos)] == [True, True]
    # juntou as frases em uma; depois demorou demais (leu outra coisa): melhor escrito na tela do que errado na voz
    outras = ["Uma frase bem diferente.", "E outra aqui para fechar."]
    http, pedidos = google(resposta(gravacao([" ".join(outras)])), resposta(gravacao(outras, por_letra=0.5)))
    assert narrador.gravar(outras, tmp_path, http) == [] and len(pedidos) == 2
    ia = next(i for i in uso.resumo()["ias"] if "Narrador" in i["nome"])
    assert not ia["ok"] and "não leu a frase" in ia["erro"]


def F(segundo, dura=2.0, pausa=False, arquivo="x"):
    return {"segundo": segundo, "texto": "oi", "pausa": pausa, "duracao": dura, "arquivo": arquivo}


def test_encaixe_uma_fala_por_vez():
    # corte de 10 a 30 s, com a abertura (25 a 26,6) antes e um trecho pulado (18 a 20)
    partes = [(25, 26.6), (10, 18), (20, 30)]
    p, f = editor.encaixar(partes, [F(10), F(24, pausa=True), F(30)])
    assert f[0]["inicio"] == 0.15 and not f[0]["parou"]
    i = next(i for i, x in enumerate(p) if x[2])
    assert p[i - 1][1] == p[i][0] == p[i + 1][0] == 24 and p[i][2] == 2.45   # congela nos 24 s e depois continua dali
    assert abs(f[1]["inicio"] - (1.6 + 8 + 4 + 0.2)) < 0.05
    for a, b in zip(f, f[1:]):
        assert b["inicio"] >= a["fim"] + 0.2
    assert p[-1][2] > 0 and editor._total(p) >= f[2]["fim"] + 0.15           # a última fala segura a imagem final
    # fala em trecho pulado vai para o trecho seguinte; fala atropelada espera a anterior
    p, f = editor.encaixar(partes, [F(10, 1), F(19, 1)])
    assert abs(f[1]["inicio"] - 9.6) < 0.05 and len(p) == 3
    p, f = editor.encaixar([(0, 20)], [F(0, 3), F(1, 2, pausa=True)])
    assert f[1]["inicio"] == 3.4 and not f[1]["parou"] and len(p) == 1
    # sem narrador nada muda, e nunca passa do limite de 3 minutos
    assert editor.encaixar(partes, []) == ([(a, b, 0.0) for a, b in partes], [])
    p, f = editor.encaixar([(0, 175)], [F(0), F(100, 5, pausa=True)])
    assert len(f) == 1 and editor._total(p) == 175


def volume(arq, a, b):
    import subprocess
    x = np.frombuffer(subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(a), "-t", str(b - a), "-i", str(arq), "-ac", "1", "-f",
                                      "f32le", "-"], capture_output=True, check=True).stdout, np.float32)
    return x


def test_short_com_narrador_fica_no_tempo_certo(video, tmp_path):
    config.salvar_ajustes({"gemini_api_key": "g"})
    c = db.salvar(db.Corte(video_id=video.id, inicio=12, fim=22, climax=20.5, narracao=[
        {"segundo": 12, "texto": FALAS[0], "pausa": False}, {"segundo": 18, "texto": FALAS[1], "pausa": True},
        {"segundo": 22, "texto": FALAS[2], "pausa": False}]))
    falas = narrador.do_corte(c, tmp_path, google(resposta(gravacao(FALAS)))[0])
    assert all(f["arquivo"] for f in falas)
    destino = tmp_path / "n.mp4"
    d = editor.renderizar(video, c, oficina.fonte(video), [(12, 22)], [], True, destino, narrador=falas)
    pedacos, prontas = editor.encaixar([(12, 22)], falas)
    assert abs(d - editor._total(pedacos)) < 0.05 and d > 13 and abs(midia.info(destino)["duracao"] - d) < 0.1
    # a voz de mentira é um tom de 180 Hz: tem que estar lá durante a fala e não fora dela
    for f in prontas:
        x = volume(destino, f["inicio"] + 0.1, f["fim"] - 0.1)
        espectro = np.abs(np.fft.rfft(x))
        pico = np.fft.rfftfreq(len(x), 1 / 44100)[espectro.argmax()]
        assert abs(pico - 180) < 8, (f["inicio"], pico)


def test_legenda_do_narrador_nao_encosta_na_do_jogador():
    jogador = [{"inicio": 1 + i * 0.4, "fim": 1.3 + i * 0.4, "texto": f"p{i}"} for i in range(12)]
    ev = legendas.eventos(jogador, True, "", [], "", "cheio", "#00FF00", 8, [
        {"inicio": 2.0, "fim": 4.0, "texto": "isso vai dar ruim", "arquivo": "x"}, {"inicio": 6.5, "fim": 7.5, "texto": "E agora?", "arquivo": None}])
    ordem = sorted(ev, key=lambda e: e[0])
    for a, b in zip(ordem, ordem[1:]):
        assert a[1] <= b[0] + 0.011, (a, b)
    assert sum("RUIM" in e[4] for e in ev) and any(e[2] == "Gancho" and "E AGORA?" in e[4] for e in ev)


def test_banco_antigo_ganha_a_coluna(video):
    db.salvar(db.Corte(video_id=video.id, inicio=1, fim=9, titulo="antigo"))
    con = sqlite3.connect(config.settings().db_path)
    con.execute("ALTER TABLE cortes DROP COLUMN narracao")
    con.commit(), con.close()
    assert db.cortes()[0].titulo == "antigo" and db.cortes()[0].narracao == []


@pytest.fixture
def web(video):
    with TestClient(app) as c:
        c.auth = ("admin", "teste")
        yield c


def corte_pronto(video, **k):
    p = oficina.pasta(video.id) / "corte_1.mp4"
    p.write_bytes(b"0")
    return db.salvar(db.Corte(**{**dict(video_id=video.id, inicio=10, fim=30, climax=20, titulo="Oi", arquivo=oficina.rel(p),
                                        status=db.AGUARDANDO, nota=80), **k}))


def test_painel_edita_e_pede_narracao(web, video, monkeypatch):
    c = corte_pronto(video)
    base = {"titulo": "Oi", "inicio": "0:10.0", "fim": "0:30.0", "layout": "cheio", "foco_x": "0.5", "legendas": "1", "pular_parado": "1",
            "acao": "salvar", "jogo_nome": ""}
    assert 'name="fala_0"' in web.get(f"/corte/{c.id}").text
    web.post(f"/corte/{c.id}", data={**base, "fala_0": "", "fala_1": "", "fala_2": "", "pausa": ""})
    assert db.corte(c.id).status == db.AGUARDANDO            # não mudou nada: não monta de novo
    web.post(f"/corte/{c.id}", data={**base, "fala_0": "Começou", "fala_1": "Agora vai", "fala_2": "", "pausa": "1"})
    c = db.corte(c.id)
    assert c.status == db.NA_FILA and c.narracao == [{"segundo": 10, "texto": "Começou", "pausa": False},
                                                     {"segundo": 15, "texto": "Agora vai", "pausa": True}]
    c.status = db.AGUARDANDO
    db.salvar(c)
    assert "Agora vai" in web.get(f"/corte/{c.id}").text and "não gravou" in web.get(f"/corte/{c.id}").text
    pedidos = []
    monkeypatch.setattr(seletor, "gerar_estruturado", lambda s, p, f, tarefa="": pedidos.append(p) or f(falas=[
        seletor.FalaNarrador(segundo=5, texto="Outra ideia", pausa=False)]))
    r = web.post(f"/corte/{c.id}/acao", data={"acao": "narrar", "volta": f"/corte/{c.id}"})
    c = db.corte(c.id)
    assert "Narração escrita" in r.text and c.narracao == [{"segundo": 10, "texto": "Outra ideia", "pausa": False}] and c.status == db.NA_FILA
    assert "Agora vai" in pedidos[0][0]["text"]              # pede uma diferente da que já tinha


def test_configuracoes_do_narrador(web, monkeypatch):
    assert "falta a chave" in web.post("/ajustes/testar", data={"qual": "narrador"}).text
    assert web.get("/ajustes/voz.wav").status_code == 404
    web.post("/ajustes", data={"edicao": "limpo", "voz": "Leda", "gemini_api_key": "g"})
    s = config.settings()
    assert (s.edicao, s.voz, s.efeitos) == ("limpo", "Leda", False)
    from cortes.web import AMOSTRA
    monkeypatch.setattr(narrador, "_pedir", lambda *a: narrador._abrir(gravacao([AMOSTRA]), ""))
    assert "Narrador funcionando" in web.post("/ajustes/testar", data={"qual": "narrador"}).text
    assert web.get("/ajustes/voz.wav").content[:4] == b"RIFF" and "/ajustes/voz.wav" in web.get("/ajustes").text
