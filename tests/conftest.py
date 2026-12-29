import os
import tempfile

os.environ.update(DIR_DADOS=tempfile.mkdtemp(prefix="cortes_teste_"), SEM_AGENDADOR="1", PAINEL_USUARIO="admin",
                  PAINEL_SENHA="teste", MODO_TESTE="1")
for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET",
          "YOUTUBE_REFRESH_TOKEN"):
    os.environ[k] = ""

import shutil
import subprocess

import pytest

from cortes import ajudante, config, db


@pytest.fixture(autouse=True)
def limpo():
    """Cada teste começa com o banco, os arquivos e as configurações vazios."""
    shutil.rmtree(config.DIR_DADOS, ignore_errors=True)
    config._cache = None
    config.settings()
    ajudante._andamento.clear()
    yield


@pytest.fixture(scope="session")
def gameplay(tmp_path_factory):
    """Gravação deitada de 60 s: quase silêncio, com dois 'gritos' (20-22 s e 45-47 s)."""
    arq = tmp_path_factory.mktemp("video") / "gameplay.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=60", "-f", "lavfi", "-i",
                    "anoisesrc=d=60:c=pink:a=0.6", "-af",
                    "volume='if(between(t,20,22)+between(t,45,47),1,0.01)':eval=frame", "-c:v", "libx264", "-preset",
                    "ultrafast", "-crf", "32", "-c:a", "aac", "-shortest", str(arq)], check=True)
    return arq


@pytest.fixture
def video(gameplay):
    """O vídeo já enviado, esperando na fila."""
    from cortes import midia, oficina
    v = db.salvar(db.Video(nome="gameplay.mp4", jogo_nome="Blox Fruits", jogo_link="https://www.roblox.com/games/2753915549",
                           opcoes={"quantidade": 2, "tamanho": "curto", "layout": "auto", "legendas": True,
                                   "pular_parado": True}, **midia.info(gameplay)))
    destino = oficina.pasta(v.id) / "original.mp4"
    shutil.copy(gameplay, destino)
    v.arquivo = oficina.rel(destino)
    return db.salvar(v)
