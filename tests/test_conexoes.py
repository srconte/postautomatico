"""Instagram só com token + banco de imagens Pixabay (APIs simuladas)."""
import dataclasses
from datetime import datetime, timedelta

import httpx

from e10post import config
from e10post.agents import banco_imagens
from e10post.config import settings
from e10post.platforms import instagram


def _cliente(responder):
    return httpx.Client(transport=httpx.MockTransport(responder))


def test_descobre_conta_login_do_instagram():
    def r(req):
        if req.url.host == "graph.instagram.com" and req.url.path.endswith("/me"):
            assert req.url.params["access_token"] == "IGAAtoken"
            return httpx.Response(200, json={"id": "app1", "user_id": "1789", "username": "e10educacional"})
        return httpx.Response(400, json={"error": {"message": "x"}})
    c = instagram.descobrir_conta(" IGAAtoken ", _cliente(r))
    assert c == {"ig_user_id": "1789", "ig_username": "e10educacional", "ig_api_base": instagram.BASE_INSTAGRAM,
                 "ig_token": "IGAAtoken", "permanente": True}


def test_descobre_conta_login_do_facebook():
    def r(req):
        if req.url.host == "graph.instagram.com":
            return httpx.Response(400, json={"error": {"message": "Invalid OAuth"}})
        return httpx.Response(200, json={"data": [{"name": "Outra"}, {"name": "E10", "instagram_business_account":
                                                                     {"id": "555", "username": "e10"}}]})
    c = instagram.descobrir_conta("EAAtoken", _cliente(r))
    assert c["ig_user_id"] == "555" and c["ig_api_base"] == instagram.BASE_FACEBOOK


def test_token_eaa_vira_permanente_com_chave_do_app():
    config.salvar_ajustes({"meta_app_id": "123", "meta_app_secret": "segredo"})

    def r(req):
        if req.url.host == "graph.instagram.com":
            return httpx.Response(400, json={"error": {"message": "Invalid OAuth"}})
        if req.url.path.endswith("/oauth/access_token"):
            assert req.url.params["fb_exchange_token"] == "EAAcurto" and req.url.params["client_secret"] == "segredo"
            return httpx.Response(200, json={"access_token": "EAAlongo"})
        assert req.url.params["access_token"] == "EAAlongo"
        return httpx.Response(200, json={"data": [{"name": "E10", "access_token": "EAApagina",
                                                   "instagram_business_account": {"id": "777", "username": "e10"}}]})
    c = instagram.descobrir_conta("EAA\ncurto ", _cliente(r))
    assert c["ig_token"] == "EAApagina" and c["permanente"] and c["ig_user_id"] == "777"


def test_token_eaa_sem_instagram_ligado_explica():
    def r(req):
        if req.url.host == "graph.instagram.com":
            return httpx.Response(400, json={"error": {"message": "Invalid OAuth"}})
        if req.url.path.endswith("/me/accounts") or req.url.path.endswith("/me/businesses"):
            return httpx.Response(200, json={"data": [{"name": "Eduardo Conte"}]})
        return httpx.Response(400, json={"error": {"message": "x"}})
    try:
        instagram.descobrir_conta("EAAx", _cliente(r))
        assert False
    except instagram.ErroInstagram as e:
        assert "Eduardo Conte" in str(e) and "Contas vinculadas" in str(e)


def test_token_do_login_empresas_sem_pagina():
    def r(req):
        p = req.url.path
        if req.url.host == "graph.instagram.com":
            return httpx.Response(400, json={"error": {"message": "Invalid OAuth"}})
        if p.endswith("/me/accounts"):
            return httpx.Response(200, json={"data": []})
        if p.endswith("/debug_token"):
            return httpx.Response(200, json={"data": {"granular_scopes": [
                {"scope": "business_management", "target_ids": ["9"]},
                {"scope": "instagram_content_publish", "target_ids": ["1784"]}]}})
        if p.endswith("/me/businesses"):
            return httpx.Response(200, json={"data": []})
        if p.endswith("/1784"):
            return httpx.Response(200, json={"id": "1784", "username": "e10educacional"})
        return httpx.Response(400, json={"error": {"message": "x"}})
    c = instagram.descobrir_conta("EAAx", _cliente(r))
    assert c["ig_user_id"] == "1784" and c["ig_username"] == "e10educacional" and c["ig_token"] == "EAAx"


def test_token_login_unificado_com_numero_da_conta():
    def r(req):
        if req.url.host == "graph.facebook.com" and req.url.path.endswith("/17841480136583742"):
            return httpx.Response(200, json={"id": "17841480136583742", "username": "e10.educacional"})
        return httpx.Response(400, json={"error": {"message": "x"}})
    c = instagram.descobrir_conta("EAAaA", _cliente(r), ig_id=" 17841480136583742 ")
    assert c["ig_user_id"] == "17841480136583742" and c["ig_api_base"] == instagram.BASE_FACEBOOK


def test_token_invalido_da_erro_claro():
    def r(req):
        return httpx.Response(400, json={"error": {"message": "Invalid OAuth access token"}})
    try:
        instagram.descobrir_conta("ruim", _cliente(r))
        assert False
    except instagram.ErroInstagram as e:
        assert "Invalid OAuth" in str(e)


def test_renovacao_automatica_do_token(monkeypatch):
    config.salvar_ajustes({"ig_token": "antigo", "ig_api_base": instagram.BASE_INSTAGRAM,
                           "ig_token_renovado_em": (datetime.now(settings().fuso) - timedelta(days=10)).isoformat()})
    monkeypatch.setattr(instagram, "renovar_token", lambda t, http=None: "novo" if t == "antigo" else None)
    instagram.manter_token_em_dia()
    assert settings().ig_token == "novo"
    # renovado há pouco: não renova de novo
    monkeypatch.setattr(instagram, "renovar_token", lambda *a, **k: (_ for _ in ()).throw(AssertionError("não devia")))
    instagram.manter_token_em_dia()


def test_tela_conectar_instagram(monkeypatch):
    from fastapi.testclient import TestClient
    from e10post.web import app
    monkeypatch.setattr(instagram, "descobrir_conta", lambda t: {"ig_user_id": "1789", "ig_username": "e10",
                                                                 "ig_api_base": instagram.BASE_INSTAGRAM})
    with TestClient(app) as c:
        r = c.post("/ajustes/instagram", data={"token": "IGAAx"}, auth=("admin", "teste"), follow_redirects=False)
        assert r.status_code == 303
        assert "@e10" in c.get("/ajustes", auth=("admin", "teste")).text
    s = settings()
    assert (s.ig_user_id, s.ig_token, s.ig_username) == ("1789", "IGAAx", "e10")


def test_pixabay_foto_e_video(monkeypatch, tmp_path):
    real = dataclasses.replace(settings(), pixabay_api_key="k", pexels_api_key="")
    monkeypatch.setattr(banco_imagens, "settings", lambda: real)
    pedidos = []

    def falso_get(url, params=None, **kw):
        pedidos.append((url, params))
        if url.endswith("/videos/"):
            return httpx.Response(200, request=httpx.Request("GET", url), json={"hits": [
                {"id": 1, "duration": 2, "videos": {"large": {"url": "https://v/curto.mp4", "width": 1920, "height": 1080}}},
                {"id": 2, "duration": 12, "videos": {"large": {"url": "https://v/h.mp4", "width": 1920, "height": 1080},
                                                     "small": {"url": "https://v/pequeno.mp4", "width": 640, "height": 360}}},
                {"id": 3, "duration": 9, "videos": {"medium": {"url": "https://v/vert.mp4", "width": 1080, "height": 1920}}}]})
        return httpx.Response(200, request=httpx.Request("GET", url),
                              json={"hits": [{"id": 9, "largeImageURL": "https://p/foto.jpg"}]})
    baixados = []
    monkeypatch.setattr(banco_imagens.httpx, "get", falso_get)
    monkeypatch.setattr(banco_imagens, "_baixar", lambda url, ext: baixados.append(url) or tmp_path / f"x{ext}")

    assert banco_imagens.disponivel() and banco_imagens.fornecedores() == ["pixabay"]
    assert banco_imagens.buscar_foto("sales team") is not None
    assert baixados[-1] == "https://p/foto.jpg"
    assert pedidos[0][1]["key"] == "k" and pedidos[0][1]["orientation"] == "vertical"
    banco_imagens.buscar_video("fiber technician")
    assert baixados[-1] == "https://v/vert.mp4"  # prefere vertical, ignora curto e baixa resolução


def test_modo_economico_usa_modelos_baratos():
    from e10post import llm
    assert llm.modelo_para("texto")[0] == "claude-haiku-5-5"
    assert llm._extras("claude-haiku-5-5") == {}  # Haiku não tem fallback no servidor
    config.salvar_ajustes({"modo_ia": "equilibrado"})
    assert llm.modelo_para("texto")[0] == "claude-sonnet-5-5" and llm.modelo_para("leve")[0] == "claude-haiku-5-5"
    assert llm._extras("claude-sonnet-5-5")["fallbacks"] == "default"
    config.salvar_ajustes({"modo_ia": "maximo", "anthropic_model": "claude-opus-5-5"})
    assert llm.modelo_para("leve")[0] == "claude-opus-5-5"


def test_tendencias_semanais_e_desempenho_diario():
    from e10post import agendador
    sched = agendador.BackgroundScheduler(timezone=settings().fuso)
    agendador._programar_horarios(sched)
    jobs = {j.id: str(j.trigger) for j in sched.get_jobs()}
    assert "day_of_week='mon'" in jobs["tendencias"] and "day_of_week" not in jobs["desempenho"]
    ag = dict(config.agenda()); ag["frequencia_tendencias"] = "mensal"; config.salvar_agenda(ag)
    agendador._programar_horarios(sched)
    assert "day='1'" in {j.id: str(j.trigger) for j in sched.get_jobs()}["tendencias"]
