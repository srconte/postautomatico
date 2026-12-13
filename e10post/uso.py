"""Registro de uso das IAs: quem trabalhou, quanto custou, se deu erro e se o conteúdo foi bom.

Tudo fica na tabela `uso_ia` do banco. Os custos do Claude são calculados pelos tokens que a
própria API informa; os da OpenAI são estimativa pela tabela de preço por imagem; o Gemini
no plano grátis custa zero.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from . import db
from .config import settings

log = logging.getLogger(__name__)

# Preço por milhão de tokens (entrada, saída), em dólares
PRECOS_CLAUDE = {
    "haiku": (0.10, 0.50),
    "sonnet": (2.0, 10.0),
    "opus": (4.0, 20.0),
    "fable": (8.0, 40.0),
}
BUSCA_WEB_USD = 10 / 1000  # Claude: US$ 10 a cada 1000 buscas

# Preço aproximado por imagem retrato (1024x1536), em dólares. Estimativa: confira na sua conta da OpenAI.
PRECOS_IMAGEM = {
    "gpt-image-1-mini": {"low": 0.006, "medium": 0.015, "high": 0.052},
    "gpt-image-1": {"low": 0.016, "medium": 0.063, "high": 0.25},
}
PRECO_IMAGEM_PADRAO = {"low": 0.013, "medium": 0.05, "high": 0.20}

NOMES = {"gemini": "Gemini (Google)", "claude": "Claude (Anthropic)", "openai": "OpenAI (imagens)", "voz": "Voz (locução)"}
PAPEIS = {"gemini": "textos dos posts e pesquisa de tendências", "claude": "vídeos: roteiro, locução e música; marca",
          "openai": "imagens exclusivas dos posts", "voz": "narração dos Reels"}

# Quem escreveu o último texto (o orquestrador anota no post)
ultimo_texto = ""


def _familia(modelo: str) -> str:
    m = modelo.lower()
    return next((f for f in PRECOS_CLAUDE if f in m), "sonnet")


def custo_claude(modelo: str, entrada: int, saida: int, cache_leitura: int = 0, cache_escrita: int = 0,
                 buscas: int = 0) -> float:
    pin, pout = PRECOS_CLAUDE[_familia(modelo)]
    return (entrada * pin + cache_leitura * pin * 0.1 + cache_escrita * pin * 1.25 + saida * pout) / 1e6 \
        + buscas * BUSCA_WEB_USD


def custo_imagem(modelo: str, qualidade: str) -> float:
    tabela = PRECOS_IMAGEM.get(modelo, PRECO_IMAGEM_PADRAO)
    return tabela.get(qualidade or "medium", tabela["medium"])


def registrar(provedor: str, modelo: str = "", tarefa: str = "", entrada: int = 0, saida: int = 0,
              cache_leitura: int = 0, cache_escrita: int = 0, buscas: int = 0, custo: float = 0.0,
              ok: bool = True, erro: str = "", reserva: bool = False) -> None:
    """Anota uma chamada. Nunca derruba o trabalho principal se o registro falhar."""
    try:
        with db.conexao() as con:
            con.execute(
                "INSERT INTO uso_ia (quando, provedor, modelo, tarefa, entrada, saida, cache_leitura, cache_escrita,"
                " buscas, custo_usd, ok, erro, reserva) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (datetime.now(settings().fuso).isoformat(timespec="seconds"), provedor, modelo, tarefa,
                 int(entrada or 0), int(saida or 0), int(cache_leitura or 0), int(cache_escrita or 0),
                 int(buscas or 0), round(float(custo or 0), 6), 1 if ok else 0, (erro or "")[:500],
                 1 if reserva else 0))
    except Exception as e:  # noqa: BLE001
        log.warning("Não consegui registrar o uso da IA: %s", e)


def _linhas(desde: str) -> list[dict]:
    with db.conexao() as con:
        return [dict(r) for r in con.execute("SELECT * FROM uso_ia WHERE quando >= ? ORDER BY quando", (desde,))]


def _configurado(p: str) -> bool:
    s = settings()
    return {"gemini": bool(s.gemini_api_key), "claude": bool(s.anthropic_api_key),
            "openai": bool(s.openai_api_key) and s.fonte_imagens in ("ia", "misto"),
            "voz": s.voz_provedor != "desligado"}[p]


def painel() -> dict:
    """Tudo o que a tela 📊 mostra."""
    s = settings()
    agora = datetime.now(s.fuso)
    hoje = agora.date().isoformat()
    mes = agora.date().replace(day=1).isoformat()
    linhas = _linhas((agora - timedelta(days=35)).date().isoformat())
    do_mes = [r for r in linhas if r["quando"] >= mes]

    cartoes = []
    for p in ("gemini", "claude", "openai", "voz"):
        minhas = [r for r in linhas if r["provedor"] == p]
        ultima = minhas[-1] if minhas else None
        ultimo_ok = next((r for r in reversed(minhas) if r["ok"]), None)
        semana = [r for r in minhas if r["quando"] >= (agora - timedelta(days=7)).isoformat()]
        if not _configurado(p):
            estado, cor = "desligada", "cinza"
        elif ultima is None:
            estado, cor = "ligada, ainda sem uso", "cinza"
        elif ultima["ok"]:
            estado, cor = "funcionando", "verde"
        else:
            estado, cor = "com erro na última vez", "verm"
        cartoes.append({
            "id": p, "nome": NOMES[p], "papel": PAPEIS[p], "estado": estado, "cor": cor,
            "ultimo_ok": ultimo_ok["quando"] if ultimo_ok else "",
            "ultimo_erro": next((r["erro"] for r in reversed(minhas) if not r["ok"]), ""),
            "ultimo_erro_em": next((r["quando"] for r in reversed(minhas) if not r["ok"]), ""),
            "modelo_atual": {"gemini": s.gemini_modelo, "openai": s.imagens_ia_modelo, "voz": s.voz_provedor,
                             "claude": ""}.get(p, ""),
            "chamadas_hoje": sum(r["quando"] >= hoje for r in minhas),
            "chamadas_mes": sum(r["quando"] >= mes for r in minhas),
            "erros_semana": sum(not r["ok"] for r in semana),
            "custo_hoje": sum(r["custo_usd"] for r in minhas if r["quando"] >= hoje),
            "custo_mes": sum(r["custo_usd"] for r in minhas if r["quando"] >= mes),
            "tokens_mes": sum(r["entrada"] + r["saida"] + r["cache_leitura"] for r in minhas if r["quando"] >= mes),
            "cache_mes": sum(r["cache_leitura"] for r in minhas if r["quando"] >= mes),
        })

    dias = []
    for i in range(13, -1, -1):
        d = (agora - timedelta(days=i)).date().isoformat()
        do_dia = [r for r in linhas if r["quando"].startswith(d)]
        if do_dia:
            dias.append({"dia": d, **{p: sum(r["custo_usd"] for r in do_dia if r["provedor"] == p)
                                      for p in ("claude", "openai")},
                         "chamadas": len(do_dia), "erros": sum(not r["ok"] for r in do_dia),
                         "total": sum(r["custo_usd"] for r in do_dia)})

    total_mes = sum(r["custo_usd"] for r in do_mes)
    posts_mes = [p for p in db.listar(limite=2000) if p.criado_em >= mes]
    dias_passados = agora.day
    return {
        "cartoes": cartoes, "dias": dias, "total_hoje": sum(c["custo_hoje"] for c in cartoes),
        "total_mes": total_mes, "previsao_mes": total_mes / dias_passados * 30 if dias_passados else 0,
        "posts_mes": len(posts_mes), "custo_por_post": total_mes / len(posts_mes) if posts_mes else 0,
        "reservas_mes": sum(r["reserva"] for r in do_mes),
        "por_tarefa": _por_tarefa(do_mes), "qualidade": qualidade(),
    }


def total_mes() -> float:
    mes = datetime.now(settings().fuso).date().replace(day=1).isoformat()
    try:
        return sum(r["custo_usd"] for r in _linhas(mes))
    except Exception:  # noqa: BLE001
        return 0.0


def _por_tarefa(linhas: list[dict]) -> list[dict]:
    grupos: dict[tuple, dict] = {}
    for r in linhas:
        g = grupos.setdefault((r["provedor"], r["tarefa"], r["modelo"]), {
            "provedor": r["provedor"], "tarefa": r["tarefa"], "modelo": r["modelo"], "chamadas": 0, "custo": 0.0})
        g["chamadas"] += 1
        g["custo"] += r["custo_usd"]
    return sorted(grupos.values(), key=lambda g: g["custo"], reverse=True)


def qualidade() -> list[dict]:
    """Compara o resultado por quem escreveu e por tipo de imagem: aprovação do Revisor e números reais do Instagram."""
    from .agents import analista
    reais = {p["id"]: p for p in analista.dados().get("posts", [])}
    grupos: dict[str, dict] = {}

    def somar(chave: str, post, numeros: dict | None):
        g = grupos.setdefault(chave, {"grupo": chave, "posts": 0, "aprovados": 0, "publicados": 0,
                                      "views": 0, "likes": 0, "comentarios": 0, "medidos": 0})
        g["posts"] += 1
        g["aprovados"] += not post.revisao.startswith("REPROVADO")
        g["publicados"] += post.status == db.PUBLICADO
        if numeros:
            g["medidos"] += 1
            g["views"] += numeros.get("views", 0)
            g["likes"] += numeros.get("likes", 0)
            g["comentarios"] += numeros.get("comentarios", 0)

    for p in db.listar(limite=2000):
        if p.plataforma != "instagram" or p.status == db.REJEITADO:
            continue
        numeros = reais.get(p.id_externo) if p.id_externo else None
        texto = p.conteudo.get("ia_texto")
        if texto:
            somar("Texto: " + texto, p, numeros)
        img = p.conteudo.get("imagem_fonte")
        if img:
            somar("Imagem: " + {"ia": "criada pela IA", "banco": "banco de fotos", "arte": "arte da marca"}.get(img, img),
                  p, numeros)
        arte = p.conteudo.get("estilo_arte")
        if img == "ia" and arte:
            somar("Estilo: " + arte.split(",")[0][:40], p, numeros)
    saida = []
    for g in grupos.values():
        m = g["medidos"] or 1
        saida.append({**g, "taxa_aprovacao": round(100 * g["aprovados"] / g["posts"]) if g["posts"] else 0,
                      "media_views": round(g["views"] / m), "media_likes": round(g["likes"] / m, 1),
                      "media_coment": round(g["comentarios"] / m, 1)})
    return sorted(saida, key=lambda g: g["grupo"])
