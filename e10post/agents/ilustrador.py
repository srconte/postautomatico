"""Agente Ilustrador: cria imagens exclusivas com a API de imagens da OpenAI (gpt-image).

O Claude (Redator) descreve a cena de cada post; o Ilustrador escolhe um estilo artístico
diferente a cada post (para o feed não ficar repetitivo) e pede a imagem à OpenAI.
O texto NUNCA vai dentro da imagem: o Designer escreve por cima, com as fontes e cores da marca.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import random
from datetime import datetime
from pathlib import Path

import httpx
from PIL import Image

from .. import uso
from ..config import marca, salvar_ajustes, settings

log = logging.getLogger(__name__)

URL = "https://api.openai.com/v1/images/generations"

# Variedade: cada post sorteia um estilo (respeitando as cores e a direção da marca)
ESTILOS_ARTE = [
    "cinematic photograph, shallow depth of field, dramatic lighting",
    "modern 3D render, soft studio lighting, glossy materials",
    "clean isometric 3D illustration",
    "bold flat vector illustration with geometric shapes",
    "editorial magazine photo, natural light, candid moment",
    "futuristic neon tech aesthetic, fiber optic light trails",
    "minimalist composition with a single strong subject and lots of negative space",
    "vibrant pop-art inspired illustration",
    "top-down flat lay photograph of work objects",
    "dynamic low-angle photo with motion blur, energetic",
]


def disponivel() -> bool:
    s = settings()
    return bool(s.openai_api_key) and s.fonte_imagens in ("ia", "misto")


def _contador() -> Path:
    return settings().dir_dados / "imagens_ia_por_dia.json"


def _usadas_hoje() -> int:
    try:
        d = json.loads(_contador().read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return 0
    return int(d.get(datetime.now(settings().fuso).date().isoformat(), 0))


def _contar() -> None:
    hoje = datetime.now(settings().fuso).date().isoformat()
    _contador().write_text(json.dumps({hoje: _usadas_hoje() + 1}))


def limite_atingido() -> bool:
    try:
        limite = int(settings().imagens_ia_limite_dia)
    except (TypeError, ValueError):
        limite = 8
    return _usadas_hoje() >= limite


def escolher_estilo(semente: int) -> str:
    return ESTILOS_ARTE[semente % len(ESTILOS_ARTE)]


def montar_prompt(cena: str, estilo_arte: str) -> str:
    v = marca().get("visual", {})
    cores = ", ".join(c for c in (v.get("cor_primaria"), v.get("cor_secundaria"), v.get("cor_destaque")) if c)
    return (
        f"{cena.strip().rstrip('.')}. Visual style: {estilo_arte}. "
        f"Use the brand color palette as accents: {cores}. "
        + (f"Art direction: {v['direcao_de_imagem']}. " if v.get("direcao_de_imagem") else "")
        + "Context: social media post for a Brazilian company that trains sales and support teams of internet "
        "providers (telecom, fiber optics). Brazilian people when people appear. Eye-catching, premium, modern. "
        "Vertical composition, keep the top third calmer (headline text will be placed over it). "
        "ABSOLUTELY NO text, letters, numbers, logos, watermarks or signs in the image."
    )


def gerar(cena: str, estilo_arte: str, http: httpx.Client | None = None) -> Path | None:
    """Gera (ou reaproveita do cache) a imagem da cena. None se não der: o post usa o banco de fotos."""
    if not disponivel() or not cena.strip():
        return None
    s = settings()
    prompt = montar_prompt(cena, estilo_arte)
    pasta = s.dir_dados / "ia_imagens"
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / (hashlib.sha1(f"{s.imagens_ia_modelo}|{prompt}".encode()).hexdigest()[:16] + ".jpg")
    if destino.exists():
        return destino
    if limite_atingido():
        log.info("Ilustrador: limite diário de imagens atingido; usando banco de fotos")
        return None
    http = http or httpx.Client(timeout=180)
    modelo, qualidade = s.imagens_ia_modelo or MODELOS_RESERVA[0], s.imagens_ia_qualidade or "medium"
    try:
        r, modelo = _pedir(http, prompt, qualidade)
        if r.status_code >= 400:
            log.warning("OpenAI recusou a imagem: %s", r.text[:400])
            uso.registrar("openai", modelo, "imagem", ok=False, erro=f"{r.status_code}: {r.text[:300]}")
            return None
        dado = r.json()["data"][0]
        if dado.get("b64_json"):
            bruto = base64.b64decode(dado["b64_json"])
        else:
            bruto = http.get(dado["url"]).content
        Image.open(io.BytesIO(bruto)).convert("RGB").save(destino, "JPEG", quality=92)
        _contar()
        uso.registrar("openai", modelo, "imagem", custo=uso.custo_imagem(modelo, qualidade))
        log.info("Ilustrador: imagem criada (%s)", estilo_arte.split(",")[0])
        return destino
    except Exception as e:  # noqa: BLE001
        log.warning("Ilustrador falhou: %s", e)
        uso.registrar("openai", modelo, "imagem", ok=False, erro=str(e))
        return None


# Se o modelo escolhido não existir na sua conta, tenta estes (e guarda o que funcionar)
MODELOS_RESERVA = ("gpt-image-1", "gpt-image-1.5", "gpt-image-1-mini")


def _modelo_inexistente(r: httpx.Response) -> bool:
    """Só 'modelo não existe'. Outros erros (conta não verificada, sem crédito...) são mostrados como são."""
    if r.status_code not in (400, 404):
        return False
    try:
        erro = r.json().get("error", {})
    except ValueError:
        return False
    return "does not exist" in str(erro.get("message", "")).lower() or erro.get("code") == "model_not_found"


def _pedir(http: httpx.Client, prompt: str, qualidade: str) -> tuple[httpx.Response, str]:
    s = settings()
    escolhido = s.imagens_ia_modelo or MODELOS_RESERVA[0]
    primeira: tuple[httpx.Response, str] | None = None
    for modelo in dict.fromkeys((escolhido, *MODELOS_RESERVA)):
        r = http.post(URL, headers={"Authorization": f"Bearer {s.openai_api_key}"}, json={
            "model": modelo, "prompt": prompt, "n": 1, "size": "1024x1536", "quality": qualidade})
        if r.status_code < 400:
            if modelo != escolhido:
                log.info("Ilustrador: modelo %s não funcionou; usando %s", escolhido, modelo)
                salvar_ajustes({"imagens_ia_modelo": modelo})
            return r, modelo
        if not _modelo_inexistente(r):
            # erro de verdade (ex.: organização não verificada): mostra este, não o "não existe" dos outros
            return r, modelo
        primeira = primeira or (r, modelo)
    return primeira  # type: ignore[return-value]


def testar() -> tuple[bool, str]:
    """Gera uma imagem de teste e devolve (ok, mensagem)."""
    if not settings().openai_api_key:
        return False, "Falta a chave da OpenAI."
    s = settings()
    r, modelo = _pedir(httpx.Client(timeout=180), montar_prompt(
        "A confident Brazilian salesperson with a headset smiling at a customer", random.choice(ESTILOS_ARTE)), "low")
    if r.status_code >= 400:
        uso.registrar("openai", modelo, "teste", ok=False, erro=f"{r.status_code}: {r.text[:300]}")
        try:
            msg = r.json().get("error", {}).get("message", r.text[:300])
        except ValueError:
            msg = r.text[:300]
        return False, f"(modelo {modelo}) {msg}"
    dado = r.json()["data"][0]
    bruto = base64.b64decode(dado["b64_json"]) if dado.get("b64_json") else httpx.get(dado["url"]).content
    destino = s.dir_dados / "previa" / "imagem_ia_teste.jpg"
    destino.parent.mkdir(parents=True, exist_ok=True)
    Image.open(io.BytesIO(bruto)).convert("RGB").save(destino, "JPEG", quality=90)
    uso.registrar("openai", modelo, "teste", custo=uso.custo_imagem(modelo, "low"))
    return True, f"Imagem de teste criada (modelo {modelo})."
