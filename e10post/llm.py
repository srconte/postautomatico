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


_cliente: tuple[str, anthropic.Anthropic] | None = None


def cliente() -> anthropic.Anthropic:
    """Recria o cliente se a chave for trocada pelo painel."""
    global _cliente
    chave = settings().anthropic_api_key
    if _cliente is None or _cliente[0] != chave:
        _cliente = (chave, anthropic.Anthropic(api_key=chave))
    return _cliente[1]


def gerar_estruturado(sistema: str, pedido: str | list, formato: type[T], esforco: str = "medium") -> T:
    """Uma chamada ao Claude que devolve um objeto Pydantic validado."""
    resp = cliente().beta.messages.parse(
        model=settings().anthropic_model,
        max_tokens=16000,
        betas=[FALLBACK_BETA],
        fallbacks="default",
        system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": pedido}],
        output_format=formato,
        output_config={"effort": esforco},
    )
    if resp.stop_reason == "refusal":
        raise ErroLLM(f"Claude recusou o pedido: {resp.stop_details}")
    if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
        raise ErroLLM(f"Resposta incompleta (stop_reason={resp.stop_reason})")
    return resp.parsed_output


def pesquisar_web(sistema: str, pedido: str, max_buscas: int = 8) -> str:
    """Claude pesquisa na web (ferramenta de busca da Anthropic) e devolve um relatório em texto."""
    mensagens: list = [{"role": "user", "content": pedido}]
    ferramentas = [{"type": "web_search_20260318", "name": "web_search", "max_uses": max_buscas}]
    with cliente().beta.messages.stream(
        model=settings().anthropic_model,
        max_tokens=32000,
        betas=[FALLBACK_BETA],
        fallbacks="default",
        system=sistema,
        tools=ferramentas,
        messages=mensagens,
        output_config={"effort": "medium"},
    ) as stream:
        resp = stream.get_final_message()
    # A busca pode pausar turnos longos; continuamos até terminar.
    voltas = 0
    while resp.stop_reason == "pause_turn" and voltas < 5:
        voltas += 1
        mensagens.append({"role": "assistant", "content": resp.content})
        with cliente().beta.messages.stream(
            model=settings().anthropic_model, max_tokens=32000, betas=[FALLBACK_BETA],
            fallbacks="default", system=sistema, tools=ferramentas, messages=mensagens,
            output_config={"effort": "medium"},
        ) as stream:
            resp = stream.get_final_message()
    if resp.stop_reason == "refusal":
        raise ErroLLM("Claude recusou a pesquisa")
    return "\n".join(b.text for b in resp.content if b.type == "text")
