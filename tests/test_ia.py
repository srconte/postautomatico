"""IA simulada: transcrição, escolha dos cortes e o caminho inteiro da oficina."""
import json

import httpx
import pytest

from cortes import config, db, llm, narrador, oficina, seletor, transcricao
from cortes.seletor import Camera, Candidato, Candidatos, Escolha, Escolhido


@pytest.fixture
def ia(monkeypatch):
    """Claude de mentira. Guarda os pedidos recebidos."""
    pedidos = []
    config.salvar_ajustes({"anthropic_api_key": "a"})

    def corte(i, ini, fim, climax, nota):
        return Escolhido(candidato=i, inicio=ini, fim=fim, climax=climax, abrir_pelo_climax=True, layout="cheio", foco_x=0.5,
                         gancho="Ele não me viu", titulo=f"Quase perdi tudo {i}", descricao="Foi por pouco.",
                         hashtags=["#BloxFruits", "roblox brasil"], textos_na_tela=[], nota=nota, narracao=[
                             seletor.FalaNarrador(segundo=ini, texto="Ele nem imagina o que vem aí.", pausa=True),
                             seletor.FalaNarrador(segundo=climax - 2, texto="Aqui eu já tinha <corrido>!", pausa=True)])

    def falso(sistema, pedido, formato, tarefa="leve"):
        pedidos.append((formato, pedido))
        if formato is Candidatos:
            return Candidatos(candidatos=[Candidato(inicio=8, fim=23, climax=21, motivo="grito"),
                                          Candidato(inicio=33, fim=48, climax=46, motivo="outro grito")])
        if formato is Escolha:
            return Escolha(cortes=[corte(0, 8, 23, 21, 70), corte(1, 33, 48, 46, 91), corte(1, 34, 47, 46, 40)])
        return Camera(tem_camera=False, x=0, y=0, w=0, h=0)
    monkeypatch.setattr(seletor, "gerar_estruturado", falso)
    return pedidos


def test_do_video_grande_aos_shorts_prontos(video, ia):
    (oficina.pasta(video.id) / "transcricao.json").write_text(json.dumps(
        {"palavras": [{"inicio": 10 + i, "fim": 10.6 + i, "texto": f"fala{i}"} for i in range(12)], "exato": True, "aviso": ""}))
    while oficina.trabalhar_uma_vez():
        pass
    v = db.video(video.id)
    assert v.status == db.PRONTO, v.erro
    lista = db.cortes(video_id=v.id)
    assert [c.nota for c in lista] == [91, 70]          # o repetido (nota 40) saiu
    for c in lista:
        assert c.status == db.AGUARDANDO and (config.settings().dir_cortes / c.arquivo).exists()
        assert c.jogo_link.endswith("2753915549") and c.hashtags[0] == "#bloxfruits" and "#shorts" in c.hashtags
        assert len(c.hashtags) == len(set(c.hashtags)) and c.abrir_pelo_climax
        # a 1ª fala nunca congela a imagem, e o texto não leva sinal que a voz leria como comando
        assert [(f["texto"], f["pausa"]) for f in c.narracao] == [("Ele nem imagina o que vem aí.", False), ("Aqui eu já tinha corrido !", True)]
        # abertura (1,6 s) + corte (até 15 s, menos o que estava parado) + a imagem congelada enquanto o narrador comenta
        assert narrador.sem_voz(c, oficina.pasta(v.id)) and c.duracao > 5   # sem chave do Gemini: comentário escrito
    imagens = [b for f, p in ia if f is Escolha for b in p if b["type"] == "image"]
    assert len(imagens) >= 2                             # a IA viu os momentos, não só leu


def test_sem_ia_corta_pelos_gritos(video):
    while oficina.trabalhar_uma_vez():
        pass
    lista = db.cortes(video_id=video.id)
    assert len(lista) == 2 and all(any(c.inicio <= t <= c.fim for c in lista) for t in (20.5, 45.5))
    assert "sem legenda" in db.video(video.id).aviso


def test_falha_vira_erro_com_motivo_e_da_para_tentar_de_novo(video, monkeypatch):
    monkeypatch.setattr(seletor, "escolher", lambda *a: [])
    assert oficina.trabalhar_uma_vez()
    v = db.video(video.id)
    assert v.status == db.ERRO and "nenhum trecho forte" in v.erro


def _cliente(responder):
    return httpx.Client(transport=httpx.MockTransport(responder))


def test_openai_da_o_tempo_das_palavras_e_descarta_barulho(video):
    config.salvar_ajustes({"openai_api_key": "o"})
    vistos = []

    def r(req):
        vistos.append(req.content)
        return httpx.Response(200, json={"words": [{"word": "corre", "start": 1.0, "end": 1.4}, {"word": "legendas", "start": 9, "end": 9.5}],
                                         "segments": [{"start": 8, "end": 10, "no_speech_prob": 0.9, "avg_logprob": -1.2}]})
    destino = oficina.pasta(video.id) / "t.json"
    t = transcricao.transcrever(video, oficina.fonte(video), destino, _cliente(r))
    assert t["exato"] and [p["texto"] for p in t["palavras"]] == ["corre"]
    assert b"timestamp_granularities[]" in vistos[0] and vistos[0].count(b"word") >= 1 and b"verbose_json" in vistos[0]
    transcricao.transcrever(video, oficina.fonte(video), destino, _cliente(r))
    assert len(vistos) == 1   # guardado: não paga duas vezes


def test_openai_fora_do_ar_o_gemini_assume(video, monkeypatch):
    config.salvar_ajustes({"openai_api_key": "o", "gemini_api_key": "g"})
    monkeypatch.setattr(llm, "_gemini_estruturado", lambda *a, **k: transcricao.Frases(
        frases=[transcricao.Frase(inicio=2, fim=4, texto="olha isso aqui")]))
    t = transcricao.transcrever(video, oficina.fonte(video), oficina.pasta(video.id) / "t.json",
                                _cliente(lambda req: httpx.Response(404, json={"error": {"message": "model does not exist"}})))
    assert not t["exato"] and len(t["palavras"]) == 3 and "Gemini assumiu" in t["aviso"]
    assert t["palavras"][0]["inicio"] == 2 and abs(t["palavras"][-1]["fim"] - 4) < 0.05


def test_uma_ia_cobre_a_outra(monkeypatch):
    config.salvar_ajustes({"anthropic_api_key": "a", "gemini_api_key": "g"})

    def cai(*a):
        raise RuntimeError("sem crédito")
    monkeypatch.setattr(llm, "_claude_estruturado", cai)
    monkeypatch.setattr(llm, "_gemini_estruturado", lambda *a: Candidatos(candidatos=[]))
    assert llm.gerar_estruturado("s", "p", Candidatos, tarefa="cortes").candidatos == []
    from cortes import uso
    assert any(not i["ok"] and "sem crédito" in i["erro"] for i in uso.resumo()["ias"])


def test_quantos_cortes_pelo_tamanho_do_video():
    def n(segundos, pedido=0):
        return seletor.quantidade(db.Video(nome="x", duracao=segundos, opcoes={"quantidade": pedido}))
    assert (n(40), n(200), n(600), n(7200)) == (1, 2, 2, 2) and n(7200, 1) == 1 and n(200, 99) == 2
