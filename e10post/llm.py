"""Acesso ao Claude (API da Anthropic) usado por todos os agentes."""
from __future__ import annotations

import logging
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from .config import settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

# Se o modelo principal recusar uma solicitação, a própria API tenta um
# modelo alternativo na mesma chamada (fallback do lado do servidor).
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ErroLLM(RuntimeError):
    pass


HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"

# Qual modelo/esforço cada tipo de tarefa usa em cada "modo de gasto".
#   leve     = planejar o dia, revisar, organizar listas
#   texto    = escrever os posts (o que o público lê)
#   pesquisa = pesquisar tendências na web
#   diretor  = ler seu briefing e montar a marca (raro: só quando você muda o texto)
MODOS = {
    "economico": {"leve": (HAIKU, "low"), "texto": (HAIKU, "medium"), "pesquisa": (HAIKU, "low"),
                  "diretor": (SONNET, "medium")},
    "equilibrado": {"leve": (HAIKU, "low"), "texto": (SONNET, "low"), "pesquisa": (SONNET, "low"),
                    "diretor": (SONNET, "high")},
    "maximo": {"leve": (None, "medium"), "texto": (None, "medium"), "pesquisa": (None, "medium"),
               "diretor": (None, "high")},
}


def modelo_para(tarefa: str) -> tuple[str, str]:
    s = settings()
    modelo, esforco = MODOS.get(s.modo_ia, MODOS["economico"]).get(tarefa, (None, "medium"))
    return modelo or s.anthropic_model, esforco


def _extras(modelo: str) -> dict:
    """Fallback do lado do servidor (se o modelo recusar). O Haiku não tem esse recurso."""
    if "haiku" in modelo:
        return {}
    return {"betas": [FALLBACK_BETA], "fallbacks": "default"}


_cliente: tuple[str, anthropic.Anthropic] | None = None


def cliente() -> anthropic.Anthropic:
    """Recria o cliente se a chave for trocada pelo painel."""
    global _cliente
    chave = settings().anthropic_api_key
    if _cliente is None or _cliente[0] != chave:
        _cliente = (chave, anthropic.Anthropic(api_key=chave))
    return _cliente[1]


def gerar_estruturado(sistema: str, pedido: str | list, formato: type[T], esforco: str = "",
                      tarefa: str = "leve") -> T:
    """Uma chamada ao Claude que devolve um objeto Pydantic validado (modelo escolhido pelo modo de gasto)."""
    modelo, esforco_padrao = modelo_para(tarefa)
    resp = cliente().beta.messages.parse(
        model=modelo,
        max_tokens=16000,
        **_extras(modelo),
        # a ficha da marca se repete em toda chamada: fica em cache (~10% do preço)
        system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": pedido}],
        output_format=formato,
        output_config={"effort": esforco_padrao if settings().modo_ia != "maximo" else (esforco or esforco_padrao)},
    )
    u = resp.usage
    log.info("IA %s/%s: entrada %s (cache %s) saída %s", tarefa, modelo, u.input_tokens,
             getattr(u, "cache_read_input_tokens", 0), u.output_tokens)
    if resp.stop_reason == "refusal":
        raise ErroLLM(f"Claude recusou o pedido: {resp.stop_details}")
    if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
        raise ErroLLM(f"Resposta incompleta (stop_reason={resp.stop_reason})")
    return resp.parsed_output


def pesquisar_web(sistema: str, pedido: str, max_buscas: int = 5, tarefa: str = "pesquisa") -> str:
    """Claude pesquisa na web (ferramenta de busca da Anthropic) e devolve um relatório em texto."""
    modelo, esforco = modelo_para(tarefa)
    mensagens: list = [{"role": "user", "content": pedido}]
    ferramentas = [{"type": "web_search_20260318", "name": "web_search", "max_uses": max_buscas}]
    with cliente().beta.messages.stream(
        model=modelo,
        max_tokens=32000,
        **_extras(modelo),
        system=sistema,
        tools=ferramentas,
        messages=mensagens,
        output_config={"effort": esforco},
    ) as stream:
        resp = stream.get_final_message()
    # A busca pode pausar turnos longos; continuamos até terminar.
    voltas = 0
    while resp.stop_reason == "pause_turn" and voltas < 5:
        voltas += 1
        mensagens.append({"role": "assistant", "content": resp.content})
        with cliente().beta.messages.stream(
            model=modelo, max_tokens=32000, **_extras(modelo), system=sistema, tools=ferramentas,
            messages=mensagens, output_config={"effort": esforco},
        ) as stream:
            resp = stream.get_final_message()
    if resp.stop_reason == "refusal":
        raise ErroLLM("Claude recusou a pesquisa")
    return "\n".join(b.text for b in resp.content if b.type == "text")
