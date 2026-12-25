"""Agente Ilustrador: cria imagens exclusivas com a API de imagens da OpenAI (gpt-image).

Dois modos (Ajustes → "Como a IA faz a imagem"):
- "arte" (padrão): o GPT cria a ARTE INTEIRA do post (layout, foto/ilustração e o título escrito),
  com uma direção de arte diferente a cada dia da semana. O sistema só coloca o logo.
- "fundo": o GPT cria só a imagem de fundo, sem texto; o Designer escreve o texto por cima.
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
URL_EDICAO = "https://api.openai.com/v1/images/edits"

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


# Direções de arte do modo "arte completa": mudam a cada dia e a cada formato,
# para a semana não ficar com cara de modelo repetido (nem de "imagem de IA").
DIRECOES_ARTE = [
    ("Pôster tipográfico", "bold typographic poster: the headline is the hero, set in huge heavy condensed sans-serif "
     "letters filling most of the canvas over a solid brand-color background, with one small authentic photo cut-out "
     "of a person overlapping the letters"),
    ("Capa de revista", "editorial magazine cover: full-bleed authentic documentary-style photograph, natural light, "
     "the headline in large elegant type over a calm area of the photo, refined and premium like a business magazine"),
    ("Dividido foto + cor", "split layout: the top 55% is an authentic candid photograph, the bottom 45% is a flat "
     "solid brand-color panel holding the headline in big bold type, clean straight division"),
    ("Minimalista suíço", "minimal Swiss-style graphic design: lots of white or off-white space, strict grid, "
     "headline left-aligned in strong black type, one bold geometric shape in the brand accent color, no photo clutter"),
    ("Colagem de papel", "tactile paper collage: torn paper edges, cut-out photos of real people and work objects, "
     "tape and paper textures, the headline as cut-out letters or bold type on a paper strip, handmade and warm"),
    ("Duotone", "duotone photograph in the brand colors (high contrast, grainy), with a large bold condensed headline, "
     "graphic and striking like a modern campaign poster"),
    ("Quadro de vendas", "hand-drawn marker style on a real whiteboard or notebook page in a sales office, arrows, "
     "circles and underlines, the headline handwritten in big neat marker letters, photographed realistically"),
    ("Foto de celular", "native Instagram look: candid smartphone photo of a real everyday work moment, slightly "
     "imperfect framing, with the headline on a bold sticker-like label, feels authentic not staged"),
    ("Destaque 3D", "a single tasteful 3D object as hero (e.g. a router, a fiber cable spool, a phone with a chat, a "
     "sales chart, a handshake trophy) in soft clay/matte render with soft shadows on a brand-color background, "
     "headline in big clean type"),
    ("Cinema", "cinematic film still: dramatic but natural lighting, shallow depth of field, real Brazilian "
     "professionals in action, the headline in big bold type in the negative space, like a movie poster"),
]


def escolher_direcao(dia, formato: str, extra: int = 0) -> tuple[str, str]:
    """Direção de arte do dia: muda todo dia e é diferente entre feed, story e carrossel."""
    base = {"feed": 0, "story": 1, "carrossel": 2}.get(formato, 3)
    return DIRECOES_ARTE[(dia.toordinal() * 3 + base * 4 + extra) % len(DIRECOES_ARTE)]


def montar_prompt_arte(titulo: str, apoio: str, cena: str, direcao: str, formato: str) -> str:
    v = marca().get("visual", {})
    cores = ", ".join(c for c in (v.get("cor_primaria"), v.get("cor_secundaria"), v.get("cor_destaque")) if c)
    titulo = " ".join(titulo.split())
    apoio = " ".join(apoio.split())
    linha_apoio = (f'and, smaller, this supporting line exactly: "{apoio}". ' if apoio and len(apoio.split()) <= 9
                   else "")
    tipo = {"story": "Instagram story", "carrossel": "Instagram carousel cover"}.get(formato, "Instagram feed post")
    return (
        f"Design a finished, scroll-stopping {tipo} (vertical). Art direction: {direcao}. "
        f'Write this headline in Brazilian Portuguese EXACTLY as given, with correct accents and spelling: "{titulo}" '
        + linha_apoio
        + "No other words anywhere. "
        f"Scene/idea: {cena.strip().rstrip('.')}. "
        f"Brand palette (use it prominently): {cores}. "
        + (f"Brand art direction: {v['direcao_de_imagem']}. " if v.get("direcao_de_imagem") else "")
        + "Niche: a Brazilian company that trains sales, customer service and retention teams of internet "
        "providers (ISPs, fiber optic telecom): sellers in stores and on the phone, fiber technicians, call centers, "
        "small business owners in Brazilian cities. Real Brazilian people with natural skin and real clothes. "
        "Look like work of a top human art director: intentional typography, strong hierarchy, good contrast. "
        "Avoid AI clichés: no glowing holograms, no floating random icons, no plastic skin, no over-saturated HDR, "
        "no fake sci-fi interfaces, no robots. "
        "Leave the TOP-LEFT corner (about 30% of the width, 12% of the height) plain and empty: a logo goes there. "
        "Keep all text and key elements well inside the frame, at least 10% away from every edge. "
        "Do NOT draw any logo, brand name, watermark, website or social handle."
    )


def gerar_arte(titulo: str, apoio: str, cena: str, direcao: str, formato: str,
               http: httpx.Client | None = None) -> Path | None:
    """Arte completa do post feita pelo GPT (texto incluso). None se não der: o post usa o modo de fundo."""
    if not disponivel() or not titulo.strip():
        return None
    # letras pedem qualidade: no "Rascunho" o texto sai torto, então a arte completa usa no mínimo "Boa"
    return _criar(montar_prompt_arte(titulo, apoio, cena or titulo, direcao, formato), "arte completa", http,
                  qualidade_minima="medium")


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
    return _criar(montar_prompt(cena, estilo_arte), estilo_arte.split(",")[0], http)


# onde o texto do vídeo entra em cada tipo de cena: o desenho deixa esse espaço livre
ESPACO_TEXTO = {
    "gancho": "Main subject large, in the LOWER HALF of the frame (head at mid-height). Keep the TOP 40% simple and calm, "
              "without faces or important objects: the title goes there",
    "cta": "Main subject centered, simple surroundings",
}
ESPACO_PADRAO = ("Main subject large, in the UPPER HALF of the frame (face around one third from the top). Keep the BOTTOM 45% "
                 "simple and calm, without faces or important objects: the text goes there")


def montar_prompt_video(cena: str, estilo_visual: str, recorte: bool, tipo: str = "") -> str:
    v = marca().get("visual", {})
    cores = ", ".join(c for c in (v.get("cor_primaria"), v.get("cor_secundaria"), v.get("cor_destaque")) if c)
    estilo = (estilo_visual.strip().rstrip(".") or "high-end 3D cartoon like a feature animation film, expressive "
              "characters, soft cinematic lighting, rich detail")
    enquadramento = (
        "Show ONLY the subject (character and/or object) as an isolated cut-out on a fully transparent background: no "
        "scenery, no floor, no shadow, no frame. Whole subject inside the image, large, centered."
        if recorte else
        "Full-bleed vertical 9:16 frame with depth (clear foreground, subject and background). "
        + ESPACO_TEXTO.get(tipo, ESPACO_PADRAO) + ".")
    return (
        f"Key frame of an animated short video. {cena.strip().rstrip('.')}. "
        f"Visual style, identical in every frame of this video: {estilo}. "
        f"Use the brand colors as strong accents: {cores}. {enquadramento} "
        "Context: everyday life of sellers and customers of Brazilian internet providers (fiber optic, Wi-Fi). Brazilian "
        "people. Exaggerated emotion and dynamic pose, tells the joke or the problem at a glance, thumb-stopping. "
        "ABSOLUTELY NO text, letters, numbers, logos, watermarks or user interface. Do not imitate existing characters."
    )


def gerar_cena_video(cena: str, estilo_visual: str, recorte: bool = False, referencia: Path | None = None, tipo: str = "",
                     http: httpx.Client | None = None) -> Path | None:
    """Ilustração de uma cena do vídeo. 'referencia' = 1ª ilustração do vídeo: mantém personagens e estilo iguais."""
    if not disponivel() or not cena.strip():
        return None
    return _criar(montar_prompt_video(cena, estilo_visual, recorte, tipo), "cena do vídeo", http, qualidade_minima="medium",
                  transparente=recorte, referencia=referencia)


def _editar(http: httpx.Client, prompt: str, qualidade: str, referencia: Path, transparente: bool) -> httpx.Response:
    """Imagem nova a partir de outra (mesmos personagens e estilo)."""
    s = settings()
    dados = {"model": s.imagens_ia_modelo or MODELOS_RESERVA[0], "size": "1024x1536", "quality": qualidade, "n": "1",
             "prompt": "Create a NEW scene. Use the attached image only as reference for the art style and for how the "
                       "characters look (same faces, hair, clothes); do not copy its composition. " + prompt}
    if transparente:
        dados |= {"background": "transparent", "output_format": "png"}
    with open(referencia, "rb") as f:
        return http.post(URL_EDICAO, headers={"Authorization": f"Bearer {s.openai_api_key}"}, data=dados,
                         files={"image[]": (referencia.name, f, "image/png" if referencia.suffix == ".png" else "image/jpeg")})


def _criar(prompt: str, rotulo: str, http: httpx.Client | None = None, qualidade_minima: str = "low",
           transparente: bool = False, referencia: Path | None = None) -> Path | None:
    s = settings()
    pasta = s.dir_dados / "ia_imagens"
    pasta.mkdir(parents=True, exist_ok=True)
    chave = f"{s.imagens_ia_modelo}|{prompt}" + (f"|{referencia.name}" if referencia else "")
    destino = pasta / (hashlib.sha1(chave.encode()).hexdigest()[:16] + (".png" if transparente else ".jpg"))
    if destino.exists():
        return destino
    if limite_atingido():
        log.info("Ilustrador: limite diário de imagens atingido; usando banco de fotos")
        return None
    http = http or httpx.Client(timeout=180)
    modelo, qualidade = s.imagens_ia_modelo or MODELOS_RESERVA[0], s.imagens_ia_qualidade or "medium"
    ordem = ["low", "medium", "high"]
    if qualidade in ordem and qualidade_minima in ordem and ordem.index(qualidade) < ordem.index(qualidade_minima):
        qualidade = qualidade_minima
    try:
        r = None
        if referencia and referencia.exists():
            r = _editar(http, prompt, qualidade, referencia, transparente)
            if r.status_code >= 400:
                log.warning("OpenAI não aceitou a imagem de referência (%s); criando do zero", r.text[:200])
                r = None
        if r is None:
            r, modelo = _pedir(http, prompt, qualidade, {"background": "transparent", "output_format": "png"}
                               if transparente else None)
        if r.status_code >= 400:
            log.warning("OpenAI recusou a imagem: %s", r.text[:400])
            uso.registrar("openai", modelo, "imagem", ok=False, erro=f"{r.status_code}: {r.text[:300]}")
            return None
        dado = r.json()["data"][0]
        if dado.get("b64_json"):
            bruto = base64.b64decode(dado["b64_json"])
        else:
            bruto = http.get(dado["url"]).content
        if transparente:
            Image.open(io.BytesIO(bruto)).convert("RGBA").save(destino, "PNG")
        else:
            Image.open(io.BytesIO(bruto)).convert("RGB").save(destino, "JPEG", quality=92)
        _contar()
        uso.registrar("openai", modelo, "imagem", custo=uso.custo_imagem(modelo, qualidade))
        log.info("Ilustrador: imagem criada (%s)", rotulo)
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


def _corpo(modelo: str, prompt: str, qualidade: str) -> dict:
    if modelo.startswith("dall-e"):  # modelo antigo: outros tamanhos e qualidades
        return {"model": modelo, "prompt": prompt[:3900], "n": 1, "response_format": "b64_json",
                "size": "1024x1792" if modelo == "dall-e-3" else "1024x1024",
                **({"quality": "hd" if qualidade == "high" else "standard"} if modelo == "dall-e-3" else {})}
    return {"model": modelo, "prompt": prompt, "n": 1, "size": "1024x1536", "quality": qualidade}


def modelos_de_imagem(http: httpx.Client) -> list[str] | None:
    """Pergunta à OpenAI quais modelos de imagem essa chave pode usar (os mais novos primeiro)."""
    try:
        r = http.get("https://api.openai.com/v1/models",
                     headers={"Authorization": f"Bearer {settings().openai_api_key}"})
        if r.status_code >= 400:
            return None
        ids = [m.get("id", "") for m in r.json().get("data", [])]
    except Exception:  # noqa: BLE001
        return None
    img = [i for i in ids if "image" in i or i.startswith("dall-e")]
    return sorted(img, key=lambda i: (not i.startswith("gpt-image"), "mini" in i, i), reverse=False)


def _pedir(http: httpx.Client, prompt: str, qualidade: str, extra: dict | None = None) -> tuple[httpx.Response, str]:
    s = settings()
    escolhido = s.imagens_ia_modelo or MODELOS_RESERVA[0]
    primeira: tuple[httpx.Response, str] | None = None
    tentados: list[str] = []

    def tentar(modelo: str):
        nonlocal primeira
        tentados.append(modelo)
        r = http.post(URL, headers={"Authorization": f"Bearer {s.openai_api_key}"},
                      json={**_corpo(modelo, prompt, qualidade), **(extra or {})})
        if r.status_code < 400:
            if modelo != escolhido:
                log.info("Ilustrador: modelo %s não funcionou; usando %s", escolhido, modelo)
                salvar_ajustes({"imagens_ia_modelo": modelo})
            return r, modelo
        if not _modelo_inexistente(r):
            return r, modelo  # erro de verdade (conta, crédito...): mostra este
        primeira = primeira or (r, modelo)
        return None

    for modelo in dict.fromkeys((escolhido, *MODELOS_RESERVA)):
        if (res := tentar(modelo)):
            return res
    # Nenhum dos conhecidos existe nessa chave: pergunta à OpenAI quais ela libera
    liberados = modelos_de_imagem(http)
    for modelo in (liberados or []):
        if modelo not in tentados and (res := tentar(modelo)):
            return res
    r, modelo = primeira  # type: ignore[misc]
    lista = ", ".join(liberados) if liberados else "nenhum"
    aviso = (f'{{"error": {{"message": "Essa chave da OpenAI não tem nenhum modelo de imagem liberado '
             f'(tentei: {", ".join(tentados)}; modelos de imagem que a chave enxerga: {lista}). Veja o projeto da '
             f'chave em platform.openai.com: Projects → Limits → Model usage, e libere os modelos gpt-image."}}}}')
    return httpx.Response(r.status_code, content=aviso.encode(), headers={"content-type": "application/json"}), modelo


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
