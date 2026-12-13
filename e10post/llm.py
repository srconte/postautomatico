"""Acesso às IAs de texto usadas pelos agentes: Claude (Anthropic) e, opcionalmente, Gemini (Google)."""
from __future__ import annotations

import json
import logging
import re
from typing import TypeVar

import anthropic
import httpx
from pydantic import BaseModel, ValidationError

from . import uso
from .config import salvar_ajustes, settings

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
#   video    = roteiro, locução e clima da música dos Reels
#   pesquisa = pesquisar tendências na web
#   diretor  = ler seu briefing e montar a marca (raro: só quando você muda o texto)
MODOS = {
    "economico": {"leve": (HAIKU, "low"), "texto": (HAIKU, "medium"), "video": (HAIKU, "medium"), "pesquisa": (HAIKU, "low"),
                  "diretor": (SONNET, "medium"), "motion": (SONNET, "medium")},
    "equilibrado": {"leve": (HAIKU, "low"), "texto": (SONNET, "low"), "video": (SONNET, "low"), "pesquisa": (SONNET, "low"),
                    "diretor": (SONNET, "high"), "motion": (SONNET, "medium")},
    "maximo": {"leve": (None, "medium"), "texto": (None, "medium"), "video": (None, "medium"), "pesquisa": (None, "medium"),
               "diretor": (None, "high"), "motion": (None, "high")},
}


# ----------------------------------------------------------------------
# Gemini (Google AI Studio, tem plano grátis): textos e pesquisa com busca do Google
# ----------------------------------------------------------------------
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"


def provedor(tarefa: str) -> str:
    """Quem faz a tarefa: 'gemini' ou 'claude'.

    Divisão padrão: Claude = vídeos (roteiro, locução, música) e diretor; Gemini = textos dos posts e tendências.
    """
    s = settings()
    if not s.gemini_api_key:
        return "claude"
    if not s.anthropic_api_key:
        return "gemini"
    if tarefa in ("video", "diretor", "motion"):
        return "claude"
    if tarefa in ("texto", "leve") and s.ia_texto == "gemini":
        return "gemini"
    if tarefa == "pesquisa" and s.ia_pesquisa == "gemini":
        return "gemini"
    return "claude"


def _partes_gemini(pedido: str | list) -> list[dict]:
    if isinstance(pedido, str):
        return [{"text": pedido}]
    partes = []
    for b in pedido:  # converte blocos no formato do Claude (texto/imagem)
        if b.get("type") == "text":
            partes.append({"text": b["text"]})
        elif b.get("type") == "image" and b.get("source", {}).get("type") == "base64":
            partes.append({"inline_data": {"mime_type": b["source"]["media_type"], "data": b["source"]["data"]}})
        elif b.get("type") == "audio":  # só o Gemini ouve áudio
            partes.append({"inline_data": {"mime_type": b["media_type"], "data": b["data"]}})
    return partes


GEMINI_PADRAO = "gemini-3.5-flash-lite"


def _msg_gemini(r: httpx.Response) -> str:
    try:
        return r.json().get("error", {}).get("message", r.text[:300])
    except ValueError:
        return r.text[:300]


def _gemini_substituto(r: httpx.Response, atual: str, http: httpx.Client) -> str:
    """Se o modelo foi aposentado/não existe, descobre qual usar: o que o Google indica, ou um da lista da chave."""
    msg = _msg_gemini(r)
    if r.status_code not in (400, 404) or not re.search(r"no longer available|not found|is not supported|deprecated",
                                                         msg, re.I):
        return ""
    indicado = [m for m in re.findall(r"models/([\w.\-]+[\w])", msg) if m != atual]
    if indicado:
        return indicado[-1]
    try:  # pergunta ao Google quais modelos a chave pode usar
        lista = http.get("https://generativelanguage.googleapis.com/v1beta/models",
                         headers={"x-goog-api-key": settings().gemini_api_key}, params={"pageSize": 200}).json()
    except Exception:  # noqa: BLE001
        return ""
    nomes = [m["name"].removeprefix("models/") for m in lista.get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    flash = [n for n in nomes if "flash" in n and n != atual and not re.search(r"image|tts|audio|live|exp", n)]
    return sorted(flash, key=lambda n: ("preview" in n, n), reverse=False)[0] if flash else ""


ESPERAS_GEMINI = (4, 12, 30)  # segundos entre as tentativas quando o Google está sobrecarregado


def _postar_gemini(http: httpx.Client, modelo: str, corpo: dict) -> httpx.Response:
    """'High demand' / 503 / 429 costumam passar em segundos: tenta de novo antes de desistir."""
    import time
    r = None
    for espera in (0, *ESPERAS_GEMINI):
        if espera:
            log.info("Gemini ocupado (%s); tentando de novo em %ss", r.status_code, espera)
            time.sleep(espera)
        r = http.post(GEMINI_URL.format(modelo=modelo), json=corpo,
                      headers={"x-goog-api-key": settings().gemini_api_key})
        if r.status_code not in (429, 500, 502, 503, 504):
            return r
        if r.status_code == 429 and "per day" in _msg_gemini(r).lower():
            return r  # cota do dia acabou: não adianta esperar
    return r


def gemini(sistema: str, pedido: str | list, json_mode: bool = False, buscar: bool = False,
           http: httpx.Client | None = None, tarefa: str = "") -> str:
    s = settings()
    corpo: dict = {"system_instruction": {"parts": [{"text": sistema}]},
                   "contents": [{"role": "user", "parts": _partes_gemini(pedido)}]}
    if json_mode:
        corpo["generationConfig"] = {"responseMimeType": "application/json"}
    if buscar:
        corpo["tools"] = [{"google_search": {}}]
    http = http or httpx.Client(timeout=180)
    modelo = s.gemini_modelo or GEMINI_PADRAO
    r = _postar_gemini(http, modelo, corpo)
    if r.status_code >= 400 and (novo := _gemini_substituto(r, modelo, http)):
        # o Google aposentou o modelo: troca sozinho pelo indicado e guarda
        log.warning("Gemini: modelo %s aposentado; usando %s", modelo, novo)
        salvar_ajustes({"gemini_modelo": novo})
        modelo = novo
        r = _postar_gemini(http, modelo, corpo)
    if r.status_code >= 400:
        raise ErroLLM(f"Gemini: {_msg_gemini(r)}")
    dados = r.json()
    cand = (dados.get("candidates") or [{}])[0]
    texto = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
    if not texto:
        raise ErroLLM(f"Gemini não respondeu (motivo: {cand.get('finishReason') or dados.get('promptFeedback')})")
    if buscar:  # links das fontes encontradas pela busca do Google
        fontes = [c.get("web", {}) for c in cand.get("groundingMetadata", {}).get("groundingChunks", [])]
        fontes = [f for f in fontes if f.get("uri")]
        if fontes:
            texto += "\n\nFONTES:\n" + "\n".join(f"- {f.get('title', '')}: {f['uri']}" for f in fontes)
    u = dados.get("usageMetadata", {})
    log.info("IA gemini: entrada %s saída %s", u.get("promptTokenCount"), u.get("candidatesTokenCount"))
    uso.registrar("gemini", modelo, tarefa or ("pesquisa" if buscar else "texto"),
                  entrada=u.get("promptTokenCount") or 0, saida=u.get("candidatesTokenCount") or 0,
                  buscas=1 if buscar else 0)  # plano grátis: custo zero
    return texto


def _gemini_estruturado(sistema: str, pedido: str | list, formato: type[T], tarefa: str = "") -> T:
    schema = json.dumps(formato.model_json_schema(), ensure_ascii=False)
    instr = (f"\n\nResponda SOMENTE com um JSON válido que siga exatamente este JSON Schema "
             f"(sem comentários, sem markdown):\n{schema}")
    ultimo_erro: Exception | None = None
    for _ in range(2):
        bruto = gemini(sistema + instr, pedido, json_mode=True, tarefa=tarefa).strip()
        bruto = bruto.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        try:
            return formato.model_validate_json(bruto)
        except ValidationError as e:
            ultimo_erro = e
            log.warning("Gemini devolveu JSON fora do formato; tentando de novo")
    raise ErroLLM(f"Gemini não seguiu o formato: {ultimo_erro}")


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
    """Uma chamada à IA que devolve um objeto Pydantic validado (Gemini ou Claude, conforme Configurações)."""
    reserva = False
    if provedor(tarefa) == "gemini":
        try:
            resultado = _gemini_estruturado(sistema, pedido, formato, tarefa)
            uso.ultimo_texto = "Gemini"
            return resultado
        except Exception as e:  # noqa: BLE001
            uso.registrar("gemini", settings().gemini_modelo, tarefa, ok=False, erro=str(e))
            if not settings().anthropic_api_key:
                raise
            reserva = True
            log.warning("Gemini falhou (%s); usando o Claude de reserva", e)
    modelo, esforco_padrao = modelo_para(tarefa)
    try:
        resp = _claude_parse(modelo, sistema, pedido, formato, esforco, esforco_padrao)
    except Exception as e:
        uso.registrar("claude", modelo, tarefa, ok=False, erro=str(e), reserva=reserva)
        raise
    _registrar_claude(resp, modelo, tarefa, reserva)
    if resp.stop_reason == "refusal":
        raise ErroLLM(f"Claude recusou o pedido: {resp.stop_details}")
    if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
        raise ErroLLM(f"Resposta incompleta (stop_reason={resp.stop_reason})")
    uso.ultimo_texto = "Claude " + uso._familia(modelo).capitalize()
    return resp.parsed_output


def _registrar_claude(resp, modelo: str, tarefa: str, reserva: bool = False, buscas: int = 0) -> None:
    u = resp.usage
    leitura = getattr(u, "cache_read_input_tokens", 0) or 0
    escrita = getattr(u, "cache_creation_input_tokens", 0) or 0
    stu = getattr(u, "server_tool_use", None)
    buscas = buscas or (getattr(stu, "web_search_requests", 0) or 0 if stu else 0)
    log.info("IA %s/%s: entrada %s (cache %s) saída %s", tarefa, modelo, u.input_tokens, leitura, u.output_tokens)
    ok = resp.stop_reason not in ("refusal", "max_tokens")
    uso.registrar("claude", modelo, tarefa, entrada=u.input_tokens, saida=u.output_tokens, cache_leitura=leitura,
                  cache_escrita=escrita, buscas=buscas,
                  custo=uso.custo_claude(modelo, u.input_tokens, u.output_tokens, leitura, escrita, buscas),
                  ok=ok, erro="" if ok else f"parou: {resp.stop_reason}", reserva=reserva)


def _claude_parse(modelo, sistema, pedido, formato, esforco, esforco_padrao):
    return cliente().beta.messages.parse(
        model=modelo,
        max_tokens=16000,
        **_extras(modelo),
        # a ficha da marca se repete em toda chamada: fica em cache (~10% do preço)
        system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": pedido if isinstance(pedido, str)
                   else [b for b in pedido if b.get("type") != "audio"]}],  # o Claude não ouve áudio
        output_format=formato,
        output_config={"effort": esforco_padrao if settings().modo_ia != "maximo" else (esforco or esforco_padrao)},
    )


def pesquisar_web(sistema: str, pedido: str, max_buscas: int = 5, tarefa: str = "pesquisa") -> str:
    """Pesquisa na web e devolve um relatório em texto (Gemini com busca do Google, ou Claude)."""
    reserva = False
    if provedor(tarefa) == "gemini":
        try:
            return gemini(sistema, pedido, buscar=True, tarefa=tarefa)
        except Exception as e:  # noqa: BLE001
            uso.registrar("gemini", settings().gemini_modelo, tarefa, ok=False, erro=str(e))
            if not settings().anthropic_api_key:
                raise
            reserva = True
            log.warning("Pesquisa no Gemini falhou (%s); usando o Claude de reserva", e)
    modelo, esforco = modelo_para(tarefa)
    try:
        return _pesquisar_claude(sistema, pedido, max_buscas, tarefa, modelo, esforco, reserva)
    except ErroLLM:
        raise
    except Exception as e:
        uso.registrar("claude", modelo, tarefa, ok=False, erro=str(e), reserva=reserva)
        raise


def _pesquisar_claude(sistema, pedido, max_buscas, tarefa, modelo, esforco, reserva) -> str:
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
    _registrar_claude(resp, modelo, tarefa, reserva)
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
        _registrar_claude(resp, modelo, tarefa, reserva)
    if resp.stop_reason == "refusal":
        raise ErroLLM("Claude recusou a pesquisa")
    return "\n".join(b.text for b in resp.content if b.type == "text")
