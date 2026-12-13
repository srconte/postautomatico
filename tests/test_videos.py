"""YouTube Shorts e TikTok: login, envio e reaproveitamento do Reel (APIs simuladas)."""
import subprocess
import dataclasses
from datetime import date
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi.testclient import TestClient

from e10post import config, db
from e10post.agents import estrategista
from e10post.config import agenda, settings
from e10post.orquestrador import gerar_dia
from e10post.platforms import tiktok, youtube

AUTH = ("admin", "teste")


def _cliente(responder):
    return httpx.Client(transport=httpx.MockTransport(responder))


def _ligar(*plats):
    ag = dict(agenda())
    for p in plats:
        ag[p] = {"ativo": True, "videos": [{"horario": "19:00", "reaproveitar_reel": True}]}
    config.salvar_agenda(ag)


def _video(tmp_path):
    v = tmp_path / "reel.mp4"
    v.write_bytes(b"0" * 1000)
    return v


def test_grade_inclui_youtube_e_tiktok_so_quando_ligados():
    assert all(p.plataforma == "instagram" for p in estrategista.montar_grade(date(2030, 2, 6)))
    _ligar("youtube", "tiktok")
    extras = [p for p in estrategista.montar_grade(date(2030, 2, 6)) if p.plataforma != "instagram"]
    assert {p.plataforma for p in extras} == {"youtube", "tiktok"}
    assert all(p.reaproveitar and p.formato == "reel" for p in extras)


def test_youtube_e_tiktok_usam_o_mesmo_video_do_reel():
    _ligar("youtube", "tiktok")
    posts = gerar_dia(date(2030, 2, 5), incluir_passados=True)
    reel = next(p for p in posts if p.plataforma == "instagram" and p.formato == "reel")
    copias = [p for p in posts if p.plataforma in ("youtube", "tiktok")]
    assert len(copias) == 2
    for c in copias:
        assert c.conteudo["copia_do_post"] == reel.id and c.legenda == reel.legenda
        mp4 = [m for m in c.midias if m.endswith(".mp4")]
        assert mp4 and mp4[0] != [m for m in reel.midias if m.endswith(".mp4")][0]  # cópia própria
        assert (settings().dir_midia / mp4[0]).stat().st_size > 0


def test_sem_reel_youtube_nao_gera_video_novo(monkeypatch):
    ag = dict(agenda())
    ag["instagram"] = {**ag["instagram"], "reels": []}
    config.salvar_agenda(ag)
    _ligar("youtube")
    posts = gerar_dia(date(2030, 2, 6), incluir_passados=True)
    assert not [p for p in posts if p.plataforma == "youtube"]


def test_youtube_login_e_envio(tmp_path, monkeypatch):
    config.salvar_ajustes({"youtube_client_id": "cid", "youtube_client_secret": "seg", "modo_teste": False})
    url = youtube.url_autorizacao("https://exemplo.com/youtube/callback", "st1")
    q = parse_qs(urlparse(url).query)
    assert q["client_id"] == ["cid"] and q["access_type"] == ["offline"] and q["state"] == ["st1"]

    pedidos = []

    def r(req):
        pedidos.append(req)
        if req.url.host == "oauth2.googleapis.com":
            corpo = parse_qs(req.content.decode())
            if corpo["grant_type"] == ["authorization_code"]:
                return httpx.Response(200, json={"access_token": "a1", "refresh_token": "r1"})
            assert corpo["refresh_token"] == ["r1"]
            return httpx.Response(200, json={"access_token": "a2"})
        if req.url.path.endswith("/channels"):
            return httpx.Response(200, json={"items": [{"snippet": {"title": "E10 Educacional"}}]})
        if req.method == "POST" and "upload" in req.url.path:
            assert req.url.params["uploadType"] == "resumable"
            return httpx.Response(200, headers={"location": "https://www.googleapis.com/upload/sessao1"})
        if req.method == "PUT":
            assert len(req.content) == 1000
            return httpx.Response(200, json={"id": "vid123"})
        return httpx.Response(404)
    assert youtube.trocar_codigo("cod", "https://x/cb", _cliente(r)) == {"canal": "E10 Educacional"}
    assert settings().youtube_refresh_token == "r1"
    res = youtube.YouTube(_cliente(r)).publicar("reel", [_video(tmp_path)], "Dica #vendas #provedor", "Feche mais")
    assert res.link == "https://youtube.com/shorts/vid123"
    import json
    meta = json.loads(next(p for p in pedidos if p.method == "POST" and "upload" in p.url.path).content)
    assert meta["snippet"]["title"] == "Feche mais #Shorts" and meta["snippet"]["tags"] == ["vendas", "provedor"]


def test_tiktok_login_e_envio(tmp_path, monkeypatch):
    config.salvar_ajustes({"tiktok_client_key": "ck", "tiktok_client_secret": "cs", "modo_teste": False})
    monkeypatch.setattr(tiktok.time, "sleep", lambda s: None)
    status = iter(["PROCESSING_UPLOAD", "PUBLISH_COMPLETE"])
    enviado = []

    def r(req):
        p = req.url.path
        if p.endswith("/oauth/token/"):
            corpo = parse_qs(req.content.decode())
            novo = "r2" if corpo["grant_type"] == ["refresh_token"] else "r1"
            return httpx.Response(200, json={"access_token": "a", "refresh_token": novo})
        if p.endswith("/user/info/"):
            return httpx.Response(200, json={"data": {"user": {"username": "e10educacional"}}})
        if p.endswith("/creator_info/query/"):
            return httpx.Response(200, json={"data": {"privacy_level_options": ["SELF_ONLY"]}, "error": {"code": "ok"}})
        if p.endswith("/video/init/"):
            import json
            info = json.loads(req.content)
            assert info["post_info"]["privacy_level"] == "SELF_ONLY"
            assert info["source_info"]["video_size"] == 1000
            return httpx.Response(200, json={"data": {"publish_id": "pub1", "upload_url": "https://up.tiktok/u"},
                                             "error": {"code": "ok"}})
        if req.method == "PUT":
            enviado.append(req.headers["content-range"])
            return httpx.Response(201)
        if p.endswith("/status/fetch/"):
            return httpx.Response(200, json={"data": {"status": next(status)}, "error": {"code": "ok"}})
        return httpx.Response(404)
    assert tiktok.trocar_codigo("cod", "https://exemplo.com/tiktok/callback", _cliente(r)) == {"usuario": "e10educacional"}
    res = tiktok.TikTok(_cliente(r)).publicar("reel", [_video(tmp_path)], "Dica de vendas")
    assert enviado == ["bytes 0-999/1000"]
    assert res.id_externo.startswith("pub1") and "auditoria" in res.id_externo
    assert settings().tiktok_refresh_token == "r2"  # guardou o refresh token novo


def test_tela_canais_conectar_e_callback(monkeypatch):
    from e10post import web
    monkeypatch.setattr(youtube, "trocar_codigo", lambda code, redir: config.salvar_ajustes(
        {"youtube_refresh_token": "r", "youtube_canal": "Canal E10"}) or {"canal": "Canal E10"})
    with TestClient(web.app) as c:
        assert "YouTube Shorts" in c.get("/canais", auth=AUTH).text
        r = c.post("/canais/youtube", auth=AUTH, follow_redirects=False, data={
            "acao": "conectar_web", "ativo": "on", "horario": "18:45", "privacidade": "public",
            "youtube_client_id": "cid", "youtube_client_secret": "seg"})
        assert r.headers["location"].startswith(youtube.AUTH_URL)
        st = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
        assert agenda()["youtube"]["ativo"] and agenda()["youtube"]["videos"][0]["horario"] == "18:45"
        # estado errado é recusado
        r = c.get("/youtube/callback?code=x&state=falso", auth=AUTH, follow_redirects=False)
        assert "expirado" in r.headers["location"]
        r = c.get(f"/youtube/callback?code=x&state={st}", auth=AUTH)
        assert "Canal E10" in r.text
        r = c.post("/canais/youtube", auth=AUTH, data={"acao": "desconectar"})
        assert settings().youtube_refresh_token == "" and not agenda()["youtube"]["ativo"]
        assert settings().youtube_client_secret == "seg"  # chave continua salva


def test_youtube_conectar_com_codigo(monkeypatch):
    """Jeito fácil: clicar em Conectar, digitar o código no Google, Permitir."""
    from e10post import web
    config.salvar_ajustes({"youtube_client_id": "cid", "youtube_client_secret": "seg"})
    respostas = iter(["authorization_pending", "ok"])

    def r(req):
        corpo = parse_qs(req.content.decode()) if req.content else {}
        if req.url.path == "/device/code":
            assert corpo["scope"] == [youtube.ESCOPO_CODIGO] and corpo["client_id"] == ["cid"]
            return httpx.Response(200, json={"device_code": "dev1", "user_code": "ABCD-EFGH", "expires_in": 1800,
                                             "interval": 5, "verification_url": "https://www.google.com/device"})
        if req.url.path == "/token":
            assert corpo["device_code"] == ["dev1"] and corpo["client_secret"] == ["seg"]
            if next(respostas) == "authorization_pending":
                return httpx.Response(428, json={"error": "authorization_pending"})
            return httpx.Response(200, json={"access_token": "a", "refresh_token": "rdev"})
        if req.url.path.endswith("/channels"):
            return httpx.Response(200, json={"items": [{"snippet": {"title": "E10 Educacional"}}]})
        return httpx.Response(404)
    cli = _cliente(r)
    monkeypatch.setattr(youtube.httpx, "Client", lambda *a, **k: cli)
    with TestClient(web.app) as c:
        html = c.get("/canais", auth=AUTH).text
        assert "Conectar YouTube" in html and "App do Google configurado" in html
        r = c.post("/canais/youtube", auth=AUTH, data={"acao": "conectar", "horario": "19:00"})
        assert "ABCD-EFGH" in r.text and "google.com/device" in r.text
        assert c.get("/canais/youtube/status", auth=AUTH).json() == {"estado": "esperando"}
        d = c.get("/canais/youtube/status", auth=AUTH).json()
        assert d["estado"] == "ok" and "E10 Educacional" in d["msg"]
        assert settings().youtube_refresh_token == "rdev" and settings().youtube_canal == "E10 Educacional"
        assert settings().youtube_client_id == "cid"  # campo vazio no formulário não apaga o app


def test_youtube_codigo_erros(monkeypatch):
    config.salvar_ajustes({"youtube_client_id": "web-cid", "youtube_client_secret": "s"})
    cli = _cliente(lambda req: httpx.Response(401, json={"error": "invalid_client"}))
    import pytest
    with pytest.raises(youtube.ErroYouTube, match="TVs e dispositivos"):
        youtube.iniciar_codigo(cli)
    cli = _cliente(lambda req: httpx.Response(428, json={"error": "access_denied"}))
    with pytest.raises(youtube.ErroYouTube, match="Permitir"):
        youtube.verificar_codigo("d", cli)


def test_reel_com_voz_e_musica(monkeypatch, tmp_path):
    """Locução simulada: o vídeo cresce para caber a fala e sai com áudio."""
    import subprocess
    from e10post.agents import locutor
    from e10post.orquestrador import _pasta  # noqa: F401

    def falsa(texto, destino):
        destino.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=300:duration=4",
                        str(destino)], check=True)
        return destino
    monkeypatch.setattr(locutor, "narrar", falsa)
    musica_dir = config.DIR_ASSETS_USUARIO / "musicas"
    musica_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=600:duration=30",
                    str(musica_dir / "trilha.mp3")], check=True)
    posts = gerar_dia(date(2030, 3, 5), incluir_passados=True)
    reel = next(p for p in posts if p.formato == "reel")
    mp4 = settings().dir_midia / next(m for m in reel.midias if m.endswith(".mp4"))
    from e10post.agents.locutor import duracao
    n = len(reel.conteudo["slides"])
    assert duracao(mp4) > n * 4  # cada cena tem 4s de fala
    assert all(s.get("fala") for s in reel.conteudo["slides"])


def test_refazer_fila_atualiza_copias_e_cores_do_logo(monkeypatch):
    from PIL import Image
    from e10post import web
    _ligar("youtube")
    posts = gerar_dia(date(2030, 3, 6), incluir_passados=True)
    copia = next(p for p in posts if p.plataforma == "youtube")
    antes = (settings().dir_midia / copia.midias[0]).stat().st_mtime_ns
    with TestClient(web.app) as c:
        logo = Image.new("RGBA", (200, 200), (200, 30, 30, 255))
        import io
        b = io.BytesIO(); logo.save(b, "PNG"); b.seek(0)
        c.post("/marca/logo", auth=AUTH, files={"arquivo": ("logo.png", b, "image/png")})
    assert agenda() and config.marca()["visual"]["cor_primaria"].lower() != "#0b2d5b"
    from e10post.orquestrador import refazer_fila
    assert refazer_fila() >= len(posts)
    copia2 = db.buscar(copia.id)
    assert (settings().dir_midia / copia2.midias[0]).stat().st_mtime_ns != antes


def test_video_do_banco_com_defeito_nao_derruba_o_reel(tmp_path):
    """Vídeo baixado corrompido: a cena usa a arte e o Reel sai mesmo assim."""
    from PIL import Image
    from e10post.agents import editor_video
    arte, texto = tmp_path / "a.jpg", tmp_path / "t.png"
    Image.new("RGB", (1080, 1920), (0, 40, 90)).save(arte)
    Image.new("RGBA", (1080, 1920), (0, 0, 0, 0)).save(texto)
    ruim = tmp_path / "ruim.mp4"
    ruim.write_bytes(b"<html>nao e video</html>")
    bom = tmp_path / "bom.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=1920x1080:r=25", "-t", "2", str(bom)],
                   check=True)
    cenas = [editor_video.Cena(imagem=arte, video=ruim, texto=texto),
             editor_video.Cena(imagem=arte, video=bom, texto=texto)]
    saida = editor_video.montar_cenas(cenas, tmp_path / "reel.mp4", None)
    assert saida.exists() and saida.stat().st_size > 10_000
    assert not list(tmp_path.glob("_cena_*.mp4"))  # temporários apagados
    try:
        editor_video._ffmpeg(["ffmpeg", "-v", "error", "-i", str(ruim), "-f", "null", "-"])
    except editor_video.ErroVideo as e:
        assert "ruim.mp4" in str(e) or "Invalid" in str(e)  # mostra o motivo, não o comando
