"""TikTok: login sem domínio, rascunho na caixa de entrada e nada em dobro."""
import hashlib
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from cortes import config, db, oficina, publicador, tiktok, youtube
from cortes.web import app

LIGADO = {"modo_teste": False, "tiktok_client_key": "chave", "tiktok_client_secret": "segredo", "tiktok_refresh_token": "r1",
          "tiktok_nome": "Canal", "tiktok_ativo": True, "youtube_refresh_token": "y", "canal_confirmado": True, "publico": "geral"}


class Falso:
    """TikTok de mentira, com as respostas no formato da documentação."""
    def __init__(self):
        self.inits, self.pedacos, self.tokens, self.status = [], [], [], "SEND_TO_USER_INBOX"
        self.erro_init, self.erro_envio, self.erro_token, self.escopo, self.motivo = "", 0, "", tiktok.ESCOPOS, ""

    def __call__(self, req):
        u, ok = str(req.url), {"error": {"code": "ok", "message": ""}}
        if "/oauth/token/" in u:
            d = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            self.tokens.append(d)
            if self.erro_token:
                return httpx.Response(400, json={"error": self.erro_token, "error_description": "x"})
            return httpx.Response(200, json={"access_token": "a", "refresh_token": f"r{len(self.tokens) + 1}", "expires_in": 86400, "scope": self.escopo})
        if "/user/info/" in u:
            return httpx.Response(200, json={"data": {"user": {"display_name": "Cortes BR"}}, **ok})
        if "/inbox/video/init/" in u:
            assert req.headers["authorization"] == "Bearer a"
            if self.erro_init:
                return httpx.Response(403, json={"error": {"code": self.erro_init, "message": "m"}})
            self.inits.append(json.loads(req.content))
            return httpx.Response(200, json={"data": {"publish_id": f"p{len(self.inits)}", "upload_url": "https://upload.example/v"}, **ok})
        if req.method == "PUT":
            if self.erro_envio:
                self.erro_envio -= 1
                return httpx.Response(503)
            self.pedacos.append((req.headers["content-range"], len(req.read())))
            return httpx.Response(201)
        if "/status/fetch/" in u:
            return httpx.Response(200, json={"data": {"status": self.status, "fail_reason": self.motivo}, **ok})
        return httpx.Response(200, json=ok)


@pytest.fixture
def tt(monkeypatch):
    f, original = Falso(), httpx.Client
    monkeypatch.setattr(tiktok, "_http", lambda: original(transport=httpx.MockTransport(f)))
    monkeypatch.setattr(tiktok.time, "sleep", lambda s: None)
    tiktok._acesso.update(de="", token="", vence=0)
    config.salvar_ajustes(LIGADO)
    return f


def corte(tamanho=1000, **k):
    p = oficina.pasta(1) / f"c{k.get('titulo', 'x')}.mp4"
    p.write_bytes(b"v" * tamanho)
    return db.salvar(db.Corte(**{**dict(video_id=1, inicio=0, fim=20, titulo="x", jogo_nome="Blox Fruits", credito="de Zé (CC BY)",
                                        jogo_link="https://www.roblox.com/games/1", hashtags=["#roblox", "#shorts", "#br"],
                                        arquivo=oficina.rel(p), status=db.APROVADO), **k}))


def linha(c):
    return next(t for t in db.tiktok_lista("pendente", "conferindo", "na_caixa", "publicado", "erro") if t["corte_id"] == c.id)


def agora_vai(c):
    db.tiktok_mudar(c.id, proxima="")
    tiktok.trabalhar()
    return linha(c)


@pytest.mark.parametrize("youtube_falha", [False, True])
def test_sai_no_youtube_e_chega_no_tiktok_uma_vez(tt, monkeypatch, youtube_falha):
    def publicar(self, c, video):
        if youtube_falha:
            raise youtube.ErroYouTube("cota")
        return "id", "https://youtu.be/id"
    monkeypatch.setattr(youtube.YouTube, "publicar", publicar)
    c = corte()
    for _ in range(3):
        publicador.publicar(c)
    tiktok.trabalhar()
    assert linha(c)["status"] == "conferindo" and tt.pedacos == [("bytes 0-999/1000", 1000)]
    assert tt.inits == [{"source_info": {"source": "FILE_UPLOAD", "video_size": 1000, "chunk_size": 1000, "total_chunk_count": 1}}]
    tiktok.trabalhar()
    assert linha(c)["status"] == "na_caixa"
    tt.status = "PUBLISH_COMPLETE"       # você publicou pelo celular
    assert agora_vai(c)["status"] == "publicado" and len(tt.inits) == 1
    assert config.settings().tiktok_refresh_token == "r2" and len(tt.tokens) == 1        # token trocado e reaproveitado


def test_arquivo_grande_vai_em_pedacos_e_insiste(tt, monkeypatch):
    monkeypatch.setattr(tiktok, "MAX_INTEIRO", 64)
    monkeypatch.setattr(tiktok, "PEDACO", 10)
    c, tt.erro_envio = corte(tamanho=97), 2
    db.tiktok_pedir(c.id)
    tiktok.trabalhar()
    assert len(tt.pedacos) == 9 and tt.pedacos[0] == ("bytes 0-9/97", 10) and tt.pedacos[-1] == ("bytes 80-96/97", 17)


def test_resposta_perdida_nao_manda_duas_vezes(tt):
    c, tt.erro_envio = corte(), 3
    db.tiktok_pedir(c.id)
    tiktok.trabalhar()
    t = linha(c)
    assert t["status"] == "pendente" and t["tentativas"] == 1 and t["erro"]
    assert agora_vai(c)["status"] == "conferindo" and len(tt.inits) == 1 and not tt.pedacos     # já tinha chegado
    outro, tt.erro_envio, tt.status = corte(titulo="y"), 3, "PROCESSING_UPLOAD"
    db.tiktok_pedir(outro.id)
    tiktok.trabalhar()
    agora_vai(outro)
    assert len(tt.inits) == 3 and len(tt.pedacos) == 1                                          # não tinha: manda de novo


def test_cinco_rascunhos_ou_login_vencido_esperam_voce(tt):
    c, tt.erro_init = corte(), "spam_risk_too_many_pending_share"
    db.tiktok_pedir(c.id)
    for _ in range(8):
        t = agora_vai(c)
    assert t["status"] == "pendente" and "5 rascunhos" in t["erro"] and t["tentativas"] == 0
    tiktok.trabalhar()          # só tenta de novo daqui a uma hora
    tt.erro_init, tt.erro_token = "", "invalid_grant"
    tiktok._acesso.update(vence=0)
    assert "venceu" in agora_vai(c)["erro"]
    tt.erro_token = ""
    db.tiktok_acordar()
    tiktok.trabalhar()
    assert linha(c)["status"] == "conferindo" and not linha(c)["erro"]
    tt.status, tt.motivo = "FAILED", "duration_check_failed"
    assert agora_vai(c)["status"] == "erro" and "duração" in linha(c)["erro"]


def test_limpeza_espera_o_tiktok_mas_nao_para_sempre(tt):
    novo, velho = db.agora().isoformat(), (db.agora() - timedelta(days=4)).isoformat()
    esperando = corte(titulo="a", status=db.PUBLICADO, publicado_em=novo, privacidade="public")
    antigo = corte(titulo="b", status=db.PUBLICADO, publicado_em=velho, privacidade="public")
    for c in (esperando, antigo):
        db.tiktok_pedir(c.id)
    oficina.limpar()
    assert db.corte(esperando.id).arquivo and not db.corte(antigo.id).arquivo
    tiktok.trabalhar(), tiktok.trabalhar()
    assert linha(antigo)["status"] == "erro" and "já saiu da VPS" in linha(antigo)["erro"]
    oficina.limpar()
    assert not db.corte(esperando.id).arquivo


def test_desligado_ou_em_teste_nada_vai(tt, monkeypatch):
    monkeypatch.setattr(youtube.YouTube, "publicar", lambda self, c, v: ("id", ""))
    config.salvar_ajustes({"tiktok_ativo": False})          # conta que sobrou do sistema antigo
    publicador.publicar(corte(titulo="a"))
    config.salvar_ajustes({"tiktok_ativo": True, "modo_teste": True})
    publicador.publicar(corte(titulo="b"))
    tiktok.trabalhar()
    assert not db.tiktok_lista("pendente", "conferindo") and not tt.inits and not tt.tokens


@pytest.fixture
def web():
    with TestClient(app, follow_redirects=True) as c:
        c.auth = ("admin", "teste")
        yield c


def test_login_sem_dominio(tt, web):
    config.apagar_ajustes("tiktok_refresh_token", "tiktok_client_key", "tiktok_client_secret")
    config.salvar_ajustes({"tiktok_ativo": False})
    assert "Falta o Client key" in web.post("/tiktok", data={"acao": "conectar"}).text
    web.post("/tiktok", data={"acao": "conectar", "tiktok_client_key": " chave ", "tiktok_client_secret": "segredo"})
    url = tiktok.iniciar_login()
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert q["client_key"] == "chave" and q["redirect_uri"] == tiktok.RETORNO and q["code_challenge_method"] == "S256"
    volta = f"{tiktok.RETORNO}?code=ab%2Ac%21d&scopes=x&state={q['state']}"
    assert "endereço inteiro" in web.post("/tiktok/entrar", data={"endereco": "127.0.0.1"}).text
    assert "Cortes BR" in web.post("/tiktok/entrar", data={"endereco": volta}).text
    pedido = tt.tokens[-1]
    assert pedido["code"] == "ab*c!d" and hashlib.sha256(pedido["code_verifier"].encode()).hexdigest() == q["code_challenge"]
    assert config.settings().tiktok_ligado and "já venceu" in web.post("/tiktok/entrar", data={"endereco": volta}).text   # vale uma vez
    tt.escopo = "user.info.basic"
    estado = parse_qs(urlparse(tiktok.iniciar_login()).query)["state"][0]
    assert "Falta permissão" in web.post("/tiktok/entrar", data={"endereco": f"{tiktok.RETORNO}?code=a&state={estado}"}).text
    web.post("/tiktok", data={"acao": "desconectar"})
    assert not config.settings().tiktok_ligado and "segredo" not in web.get("/tiktok").text.lower().replace("client secret", "")


def test_painel_mostra_legenda_e_so_manda_o_que_ja_saiu(tt, web):
    c = corte(titulo="Olha isso", status=db.PUBLICADO)
    espera = corte(titulo="z", status=db.AGUARDANDO)
    assert "Mandar para o TikTok" in web.get("/tiktok").text
    assert "ainda não foi publicado" in web.post("/tiktok", data={"acao": "mandar", "corte": espera.id}).text
    web.post("/tiktok", data={"acao": "mandar", "corte": c.id})
    tiktok.trabalhar(), tiktok.trabalhar()
    t = web.get("/tiktok").text
    assert "Esperando você publicar (1)" in t and "Olha isso\n🎮 Jogo: Blox Fruits\n🎥 Gravação: de Zé (CC BY)\n#roblox #br" in t
    assert "Marcado como postado" in web.post("/tiktok", data={"acao": "postei", "corte": c.id}).text and linha(c)["status"] == "publicado"
    db.apagar(c)
    assert not db.tiktok_lista("publicado")
