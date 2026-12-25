"""Servidor pequeno: montar o vídeo gastando pouca memória e não encher o disco."""
import json
import subprocess
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from e10post import db, orquestrador, web
from e10post.agents import editor_video
from e10post.config import settings


def _info(video):
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries",
                        "stream=codec_type,nb_read_frames,duration,width,height", "-of", "json", str(video)],
                       capture_output=True, text=True, check=True)
    return {s["codec_type"]: s for s in json.loads(r.stdout)["streams"]}


def test_monta_com_no_maximo_dois_clipes_abertos(tmp_path, monkeypatch, caplog):
    """Abrir todas as cenas juntas derrubava o ffmpeg por falta de memória (código -9)."""
    cenas = []
    for i in range(5):
        clipe = tmp_path / f"cena_{i}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=30:d=3.5",
                        "-pix_fmt", "yuv420p", str(clipe)], check=True)
        cenas.append(editor_video.Cena(imagem=tmp_path / "x.jpg", video=clipe))
    abertos, original = [], editor_video._ffmpeg
    monkeypatch.setattr(editor_video, "_ffmpeg", lambda cmd: (
        abertos.append(sum(1 for a, b in zip(cmd, cmd[1:]) if a == "-i" and b.endswith(".mp4"))), original(cmd))[1])
    saida = editor_video.montar_cenas(cenas, tmp_path / "saida" / "reel.mp4", None)
    assert max(abertos) == 2
    assert not [r for r in caplog.records if "corte seco" in r.message]  # todas as transições funcionaram
    info = _info(saida)
    segundos = 5 * 3.5 - 4 * editor_video.TRANSICAO
    assert int(info["video"]["nb_read_frames"]) == round(segundos * 30)
    assert (info["video"]["width"], info["video"]["height"]) == (1080, 1920)
    assert abs(float(info["audio"]["duration"]) - segundos) < 0.1
    assert [f.name for f in saida.parent.iterdir()] == ["reel.mp4"]  # nenhum temporário sobrou


def test_transicao_que_falha_vira_corte_seco(tmp_path, monkeypatch):
    """No ffmpeg 7 da VPS a transição falhava e o Reel inteiro se perdia."""
    cenas = []
    for i in range(3):
        clipe = tmp_path / f"cena_{i}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=270x480:r=30:d=3.5",
                        "-pix_fmt", "yuv420p", str(clipe)], check=True)
        cenas.append(editor_video.Cena(imagem=tmp_path / "x.jpg", video=clipe))
    original, falhas = editor_video._ffmpeg, []

    def sem_xfade(cmd):
        if any("xfade" in str(x) for x in cmd):
            falhas.append(1)
            raise editor_video.ErroVideo("ffmpeg falhou: The inputs needs to be a constant frame rate")
        return original(cmd)
    monkeypatch.setattr(editor_video, "_ffmpeg", sem_xfade)
    info = _info(editor_video.montar_cenas(cenas, tmp_path / "saida" / "reel.mp4", None))
    assert len(falhas) == 2 and int(info["video"]["nb_read_frames"]) == round((3 * 3.5 - 2 * 0.5) * 30)


def _post(status, dias_atras, id_externo="ig-1", plataforma="instagram"):
    quando = (datetime.now(settings().fuso) - timedelta(days=dias_atras)).isoformat()
    p = db.salvar(db.Post(plataforma=plataforma, formato="reel", pilar="dica", agendado_para=quando, titulo="Limpeza",
                          status=status, id_externo=id_externo if status == db.PUBLICADO else "",
                          link="https://exemplo.com/p/1", publicado_em=quando if status == db.PUBLICADO else ""))
    pasta = settings().dir_midia / quando[:10] / f"{p.id:05d}_reel"
    pasta.mkdir(parents=True)
    for nome in ("capa_01.jpg", "reel.mp4", "voz_01.mp3"):
        (pasta / nome).write_bytes(b"x" * 1000)
    p.midias = [(pasta / n).relative_to(settings().dir_midia).as_posix() for n in ("capa_01.jpg", "reel.mp4")]
    return db.salvar(p), pasta


def test_limpeza_so_apaga_o_que_ja_foi_publicado_ha_mais_de_3_dias():
    velho, pasta_velha = _post(db.PUBLICADO, 4)
    guardados = [_post(db.PUBLICADO, 2), _post(db.ERRO, 10, plataforma="youtube"), _post(db.AGUARDANDO, 10),
                 _post(db.APROVADO, 10), _post(db.PUBLICADO, 10, id_externo="teste-123")]
    assert orquestrador.limpar_publicados() >= 3000
    assert not pasta_velha.exists()  # inclusive a locução
    limpo = db.buscar(velho.id)
    assert limpo.midias == [] and limpo.status == db.PUBLICADO and limpo.link  # segue no histórico
    for p, pasta in guardados:
        assert len(list(pasta.iterdir())) == 3 and db.buscar(p.id).midias == p.midias
    with TestClient(web.app) as c:
        pagina = c.get(f"/post/{velho.id}", auth=("admin", "teste")).text
    assert "Arquivo apagado do servidor" in pagina and "a criação falhou" not in pagina
    for p, _ in guardados + [(velho, None)]:
        db.apagar(p.id)


def test_refazer_fila_nao_esvazia_copia_de_reel_ja_limpo(monkeypatch):
    reel, _ = _post(db.PUBLICADO, 4)
    copia, pasta = _post(db.AGUARDANDO, 0, plataforma="youtube")
    copia.conteudo["copia_do_post"] = reel.id
    db.salvar(copia)
    orquestrador.limpar_publicados()
    monkeypatch.setattr(orquestrador, "renderizar", lambda p, c: p)
    orquestrador.refazer_fila()
    assert db.buscar(copia.id).midias == copia.midias and (pasta / "reel.mp4").exists()
    for p in (reel, copia):
        db.apagar(p.id)


def test_login_vencido_do_youtube_explica_o_que_fazer():
    from e10post import config
    from e10post.platforms.youtube import ErroYouTube, YouTube
    config.salvar_ajustes({"youtube_client_id": "id", "youtube_client_secret": "seg", "youtube_refresh_token": "tok"})
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(
        400, json={"error": "invalid_grant", "error_description": "Token has been expired or revoked."})))
    with pytest.raises(ErroYouTube) as e:
        YouTube(http)._token()
    assert "o login venceu" in str(e.value) and "Publicar aplicativo" in str(e.value) and "{" not in str(e.value)


def test_clicar_em_varios_posts_cria_um_por_vez(monkeypatch):
    """Dois 'Tentar criar de novo' seguidos rodavam juntos e dobravam a memória."""
    import threading
    import time
    posts = [db.salvar(db.Post(plataforma="instagram", formato="reel", pilar="dica", titulo=f"P{i}", status=db.ERRO,
                               agendado_para="2030-01-01T18:30:00-03:00")) for i in range(3)]
    juntos, maximo, feitos, solta = [0], [0], [], threading.Event()

    def refazer(p):
        juntos[0] += 1
        maximo[0] = max(maximo[0], juntos[0])
        solta.wait(5)
        juntos[0] -= 1
        feitos.append(p.id)
    monkeypatch.setattr(orquestrador, "refazer_midia", refazer)
    with TestClient(web.app) as c:
        def clicar(p):
            r = c.post(f"/post/{p.id}/rapido", data={"acao": "refazer_midia"}, auth=("admin", "teste"))
            time.sleep(0.2)
            return r.text
        assert "Entrou na fila" not in clicar(posts[0])
        assert "Entrou na fila" in clicar(posts[1])
        clicar(posts[1])  # clique repetido não duplica
        clicar(posts[2])
        assert c.get("/progresso", auth=("admin", "teste")).json()["fila"] == 2
        db.apagar(posts[2].id)  # rejeitado enquanto esperava
        solta.set()
        for _ in range(50):
            if not web._tarefas:
                break
            time.sleep(0.1)
    assert maximo[0] == 1 and feitos == [posts[0].id, posts[1].id]
    for p in posts[:2]:
        db.apagar(p.id)
