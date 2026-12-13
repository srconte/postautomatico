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


# ----------------------------------------------------------------------
# Estilos de arte. O Diretor de Criação escolhe quais usar (visual.estilos).
# ----------------------------------------------------------------------
ESTILOS = {
    "foto": "Foto real de fundo com degradê na cor da marca e texto por cima",
    "gradiente": "Fundo em degradê com as cores da marca e formas suaves",
    "claro": "Fundo claro/branco, título na cor principal (visual limpo, corporativo)",
    "bloco": "Cartão em bloco de cor sobre fundo da cor secundária (visual forte, moderno)",
}


def _mistura(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _gradiente(w: int, h: int, c1, c2, variante: int) -> Image.Image:
    # calculado em baixa resolução e ampliado (rápido)
    pw, ph = w // 10, h // 10
    peq = Image.new("RGB", (pw, ph))
    px = peq.load()
    for y in range(ph):
        for x in range(pw):
            t = (x / pw) * 0.35 + (y / ph) * 0.65
            px[x, y] = _mistura(c1, c2, t * 0.55 if variante % 2 == 0 else (1 - t) * 0.55)
    return peq.resize((w, h), Image.BICUBIC)


def _cobrir(foto: Path, w: int, h: int) -> Image.Image:
    im = Image.open(foto).convert("RGB")
    esc = max(w / im.width, h / im.height)
    im = im.resize((int(im.width * esc) + 1, int(im.height * esc) + 1), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


def _veu(w: int, h: int, cor, inicio: float = 0.30, alfa_max: int = 235) -> Image.Image:
    """Degradê transparente -> cor da marca, de cima para baixo (para ler o texto sobre foto/vídeo)."""
    mascara = Image.new("L", (1, 256))
    for y in range(256):
        t = max(0.0, (y / 255 - inicio) / (1 - inicio))
        mascara.putpixel((0, y), int(alfa_max * min(1.0, t * 1.25)))
    mascara = mascara.resize((w, h))
    camada = Image.new("RGBA", (w, h), (*cor, 0))
    camada.putalpha(mascara)
    return camada


def _topo_escuro(w: int, h: int) -> Image.Image:
    """Sombra suave no topo, para o logo aparecer sobre fotos claras."""
    m = Image.new("L", (1, 256))
    for y in range(256):
        m.putpixel((0, y), int(120 * max(0.0, 1 - y / 255 / 0.22)))
    camada = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    camada.putalpha(m.resize((w, h)))
    return camada


def _fundo(estilo: str, w: int, h: int, variante: int, foto: Path | None, transparente: bool) -> Image.Image:
    v = _visual()
    c1, c2 = _cor(v["cor_primaria"]), _cor(v["cor_secundaria"])
    if transparente:  # camada de texto para pôr sobre vídeo
        camada = _veu(w, h, c1, inicio=0.35, alfa_max=220)
        camada.alpha_composite(_topo_escuro(w, h))
        return camada
    if estilo == "foto" and foto:
        img = _cobrir(foto, w, h).convert("RGBA")
        img.alpha_composite(Image.new("RGBA", (w, h), (0, 0, 0, 50)))
        img.alpha_composite(_veu(w, h, c1))
        img.alpha_composite(_topo_escuro(w, h))
        return img.convert("RGB")
    if estilo == "claro":
        img = Image.new("RGB", (w, h), _mistura((255, 255, 255), c2, 0.05))
        d = ImageDraw.Draw(img, "RGBA")
        d.ellipse((w - 380, -240, w + 240, 380), fill=(*c2, 45))
        d.ellipse((-280, h - 340, 340, h + 280), fill=(*c1, 28))
        d.rectangle((0, h - 16, w, h), fill=(*c1, 255))
        return img
    if estilo == "bloco":
        img = Image.new("RGB", (w, h), c2)
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle((50, 190 if h > 1500 else 150, w - 50, h - (260 if h > 1500 else 150)), radius=40, fill=(*c1, 255))
        d.ellipse((w - 260, -160, w + 160, 260), fill=(255, 255, 255, 40))
        return img
    # degradê da cor principal para um tom mais claro dela mesma (misturar duas cores diferentes fica "sujo")
    img = _gradiente(w, h, c1, _mistura(c1, (255, 255, 255), 0.22), variante)
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse((w - 420, -260, w + 260, 420), fill=(*c2, 60))
    d.ellipse((-300, h - 380, 380, h + 300), fill=(*c2, 45))
    return img


def _paleta(estilo: str):
    """(cor do título, cor do texto de apoio, cor de destaque, cor do rodapé)"""
    v = _visual()
    claro = _cor(v["cor_texto"])
    if estilo == "claro":
        return _cor(v["cor_primaria"]), (58, 67, 82), _cor(v["cor_destaque"]), _cor(v["cor_primaria"])
    return claro, (*claro, 230), _cor(v["cor_destaque"]), (*claro, 210)


def _logo(img: Image.Image, estilo: str):
    v = _visual()
    p = caminho(v.get("logo", "assets/logo.png"))
    d = ImageDraw.Draw(img)
    x, y = MARGEM, 70
    if estilo == "bloco":
        x, y = MARGEM, 90 if img.height < 1500 else 110
    if p.exists():
        logo = Image.open(p).convert("RGBA")
        logo.thumbnail((340, 130))
        if estilo == "bloco":
            y = max(20, (190 if img.height > 1500 else 150) - logo.height - 25)
        if _pouco_contraste(img, logo, x, y):
            # logo escuro em fundo escuro (ou claro no claro): coloca numa "pílula" branca
            pad = 18
            ImageDraw.Draw(img, "RGBA").rounded_rectangle(
                (x - pad, y - pad, x + logo.width + pad, y + logo.height + pad), radius=22, fill=(255, 255, 255, 235))
        img.paste(logo, (x, y), logo)
    else:  # sem logo: escreve o nome da marca
        cor = _cor(v["cor_primaria"]) if estilo == "claro" else _cor(v["cor_texto"])
        if estilo == "bloco":
            y = (190 if img.height > 1500 else 150) - 70
        d.text((x, y + 10), marca()["nome"].upper(), font=_fonte(40, "ExtraBold"), fill=cor)


def _pixels(im: Image.Image):
    return im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()


def _lum(c) -> float:
    r, g, b = (((v / 255) / 12.92) if v / 255 <= 0.04045 else (((v / 255) + 0.055) / 1.055) ** 2.4 for v in c[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _pouco_contraste(fundo: Image.Image, logo: Image.Image, x: int, y: int) -> bool:
    """True se boa parte do logo tem cor parecida com o fundo onde ele vai ficar."""
    regiao = fundo.convert("RGB").crop((x, y, x + logo.width, y + logo.height)).resize((40, 16))
    l_fundo = sum(_lum(p) for p in _pixels(regiao)) / (40 * 16)
    pequeno = logo.resize((80, max(1, int(80 * logo.height / logo.width))))
    opacos = [p for p in _pixels(pequeno) if p[3] > 200]
    if not opacos:
        return False
    parecidos = sum(1 for p in opacos if (max(_lum(p), l_fundo) + 0.05) / (min(_lum(p), l_fundo) + 0.05) < 2.2)
    return parecidos / len(opacos) > 0.12


def desenhar_slide(titulo: str, texto: str, formato: str, indice: int = 0, total: int = 1,
                   destino: Path | None = None, estilo: str = "gradiente", foto: Path | None = None,
                   transparente: bool = False) -> Path:
    """Desenha uma arte. transparente=True gera PNG de legenda para pôr sobre vídeo."""
    titulo, texto = limpar(titulo), limpar(texto)
    if estilo == "foto" and not foto and not transparente:
        estilo = "gradiente"
    w, h = TAMANHOS[formato]
    img = _fundo(estilo, w, h, indice, foto, transparente)
    d = ImageDraw.Draw(img, "RGBA")
    c_tit, c_txt, destaque, c_rod = _paleta(estilo)
    vertical = h > 1500
    margem = MARGEM + (40 if estilo == "bloco" else 0)
    largura = w - 2 * margem
    # stories/reels: margem de segurança em cima e embaixo (interface do Instagram)
    topo_util, base_util = (300, h - 380) if vertical else (230, h - 200)
    area = base_util - topo_util
    embaixo = estilo == "foto" or transparente  # texto na parte de baixo, foto aparece em cima

    f_tit, l_tit, tam_tit, alt_tit = _ajustar(d, titulo, "ExtraBold", largura, int(area * (0.42 if embaixo else 0.55)),
                                              100 if vertical else 90, 46)
    f_txt, l_txt, tam_txt, alt_txt = (None, [], 0, 0)
    if texto:
        f_txt, l_txt, tam_txt, alt_txt = _ajustar(d, texto, "Medium", largura, int(area * 0.3), 48, 30, 1.3)
    bloco = alt_tit + (60 + alt_txt if texto else 0)
    y = base_util - bloco if embaixo else topo_util + (area - bloco) // 2

    d.rounded_rectangle((margem, y - 40, margem + 120, y - 26), radius=7, fill=destaque)
    for linha in l_tit:
        d.text((margem, y), linha, font=f_tit, fill=c_tit)
        y += int(tam_tit * 1.15)
    if texto:
        y += 60
        for linha in l_txt:
            d.text((margem, y), linha, font=f_txt, fill=c_txt)
            y += int(tam_txt * 1.3)

    _logo(img, estilo)
    f_rod = _fonte(34, "SemiBold")
    rod_y = h - (260 if vertical else 110)
    if estilo == "bloco":
        rod_y = h - (330 if vertical else 215)
    if not transparente:
        d.text((margem, rod_y), marca().get("instagram", ""), font=f_rod, fill=c_rod)
    if total > 1 and not transparente and formato == "carrossel":
        pag = f"{indice + 1}/{total}"
        d.text((w - margem - d.textlength(pag, font=f_rod), rod_y), pag, font=f_rod, fill=destaque)
        if indice < total - 1 and formato == "carrossel":
            seta = limpar("arraste →")
            f_seta = _fonte(34, "Bold")
            d.text((w - margem - d.textlength(seta, font=f_seta), rod_y - 60), seta, font=f_seta, fill=c_rod)

    if destino is None:
        destino = settings().dir_midia / "tmp.jpg"
    destino.parent.mkdir(parents=True, exist_ok=True)
    if transparente:
        img.save(destino.with_suffix(".png"), "PNG")
        return destino.with_suffix(".png")
    img.convert("RGB").save(destino, "JPEG", quality=92, optimize=True)  # Instagram aceita JPEG
    return destino


def estilo_secundario(estilo: str) -> str:
    """Nos slides internos do carrossel, um estilo sem foto (leitura mais fácil)."""
    outros = [e for e in _visual().get("estilos", []) if e != "foto"]
    return outros[0] if outros else "gradiente"


def criar_artes(conteudo: Conteudo, formato: str, pasta: Path, estilo: str = "gradiente",
                fotos: list[Path | None] | None = None) -> list[Path]:
    fotos = fotos or []
    total = len(conteudo.slides)
    artes = []
    for i, s in enumerate(conteudo.slides):
        est = estilo if (formato != "carrossel" or i == 0 or estilo != "foto") else estilo_secundario(estilo)
        foto = fotos[i] if i < len(fotos) else None
        artes.append(desenhar_slide(s.titulo, s.texto, formato, i, total, pasta / f"slide_{i + 1:02d}.jpg", est, foto))
    return artes


def legendas_video(conteudo: Conteudo, pasta: Path) -> list[Path]:
    """PNGs transparentes com o texto de cada cena (para pôr sobre vídeos)."""
    return [desenhar_slide(s.titulo, s.texto, "reel", i, 1, pasta / f"texto_{i + 1:02d}.png", transparente=True)
            for i, s in enumerate(conteudo.slides)]


def previa(formato: str, titulo: str, texto: str, visual: dict | None = None, estilo: str = "",
           foto: Path | None = None) -> bytes:
    """Imagem de exemplo para o painel (não salva nada)."""
    token = _visual_temporario.set(visual or None)
    try:
        estilo = estilo or (_visual().get("estilos") or ["gradiente"])[0]
        destino = settings().dir_dados / "previa" / f"previa_{formato}_{estilo}.jpg"
        desenhar_slide(titulo, texto, formato, 0, 3 if formato == "carrossel" else 1, destino, estilo, foto)
        return destino.read_bytes()
    finally:
        _visual_temporario.reset(token)


def finalizar_arte(imagem: Path, formato: str, destino: Path) -> Path:
    """Arte completa feita pela IA: recorta no tamanho do formato e coloca só o logo da marca."""
    w, h = TAMANHOS.get(formato, TAMANHOS["feed"])
    img = Image.open(imagem).convert("RGB")
    alvo = w / h
    if img.width / img.height > alvo:  # sobra largura: corta as laterais
        nova = int(img.height * alvo)
        img = img.crop(((img.width - nova) // 2, 0, (img.width - nova) // 2 + nova, img.height))
    else:  # sobra altura: corta em cima e embaixo
        nova = int(img.width / alvo)
        img = img.crop((0, (img.height - nova) // 2, img.width, (img.height - nova) // 2 + nova))
    img = img.resize((w, h), Image.LANCZOS)
    _logo(img, "foto")
    destino.parent.mkdir(parents=True, exist_ok=True)
    img.save(destino, "JPEG", quality=92)
    return destino
