"""Gemini (textos/pesquisa) e imagens da OpenAI, com as APIs simuladas."""
import base64
import io
import json
from datetime import date

import httpx
from PIL import Image

from e10post import config, llm
from e10post.agents import estrategista, ilustrador, redator
from e10post.config import settings


def _png() -> str:
    b = io.BytesIO()
    Image.new("RGB", (1024, 1536), (10, 120, 200)).save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


def test_roteamento_gemini_e_claude():
    assert llm.provedor("texto") == "claude"
    config.salvar_ajustes({"gemini_api_key": "g"})
    assert llm.provedor("texto") == "gemini"  # sem chave do Claude, tudo vai pro Gemini
    config.salvar_ajustes({"anthropic_api_key": "a", "ia_texto": "claude", "ia_pesquisa": "gemini"})
    assert llm.provedor("texto") == "claude" and llm.provedor("pesquisa") == "gemini"
    assert llm.provedor("diretor") == "claude"
    assert settings().tem_ia


def test_gemini_estruturado_e_pesquisa(monkeypatch):
    config.salvar_ajustes({"gemini_api_key": "g", "gemini_modelo": "gemini-x"})
    pedidos = []

    def r(req):
        corpo = json.loads(req.content)
        pedidos.append((str(req.url), req.headers["x-goog-api-key"], corpo))
        if corpo.get("tools"):
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "Viral: técnico dança"}]},
                                  "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://v/1", "title": "TikTok"}}]}}]})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(
            {"titulo": "t", "slides": [{"titulo": "Venda mais"}], "legenda": "l", "hashtags": ["#a"]})}]}}]})
    cliente = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(llm.httpx, "Client", lambda *a, **k: cliente)
    c = llm.gerar_estruturado("sis", "pedido", redator.Conteudo, tarefa="texto")
    assert c.slides[0].titulo == "Venda mais"
    url, chave, corpo = pedidos[0]
    assert "gemini-x:generateContent" in url and chave == "g"
    assert corpo["generationConfig"]["responseMimeType"] == "application/json"
    assert "JSON Schema" in corpo["system_instruction"]["parts"][0]["text"]
    rel = llm.pesquisar_web("sis", "ache virais")
    assert "https://v/1" in rel and pedidos[-1][2]["tools"] == [{"google_search": {}}]


def test_gemini_falha_usa_claude_de_reserva(monkeypatch):
    config.salvar_ajustes({"gemini_api_key": "g", "anthropic_api_key": "a", "ia_texto": "gemini"})
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: (_ for _ in ()).throw(llm.ErroLLM("cota")))

    class Falso:
        class beta:
            class messages:
                @staticmethod
                def parse(**k):
                    class U: input_tokens = output_tokens = 1; cache_read_input_tokens = 0
                    class R: stop_reason = "end_turn"; usage = U
                    R.parsed_output = estrategista.PlanoDoDia(itens=[])
                    return R
    monkeypatch.setattr(llm, "cliente", lambda: Falso)
    assert llm.gerar_estruturado("s", "p", estrategista.PlanoDoDia, tarefa="leve").itens == []


def test_imagem_ia_no_post(monkeypatch):
    config.salvar_ajustes({"openai_api_key": "sk", "fonte_imagens": "ia", "imagens_ia_limite_dia": "2",
                           "imagens_ia_modo": "fundo"})
    pedidos = []

    def r(req):
        pedidos.append(json.loads(req.content))
        assert req.headers["authorization"] == "Bearer sk"
        return httpx.Response(200, json={"data": [{"b64_json": _png()}]})
    cliente = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(ilustrador.httpx, "Client", lambda *a, **k: cliente)
    from e10post import orquestrador
    from e10post.orquestrador import gerar_dia
    monkeypatch.setattr(orquestrador, "ilustrar_cenas", lambda c, n: {})  # aqui só os posts (vídeo: test_video_ilustrado)
    posts = gerar_dia(date(2030, 5, 7), incluir_passados=True)
    com_ia = [p for p in posts if p.conteudo.get("estilo_arte")]
    assert len(com_ia) == 2  # respeitou o limite diário
    assert all(p["size"] == "1024x1536" and "NO text" in p["prompt"] for p in pedidos)
    assert len({p.conteudo["estilo_arte"] for p in com_ia}) >= 1
    # refazer o mesmo post não gasta outra imagem (cache)
    from e10post.orquestrador import conteudo_do_post, renderizar
    n = len(pedidos)
    renderizar(com_ia[0], conteudo_do_post(com_ia[0]))
    assert len(pedidos) == n


def test_divisao_claude_videos_gemini_textos(monkeypatch):
    config.salvar_ajustes({"gemini_api_key": "g", "anthropic_api_key": "a"})
    assert llm.provedor("video") == "claude" and llm.provedor("texto") == "gemini"
    assert llm.provedor("pesquisa") == "gemini"
    chamadas = []
    monkeypatch.setattr(redator, "gerar_estruturado", lambda s, p, f, **k: chamadas.append(k["tarefa"]) or
                        redator.Conteudo(titulo="t", slides=[redator.Slide(titulo="a")], legenda="l", hashtags=[]))
    for formato in ("reel", "feed"):
        redator.escrever(estrategista.Pauta(plataforma="instagram", formato=formato, pilar="dica_rapida", horario="10:00"))
    assert chamadas == ["motion", "texto"]  # Reel agora é animado (roteiro do Claude)


def test_trilha_pelo_clima():
    from e10post.agents import editor_video
    pasta = config.DIR_ASSETS_USUARIO / "musicas"
    pasta.mkdir(parents=True, exist_ok=True)
    for n in ("calma-1.mp3", "motivacional-epic.mp3"):
        (pasta / n).write_bytes(b"x")
    assert editor_video.escolher_musica("motivacional").name == "motivacional-epic.mp3"
    assert editor_video.escolher_musica("Calma").name == "calma-1.mp3"


def test_modelo_de_imagem_inexistente_troca_sozinho(monkeypatch):
    config.salvar_ajustes({"openai_api_key": "sk", "fonte_imagens": "ia", "imagens_ia_modelo": "gpt-image-1-mini"})
    modelos = []

    def r(req):
        m = json.loads(req.content)["model"]
        modelos.append(m)
        if m == "gpt-image-1-mini":
            return httpx.Response(400, json={"error": {"message": "The model 'gpt-image-1-mini' does not exist.",
                                                       "param": "model", "code": "invalid_value"}})
        return httpx.Response(200, json={"data": [{"b64_json": _png()}]})
    cliente = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(ilustrador.httpx, "Client", lambda *a, **k: cliente)
    ok, msg = ilustrador.testar()
    assert ok and "gpt-image-1" in msg and modelos == ["gpt-image-1-mini", "gpt-image-1"]
    assert settings().imagens_ia_modelo == "gpt-image-1"  # guardou o que funciona


def test_erro_real_do_modelo_aparece(monkeypatch):
    """Conta não verificada: mostra esse erro, e não o 'não existe' de outro modelo."""
    config.salvar_ajustes({"openai_api_key": "sk", "imagens_ia_modelo": "gpt-image-1"})

    def r(req):
        m = json.loads(req.content)["model"]
        if m == "gpt-image-1":
            return httpx.Response(403, json={"error": {"message": "Your organization must be verified to use the model",
                                                       "param": "model"}})
        return httpx.Response(400, json={"error": {"message": f"The model '{m}' does not exist.", "param": "model"}})
    cliente = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(ilustrador.httpx, "Client", lambda *a, **k: cliente)
    ok, msg = ilustrador.testar()
    assert not ok and "verified" in msg and "gpt-image-1" in msg


def test_descobre_modelo_liberado_na_chave(monkeypatch):
    config.salvar_ajustes({"openai_api_key": "sk", "imagens_ia_modelo": "gpt-image-1"})
    pedidos = []

    def r(req):
        if req.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "gpt-5"}, {"id": "gpt-image-9"}, {"id": "dall-e-3"}]})
        corpo = json.loads(req.content)
        pedidos.append(corpo)
        if corpo["model"] == "gpt-image-9":
            return httpx.Response(200, json={"data": [{"b64_json": _png()}]})
        return httpx.Response(400, json={"error": {"message": f"The model '{corpo['model']}' does not exist."}})
    cliente = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(ilustrador.httpx, "Client", lambda *a, **k: cliente)
    ok, msg = ilustrador.testar()
    assert ok and "gpt-image-9" in msg and settings().imagens_ia_modelo == "gpt-image-9"
    assert ilustrador._corpo("dall-e-3", "x", "low")["size"] == "1024x1792"


def test_chave_sem_modelo_de_imagem_explica(monkeypatch):
    config.salvar_ajustes({"openai_api_key": "sk", "imagens_ia_modelo": "gpt-image-1"})

    def r(req):
        if req.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "gpt-5"}]})
        return httpx.Response(400, json={"error": {"message": "The model 'x' does not exist."}})
    cliente = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(ilustrador.httpx, "Client", lambda *a, **k: cliente)
    ok, msg = ilustrador.testar()
    assert not ok and "nenhum modelo de imagem liberado" in msg and "Model usage" in msg


def test_gemini_modelo_aposentado_troca_sozinho(monkeypatch):
    config.salvar_ajustes({"gemini_api_key": "g", "gemini_modelo": "gemini-2.5-flash"})
    urls = []

    def r(req):
        urls.append(str(req.url))
        if "gemini-2.5-flash:" in str(req.url):
            return httpx.Response(404, json={"error": {"message": "This model models/gemini-2.5-flash is no longer "
                                  "available to new users. Please update your code to use models/gemini-3.5-flash-lite "
                                  "for the latest features."}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
    cliente = httpx.Client(transport=httpx.MockTransport(r))
    monkeypatch.setattr(llm.httpx, "Client", lambda *a, **k: cliente)
    assert llm.gemini("s", "p") == "ok"
    assert "gemini-3.5-flash-lite:generateContent" in urls[-1]
    assert settings().gemini_modelo == "gemini-3.5-flash-lite"
