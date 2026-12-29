"""Agenda, envio ao YouTube, números e limpeza."""
import json
from datetime import datetime, timedelta

import httpx
import pytest

from cortes import config, db, desempenho, oficina, publicador, radar, roblox, youtube

LIGADO = {"modo_teste": False, "youtube_client_id": "i", "youtube_client_secret": "s", "youtube_refresh_token": "r",
          "youtube_canal": "Canal Roblox", "canal_confirmado": True, "publico": "geral"}


def corte(**k):
    p = oficina.pasta(1) / f"c{k.get('titulo', 'x')}.mp4"
    p.write_bytes(b"video" * 100)
    return db.salvar(db.Corte(**{**dict(video_id=1, inicio=0, fim=20, titulo="x", descricao="Olha isso", jogo_nome="Blox Fruits",
                                        jogo_link="https://www.roblox.com/games/2753915549", hashtags=["#bloxfruits", "#roblox"],
                                        arquivo=oficina.rel(p), status=db.AGUARDANDO), **k}))


@pytest.fixture
def google(monkeypatch):
    """YouTube de mentira: guarda os envios."""
    envios = []

    def r(req):
        u = str(req.url)
        if "oauth2" in u:
            return httpx.Response(200, json={"access_token": "t"})
        if req.method == "POST" and "/upload/" in u:
            envios.append(json.loads(req.content))
            return httpx.Response(200, headers={"location": "https://upload.example/1"})
        if req.method == "PUT":
            assert req.headers["content-length"] == "500" and "transfer-encoding" not in req.headers
            assert len(req.read()) == 500
            return httpx.Response(200, json={"id": f"yt{len(envios)}"})
        if "/search" in u:
            assert req.url.params["regionCode"] == "BR" and req.url.params["publishedAfter"].endswith("Z")
            return httpx.Response(200, json={"items": [{"id": {"videoId": "a"}}, {"id": {"videoId": "b"}}]})
        itens = [{"id": i, "statistics": {"viewCount": "1500", "likeCount": "90"}, "status": {"privacyStatus": "private"},
                  "snippet": {"title": "Short", "channelTitle": "Canal"},
                  "contentDetails": {"duration": "PT45S" if i != "b" else "PT3M40S"}} for i in req.url.params["id"].split(",")]
        return httpx.Response(200, json={"items": itens})
    original = httpx.Client
    monkeypatch.setattr(youtube.httpx, "Client", lambda **k: original(transport=httpx.MockTransport(r)))
    return envios


def test_publica_uma_vez_com_link_do_jogo(google):
    config.salvar_ajustes(LIGADO)
    c = publicador.aprovar(corte())
    c.agendado_para = db.agora().isoformat()
    db.salvar(c)
    publicador.publicar_pendentes()
    publicador.publicar_pendentes()
    publicador.publicar(c)   # clique repetido
    c = db.corte(c.id)
    assert c.status == db.PUBLICADO and c.link.endswith("yt1") and len(google) == 1
    s = google[0]["snippet"]
    assert "🎮 Jogo: Blox Fruits\nhttps://www.roblox.com/games/2753915549" in s["description"] and s["categoryId"] == "20"
    assert google[0]["status"] == {"privacyStatus": "public", "selfDeclaredMadeForKids": False}


@pytest.mark.parametrize("falta", [{"canal_confirmado": False}, {"publico": ""}, {"youtube_refresh_token": None}])
def test_nada_sai_antes_de_confirmar_o_canal(google, falta):
    config.salvar_ajustes({**LIGADO, **falta} if None not in falta.values() else {k: v for k, v in LIGADO.items() if k not in falta})
    c = publicador.aprovar(corte())
    c.agendado_para = db.agora().isoformat()
    db.salvar(c)
    assert publicador.publicar_pendentes() == [] and not google and db.corte(c.id).status == db.APROVADO


def test_atrasados_voltam_para_vagas_em_vez_de_sair_todos_juntos(google):
    config.salvar_ajustes(LIGADO)
    ids = [corte(titulo=str(i), status=db.APROVADO, agendado_para=(db.agora() - timedelta(days=2, minutes=i)).isoformat()).id
           for i in range(4)]
    publicador.publicar_pendentes()
    datas = [db.corte(i).agendado_para for i in ids]
    assert not google and len(set(datas)) == 4 and all(datetime.fromisoformat(d) > db.agora() for d in datas)


def test_vagas_seguem_os_horarios_do_painel():
    config.salvar_ajustes({"horarios": "9:30, 21h00, besteira"})
    vagas = publicador.proximas_vagas(5)
    assert {v[11:16] for v in vagas} == {"09:30", "21:00"} and vagas == sorted(set(vagas))


def test_mede_ensina_a_ia_e_avisa_quando_fica_privado(google):
    config.salvar_ajustes(LIGADO)
    for i in range(5):
        corte(titulo=f"t{i}", status=db.PUBLICADO, id_externo=f"v{i}", publicado_em=(db.agora() - timedelta(days=3)).isoformat())
    assert desempenho.aprendizado() == ""
    assert desempenho.atualizar() == 5
    assert "1500 views" in desempenho.aprendizado() and desempenho.presos_no_privado() == 5


def test_limpeza_so_apaga_o_que_ja_serviu():
    velho, novo = (db.agora() - timedelta(days=4)).isoformat(), db.agora().isoformat()
    sai = corte(titulo="sai", status=db.PUBLICADO, id_externo="y", publicado_em=velho)
    ficam = [corte(titulo="novo", status=db.PUBLICADO, id_externo="z", publicado_em=novo), corte(titulo="espera"),
             corte(titulo="agendado", status=db.APROVADO, agendado_para=novo)]
    for i, (st, quando) in enumerate(((db.PRONTO, velho), (db.PRONTO, novo), (db.ERRO, ""))):
        v = db.salvar(db.Video(nome=f"v{i}", status=st, pronto_em=quando))
        (oficina.pasta(v.id) / "original.mp4").write_bytes(b"x")
        v.arquivo = oficina.rel(oficina.pasta(v.id) / "original.mp4")
        db.salvar(v)
    oficina.limpar()
    assert db.corte(sai.id).arquivo == "" and db.corte(sai.id).id_externo == "y"
    assert all((config.settings().dir_cortes / db.corte(c.id).arquivo).exists() for c in ficam)
    assert [bool(oficina.fonte(db.video(i))) for i in (1, 2, 3)] == [False, True, True]


def test_reinicio_nao_repete_envio_nem_perde_a_fila():
    enviando = corte(status=db.PUBLICANDO)
    montando = corte(titulo="m", status=db.CRIANDO)
    travando = corte(titulo="t", status=db.CRIANDO, tentativas=2)
    db.retomar()
    assert db.corte(enviando.id).status == db.ERRO and db.corte(montando.id).status == db.NA_FILA
    assert db.corte(travando.id).status == db.ERRO


def test_link_do_jogo():
    limpo = "https://www.roblox.com/games/2753915549/Blox-Fruits"
    assert roblox.limpar_link("roblox.com/games/2753915549/Blox-Fruits?privateServerLinkCode=1") == limpo
    assert roblox.limpar_link("https://www.roblox.com/pt/games/2753915549/Blox-Fruits#!/about") == limpo
    assert "code=abc" in roblox.limpar_link("https://www.roblox.com/share?code=abc&type=ExperienceDetails")
    for ruim in ("https://roblox.com.golpe.net/games/1", "javascript:alert(1)", "https://robloxx.com/games/123"):
        with pytest.raises(ValueError):
            roblox.limpar_link(ruim)
    fora = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert roblox.nome_do_jogo(limpo, fora) == "Blox Fruits"
    assert roblox.limpar_nome("[🎃 UPD 24] Blox Fruits 🍎") == "Blox Fruits"


def test_radar_mostra_so_shorts_e_nao_perde_a_lista_boa(google):
    config.salvar_ajustes(LIGADO)
    fora = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    r = radar.atualizar(http=fora)
    assert [s["segundos"] for s in r["shorts"]] == [45] and r["avisos"]   # o de 3min40 não é Short
    config.apagar_ajustes("youtube_refresh_token")
    assert radar.atualizar(http=fora)["shorts"] == r["shorts"]
