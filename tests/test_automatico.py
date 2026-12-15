"""Fluxo 'escreva uma vez': logo + texto -> Diretor de Criação configura tudo."""
import io
import subprocess
from datetime import date

from PIL import Image, ImageDraw

from e10post import config, db
from e10post.agents import banco_imagens, diretor, estrategista
from e10post.config import agenda, marca, pilares, settings


def _logo_teste() -> bytes:
    im = Image.new("RGBA", (400, 200), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 260, 200), fill=(10, 40, 120, 255))     # azul escuro dominante
    d.ellipse((280, 40, 390, 150), fill=(255, 140, 0, 255))     # laranja vivo
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_cores_do_logo(tmp_path):
    p = tmp_path / "logo.png"
    p.write_bytes(_logo_teste())
    c = diretor.cores_do_logo(p)
    r, g, b = (int(c["cor_primaria"][i:i + 2], 16) for i in (1, 3, 5))
    assert b > r and b > 80                 # principal = azul
    assert c["cor_destaque"].upper().startswith("#F")  # destaque = laranja
    assert c["cor_texto"] == "#FFFFFF"


def _plano(**extra):
    base = dict(
        resumo_para_o_dono="Configurei tudo.", nome="E10 Educacional", instagram="@e10", site="e10.com.br",
        whatsapp="", descricao="Treinamentos para ISPs", publico_alvo=["ISPs"], servicos=["Curso de vendas"],
        vantagens=["Prático"], provas_sociais=[], chamada_padrao="Fale com a E10", tom_de_voz="direto",
        proibido=["política"], hashtags_base=["e10", "#isp"], cor_primaria="#0A2878", cor_secundaria="#123456",
        cor_destaque="#FF8C00", cor_texto="#FFFFFF", estilos=["foto", "claro", "inexistente"], usar_fotos=True,
        usar_videos=True, direcao_de_imagem="pessoas reais em equipes de vendas",
        buscas_padrao=["sales team", "fiber technician"],
        pilares=[diretor.Pilar(chave="dica_vendas", nome="Dica de vendas", descricao="..", carrossel=True),
                 diretor.Pilar(chave="frase", nome="Frase", descricao="..")],
        feed=[diretor.Horario(horario="11:00", pilares=["dica_vendas", "frase", "nao_existe"])],
        reels=[diretor.Horario(horario="18:00", pilares=["frase"])],
        stories=[diretor.Horario(horario="09:00", pilares=["frase"]), diretor.Horario(horario="99:00", pilares=["frase"])],
    )
    base.update(extra)
    return diretor.PlanoCriativo(**base)


def test_diretor_configura_tudo_com_ia(monkeypatch):
    monkeypatch.setattr(diretor, "settings", lambda: __import__("dataclasses").replace(config.settings(), anthropic_api_key="x"))
    monkeypatch.setattr(diretor, "pesquisar_web", lambda *a, **k: "A E10 treina provedores.")
    recebido = {}

    def falso(sistema, pedido, formato, esforco="medium", **k):
        recebido["pedido"] = pedido
        return _plano()
    monkeypatch.setattr(diretor, "gerar_estruturado", falso)

    reg = diretor.configurar("Quero fotos de pessoas reais e reels dinâmicos")
    assert reg["resumo"] == "Configurei tudo."
    assert "Quero fotos de pessoas reais" in recebido["pedido"][-1]["text"]
    m = marca()
    assert m["diretrizes_do_dono"].startswith("Quero fotos")
    assert m["hashtags_base"] == ["#e10", "#isp"]
    assert m["visual"]["estilos"] == ["foto", "claro"] and m["visual"]["usar_videos"]
    assert {k for k, v in pilares().items() if not v.get("motion")} == {"dica_vendas", "frase"}
    ag = agenda()["instagram"]
    assert ag["feed"] == [{"horario": "11:00", "pilares_rotativos": ["dica_vendas", "frase"]}]
    assert ag["stories"] == [{"horario": "09:00", "pilar": "frase"}]
    grade = estrategista.montar_grade(date(2031, 3, 3))
    assert len(grade) == 3
    assert diretor.briefing_salvo()["texto"].startswith("Quero fotos")


def test_post_com_foto_e_reel_com_videos_do_banco(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "config_motion", lambda: {**config.MOTION_PADRAO, "todos_reels": False})
    foto = tmp_path / "foto.jpg"
    Image.new("RGB", (1200, 1800), (120, 160, 200)).save(foto)
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=720x1280:rate=30",
                    "-t", "2", "-pix_fmt", "yuv420p", str(video)], check=True)
    buscas = []
    monkeypatch.setattr(banco_imagens, "disponivel", lambda: True)
    monkeypatch.setattr(banco_imagens, "buscar_foto", lambda termos, *a, **k: buscas.append(termos) or foto)
    monkeypatch.setattr(banco_imagens, "buscar_video", lambda termos, *a, **k: buscas.append(termos) or video)

    m = dict(marca())
    m["visual"] = {**m["visual"], "estilos": ["foto"], "usar_fotos": True, "usar_videos": True,
                   "buscas_padrao": ["sales team", "fiber technician"]}
    config.salvar_marca(m)
    posts = __import__("e10post.orquestrador", fromlist=["x"]).gerar_dia(date(2031, 3, 6), incluir_passados=True)  # quinta: sem vídeo animado
    assert posts and all(p.conteudo["estilo"] == "foto" for p in posts)
    reel = next(p for p in posts if p.formato == "reel")
    mp4 = settings().dir_midia / next(x for x in reel.midias if x.endswith(".mp4"))
    assert mp4.exists() and mp4.stat().st_size > 10_000
    assert buscas and all(b in ("sales team", "fiber technician") for b in buscas)  # buscas padrão do Diretor


def test_tela_comecar_sem_ia_aplica_cores_do_logo():
    from fastapi.testclient import TestClient
    from e10post.web import app

    A = ("admin", "teste")
    with TestClient(app) as c:
        r = c.post("/comecar", auth=A, data={"texto": "Quero tudo azul e laranja", "automatico": "on"},
                   files={"logo": ("logo.png", _logo_teste(), "image/png")}, follow_redirects=False)
        assert r.status_code == 303
        assert c.get("/comecar", auth=A).status_code == 200
        assert c.get("/logo", auth=A).status_code == 200
        assert c.get("/previa?estilo=claro", auth=A).status_code == 200
    assert marca()["visual"]["cor_destaque"].upper().startswith("#F")
    assert marca()["diretrizes_do_dono"] == "Quero tudo azul e laranja"
    assert settings().aprovacao_manual is False
