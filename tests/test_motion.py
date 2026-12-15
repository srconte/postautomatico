"""Vídeos animados (motion graphics): agenda, roteiro, animação e vídeo final."""
import subprocess
from datetime import date, timedelta

from fastapi.testclient import TestClient

from e10post import config, web
from e10post.agents import animador, estrategista, redator
from e10post.config import settings

AUTH = ("admin", "teste")


def test_motion_2x_por_semana_no_lugar_do_reel():
    inicio = date(2031, 3, 3)  # segunda
    semana = [estrategista.montar_grade(inicio + timedelta(i)) for i in range(7)]
    motion = [[p for p in g if config.e_motion(p.pilar)] for g in semana]
    assert [len(m) for m in motion] == [0, 1, 0, 0, 1, 0, 0]  # terça e sexta
    # substitui o reel, não soma (agenda padrão: reels de terça a sexta)
    assert [sum(p.formato == "reel" for p in g) for g in semana] == [0, 1, 1, 1, 1, 0, 0]
    # o assunto muda a cada vídeo
    assert motion[1][0].pilar != motion[4][0].pilar


def test_numero_animado():
    assert animador._valor_numero("73%") == ("", 73.0, "%", 0)
    assert animador._valor_numero("R$ 1.250") == ("R$ ", 1250.0, "", 0)
    assert animador._valor_numero("2,5x") == ("", 2.5, "x", 1)
    assert animador._fmt(1250, 0) == "1.250"


def test_ajustar_motion_garante_gancho_e_cta():
    c = redator.Conteudo(titulo="t", legenda="l", hashtags=[], slides=[
        redator.Slide(titulo="a", tipo_cena="inventado", itens=["x", "y"]), redator.Slide(titulo="b", numero="10%")])
    c = redator.ajustar_motion(c)
    assert [s.tipo_cena for s in c.slides] == ["gancho", "numero", "cta"]


def test_video_motion_completo(tmp_path):
    from e10post.orquestrador import produzir
    p = produzir(estrategista.Pauta(plataforma="instagram", formato="reel", pilar="motion_spin", horario="18:30"),
                 date(2031, 1, 7))
    assert p.conteudo["estilo"] == "motion" and p.midias[-1].endswith("reel.mp4")
    video = settings().dir_midia / p.midias[-1]
    info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height",
                           "-of", "csv=p=0", str(video)], capture_output=True, text=True).stdout
    assert "video,1080,1920" in info and "audio" in info
    assert not list(video.parent.glob("cena_*.mp4"))  # só o vídeo final fica
    assert [s["tipo_cena"] for s in p.conteudo["slides"]][:2] == ["gancho", "etapas"]


def test_tela_agenda_motion_e_resumo():
    with TestClient(web.app) as c:
        html = c.get("/agenda", auth=AUTH).text
        assert "Vídeos animados" in html and "Quanto sai com esta agenda" in html and "Por mês" in html
        import json
        ag = json.loads(html.split("const AG = ")[1].split(";\n")[0])
        ag["motion"] = {"ativo": True, "horario": "19:15", "dias": ["qua"], "pilares_rotativos": ["motion_objecao"]}
        c.post("/agenda", auth=AUTH, data={"dados": json.dumps(ag)})
    assert config.config_motion()["dias"] == ["qua"]
    quarta = estrategista.montar_grade(date(2031, 3, 5))
    assert [p.pilar for p in quarta if p.formato == "reel" and p.horario == "19:15"] == ["motion_objecao"]


def test_relatorio_da_producao_explica_o_que_aconteceu(monkeypatch):
    from e10post import orquestrador
    original = orquestrador.produzir

    def produzir(pauta, dia):
        if pauta.formato == "story" and pauta.horario == "12:30":
            raise RuntimeError("Gemini fora do ar")
        return original(pauta, dia)
    monkeypatch.setattr(orquestrador, "produzir", produzir)
    orquestrador.gerar_dia(date(2031, 4, 9), incluir_passados=True)
    rel = orquestrador.ultima_producao()
    assert rel["dia"] == "2031-04-09"
    erro = [r for r in rel["itens"] if r["situacao"] == "erro"]
    assert len(erro) == 1 and "Gemini fora do ar" in erro[0]["detalhe"]
    assert any(r["tipo"] in ("Reel", "Vídeo animado") and r["situacao"] == "criado" for r in rel["itens"])
    # dia passado sem incluir_passados: tudo "horário passou"
    orquestrador.gerar_dia(date(2020, 1, 1))
    assert {r["situacao"] for r in orquestrador.ultima_producao()["itens"]} == {"horario_passou"}
    from fastapi.testclient import TestClient
    from e10post.agents import diretor
    monkeypatch.setattr(diretor, "briefing_salvo", lambda: {"texto": "x"})
    with TestClient(web.app) as c:
        assert "Última produção" in c.get("/", auth=AUTH).text


def test_cenas_novas_renderizam(tmp_path):
    from e10post.agents import animador
    cenas = [
        {"tipo": "chat", "rotulo": "Carlos", "itens": ["C: Tá caro", "V: Caro comparado a quê?"]},
        {"tipo": "ligacao", "rotulo": "Dona Marta", "titulo": "Quero cancelar"},
        {"tipo": "quiz", "titulo": "O que fazer?", "itens": ["A) Desconto", "B) Perguntar"], "rotulo": "B"},
        {"tipo": "grafico", "titulo": "Conversão", "itens": ["Sem: 8%", "Com: 31%"]},
        {"tipo": "fluxo", "titulo": "Caminho", "itens": ["Provedor: origem", "ONU: recebe", "Roteador: Wi-Fi"]},
        {"tipo": "personagens", "itens": ["C(bravo): Caiu de novo!", "V(neutro): Vou resolver agora", "C(feliz): Ótimo"]},
        {"tipo": "casa", "rotulo": "ruim", "titulo": "Roteador no armário"},
        {"tipo": "casa", "rotulo": "frequencias"},
    ]
    for i, c in enumerate(cenas):
        v = animador.renderizar_cena(c, 1.2, tmp_path / f"c{i}.mp4", fala="Olha só isso aqui na É dez",
                                     voz_inicio=0.1, voz_duracao=1.0)
        assert v.stat().st_size > 1000
    p = animador.tempos_palavras("Fala com a É dez agora", 0.5, 2.0)
    assert [x[0] for x in p] == ["Fala", "com", "a", "E10", "agora"] and p[0][1] == 0.5 and p[-1][2] <= 2.5


def test_todos_os_reels_animados():
    from e10post.config import reel_animado
    assert reel_animado("dica_vendas_video", "reel")
    assert not reel_animado("meu_video", "reel") and not reel_animado("dica_vendas_carrossel", "carrossel")
    ag = config.agenda()
    config.salvar_agenda({**ag, "motion": {**config.config_motion(), "todos_reels": False}})
    assert not reel_animado("dica_vendas_video", "reel") and reel_animado("motion_spin", "reel")
    config.salvar_agenda(ag)
