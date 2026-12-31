"""Acesso às IAs: Claude (Anthropic) e Gemini (Google). Uma cobre a outra quando falha."""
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

# Qual modelo/esforço cada tarefa usa em cada "modo de gasto".
#   cortes = achar os melhores momentos e escrever gancho, título e descrição (é o que faz o Short viralizar)
#   visao  = olhar uma imagem e achar a câmera do jogador
#   leve   = resumir o que está em alta
MODOS = {
    "economico": {"cortes": (SONNET, "medium"), "visao": (SONNET, "low"), "leve": (HAIKU, "medium")},
    "equilibrado": {"cortes": (SONNET, "high"), "visao": (SONNET, "low"), "leve": (SONNET, "low")},
    "maximo": {"cortes": (None, "high"), "visao": (None, "low"), "leve": (None, "medium")},
}


# ----------------------------------------------------------------------
# Gemini (Google AI Studio, tem plano grátis)
# ----------------------------------------------------------------------
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"


def provedor(tarefa: str) -> str:
    """Quem faz a tarefa. Claude escolhe os cortes; o Gemini (grátis) resume tendências. Um cobre a falta do outro."""
    s = settings()
    if s.gemini_api_key and (tarefa == "leve" or not s.anthropic_api_key):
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
        if r.status_code == 429 and re.search(r"per ?day", r.text, re.I):
            return r  # cota do dia acabou: não adianta esperar
    return r


def gemini(sistema: str, pedido: str | list, json_mode: bool = False, http: httpx.Client | None = None,
           tarefa: str = "") -> str:
    s = settings()
    corpo: dict = {"system_instruction": {"parts": [{"text": sistema}]},
                   "contents": [{"role": "user", "parts": _partes_gemini(pedido)}]}
    if json_mode:
        corpo["generationConfig"] = {"responseMimeType": "application/json"}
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
    u = dados.get("usageMetadata", {})
    log.info("IA gemini: entrada %s saída %s", u.get("promptTokenCount"), u.get("candidatesTokenCount"))
    uso.registrar("gemini", modelo, tarefa, entrada=u.get("promptTokenCount") or 0,
                  saida=u.get("candidatesTokenCount") or 0)  # plano grátis: custo zero
    return texto


def _gemini_estruturado(sistema: str, pedido: str | list, formato: type[T], tarefa: str = "",
                        http: httpx.Client | None = None) -> T:
    schema = json.dumps(formato.model_json_schema(), ensure_ascii=False)
    instr = (f"\n\nResponda SOMENTE com um JSON válido que siga exatamente este JSON Schema "
             f"(sem comentários, sem markdown):\n{schema}")
    ultimo_erro: Exception | None = None
    for _ in range(2):
        bruto = gemini(sistema + instr, pedido, json_mode=True, http=http, tarefa=tarefa).strip()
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


def gerar_estruturado(sistema: str, pedido: str | list, formato: type[T], tarefa: str = "leve") -> T:
    """Uma chamada à IA que devolve um objeto validado. Se a IA da tarefa falhar, a outra (se tiver chave) assume."""
    s = settings()
    ordem = ["gemini", "claude"] if provedor(tarefa) == "gemini" else ["claude", "gemini"]
    ordem = [p for p in ordem if (s.gemini_api_key if p == "gemini" else s.anthropic_api_key)]
    if not ordem:
        raise ErroLLM("nenhuma IA conectada (coloque a chave do Claude ou do Gemini em Configurações)")
    ultimo: Exception | None = None
    for p in ordem:
        try:
            return (_gemini_estruturado if p == "gemini" else _claude_estruturado)(sistema, pedido, formato, tarefa)
        except Exception as e:  # noqa: BLE001
            ultimo = e
            uso.registrar(p, s.gemini_modelo if p == "gemini" else modelo_para(tarefa)[0], tarefa, ok=False, erro=str(e))
            log.warning("%s falhou em %s: %s", p, tarefa, e)
    raise ErroLLM(str(ultimo)) from ultimo


def _claude_estruturado(sistema: str, pedido: str | list, formato: type[T], tarefa: str) -> T:
    modelo, esforco = modelo_para(tarefa)
    resp = _claude_parse(modelo, sistema, pedido, formato, esforco)
    u = resp.usage
    leitura, escrita = (getattr(u, c, 0) or 0 for c in ("cache_read_input_tokens", "cache_creation_input_tokens"))
    uso.registrar("claude", modelo, tarefa, entrada=u.input_tokens + leitura + escrita, saida=u.output_tokens,
                  custo=uso.custo_claude(modelo, u.input_tokens, u.output_tokens, leitura, escrita))
    if resp.stop_reason == "refusal":
        raise ErroLLM(f"o Claude recusou o pedido: {resp.stop_details}")
    if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
        raise ErroLLM(f"resposta incompleta do Claude ({resp.stop_reason})")
    return resp.parsed_output


def _claude_parse(modelo, sistema, pedido, formato, esforco):
    return cliente().beta.messages.parse(
        model=modelo,
        max_tokens=16000,
        **_extras(modelo),
        # as regras se repetem em toda chamada: ficam em cache (~10% do preço)
        system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": pedido if isinstance(pedido, str)
                   else [b for b in pedido if b.get("type") != "audio"]}],  # o Claude não ouve áudio
        output_format=formato,
        output_config={"effort": esforco},
    )
