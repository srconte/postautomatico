"""Vídeo gravado pelo dono: envia, a IA escreve a legenda e entra na agenda."""
import subprocess
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from e10post import config, db, meus_videos
from e10post.config import settings

AUTH = ("admin", "teste")


def _video(caminho):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=720x1280:rate=30:d=3",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-shortest", "-c:v", "libx264",
                    "-c:a", "aac", str(caminho)], check=True)
    return caminho


def test_envio_vai_para_proxima_vaga(tmp_path, monkeypatch):
    vaga = meus_videos.proxima_vaga()
    assert vaga and datetime.fromisoformat(vaga) > datetime.now(settings().fuso)
    post = meus_videos.processar(_video(tmp_path / "gravei.mov"), "dica de objeção de preço", "vaga")
    assert post.agendado_para == vaga and post.status == db.APROVADO
    assert post.legenda and post.titulo != "Meu vídeo" or not settings().tem_ia
    assert any(m.endswith(".mp4") for m in post.midias) and any(m.endswith(".jpg") for m in post.midias)
    # a vaga ficou ocupada: o próximo vídeo vai para outra
    assert meus_videos.proxima_vaga() != vaga
    # a produção automática não cria outro Reel no mesmo horário
    from e10post.orquestrador import gerar_dia
    dia = datetime.fromisoformat(vaga).date()
    gerar_dia(dia, incluir_passados=True)
    reels = [p for p in db.listar(limite=500) if p.agendado_para == vaga and p.plataforma == "instagram"
             and p.formato == "reel"]
    assert [p.id for p in reels] == [post.id]


def test_ia_ve_o_video_e_escreve(tmp_path, monkeypatch):
    from e10post import llm
    pedidos = []

    def falso(sistema, pedido, formato, **k):
        pedidos.append(pedido)
        return formato(titulo="Como responder 'tá caro'", legenda="Cliente disse que tá caro?", hashtags=["vendas"])
    monkeypatch.setattr(llm, "gerar_estruturado", falso)
    config.salvar_ajustes({"gemini_api_key": "g"})
    quando = (datetime.now() + timedelta(days=3)).replace(hour=10, minute=0).strftime("%Y-%m-%dT%H:%M")
    post = meus_videos.processar(_video(tmp_path / "v.mp4"), "", "escolher", quando)
    tipos = [b["type"] for b in pedidos[0]]
    assert tipos.count("image") >= 3 and "audio" in tipos
    assert post.titulo == "Como responder 'tá caro'" and post.conteudo["hashtags"] == ["#vendas"]
    assert post.agendado_para.startswith(quando)


def test_tela_e_envio_pelo_painel(tmp_path, monkeypatch):
    from e10post import web
    chamado = []
    monkeypatch.setattr(web, "em_segundo_plano", lambda nome, fn, *a: chamado.append(a))
    c = TestClient(web.app)
    assert "Enviar vídeo" in c.get("/meus-videos", auth=AUTH).text
    v = _video(tmp_path / "x.mp4")
    r = c.post("/meus-videos", auth=AUTH, data={"descricao": "oi", "modo": "agora"},
               files={"arquivo": ("x.mp4", v.read_bytes(), "video/mp4")}, follow_redirects=False)
    assert r.status_code == 303 and chamado and chamado[0][0].exists() and chamado[0][2] == "agora"
    r = c.post("/meus-videos", auth=AUTH, data={"modo": "vaga"},
               files={"arquivo": ("x.exe", b"oi", "application/octet-stream")}, follow_redirects=False)
    assert "n%C3%A3o%20aceito" in r.headers["location"] or "aceito" in r.headers["location"]


def test_meu_video_vai_sempre_para_o_youtube(tmp_path):
    config.salvar_ajustes({"youtube_refresh_token": "r"})
    ag = config.agenda()
    config.salvar_agenda({**ag, "youtube": {"ativo": False, "videos": [{"horario": "19:00", "reaproveitar_reel": True}]}})
    post = meus_videos.processar(_video(tmp_path / "y.mp4"), "teste", "vaga")
    copias = [p for p in db.listar(limite=500) if p.conteudo.get("copia_do_post") == post.id]
    assert [c.plataforma for c in copias] == ["youtube"]
    assert copias[0].agendado_para >= post.agendado_para and copias[0].midias
