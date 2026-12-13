"""Barra de progresso, Gemini lotado, repescagem e arte completa feita pelo GPT."""
import base64
import io
import json
from datetime import date

import httpx
from PIL import Image

from e10post import agendador, config, llm, progresso
from e10post.agents import ilustrador


def _png(cor=(200, 40, 40)) -> str:
    b = io.BytesIO()
    Image.new("RGB", (1024, 1536), cor).save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


def test_progresso_conta_etapas():
    progresso.iniciar("Teste", 4)
    progresso.etapa("item 1", 0)
    progresso.detalhe("animando", 0.5)
    e = progresso.ler()
    assert e["ativo"] and e["porcentagem"] == 12 and e["detalhe"] == "animando"
    progresso.etapa("item 3", 2)
    assert progresso.ler()["porcentagem"] == 50
    progresso.terminar("✅ pronto")
    e = progresso.ler()
    assert not e["ativo"] and e["porcentagem"] == 100 and e["etapa"] == "✅ pronto"


def test_gerar_dia_atualiza_progresso_e_rota():
    from e10post.orquestrador import gerar_dia
    gerar_dia(date(2030, 6, 4), incluir_passados=True)
    e = progresso.ler()
    assert not e["ativo"] and e["porcentagem"] == 100 and "posts criados" in e["etapa"]
    from fastapi.testclient import TestClient
    from e10post.web import app
    r = TestClient(app).get("/progresso", auth=("admin", "teste"))
    assert r.status_code == 200 and r.json()["porcentagem"] == 100


def test_gemini_lotado_tenta_de_novo(monkeypatch):
    config.salvar_ajustes({"gemini_api_key": "g", "gemini_modelo": "gemini-x"})
    monkeypatch.setattr(llm, "ESPERAS_GEMINI", (0.01, 0.01, 0.01))
    vezes = []

    def r(req):
        vezes.append(1)
        if len(vezes) < 3:
            return httpx.Response(503, json={"error": {"message": "This model is currently experiencing high demand."}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
    cliente = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(llm.httpx, "Client", lambda *a, **k: cliente)
    assert llm.gemini("s", "p") == "ok" and len(vezes) == 3


def test_repescagem_so_quando_faltou(monkeypatch):
    chamadas = []
    monkeypatch.setattr(agendador, "gerar_dia", lambda d: chamadas.append(d) or [])
    alvo = agendador.amanha()
    from e10post import orquestrador
    monkeypatch.setattr(orquestrador, "ultima_producao",
                        lambda: {"dia": alvo.isoformat(), "itens": [{"situacao": "criado"}]})
    agendador.repescar()
    assert chamadas == []
    monkeypatch.setattr(orquestrador, "ultima_producao",
                        lambda: {"dia": alvo.isoformat(), "itens": [{"situacao": "erro"}]})
    agendador.repescar()
    assert chamadas == [alvo]


def test_direcao_de_arte_varia_na_semana():
    nomes = {ilustrador.escolher_direcao(date(2031, 1, 6 + i), "feed")[0] for i in range(7)}
    assert len(nomes) == 7
    d = date(2031, 1, 6)
    assert len({ilustrador.escolher_direcao(d, f)[0] for f in ("feed", "story", "carrossel")}) == 3


def test_arte_completa_pelo_gpt_so_com_logo(monkeypatch):
    config.salvar_ajustes({"openai_api_key": "sk", "fonte_imagens": "ia", "imagens_ia_limite_dia": "20",
                           "imagens_ia_qualidade": "low", "imagens_ia_modo": "arte"})
    pedidos = []

    def r(req):
        pedidos.append(json.loads(req.content))
        return httpx.Response(200, json={"data": [{"b64_json": _png()}]})
    cliente = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(ilustrador.httpx, "Client", lambda *a, **k: cliente)
    from e10post.orquestrador import gerar_dia
    posts = [p for p in gerar_dia(date(2030, 6, 5), incluir_passados=True)
             if p.formato in ("feed", "story", "carrossel")]
    assert posts and pedidos
    assert all(p.conteudo["estilo_arte"].startswith("Arte completa") for p in posts)
    assert all('EXACTLY as given' in p["prompt"] and "internet" in p["prompt"] and p["quality"] == "medium"
               for p in pedidos)
    feed = next((p for p in posts if p.formato == "feed"), posts[0])
    img = Image.open(config.settings().dir_midia / feed.midias[0])
    assert img.size in ((1080, 1350), (1080, 1920))
    # o meio da arte é da IA (vermelho), não um fundo do designer
    assert img.getpixel((img.width // 2, img.height // 2))[0] > 150
