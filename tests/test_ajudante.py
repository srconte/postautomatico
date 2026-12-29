"""Ajudante no computador do dono: o programa de verdade (Deno) baixando e entregando num painel de verdade."""
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from cortes import ajudante, busca, config, db, oficina
from cortes.web import app

JS = Path(__file__).parent.parent / "ajudante" / "ajudante.js"
DENO = shutil.which("deno") or str(Path(sys.executable).parent / "deno")
YT = "livre000001"


def na_espera(**k):
    return db.salvar(db.Video(**{**dict(nome="Desafio no Roblox", duracao=60, status=db.NO_PC, opcoes={"yt": YT}), **k}))


@pytest.fixture
def painel():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    porta = s.getsockname()[1]
    s.close()
    u = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=porta, log_level="error"))
    t = threading.Thread(target=u.run, daemon=True)
    t.start()
    while not u.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{porta}"
    u.should_exit = True
    t.join(5)


def rodar(painel, pasta, ytdlp, chave=None):
    pasta.mkdir(exist_ok=True)
    (pasta / "config.json").write_text(json.dumps({"painel": painel, "chave": chave or ajudante.chave()}))
    (pasta / "yt-dlp").write_text(ytdlp)
    (pasta / "yt-dlp").chmod(0o755)
    # as mesmas permissões do instalador: só fala com o painel, só mexe na própria pasta, só roda o yt-dlp
    r = subprocess.run([DENO, "run", "--no-prompt", f"--allow-net={painel[7:]}", f"--allow-read={pasta}", f"--allow-write={pasta}",
                        f"--allow-run={pasta / 'yt-dlp'}", str(pasta / "ajudante.js"), str(pasta), "uma-vez"],
                       capture_output=True, text=True, timeout=60, env={**os.environ, "NO_COLOR": "1"})
    return r.stdout + r.stderr


@pytest.fixture
def pasta(tmp_path):
    p = tmp_path / "Ajudante com espaço"
    p.mkdir()
    shutil.copy(JS, p)
    return p


def test_baixa_em_casa_e_entrega_na_vps(painel, pasta, gameplay, tmp_path, monkeypatch):
    """yt-dlp de verdade, com vídeo e som separados como no YouTube (DASH num servidor local)."""
    import functools
    import http.server
    dash = tmp_path / "dash"
    dash.mkdir()
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(gameplay), "-map", "0:v", "-map", "0:a", "-c", "copy", "-f", "dash",
                    str(dash / "v.mpd")], check=True)

    class Quieto(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quieto, directory=dash))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    v = na_espera()
    # troca só o endereço: todas as outras opções vão para o yt-dlp como o ajudante mandou
    vistos, andou = [], ajudante.andou
    monkeypatch.setattr(ajudante, "andou", lambda vid, etapa, pct: (andou(vid, etapa, pct), vistos.append((etapa, ajudante.andamento()["porcentagem"]))))
    saida = rodar(painel, pasta, f'''#!/bin/bash
echo "$@" >> "{tmp_path}/pedidos.txt"
exec {sys.executable} -m yt_dlp "${{@:1:$#-1}}" http://127.0.0.1:{web.server_port}/v.mpd
''')
    web.shutdown()
    v = db.video(v.id)
    assert "Entregue" in saida, saida
    assert v.status == db.NA_FILA and (v.largura, v.tem_audio) == (640, 1) and abs(v.duracao - 60) < 0.5
    assert oficina.fonte(v).name == "original.mkv" and not list(config.settings().dir_envios.glob("*.parcial"))
    pedidos = (tmp_path / "pedidos.txt").read_text()
    assert pedidos.count(f"https://www.youtube.com/watch?v={YT}") == 2 and "--js-runtimes deno:" in pedidos
    assert vistos and vistos[0] == ("video", 0) and not ajudante.desatualizado() and ajudante.andamento() is None
    assert ajudante.ligado() and not (pasta / "baixando").exists()


def test_porcentagem_chega_ao_painel(painel, pasta):
    """Download lento de mentira, com as linhas que o yt-dlp escreve: total certo, estimado ou desconhecido (NA)."""
    na_espera()
    vistos, parar = [], threading.Event()

    def olhar():
        while not parar.wait(0.2):
            p = ajudante.andamento()
            if p and (p["etapa"], p["porcentagem"]) not in vistos:
                vistos.append((p["etapa"], p["porcentagem"]))
    t = threading.Thread(target=olhar)
    t.start()
    rodar(painel, pasta, '''#!/bin/bash
case "$*" in *video.%*) echo "QUANTO 10 NA NA"; echo "QUANTO 43 100 NA"; sleep 3.5; echo "QUANTO 80 NA 100.7"; sleep 3.5;;
*) echo "ERROR: Private video" >&2; exit 1;; esac
''')
    parar.set()
    t.join()
    assert ("Baixando o vídeo", 43) in vistos and ("Baixando o vídeo", 79) in vistos, vistos


def test_erro_em_casa_aparece_no_painel(painel, pasta):
    v = na_espera()
    saida = rodar(painel, pasta, '#!/bin/bash\necho "ERROR: [youtube] x: Private video <b>" >&2; exit 1\n')
    v = db.video(v.id)
    assert v.status == db.ERRO and "não está mais disponível" in v.erro, saida
    assert "não reconheceu" in rodar(painel, pasta, "", chave="x" * 30)


def test_ajudante_ignora_pedido_estranho(painel, pasta, monkeypatch):
    monkeypatch.setattr("cortes.web.ajudante.tarefa", lambda: {"id": 1, "yt": "--exec=rm -rf"})
    saida = rodar(painel, pasta, f'#!/bin/bash\ntouch "{pasta}/rodou"\n')
    assert "pedido estranho" in saida and not (pasta / "rodou").exists()


@pytest.fixture
def web():
    with TestClient(app) as c:
        yield c


def test_chave_do_ajudante_nao_abre_o_painel(web):
    k = {"X-Ajudante": ajudante.chave()}
    assert web.get("/ajudante/tarefa").status_code == 401
    assert web.get("/ajudante/tarefa", headers={"X-Ajudante": "errada"}).status_code == 401
    assert web.get("/ajudante/tarefa", headers=k).json() == {}
    assert web.get("/", headers=k).status_code == 401 and web.get("/buscar", headers=k).status_code == 401
    v = db.salvar(db.Video(nome="x", status=db.PRONTO))      # não mexe em vídeo que não está esperando
    assert web.put(f"/ajudante/{v.id}/video?pos=0", content=b"x", headers=k).status_code == 404
    assert web.post(f"/ajudante/{v.id}/fim", data={"video": 1}, headers=k).status_code == 404
    e = na_espera()
    assert web.put(f"/ajudante/{e.id}/outra?pos=0", content=b"x", headers=k).status_code == 404


def test_painel_conta_o_que_esta_acontecendo(web):
    k, v = {"X-Ajudante": ajudante.chave(), "X-Versao": "2"}, na_espera()
    web.auth = ("admin", "teste")

    def etapa():
        return web.get("/progresso").json()["pc"]["etapa"]
    assert "não está conectado" in etapa()
    web.get("/ajudante/tarefa", headers={"X-Ajudante": k["X-Ajudante"]})          # ajudante instalado antes desta versão
    config.salvar_ajustes({"baixar_youtube": True})
    assert "atualize o ajudante" in etapa() and "Atualize o ajudante" in web.get("/buscar").text
    web.get("/ajudante/tarefa", headers=k)
    assert "começa em até 1 minuto" in etapa() and "Atualize o ajudante" not in web.get("/buscar").text
    assert web.post(f"/ajudante/{v.id}/progresso?etapa=entregando&pct=250", headers=k).status_code == 200
    assert web.get("/progresso").json()["pc"] == {"id": v.id, "nome": v.nome, "etapa": "Entregando na VPS", "porcentagem": 100}
    assert web.post(f"/ajudante/{v.id}/progresso?etapa=outra&pct=1", headers=k).status_code == 404
    assert web.post(f"/ajudante/{v.id}/progresso?etapa=video&pct=1").status_code == 401
    db.apagar(v)
    assert web.get("/progresso").json()["pc"] is None


def test_recusa_arquivo_errado_e_retoma_envio(web, gameplay):
    k, v, dados = {"X-Ajudante": ajudante.chave()}, na_espera(duracao=600), gameplay.read_bytes()
    assert web.put(f"/ajudante/{v.id}/video?pos=0", content=dados[:1000], headers=k).json() == {"pos": 1000}
    r = web.put(f"/ajudante/{v.id}/video?pos=0", content=dados[:1000], headers=k)
    assert r.status_code == 409 and r.json() == {"pos": 1000}
    web.put(f"/ajudante/{v.id}/video?pos=1000", content=dados[1000:], headers=k)
    r = web.post(f"/ajudante/{v.id}/fim", data={"video": len(dados)}, headers=k).json()
    assert "duração não bate" in r["erro"] and db.video(v.id).status == db.ERRO


def test_quem_baixa_e_o_computador_depois_de_instalado(web, monkeypatch):
    bloqueado = na_espera(status=db.ERRO, erro=busca.explicar("Sign in to confirm you're not a bot"))
    ingles = na_espera(status=db.ERRO, erro=bloqueado.erro, nome="I Tried Bounty Hunting with ZERO Flash Step Cooldown in Blox Fruits PVP",
                       opcoes={"yt": YT, "auto": True})
    assert "Instale o ajudante" in bloqueado.erro
    web.get("/ajudante/tarefa", headers={"X-Ajudante": ajudante.chave()})      # primeiro sinal: retoma o que estava travado
    assert db.video(bloqueado.id).status == db.NO_PC and db.video(ingles.id).status == db.ERRO
    db.apagar(bloqueado)
    monkeypatch.setattr(busca, "_rodar", lambda *a: pytest.fail("a VPS não deveria tentar"))
    v = na_espera(status=db.NA_FILA)
    oficina.trabalhar_uma_vez()
    assert db.video(v.id).status == db.NO_PC
    db.retomar()
    assert db.video(v.id).status == db.NO_PC                                   # reiniciar a VPS não perde o pedido
    ajudante.esquecer()
    assert db.video(v.id).status == db.ERRO and not ajudante.visto()


def test_painel_mostra_o_comando_do_sistema_certo(web):
    config.salvar_ajustes({"baixar_youtube": True})
    web.auth = ("admin", "teste")
    t = web.get("/buscar").text
    assert "não instalado" in t and f"bash -s -- http://testserver {ajudante.chave()}" in t and "instalar.ps1" in t
    assert t.index("instalar.sh") < t.index("instalar.ps1")
    t = web.get("/buscar", headers={"user-agent": "Mozilla/5.0 (Windows NT 10.0)"}).text
    assert t.index("instalar.ps1") < t.index("instalar.sh")


def test_so_video_brasileiro():
    def ok(titulo, idioma="", pais="", descricao=""):
        return busca.brasileiro({"titulo": titulo, "idioma": idioma, "descricao": descricao}, pais)
    for fora in ("I Tried Bounty Hunting with ZERO Flash Step Cooldown in Blox Fruits PVP", "SOBREVIVÍ en el bosque con mi hermano",
                 "How to get EVERY fruit", "Blox Fruits PVP", "Como ganar en Roblox"):
        assert not ok(fora), fora
    for br in ("Tentei zerar Blox Fruits sem morrer", "99 NOITES NA FLORESTA com inscritos", "JOGANDO BROOKHAVEN", "O monstro mais rápido do Roblox"):
        assert ok(br), br
    assert ok("Blox Fruits PVP", pais="BR") and ok("Blox Fruits PVP", idioma="pt-BR") and ok("Blox Fruits PVP", descricao="hoje eu fui caçar")
    assert not ok("Blox Fruits PVP", pais="US") and not ok("Meu jogo novo", idioma="pt-PT") and not ok("Meu jogo novo", idioma="pt", pais="PT")
    assert not ok("I got the best fruit", pais="BR") and not ok("Blox Fruits PVP", descricao="www.canal.com.br")
