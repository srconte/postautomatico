"""Painel 📊 Uso e qualidade das IAs: registro de chamadas, custos e qualidade por grupo."""
import json

import httpx
from fastapi.testclient import TestClient

from e10post import config, db, llm, uso, web
from e10post.agents import analista, redator
from e10post.config import settings

AUTH = ("admin", "teste")


def _limpar():
    with db.conexao() as con:
        con.execute("DELETE FROM uso_ia")


def test_custos():
    assert uso.custo_claude("claude-haiku-5-5", 1_000_000, 0) == 0.10
    assert round(uso.custo_claude("claude-sonnet-5-5", 0, 1_000_000, cache_leitura=1_000_000), 4) == 10.2
    assert uso.custo_claude("claude-opus-5-5", 0, 0, buscas=100) == 1.0
    assert uso.custo_imagem("gpt-image-1-mini", "low") < uso.custo_imagem("gpt-image-1", "high")
    assert uso.custo_imagem("modelo-novo", "medium") > 0


def test_registra_claude_gemini_e_reserva(monkeypatch):
    _limpar()
    config.salvar_ajustes({"gemini_api_key": "g", "anthropic_api_key": "a", "ia_texto": "gemini"})

    def r(req):
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(
            {"titulo": "t", "slides": [{"titulo": "x"}], "legenda": "l", "hashtags": []})}]}}],
            "usageMetadata": {"promptTokenCount": 500, "candidatesTokenCount": 80}})
    cli = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(llm.httpx, "Client", lambda *a, **k: cli)
    llm.gerar_estruturado("s", "p", redator.Conteudo, tarefa="texto")
    assert uso.ultimo_texto == "Gemini"

    class Falso:
        class beta:
            class messages:
                @staticmethod
                def parse(**k):
                    class U:
                        input_tokens, output_tokens = 1000, 2000
                        cache_read_input_tokens, cache_creation_input_tokens = 4000, 0
                        server_tool_use = None
                    class R:
                        stop_reason = "end_turn"; usage = U
                    R.parsed_output = redator.Conteudo(titulo="t", slides=[], legenda="l", hashtags=[])
                    return R
    monkeypatch.setattr(llm, "cliente", lambda: Falso)
    llm.gerar_estruturado("s", "p", redator.Conteudo, tarefa="video")  # vídeo = Claude
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: (_ for _ in ()).throw(llm.ErroLLM("cota esgotada")))
    llm.gerar_estruturado("s", "p", redator.Conteudo, tarefa="texto")  # Gemini falha, Claude cobre
    assert uso.ultimo_texto == "Claude Haiku"

    u = uso.painel()
    c = {x["id"]: x for x in u["cartoes"]}
    assert c["gemini"]["cor"] == "verm" and "cota" in c["gemini"]["ultimo_erro"]
    assert c["gemini"]["custo_mes"] == 0 and c["gemini"]["chamadas_mes"] == 2
    assert c["claude"]["cor"] == "verde" and c["claude"]["chamadas_mes"] == 2
    esperado = 2 * uso.custo_claude("claude-haiku-5-5", 1000, 2000, 4000)
    assert abs(c["claude"]["custo_mes"] - esperado) < 1e-6 and u["reservas_mes"] == 1
    assert c["openai"]["estado"] == "desligada"
    assert abs(uso.total_mes() - esperado) < 1e-6


def test_tela_uso_e_qualidade(monkeypatch):
    _limpar()
    uso.registrar("openai", "gpt-image-1-mini", "imagem", custo=0.015)
    from datetime import date
    from e10post.orquestrador import gerar_dia
    posts = gerar_dia(date(2031, 3, 4), incluir_passados=True)
    assert all(p.conteudo.get("ia_texto") == "exemplo fixo" for p in posts if p.plataforma == "instagram")
    feed = next(p for p in posts if p.formato != "reel" and p.plataforma == "instagram")
    assert feed.conteudo["imagem_fonte"] in ("arte", "banco")
    feed.status, feed.id_externo = db.PUBLICADO, "ig123"
    db.salvar(feed)
    monkeypatch.setattr(analista, "dados", lambda: {"posts": [{"id": "ig123", "views": 900, "likes": 40, "comentarios": 3}]})
    q = {g["grupo"]: g for g in uso.qualidade()}
    g = q["Texto: exemplo fixo"]
    assert g["medidos"] == 1 and g["media_views"] == 900 and g["taxa_aprovacao"] >= 0
    with TestClient(web.app) as cli:
        html = cli.get("/uso", auth=AUTH).text
        assert "Estão funcionando?" in html and "OpenAI (imagens)" in html and "US$ 0.015" in html
        assert "Texto: exemplo fixo" in html
