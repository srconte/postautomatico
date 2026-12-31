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


def test_no_maximo_2_por_dia_da_mesma_pessoa():
    config.salvar_ajustes({"horarios": "10:00, 14:00, 18:00, 22:00"})
    ze, ana, meu = (db.salvar(db.Video(nome="v", opcoes=o)).id for o in ({"yt": "a", "canal": "Z"}, {"yt": "b", "canal": "A"}, {}))
    cortes = [publicador.aprovar(corte(titulo=f"{v}{i}", video_id=v)) for v in (ze, ana) for i in range(6)]
    for v in (ze, ana):
        dias = [c.agendado_para[:10] for c in cortes if c.video_id == v]
        assert len(dias) == 6 and max(dias.count(d) for d in dias) == 2
    assert len({c.agendado_para for c in cortes}) == 12
    do_ze = [c for c in cortes if c.video_id == ze]
    do_ze[0].agendado_para = ""                                               # reagendar: ele mesmo não conta contra si
    assert publicador.aprovar(do_ze[0]).agendado_para[:10] <= do_ze[2].agendado_para[:10]
    depois = datetime.fromisoformat(max(c.agendado_para for c in cortes))
    seus = [publicador.aprovar(corte(titulo=f"m{i}", video_id=meu)).agendado_para for i in range(20)]
    livres = [d[:10] for d in seus if datetime.fromisoformat(d) > depois + timedelta(days=1)]
    assert max(livres.count(d) for d in livres) == 4                          # vídeo seu não tem limite


def test_mede_ensina_a_ia_e_avisa_quando_fica_privado(google):
    config.salvar_ajustes(LIGADO)
    for i in range(5):
        corte(titulo=f"t{i}", status=db.PUBLICADO, id_externo=f"v{i}", publicado_em=(db.agora() - timedelta(days=3)).isoformat())
    assert desempenho.aprendizado() == ""
    assert desempenho.atualizar() == 5
    assert "1500 views" in desempenho.aprendizado() and desempenho.presos_no_privado() == 5


def original(status, pronto_em):
    v = db.salvar(db.Video(nome="v", status=status, pronto_em=pronto_em))
    (oficina.pasta(v.id) / "original.mp4").write_bytes(b"x")
    v.arquivo = oficina.rel(oficina.pasta(v.id) / "original.mp4")
    return db.salvar(v)


def test_corte_sai_da_vps_assim_que_o_youtube_confirma():
    novo, velho = db.agora().isoformat(), (db.agora() - timedelta(days=4)).isoformat()
    base = {"status": db.PUBLICADO, "id_externo": "y", "publicado_em": novo}
    no_ar = corte(titulo="no_ar", privacidade="public", **base)
    velho_sem_medir = corte(titulo="velho", **{**base, "publicado_em": velho})
    ficam = [corte(titulo="ainda_nao_confirmado", **base),
             corte(titulo="travado", privacidade="private", **base),   # você ainda pode baixar e postar à mão
             corte(titulo="simulado", **{**base, "id_externo": "teste-1", "publicado_em": velho}),
             corte(titulo="espera"), corte(titulo="agendado", status=db.APROVADO, agendado_para=novo)]
    oficina.limpar()
    for c in (no_ar, velho_sem_medir):
        assert db.corte(c.id).arquivo == "" and not (config.settings().dir_cortes / c.arquivo).exists()
        assert db.corte(c.id).id_externo == "y"      # o histórico continua
    assert all((config.settings().dir_cortes / db.corte(c.id).arquivo).exists() for c in ficam)


def test_video_grande_sai_quando_todos_os_cortes_estao_resolvidos():
    novo, velho = db.agora().isoformat(), (db.agora() - timedelta(days=4)).isoformat()
    resolvido, pendente, vencido, com_erro = (original(db.PRONTO, novo), original(db.PRONTO, novo), original(db.PRONTO, velho),
                                              original(db.ERRO, ""))
    feito = dict(status=db.PUBLICADO, id_externo="y", publicado_em=novo, privacidade="public")
    corte(titulo="a", video_id=resolvido.id, **feito)
    corte(titulo="b", video_id=pendente.id, **feito)
    corte(titulo="c", video_id=pendente.id)
    corte(titulo="d", video_id=vencido.id)
    oficina.limpar()
    assert [bool(oficina.fonte(db.video(v.id))) for v in (resolvido, pendente, vencido, com_erro)] == [False, True, False, True]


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


def test_credito_do_dono_nunca_se_perde():
    """Do vídeo baixado até o texto do YouTube e do TikTok, mesmo que você edite o corte ou apague o campo."""
    from fastapi.testclient import TestClient
    from cortes import tiktok
    from cortes.web import app
    credito = f"“{'t' * 80}”, de {'c' * 50}: https://youtu.be/livre000001 (licença Creative Commons CC BY, com cortes e edição)"
    v = db.salvar(db.Video(nome="v", duracao=60, credito=credito, opcoes={"yt": "livre000001"}))
    c = corte(video_id=v.id, credito=credito)
    base = {"titulo": "novo", "inicio": "0:00", "fim": "0:20", "layout": "cheio", "foco_x": "0.5", "jogo_nome": c.jogo_nome, "legendas": "1",
            "pular_parado": "1", "acao": "salvar"}
    with TestClient(app) as web:
        web.auth = ("admin", "teste")
        for escrito in (credito, "", "   "):
            web.post(f"/corte/{c.id}", data={**base, "credito": escrito})
            salvo = db.corte(c.id)
            assert salvo.titulo == "novo" and salvo.credito == credito
            assert credito in youtube.descricao_final(salvo) and credito in tiktok.legenda(salvo)
