"""Agente Designer: gera as artes (JPG) com a identidade visual da E10."""
from __future__ import annotations

import re
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ..config import caminho, marca, settings
from .redator import Conteudo

TAMANHOS = {
    "feed": (1080, 1350),       # 4:5 retrato (ocupa mais tela no feed)
    "carrossel": (1080, 1350),
    "story": (1080, 1920),      # 9:16
    "reel": (1080, 1920),
    "short": (1080, 1920),
}
MARGEM = 90


_visual_temporario: ContextVar[dict | None] = ContextVar("visual_temporario", default=None)


def _visual() -> dict:
    """Cores/logo/fonte da marca (com ajustes temporários da prévia do painel)."""
    v = dict(marca().get("visual", {}))
    v.update(_visual_temporario.get() or {})
    return v


def _cor(hexa: str) -> tuple[int, int, int]:
    hexa = hexa.lstrip("#")
    return tuple(int(hexa[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _fonte(tamanho: int, peso: str) -> ImageFont.FreeTypeFont:
    caminho_fonte = caminho(_visual().get("fonte", "assets/fonts/Montserrat.ttf"))
    try:
        f = ImageFont.truetype(str(caminho_fonte), tamanho)
        try:
            f.set_variation_by_name(peso)
        except Exception:
            pass
        return f
    except OSError:
        return ImageFont.load_default(tamanho)


@lru_cache
def _glifos_da_fonte(arquivo: str) -> frozenset[int]:
    try:
        from fontTools.ttLib import TTFont
        return frozenset(TTFont(arquivo).getBestCmap())
    except Exception:
        return frozenset()


def _glifos() -> frozenset[int]:
    return _glifos_da_fonte(str(caminho(_visual().get("fonte", "assets/fonts/Montserrat.ttf"))))


def limpar(texto: str) -> str:
    """Remove emojis/símbolos que a fonte não desenha (eles continuam na legenda)."""
    g = _glifos()
    if not g:
        return texto
    limpo = "".join(ch for ch in texto if ch in "\n" or ord(ch) in g)
    return re.sub(r"[ \t]+", " ", limpo).strip()


def _quebrar(draw: ImageDraw.ImageDraw, texto: str, fonte, largura: int) -> list[str]:
    linhas: list[str] = []
    for paragrafo in texto.split("\n"):
        atual = ""
        for palavra in paragrafo.split():
            teste = f"{atual} {palavra}".strip()
            if draw.textlength(teste, font=fonte) <= largura:
                atual = teste
            else:
                if atual:
                    linhas.append(atual)
                atual = palavra
        linhas.append(atual)
    return [l for l in linhas if l] or [""]


def _ajustar(draw, texto, peso, largura, altura_max, maior, menor, entrelinha=1.15):
    """Diminui a fonte até o texto caber na área."""
    tam = maior
    while True:
        f = _fonte(tam, peso)
        linhas = _quebrar(draw, texto, f, largura)
        alt = int(len(linhas) * tam * entrelinha)
        if alt <= altura_max or tam <= menor:
            return f, linhas, tam, alt
        tam -= 4


def _fundo(w: int, h: int, variante: int) -> Image.Image:
    v = _visual()
    c1, c2 = _cor(v["cor_primaria"]), _cor(v["cor_secundaria"])
    # gradiente diagonal: calculado em baixa resolução e ampliado (rápido)
    pw, ph = w // 10, h // 10
    peq = Image.new("RGB", (pw, ph))
    px = peq.load()
    for y in range(ph):
        for x in range(pw):
            t = (x / pw) * 0.35 + (y / ph) * 0.65
            t = t * 0.55 if variante % 2 == 0 else (1 - t) * 0.55
            px[x, y] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
    img = peq.resize((w, h), Image.BICUBIC)
    d = ImageDraw.Draw(img, "RGBA")
    # elementos gráficos: círculos translúcidos
    d.ellipse((w - 420, -260, w + 260, 420), fill=(*c2, 60))
    d.ellipse((-300, h - 380, 380, h + 300), fill=(*c2, 45))
    return img


def _logo(img: Image.Image, pos: str = "topo"):
    v = _visual()
    p = caminho(v.get("logo", "assets/logo.png"))
    w, h = img.size
    d = ImageDraw.Draw(img)
    if p.exists():
        logo = Image.open(p).convert("RGBA")
        logo.thumbnail((260, 120))
        y = 70 if pos == "topo" else h - logo.height - 70
        img.paste(logo, (MARGEM, y), logo)
    else:  # sem logo: escreve o nome da marca
        f = _fonte(40, "ExtraBold")
        y = 80 if pos == "topo" else h - 120
        d.text((MARGEM, y), marca()["nome"].upper(), font=f, fill=_cor(v["cor_texto"]))


def desenhar_slide(titulo: str, texto: str, formato: str, indice: int = 0, total: int = 1,
                   destino: Path | None = None) -> Path:
    v = _visual()
    titulo, texto = limpar(titulo), limpar(texto)
    w, h = TAMANHOS[formato]
    img = _fundo(w, h, indice)
    d = ImageDraw.Draw(img, "RGBA")
    branco, destaque = _cor(v["cor_texto"]), _cor(v["cor_destaque"])
    largura = w - 2 * MARGEM
    vertical = h > 1500
    # stories/reels: deixa margem de segurança em cima e embaixo (interface do Instagram)
    topo_util, base_util = (260, h - 330) if vertical else (220, h - 200)
    area = base_util - topo_util

    f_tit, l_tit, tam_tit, alt_tit = _ajustar(d, titulo, "ExtraBold", largura, int(area * 0.55), 104 if vertical else 92, 48)
    f_txt, l_txt, tam_txt, alt_txt = (None, [], 0, 0)
    if texto:
        f_txt, l_txt, tam_txt, alt_txt = _ajustar(d, texto, "Medium", largura, int(area * 0.35), 50, 30, 1.3)

    bloco = alt_tit + (70 + alt_txt if texto else 0)
    y = topo_util + (area - bloco) // 2
    # barra de destaque acima do título
    d.rounded_rectangle((MARGEM, y - 40, MARGEM + 120, y - 26), radius=7, fill=destaque)
    for linha in l_tit:
        d.text((MARGEM, y), linha, font=f_tit, fill=branco)
        y += int(tam_tit * 1.15)
    if texto:
        y += 70
        for linha in l_txt:
            d.text((MARGEM, y), linha, font=f_txt, fill=(*branco, 225))
            y += int(tam_txt * 1.3)

    _logo(img, "topo")
    # rodapé: @ e paginação do carrossel
    f_rod = _fonte(34, "SemiBold")
    rod_y = h - (250 if vertical else 110)
    d.text((MARGEM, rod_y), marca().get("instagram", ""), font=f_rod, fill=(*branco, 200))
    if total > 1:
        pag = f"{indice + 1}/{total}"
        d.text((w - MARGEM - d.textlength(pag, font=f_rod), rod_y), pag, font=f_rod, fill=destaque)
        if indice < total - 1 and formato == "carrossel":
            seta = limpar("arraste →")
            f_seta = _fonte(34, "Bold")
            d.text((w - MARGEM - d.textlength(seta, font=f_seta), rod_y - 60), seta, font=f_seta, fill=(*branco, 200))

    if destino is None:
        destino = settings().dir_midia / "tmp.jpg"
    destino.parent.mkdir(parents=True, exist_ok=True)
    img.save(destino, "JPEG", quality=92, optimize=True)  # Instagram aceita JPEG para imagens
    return destino


def criar_artes(conteudo: Conteudo, formato: str, pasta: Path) -> list[Path]:
    fmt = "carrossel" if formato == "carrossel" else formato
    total = len(conteudo.slides)
    return [
        desenhar_slide(s.titulo, s.texto, fmt, i, total, pasta / f"slide_{i + 1:02d}.jpg")
        for i, s in enumerate(conteudo.slides)
    ]


def previa(formato: str, titulo: str, texto: str, visual: dict | None = None) -> bytes:
    """Imagem de exemplo para o painel (não salva nada)."""
    token = _visual_temporario.set(visual or None)
    try:
        destino = settings().dir_dados / "previa" / f"previa_{formato}.jpg"
        desenhar_slide(titulo, texto, formato, 0, 3 if formato == "carrossel" else 1, destino)
        return destino.read_bytes()
    finally:
        _visual_temporario.reset(token)
