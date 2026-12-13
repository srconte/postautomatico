"""Agente Animador: vídeos em MOTION GRAPHICS (tudo animado, quadro a quadro), nas cores e no logo da marca.

Cada cena do roteiro tem um "tipo" e vira uma animação própria:
  gancho     -> palavras entram uma a uma, com pulo (kinetic typography)
  numero     -> contador que sobe até a estatística + barra/anel enchendo
  lista      -> itens entrando com ✓ um de cada vez (dicas, passos)
  etapas     -> cartões em sequência que acendem (ex.: S-P-I-N, funil, método)
  objecao    -> conversa: balão do cliente com a objeção, resposta do vendedor sendo digitada
  comparacao -> tela dividida "Errado x Certo" / "Antes x Depois"
  historia   -> foto de fundo com zoom + legenda aparecendo (storytelling)
  frase      -> frase de impacto com destaque animado
  cta        -> logo + chamada para ação pulsando

Fundo vivo: manchas de cor da marca flutuando, partículas e barra de progresso do vídeo.
Os quadros são desenhados com Pillow e enviados direto ao ffmpeg (sem arquivos temporários).
"""
from __future__ import annotations

import math
import random
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from ..config import caminho, marca
from . import designer
from .designer import _cor, _fonte, _visual, limpar

W, H = 1080, 1920
FPS = 30
MARGEM = 90
TIPOS = ("gancho", "numero", "lista", "etapas", "objecao", "comparacao", "historia", "frase", "cta")


# ----------------------------------------------------------------------
# curvas de animação (0..1 -> 0..1)
# ----------------------------------------------------------------------
def _lim(x: float) -> float:
    return max(0.0, min(1.0, x))


def sai(x: float) -> float:          # desacelera no fim
    x = _lim(x)
    return 1 - (1 - x) ** 3


def mola(x: float) -> float:         # passa do ponto e volta (pulo)
    x = _lim(x)
    c = 1.70158 * 1.4
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def _prog(t: float, inicio: float, dur: float = 0.45) -> float:
    return _lim((t - inicio) / dur)


def _mistura(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# ----------------------------------------------------------------------
# paleta e peças fixas
# ----------------------------------------------------------------------
class Estilo:
    def __init__(self) -> None:
        v = _visual()
        self.pri = _cor(v.get("cor_primaria", "#0B2D5B"))
        self.sec = _cor(v.get("cor_secundaria", "#13A8E0"))
        self.dest = _cor(v.get("cor_destaque", "#FFC107"))
        self.txt = _cor(v.get("cor_texto", "#FFFFFF"))
        self.escuro = _mistura(self.pri, (0, 0, 0), 0.45)
        logo = caminho(v.get("logo", "assets/logo.png"))
        self.logo = None
        if logo.exists():
            self.logo = Image.open(logo).convert("RGBA")
        self.nome = marca().get("nome", "E10")


def _fundo_vivo(e: Estilo, semente: int) -> Image.Image:
    """Imagem maior que a tela com manchas de cor desfocadas: recortada com deslocamento, dá a sensação de movimento."""
    rnd = random.Random(semente)
    big = Image.new("RGB", (W + 400, H + 400), e.escuro)
    d = ImageDraw.Draw(big)
    for y in range(0, H + 400, 8):  # degradê vertical
        d.rectangle((0, y, W + 400, y + 8), fill=_mistura(e.escuro, e.pri, y / (H + 400)))
    camada = Image.new("RGBA", big.size, (0, 0, 0, 0))
    dc = ImageDraw.Draw(camada)
    for cor in (e.sec, e.dest, e.sec, e.pri):
        r = rnd.randint(260, 520)
        x, y = rnd.randint(0, W + 400), rnd.randint(0, H + 400)
        dc.ellipse((x - r, y - r, x + r, y + r), fill=(*cor, rnd.randint(60, 110)))
    camada = camada.filter(ImageFilter.GaussianBlur(140))
    big.paste(camada, (0, 0), camada)
    return big


class Quadro:
    """Desenha um quadro da cena: fundo em movimento + elementos + logo + barra de progresso."""

    def __init__(self, e: Estilo, fundo: Image.Image, foto: Image.Image | None = None):
        self.e, self.fundo, self.foto = e, fundo, foto
        rnd = random.Random(7)
        self.particulas = [(rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(3, 9), rnd.uniform(20, 60))
                           for _ in range(26)]

    def base(self, t: float, t_global: float, dur: float) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        if self.foto is not None:
            z = 1.0 + 0.08 * (t / max(dur, 0.1))  # zoom lento (Ken Burns)
            fw, fh = int(W * z), int(H * z)
            img = self.foto.resize((fw, fh)).crop(((fw - W) // 2, (fh - H) // 2, (fw - W) // 2 + W, (fh - H) // 2 + H))
            veu = Image.new("RGBA", (W, H), (*self.e.escuro, 0))
            dv = ImageDraw.Draw(veu)
            for y in range(H // 3, H, 10):
                dv.rectangle((0, y, W, y + 10), fill=(*self.e.escuro, int(235 * (y - H / 3) / (H * 2 / 3))))
            img.paste(veu, (0, 0), veu)
        else:
            ox = int(200 + 160 * math.sin(t_global * 0.35))
            oy = int(200 + 160 * math.cos(t_global * 0.27))
            img = self.fundo.crop((ox, oy, ox + W, oy + H))
        d = ImageDraw.Draw(img, "RGBA")
        for x, y, r, vel in self.particulas:
            yy = (y - t_global * vel) % H
            d.ellipse((x - r, yy - r, x + r, yy + r), fill=(*self.e.txt, 38))
        return img, d

    def acabamento(self, img: Image.Image, d: ImageDraw.ImageDraw, t_global: float, total: float) -> Image.Image:
        if self.e.logo is not None:
            logo = self.e.logo.copy()
            logo.thumbnail((260, 110))
            pad = 16
            d.rounded_rectangle((MARGEM - pad, 80 - pad, MARGEM + logo.width + pad, 80 + logo.height + pad),
                                radius=20, fill=(255, 255, 255, 230))
            img.paste(logo, (MARGEM, 80), logo)
        else:
            d.text((MARGEM, 90), self.e.nome.upper(), font=_fonte(44, "ExtraBold"), fill=self.e.txt)
        # barra de progresso do vídeo (prende a atenção até o fim)
        d.rectangle((0, H - 14, W, H), fill=(*self.e.txt, 40))
        d.rectangle((0, H - 14, int(W * _lim(t_global / max(total, 0.1))), H), fill=self.e.dest)
        return img


# ----------------------------------------------------------------------
# utilidades de texto
# ----------------------------------------------------------------------
def _linhas(d: ImageDraw.ImageDraw, texto: str, fonte, largura: int) -> list[str]:
    return designer._quebrar(d, limpar(texto), fonte, largura)


def _texto_centro(d, texto, fonte, y, cor, largura=W - 2 * MARGEM, alfa=255, entrelinha=1.15) -> int:
    for linha in _linhas(d, texto, fonte, largura):
        lw = d.textlength(linha, font=fonte)
        d.text(((W - lw) / 2, y), linha, font=fonte, fill=(*cor[:3], int(alfa)))
        y += int(fonte.size * entrelinha)
    return y


def _caixa_texto(d, texto, fonte, largura) -> int:
    return len(_linhas(d, texto, fonte, largura)) * int(fonte.size * 1.15)


def _legenda(d, e: Estilo, texto: str, t: float, inicio: float = 0.6, y: int = 1460):
    """Texto de apoio no rodapé, entrando de baixo."""
    if not texto:
        return
    p = sai(_prog(t, inicio, 0.5))
    if p <= 0:
        return
    _texto_centro(d, texto, _fonte(46, "Medium"), y + int(40 * (1 - p)), e.txt, alfa=230 * p)


# ----------------------------------------------------------------------
# cenas
# ----------------------------------------------------------------------
def cena_gancho(img, d, e, c, t):
    palavras = limpar(c.get("titulo", "")).split()
    fonte = _fonte(112 if len(palavras) <= 5 else 92, "Black")
    linhas, atual = [], []
    for p in palavras:
        teste = " ".join(atual + [p])
        if d.textlength(teste, font=fonte) > W - 2 * MARGEM and atual:
            linhas.append(atual)
            atual = [p]
        else:
            atual.append(p)
    if atual:
        linhas.append(atual)
    altura = len(linhas) * int(fonte.size * 1.15)
    y = (H - altura) // 2 - 120
    k = 0
    destaque = max(range(len(palavras)), key=lambda i: len(palavras[i])) if palavras else -1
    for ln in linhas:
        largura = d.textlength(" ".join(ln), font=fonte)
        x = (W - largura) / 2
        for p in ln:
            prog = _prog(t, 0.12 * k, 0.4)
            if prog > 0:
                s = mola(prog)
                cor = e.dest if k == destaque else e.txt
                dy = int(60 * (1 - s))
                d.text((x, y + dy), p, font=fonte, fill=(*cor, int(255 * _lim(prog * 2))))
            x += d.textlength(p + " ", font=fonte)
            k += 1
        y += int(fonte.size * 1.15)
    # sublinhado que cresce
    p = sai(_prog(t, 0.12 * k + 0.1, 0.5))
    d.rounded_rectangle((W / 2 - 220 * p, y + 20, W / 2 + 220 * p, y + 34), radius=7, fill=e.dest)
    _legenda(d, e, c.get("texto", ""), t, 0.12 * k + 0.3, y + 90)


def _valor_numero(n: str) -> tuple[str, float, str, int]:
    """'73%' -> ('', 73, '%', 0); 'R$ 1.250' -> ('R$ ', 1250, '', 0); '2,5x' -> ('', 2.5, 'x', 1)."""
    import re
    m = re.search(r"(\d[\d.,]*)", n or "")
    if not m:
        return n or "", 0.0, "", 0
    bruto = m.group(1)
    dec = 0
    if "," in bruto:
        inteiro, frac = bruto.rsplit(",", 1)
        dec = len(frac)
        valor = float(inteiro.replace(".", "") + "." + frac)
    else:
        valor = float(bruto.replace(".", ""))
    return n[:m.start()], valor, n[m.end():], dec


def _fmt(v: float, dec: int) -> str:
    s = f"{v:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s


def cena_numero(img, d, e, c, t):
    pre, valor, suf, dec = _valor_numero(c.get("numero", ""))
    p = sai(_prog(t, 0.2, 1.4))
    cx, cy, r = W // 2, 760, 300
    # anel que enche junto com o número
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(*e.txt, 45), width=34)
    frac = (valor / 100 if suf.strip() == "%" and valor <= 100 else 1.0) * p
    if frac > 0:
        d.arc((cx - r, cy - r, cx + r, cy + r), -90, -90 + 360 * frac, fill=e.dest, width=34)
    texto = f"{pre}{_fmt(valor * p, dec)}{suf}" if valor else c.get("numero", "")
    fonte = _fonte(170 if len(texto) <= 5 else 120, "Black")
    s = mola(_prog(t, 0.0, 0.5))
    tw = d.textlength(texto, font=fonte)
    d.text(((W - tw) / 2, cy - fonte.size * 0.62 + 30 * (1 - s)), texto, font=fonte, fill=(*e.txt, int(255 * _lim(s))))
    y = cy + r + 80
    pt = sai(_prog(t, 0.6, 0.5))
    y = _texto_centro(d, c.get("titulo", ""), _fonte(64, "ExtraBold"), y + int(30 * (1 - pt)), e.txt, alfa=255 * pt)
    _legenda(d, e, c.get("texto", ""), t, 1.0, y + 30)
    if c.get("fonte_dado"):
        _texto_centro(d, "Fonte: " + c["fonte_dado"], _fonte(30, "Medium"), H - 150, e.txt, alfa=170 * pt)


def _titulo_topo(d, e, c, t, y=430) -> int:
    p = sai(_prog(t, 0.0, 0.5))
    return _texto_centro(d, c.get("titulo", ""), _fonte(78, "Black"), y + int(40 * (1 - p)), e.txt, alfa=255 * p)


def cena_lista(img, d, e, c, t):
    y = _titulo_topo(d, e, c, t) + 60
    itens = [i for i in (c.get("itens") or []) if i][:5]
    fonte = _fonte(54, "Bold")
    for k, item in enumerate(itens):
        p = sai(_prog(t, 0.5 + 0.45 * k, 0.45))
        if p <= 0:
            continue
        x0 = MARGEM + int(120 * (1 - p))
        altura = max(150, _caixa_texto(d, item, fonte, W - 2 * MARGEM - 170) + 60)
        d.rounded_rectangle((x0, y, W - MARGEM, y + altura), radius=34, fill=(*e.txt, int(30 * p)),
                            outline=(*e.txt, int(70 * p)), width=2)
        cx, cy = x0 + 62, y + altura // 2
        s = mola(_prog(t, 0.7 + 0.45 * k, 0.35))
        d.ellipse((cx - 36 * s, cy - 36 * s, cx + 36 * s, cy + 36 * s), fill=e.dest)
        if s > 0.6:
            d.line([(cx - 16, cy), (cx - 4, cy + 13), (cx + 18, cy - 13)], fill=e.escuro, width=9)
        ty = y + (altura - _caixa_texto(d, item, fonte, W - 2 * MARGEM - 170)) // 2
        for ln in _linhas(d, item, fonte, W - 2 * MARGEM - 170):
            d.text((x0 + 125, ty), ln, font=fonte, fill=(*e.txt, int(255 * p)))
            ty += int(fonte.size * 1.15)
        y += altura + 28


def cena_etapas(img, d, e, c, t):
    y = _titulo_topo(d, e, c, t, 380) + 60
    itens = [i for i in (c.get("itens") or []) if i][:5]
    n = max(1, len(itens))
    dur_cada = max(0.7, (c.get("_dur", 6) - 1.2) / n)
    ativo = int(_lim((t - 0.6) / (dur_cada * n)) * n) if t > 0.6 else -1
    for k, item in enumerate(itens):
        partes = item.split(":", 1)
        letra = partes[0].strip()[:14] if len(partes) == 2 else str(k + 1)
        desc = partes[1].strip() if len(partes) == 2 else item
        p = sai(_prog(t, 0.3 + 0.15 * k, 0.4))
        if p <= 0:
            continue
        aceso = k <= ativo
        altura = 215
        x0 = MARGEM + int(80 * (1 - p))
        fundo = (*e.dest, 255) if k == ativo else ((*e.txt, 45) if aceso else (*e.txt, 18))
        d.rounded_rectangle((x0, y, W - MARGEM, y + altura), radius=36, fill=fundo)
        fl = _fonte(80 if len(letra) <= 2 else 46, "Black")
        cor_l = e.escuro if k == ativo else e.dest
        lw = d.textlength(letra, font=fl)
        d.text((x0 + 95 - lw / 2, y + (altura - fl.size) / 2 - 8), letra, font=fl, fill=cor_l)
        fd = _fonte(48, "Bold")
        linhas = _linhas(d, desc, fd, W - MARGEM - x0 - 230)[:3]
        ty = y + (altura - len(linhas) * int(fd.size * 1.15)) / 2
        for ln in linhas:
            d.text((x0 + 200, ty), ln, font=fd, fill=(*(e.escuro if k == ativo else e.txt), int(255 * p)))
            ty += int(fd.size * 1.15)
        y += altura + 26


def _balao(d, x0, y, largura, texto, fonte, cor_fundo, cor_txt, direita: bool, p: float):
    linhas = _linhas(d, texto, fonte, largura - 80)
    altura = len(linhas) * int(fonte.size * 1.2) + 70
    if direita:
        x0 = W - MARGEM - largura
    s = mola(p)
    cx = x0 + (largura if direita else 0)
    caixa = (cx + (x0 - cx) * s, y + altura * (1 - s) / 2, cx + (x0 + largura - cx) * s, y + altura * (1 + s) / 2)
    if caixa[2] - caixa[0] < 20:
        return altura
    d.rounded_rectangle(caixa, radius=44, fill=cor_fundo)
    if p > 0.5:
        ty = y + 35
        for ln in linhas:
            d.text((x0 + 40, ty), ln, font=fonte, fill=cor_txt)
            ty += int(fonte.size * 1.2)
    return altura


def cena_objecao(img, d, e, c, t):
    y = _titulo_topo(d, e, c, t, 430) + 110
    fonte = _fonte(54, "Bold")
    objecao = c.get("objecao") or c.get("titulo", "")
    resposta = c.get("resposta") or c.get("texto", "")
    p1 = _prog(t, 0.4, 0.45)
    if p1 > 0:
        d.text((MARGEM + 10, y - 56), "CLIENTE", font=_fonte(30, "ExtraBold"), fill=(*e.txt, 190))
        y += _balao(d, MARGEM, y, 760, f"“{objecao}”", fonte, (*e.txt, 235), e.escuro, False, p1) + 110
    # resposta sendo "digitada"
    inicio = 1.3
    if t > inicio:
        vel = min(len(resposta) / 28, max(0.8, c.get("_dur", 6) - inicio - 1.0))  # termina antes da cena acabar
        n = int(len(resposta) * _lim((t - inicio) / max(0.5, vel)))
        parcial = resposta[:n]
        if n < len(resposta) and int(t * 3) % 2 == 0:
            parcial += "|"
        tw = d.textlength("VENDEDOR", font=_fonte(30, "ExtraBold"))
        d.text((W - MARGEM - tw - 10, y - 56), "VENDEDOR", font=_fonte(30, "ExtraBold"), fill=(*e.dest, 230))
        _balao(d, MARGEM, y, 820, parcial or " ", fonte, (*e.dest, 245), e.escuro, True, _prog(t, inicio, 0.4))
    elif t > 0.9:  # "digitando..."
        x = W - MARGEM - 200
        d.rounded_rectangle((x, y, W - MARGEM, y + 100), radius=40, fill=(*e.dest, 230))
        for k in range(3):
            a = 0.5 + 0.5 * math.sin(t * 9 - k)
            d.ellipse((x + 50 + k * 40, y + 40, x + 70 + k * 40, y + 60), fill=(*e.escuro, int(120 + 135 * a)))


def cena_comparacao(img, d, e, c, t):
    y = _titulo_topo(d, e, c, t, 400) + 70
    itens = c.get("itens") or []
    ruim = itens[0] if itens else "Errado"
    bom = itens[1] if len(itens) > 1 else c.get("texto", "Certo")
    rot = (c.get("rotulos") or ["ERRADO", "CERTO"])
    fonte = _fonte(54, "Bold")
    for k, (txt, cor, sinal) in enumerate(((ruim, (220, 60, 70), "✕"), (bom, (40, 190, 110), "✓"))):
        p = sai(_prog(t, 0.4 + 0.9 * k, 0.5))
        if p <= 0:
            continue
        altura = max(300, _caixa_texto(d, txt, fonte, W - 2 * MARGEM - 80) + 150)
        x0 = MARGEM + int((-1 if k == 0 else 1) * 160 * (1 - p))
        d.rounded_rectangle((x0, y, x0 + W - 2 * MARGEM, y + altura), radius=40, fill=(*cor, int(225 * p)))
        r = rot[k] if k < len(rot) else ""
        d.text((x0 + 40, y + 30), f"{r}".upper(), font=_fonte(36, "Black"), fill=(255, 255, 255))
        ty = y + 95
        for ln in _linhas(d, txt, fonte, W - 2 * MARGEM - 80):
            d.text((x0 + 40, ty), ln, font=fonte, fill=(255, 255, 255))
            ty += int(fonte.size * 1.15)
        y += altura + 40


def cena_historia(img, d, e, c, t):
    # foto de fundo com zoom (no Quadro); aqui só o texto em baixo, entrando
    p = sai(_prog(t, 0.2, 0.6))
    y = 1180 + int(60 * (1 - p))
    if c.get("rotulo"):
        f = _fonte(34, "Black")
        tw = d.textlength(c["rotulo"].upper(), font=f)
        d.rounded_rectangle((MARGEM, y - 80, MARGEM + tw + 50, y - 20), radius=26, fill=(*e.dest, int(255 * p)))
        d.text((MARGEM + 25, y - 72), c["rotulo"].upper(), font=f, fill=e.escuro)
    fonte = _fonte(72, "Black")
    for ln in _linhas(d, c.get("titulo", ""), fonte, W - 2 * MARGEM):
        d.text((MARGEM, y), ln, font=fonte, fill=(*e.txt, int(255 * p)))
        y += int(fonte.size * 1.12)
    pt = sai(_prog(t, 0.8, 0.5))
    fonte2 = _fonte(44, "Medium")
    for ln in _linhas(d, c.get("texto", ""), fonte2, W - 2 * MARGEM):
        d.text((MARGEM, y + 20), ln, font=fonte2, fill=(*e.txt, int(225 * pt)))
        y += int(fonte2.size * 1.2)


def cena_frase(img, d, e, c, t):
    p = sai(_prog(t, 0.1, 0.6))
    fq = _fonte(300, "Black")
    d.text((MARGEM - 10, 430 - 40 * (1 - p)), "“", font=fq, fill=(*e.dest, int(200 * p)))
    fonte = _fonte(84, "Black")
    linhas = _linhas(d, c.get("titulo", ""), fonte, W - 2 * MARGEM)
    y = 720
    for k, ln in enumerate(linhas):
        pk = sai(_prog(t, 0.3 + 0.18 * k, 0.5))
        d.text((MARGEM + int(60 * (1 - pk)), y), ln, font=fonte, fill=(*e.txt, int(255 * pk)))
        y += int(fonte.size * 1.15)
    pm = sai(_prog(t, 0.4 + 0.18 * len(linhas), 0.6))
    d.rounded_rectangle((MARGEM, y + 30, MARGEM + 360 * pm, y + 44), radius=7, fill=e.dest)
    _legenda(d, e, c.get("texto", ""), t, 0.8 + 0.18 * len(linhas), y + 100)


def cena_cta(img, d, e, c, t):
    s = mola(_prog(t, 0.0, 0.6))
    if e.logo is not None:
        logo = e.logo.copy()
        lado = int(520 * max(0.05, s))
        logo.thumbnail((lado, lado))
        cx, cy = W // 2, 640
        r = max(logo.width, logo.height) // 2 + 60
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 255, 255, 235))
        img.paste(logo, (cx - logo.width // 2, cy - logo.height // 2), logo)
    y = 1020
    p = sai(_prog(t, 0.4, 0.5))
    y = _texto_centro(d, c.get("titulo", ""), _fonte(76, "Black"), y + int(30 * (1 - p)), e.txt, alfa=255 * p)
    botao = limpar(c.get("texto", "") or marca().get("chamada_padrao", "Fale com a gente"))
    pb = _prog(t, 0.9, 0.4)
    if pb > 0:
        pulso = 1 + 0.04 * math.sin(t * 6)
        fb = _fonte(44, "ExtraBold")
        linhas = _linhas(d, botao, fb, 760)[:2]
        bw = min(W - 2 * MARGEM, max(d.textlength(ln, font=fb) for ln in linhas) + 120) * pulso * mola(pb)
        bh = (len(linhas) * int(fb.size * 1.2) + 60) * pulso
        d.rounded_rectangle((W / 2 - bw / 2, y + 60, W / 2 + bw / 2, y + 60 + bh), radius=int(bh / 2), fill=e.dest)
        if pb > 0.6:
            ty = y + 60 + (bh - len(linhas) * int(fb.size * 1.2)) / 2
            for ln in linhas:
                lw = d.textlength(ln, font=fb)
                d.text(((W - lw) / 2, ty), ln, font=fb, fill=e.escuro)
                ty += int(fb.size * 1.2)


CENAS = {"gancho": cena_gancho, "numero": cena_numero, "lista": cena_lista, "etapas": cena_etapas,
         "objecao": cena_objecao, "comparacao": cena_comparacao, "historia": cena_historia, "frase": cena_frase,
         "cta": cena_cta}


# ----------------------------------------------------------------------
# render
# ----------------------------------------------------------------------
def renderizar_cena(cena: dict, duracao: float, destino: Path, inicio_global: float = 0.0, total: float = 0.0,
                    foto: Path | None = None, semente: int = 0) -> Path:
    """Gera o MP4 (sem áudio) de uma cena animada."""
    e = Estilo()
    fundo = _fundo_vivo(e, semente)
    imagem_foto = None
    if foto and Path(foto).exists():
        imagem_foto = designer._cobrir(Path(foto), W, H)
    q = Quadro(e, fundo, imagem_foto if cena.get("tipo") == "historia" else None)
    desenhar = CENAS.get(cena.get("tipo", ""), cena_gancho)
    c = {**cena, "_dur": duracao}
    destino.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
         "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
         "-threads", "2", str(destino)], stdin=subprocess.PIPE)
    assert proc.stdin
    try:
        for f in range(max(1, int(round(duracao * FPS)))):
            t = f / FPS
            img, d = q.base(t, inicio_global + t, duracao)
            desenhar(img, d, e, c, t)
            img = q.acabamento(img, d, inicio_global + t, total or duracao)
            proc.stdin.write(img.convert("RGB").tobytes())
    finally:
        proc.stdin.close()
        proc.wait()
    if proc.returncode:
        raise RuntimeError("ffmpeg falhou ao gerar a animação")
    return destino


def capa(cena: dict, destino: Path, foto: Path | None = None) -> Path:
    """Um quadro da cena já animada (para capa/prévia no painel)."""
    e = Estilo()
    imagem_foto = designer._cobrir(Path(foto), W, H) if foto and Path(foto).exists() else None
    q = Quadro(e, _fundo_vivo(e, 0), imagem_foto if cena.get("tipo") == "historia" else None)
    img, d = q.base(4.0, 4.0, 5.0)
    CENAS.get(cena.get("tipo", ""), cena_gancho)(img, d, e, {**cena, "_dur": 5.0}, 4.0)
    img = q.acabamento(img, d, 4.0, 8.0)
    destino.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(destino, "JPEG", quality=90)
    return destino
